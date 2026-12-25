"""EPA SWMM 5 as a BMI 2.0 model, in SI units, through swmm-toolkit's solver API.

One SWMM model per Python process: swmm-toolkit's solver keeps the model in
global memory, so a second model can't be open at the same time (pyswmm has the
same limit). Couple several SWMM sites by running each in its own process.
"""

from __future__ import annotations

import datetime as dt
import math
import os
import re
import sys
import tomllib
import warnings
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import numpy as np
from bmipy import Bmi
from swmm.toolkit import shared_enum as E
from swmm.toolkit import solver as S

from . import added as _add
from . import groundwater as _gw
from . import inp as _inp
from .units import CONC_QUANTITY, CONC_SI_UNITS, FLOW_UNITS, FT, LOAD_SI_UNITS, Units

GRID_SUBCATCH, GRID_NODE, GRID_OUTFALL, GRID_STORAGE, GRID_GAGE, GRID_LINK, GRID_SYSTEM = range(7)
_GRID_OBJECTS = {
    GRID_SUBCATCH: "subcatchment",
    GRID_NODE: "node",
    GRID_OUTFALL: "outfall",
    GRID_STORAGE: "storage",
    GRID_GAGE: "rain_gage",
    GRID_LINK: "link",
    GRID_SYSTEM: "system",
}

# Cumulative quantities come as three variables each, a time integral of a rate over a window: since the run's
# start (`time_integral_of_`), since the last mark() (`since-mark_time_integral_of_`), and over the last update() or
# update_until() (`last-update_time_integral_of_`). The window is a prefix on the quantity part of the name.
SINCE_START, SINCE_MARK, LAST_UPDATE = "", "since-mark_", "last-update_"
WINDOWS = (SINCE_START, SINCE_MARK, LAST_UPDATE)
TOTAL = "__time_integral_of_"


def windowed(name: str, window: str) -> str:
    """A since-start total's name with another window: ``windowed(n, SINCE_MARK)``."""
    if TOTAL not in name:
        raise ValueError(f"{name!r} isn't a total (a time_integral_of_ name)")
    return name.replace(TOTAL, f"__{window}time_integral_of_", 1)

INPUT_INFLOW = "node_water~incoming~external__volume_flow_rate"
# how long SWMM took to bring a node's set inflow from its old rate to the new: the routing step that followed the
# set, s (docs/swmm-notes.md, The step a set inflow ramps over). NaN until a node's inflow is set and SWMM has stepped
INFLOW_RAMP = "node_water~incoming~external__ramp_duration"
INPUT_RAIN = "atmosphere_water__precipitation_leq-volume_flux"
# a storage unit's withdrawal (docs/swmm-notes.md, Withdrawals from a storage unit): the rate asked (m3 s-1), taken
# only while the unit is above its minimum depth (m)
INPUT_WITHDRAWAL = "storage-unit_water__withdrawal_volume_flow_rate"
INPUT_FLOOR = "storage-unit_water__withdrawal_threshold_depth"
# a subcatchment aquifer's deep percolation (docs/swmm-notes.md, Aquifers): flux + leakance x (water table - head),
# m s-1, positive down; SWMM computes and books it at each runoff step
INPUT_DEEP_FLUX = "subcatchment_aquifer_water__deep_percolation_volume_flux"
INPUT_LEAKANCE = "subcatchment_aquifer_bottom__leakance"
INPUT_BOTTOM_HEAD = "subcatchment_aquifer_bottom_water__hydraulic_head"
# an upward deep flux stops this far below the surface (m), tapering from twice as far [A] (SwmmBmi._set_deep)
UPWARD_STOP_M = 0.15
# water added on a subcatchment as rain is (docs/swmm-notes.md, Water added on a subcatchment): m s-1 over the
# subcatchment, from the time it is set; only on the subcatchments opened for it (added_water)
INPUT_ADDED = "subcatchment_water~added__volume_flux"
_INPUTS = (INPUT_INFLOW, INPUT_RAIN, INPUT_ADDED, INPUT_WITHDRAWAL, INPUT_FLOOR, INPUT_DEEP_FLUX, INPUT_LEAKANCE,
           INPUT_BOTTOM_HEAD)
_DEEP_INPUTS = (INPUT_DEEP_FLUX, INPUT_LEAKANCE, INPUT_BOTTOM_HEAD)

_active: "SwmmBmi | None" = None

# SWMM's longest file path (consts.h); swmm_open copies the names into buffers of this length
MAXFNAME = 259


def _windows_code_page() -> int | None:
    """The ANSI code page Windows reads a C program's file names in, or None off Windows. swmm-toolkit hands SWMM
    each path as UTF-8 and SWMM's fopen reads it in this code page, so a name outside ASCII reaches the disk as
    another name unless the code page is UTF-8 (65001)."""
    if sys.platform != "win32":
        return None
    import ctypes

    return ctypes.windll.kernel32.GetACP()


@dataclass
class _Var:
    grid: int
    units: str
    read: Callable[[], np.ndarray] | None = None   # rates and states
    cumulative: str | None = None                  # key into the snapshot
    window: str = SINCE_START


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


class SwmmBmi(Bmi):
    """EPA SWMM 5 under BMI 2.0.

    ``initialize`` takes an .inp file, or a TOML file::

        inp = "campus.inp"
        run_dir = "runs/a"        # optional: where the .rpt and .out files go
        report = true             # optional: write SWMM's report at finalize
        last_update = true        # optional: false drops the last-update_ totals
        added_water = ["LAWN"]    # optional: subcatchments that take subcatchment_water~added__volume_flux
                                  # (true: every subcatchment)
        inflow_ramp = true        # optional: with a variable routing step, time the step after each set inflow

    Time is in seconds since the model's START_DATE and START_TIME. ``update``
    takes one SWMM routing step; ``update_until(t)`` lands exactly on ``t``
    (whole seconds), shortening SWMM's last routing step to get there.
    Every value is in SI: m, m2, m3, m3 s-1, m s-1, kg, kg m-3, kg s-1 (count, count m-3, count s-1 for a
    count pollutant, whose names say number in place of mass).

    ``last_update=False`` (or ``last_update = false`` in the TOML) drops the
    ``last-update_time_integral_of_`` totals, so ``update()`` no longer reads SWMM's totals
    before every step. Stepping by ``update()`` is then as fast as SWMM alone.

    ``added_water`` (a list of subcatchment names, or True for all) opens those
    subcatchments for ``subcatchment_water~added__volume_flux``: water put on
    them as rain is, from the time it is set. SWMM then runs on a copy of the
    .inp with a gage of its own for each, and its runoff clock stops wherever
    the wrapper's does (docs/swmm-notes.md, Water added on a subcatchment).
    Without it SWMM steps as it does alone.

    ``inflow_ramp`` matters only with a variable routing step. SWMM brings an
    inflow set at a node in over the routing step that follows, and
    ``node_water~incoming~external__ramp_duration`` is that step's length.
    With a fixed step it is always offered. With a variable step it is offered
    only with ``inflow_ramp``: the wrapper then takes the first routing step
    after a set alone, to time it, and SWMM's runoff clock ends with its
    routing clock at that ``update_until``'s time (docs/swmm-notes.md, The step
    a set inflow ramps over).
    """

    _name = "EPA SWMM 5 (epaswmm-bmi)"

    def __init__(self, last_update: bool = True, added_water: bool | list[str] | None = None,
                 inflow_ramp: bool = False):
        self._open = False
        self._initialized = False          # stays true after finalize: the model's metadata can still be read
        self._vars: dict[str, _Var] = {}
        self._track_last_update = last_update
        self._added_asked = added_water
        self._ramp_asked = bool(inflow_ramp)
        self._run_inp: Path | None = None

    # ------------------------------------------------------------------ setup
    def initialize(self, config_file: str | None = None) -> None:
        global _active
        if config_file is None:
            raise ValueError("initialize needs an .inp file or a TOML config")
        if _active is not None and _active._open:
            raise RuntimeError(
                "a SWMM model is already open in this process; swmm-toolkit holds one model at a time. "
                "finalize() it first, or run the second model in its own process"
            )
        self._initialized = False
        cfg_path = Path(config_file)
        if cfg_path.suffix.lower() == ".toml":
            with open(cfg_path, "rb") as f:            # TOML is UTF-8, whatever the platform's default
                cfg = tomllib.load(f)
            inp = (cfg_path.parent / cfg["inp"]).resolve()
            run_dir = (cfg_path.parent / cfg.get("run_dir", inp.parent)).resolve()
            self._write_report = bool(cfg.get("report", True))
            self._track_last_update = bool(cfg.get("last_update", self._track_last_update))
            self._added_asked = cfg.get("added_water", self._added_asked)
            self._ramp_asked = bool(cfg.get("inflow_ramp", self._ramp_asked))
        else:
            inp = cfg_path.resolve()
            run_dir = inp.parent
            self._write_report = True
        self.inp_path = inp
        self.rpt_path = run_dir / (inp.stem + ".rpt")
        self.out_path = run_dir / (inp.stem + ".out")
        for what, path in (("input file", inp), ("report", self.rpt_path), ("output file", self.out_path)):
            n = len(str(path).encode("utf-8", "surrogateescape"))
            if n > MAXFNAME:
                raise ValueError(
                    f"SWMM keeps a file's path to {MAXFNAME} bytes (MAXFNAME) and cuts a longer one, so the {what} "
                    f"would be read or written under another name; {path} is {n}. Use a shorter path or run_dir"
                )
            cp = _windows_code_page()
            if cp is not None and cp != 65001 and not str(path).isascii():
                raise ValueError(
                    f"on Windows SWMM opens files by the system's code page (cp{cp}), not UTF-8, so the {what} "
                    f"would be read or written under another name; {path} has a character outside ASCII. Use a "
                    "path of ASCII characters (run_dir for the report and output), or turn on Windows' UTF-8 "
                    "code page (Beta: Use Unicode UTF-8 for worldwide language support)"
                )
        run_dir.mkdir(parents=True, exist_ok=True)
        opened = self._added_copy(inp)

        # a failed swmm_open leaves SWMM's .inp and .rpt files open until swmm_close
        try:
            S.swmm_open(str(opened), str(self.rpt_path), str(self.out_path))
        except Exception as e:
            S.swmm_close()
            self._drop_copy()
            raise self._swmm_error("open", e) from e
        # anything that fails from here ends and closes SWMM, so the process can open a model again
        started = False
        try:
            self._report_from_the_start()
            S.swmm_start(True)
            started = True
            self._setup()
        except BaseException as e:
            if started:
                try:
                    S.swmm_end()
                except Exception:
                    pass                                # the first error is the one to report
            S.swmm_close()                              # SWMM's report is complete once closed
            self._drop_copy()
            err = self._swmm_error("start", e) if isinstance(e, Exception) else e
            if err is e:
                raise
            raise err from e
        self._open = True
        self._initialized = True
        _active = self

    def _added_copy(self, inp: Path) -> Path:
        """The .inp SWMM opens: the model's own, or, with subcatchments opened for added water, a copy beside it with a
        gage of their own for each (added.py). Beside it, since SWMM reads the files an .inp names from its folder."""
        self._run_inp = None
        self._added_names: list[str] = []
        self._added_gages: list[str] = []
        asked = self._added_asked
        if asked is None or asked is False or (isinstance(asked, (list, tuple)) and not asked):
            return inp
        if _add.WHY_NOT:
            raise ValueError(f"added_water: SWMM can't take water added during the run here: {_add.WHY_NOT}")
        secs = _inp.read_sections(inp)
        subs = [row[0] for row in secs.get("SUBCATCHMENTS", []) if row]
        if asked is True:
            names = subs
        elif isinstance(asked, (list, tuple)) and all(isinstance(n, str) for n in asked):
            names = list(dict.fromkeys(asked))
            unknown = [n for n in names if n not in subs]
            if unknown:
                raise ValueError(f"added_water: {inp.name} has no subcatchments {unknown}")
        else:
            raise ValueError(f"added_water: a list of subcatchment names, or true for all; not {asked!r}")
        opts = {row[0].upper(): row[1].upper() for row in secs.get("OPTIONS", []) if len(row) >= 2}
        if opts.get("IGNORE_RAINFALL") == "YES":
            raise ValueError("added_water: the model ignores rainfall (IGNORE_RAINFALL YES), and the water is put on "
                             "as rain")
        temps = [row for row in secs.get("TEMPERATURE", []) if row and row[0].upper() in ("TIMESERIES", "FILE")]
        if temps and opts.get("IGNORE_SNOWMELT") != "YES":
            raise ValueError(
                "added_water: the model has air temperatures and doesn't ignore snowmelt, so below its dividing "
                "temperature SWMM turns a gage's water to snow, and the water is put on through a gage. Not built: "
                "it needs the water added after SWMM's snow split, inside the solver (docs/swmm-notes.md, Water added "
                "on a subcatchment)")
        taken = {row[0] for rows in secs.values() for row in rows if row}
        gages, series = _add.gage_lines(len(names), taken)
        run = inp.with_name(f".{inp.stem}.added-water.{os.getpid()}.inp")
        n = len(str(run).encode("utf-8", "surrogateescape"))
        if n > MAXFNAME:
            raise ValueError(f"SWMM keeps a file's path to {MAXFNAME} bytes (MAXFNAME); the run's copy of the input "
                             f"file, {run}, is {n}. Use a shorter path")
        text = inp.read_text(encoding="utf-8", errors="surrogateescape")
        run.write_text(_add.run_copy(text, gages, series), encoding="utf-8", errors="surrogateescape")
        self._run_inp, self._added_names, self._added_gages = run, names, gages
        return run

    def _drop_copy(self) -> None:
        if self._run_inp is not None:
            self._run_inp.unlink(missing_ok=True)

    def _open_added(self) -> None:
        """Point each subcatchment opened for added water at its own gage (added.py)."""
        nsub = self._n[GRID_SUBCATCH]
        self._add = None
        self._added_rate = np.zeros(nsub)      # set, m s-1
        self._added_applied = np.zeros(nsub)   # over the last piece SWMM ran, m s-1
        self._added_vol = np.zeros(nsub)       # put on since the start, m3
        self._added_on = np.zeros(nsub, dtype=bool)
        if self._run_inp is None:
            return
        u = self.units
        subs = self._ids[GRID_SUBCATCH]
        self._add = _add.Clock(subs, [u.area_internal(S.subcatch_get_parameter(i, E.SubcatchProperty.AREA))
                                      for i in range(nsub)])
        every = [S.project_get_id(E.ObjectType.GAGE, i) for i in range(S.project_get_count(E.ObjectType.GAGE))]
        self._add_own: list[tuple[int, int, int]] = []     # (subcatchment, its own gage or -1, its added gage)
        for name, g in zip(self._added_names, self._added_gages):
            j, h = subs.index(name), every.index(g)
            self._add_own.append((j, self._add.gage_of(j), h))
            self._add.point(j, h)
            S.raingage_set_precipitation(h, 0.0)           # through the API from now: used, no co-gage
            self._added_on[j] = True
        self._end_ms = self._add.total

    def _setup(self) -> None:
        inp = self.inp_path
        self.units = Units(FLOW_UNITS[int(S.simulation_get_unit(E.UnitProperty.FLOW_UNIT))])
        self._sections = _inp.read_sections(inp)
        self._read_objects()
        start = dt.datetime(*S.simulation_get_datetime(E.TimeProperty.START_DATE))
        end = dt.datetime(*S.simulation_get_datetime(E.TimeProperty.END_DATE))
        self.start_datetime = start
        self._end = (end - start).total_seconds()
        self._t = 0.0
        self._route_step = float(S.simulation_get_parameter(E.SimSetting.ROUTE_STEP))
        self._inflow = np.zeros(self._n[GRID_NODE])
        self._inflow_set = np.zeros(self._n[GRID_NODE], dtype=bool)
        nst = self._n[GRID_STORAGE]
        self._wd_asked = np.zeros(nst)     # the rate asked of each storage unit, m3 s-1
        self._wd_floor = np.zeros(nst)     # its minimum depth, m
        self._wd_now = np.zeros(nst)       # the rate taken over the step just run, m3 s-1
        self._withdrawn = np.zeros(nst)    # taken since the start, m3
        self._rain = np.zeros(self._n[GRID_GAGE])
        self._rain_set = np.zeros(self._n[GRID_GAGE], dtype=bool)
        self._open_aquifers()
        self._open_added()
        self._open_ramp()
        self._define_vars()
        self._cache = None
        self._start_snap = self._snapshot()
        self._mark_snap = self._start_snap
        self._before = self._start_snap

    def _open_ramp(self) -> None:
        """The step a set inflow ramps over (docs/swmm-notes.md): known with a fixed routing step; with a variable
        one, timed where asked (inflow_ramp) and SWMM's clock can be reached."""
        n = self._n[GRID_NODE]
        self._ramp = np.full(n, np.nan)             # per node: the routing step after its inflow was last set, s
        self._ramp_pending = np.zeros(n, dtype=bool)  # set since SWMM last stepped
        self._variable = _inp.variable_step(self._sections)
        self._steps = None                          # SWMM's clock, where a step is taken alone
        self._ramp_on = not self._variable
        if not (self._variable and self._ramp_asked):
            return
        why = _add.steps_library()[1]
        if not why and _inp.averaged_report(self._sections):
            # the routing duration is brought up to date by a stride of no seconds, which saves no results but
            # would add the current state to SWMM's averages once more
            why = "the model reports averages ([REPORT] AVERAGES YES)"
        if why:
            warnings.warn(f"inflow_ramp: {INFLOW_RAMP} isn't offered with {self.inp_path.name}'s variable routing "
                          f"step: {why}", stacklevel=5)
            return
        self._steps = _add.Steps()
        self._steps_end = self._steps.total
        self._ramp_on = True

    def _ramp_took(self, seconds: float) -> None:
        """The routing step just run was the first since these nodes' inflows were set."""
        self._ramp[self._ramp_pending] = seconds
        self._ramp_pending[:] = False

    def _first_step(self, stop: float) -> None:
        """One routing step alone, timed: the step a stride to ``stop`` (ms; SWMM's TotalDuration is there) would
        start with. SWMM's own copy of the duration follows TotalDuration only as a stride ends, so a stride of no
        seconds brings it there first; it runs no step. A stride shorter than the routing step caps the step at
        its whole seconds (swmm_stride), and so does this."""
        c = self._steps
        now = c.routing_time()
        S.swmm_stride(0)
        route = c.route
        n = max(1, math.ceil((stop - now) / 1000.0 - 1e-9))
        if n < route:
            c.route = float(n)
        try:
            S.swmm_step()
        finally:
            c.route = route
        ms = c.routing_time() - now
        if ms <= 0.0:
            raise RuntimeError(f"SWMM didn't advance from {now / 1000.0} s")
        whole = round(ms)                 # a variable step is whole milliseconds (dynwave_getRoutingStep)
        self._ramp_took((whole if abs(ms - whole) < 1e-3 else ms) / 1000.0)

    def _timed_until(self, time: float) -> None:
        """Run to ``time`` (s) with the first routing step taken alone and timed (a variable step, inflows set since
        the last step): the same routing steps as one stride there. SWMM's TotalDuration is lowered to ``time``
        for it, since the rest strides from a time that isn't whole seconds, so a runoff step ends there too."""
        c = self._steps
        stop = min(time * 1000.0, self._steps_end)
        c.total = stop
        try:
            self._first_step(stop)
            left = (stop - c.routing_time()) / 1000.0
            if left > 1e-9:
                S.swmm_stride(max(1, math.ceil(left - 1e-9)))
        finally:
            c.total = self._steps_end
        S.swmm_stride(0)                  # SWMM's copy of the duration back at the run's, so update() still steps
        self._t = c.routing_time() / 1000.0
        self._cache = None

    def _open_aquifers(self) -> None:
        """The aquifer hooks (groundwater.py), where the model has aquifers and the hooks load."""
        self._gw = None
        nsub = self._n[GRID_SUBCATCH]
        self._deep = {k: np.zeros(nsub) for k in _DEEP_INPUTS}
        self._deep[INPUT_BOTTOM_HEAD][:] = np.nan
        self._deep_set = np.zeros(nsub, dtype=bool)
        if not self._sections.get("GROUNDWATER"):
            return
        if _gw.WHY_NOT:
            warnings.warn(
                f"{self.inp_path.name} has aquifers, but their variables aren't offered: {_gw.WHY_NOT}",
                stacklevel=5,
            )
            return
        areas = [self.units.area_internal(S.subcatch_get_parameter(i, E.SubcatchProperty.AREA)) for i in range(nsub)]
        self._gw = _gw.Hooks(self._ids[GRID_SUBCATCH], areas)
        self._gw_idx = np.array(self._gw.indices(), dtype=np.intp)
        self._gw_bottom = np.full(nsub, np.nan)
        for j in self._gw_idx:
            self._gw_bottom[j] = self._gw.gw(int(j)).bottomElev * FT

    def _water_table(self) -> np.ndarray:
        out = np.full(self._n[GRID_SUBCATCH], np.nan)
        for j in self._gw_idx:
            out[j] = self._gw.state(int(j))[1] * FT
        return out

    def _aquifer_volume(self) -> np.ndarray:
        out = np.zeros(self._n[GRID_SUBCATCH])
        for j in self._gw_idx:
            out[j] = self.units.internal_volume(self._gw.volume(int(j)) * self._gw.area(int(j)))
        return out

    def _set_deep(self, inds: np.ndarray) -> None:
        """Write each subcatchment's deep percolation as SWMM's DEEP expression, in its user units:
        q = flux + leakance x (water table - head), with HGW the water table's height above the aquifer's bottom.

        An upward q tapers to 0 as the water table rises from 2 UPWARD_STOP_M to UPWARD_STOP_M below the surface
        (HGS): with the upper zone thinner than that, SWMM's clamps on its moisture make water (gwater.c: evaporation
        from a zone millimetres thick drives its moisture below the wilting point, which is then reset). The taper is
        smooth, so SWMM's adaptive integration of the zones follows it within a step."""
        u = self.units
        per_m = u.to_length(1.0)                      # user length per m
        for j in inds:
            j = int(j)
            q0, k, h = (float(self._deep[n][j]) for n in _DEEP_INPUTS)
            if k > 0.0 and not math.isfinite(h):
                raise ValueError(f"{INPUT_LEAKANCE}: subcatchment {self._ids[GRID_SUBCATCH][j]!r} has a leakance "
                                 f"but no {INPUT_BOTTOM_HEAD}; set the head first")
            a = u.to_rain_rate(q0 - (k * (h - self._gw_bottom[j]) if k > 0.0 else 0.0))
            b = u.to_rain_rate(k) / per_m             # user rain rate per user length
            e = f"({_num(a)} + {_num(b)} * HGW)"
            d = _num(u.to_length(UPWARD_STOP_M))
            r = f"((HGS - HGW - {d}) / {d})"              # 1 at 2 d below the surface, 0 at d
            room = f"({r} * STEP({r}) - ({r} - 1) * STEP({r} - 1))"
            expr = f"{e} * (1 - STEP(0 - {e}) * (1 - {room}))"
            self._gw.set_deep_expression(self._ids[GRID_SUBCATCH][j], expr)
            self._deep_set[j] = True

    def _swmm_error(self, what: str, err: Exception) -> Exception:
        """swmm-toolkit raises a bare Exception with SWMM's error code ("ERROR 200: one or more errors in input
        file"). SWMM writes the errors themselves, with the line of the .inp at fault, to its report; they are added
        to the message. Other exceptions pass through as they are."""
        if type(err) is not Exception:
            return err
        found: list[str] = []
        try:
            lines = self.rpt_path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            lines = []
        for i, line in enumerate(lines):
            if line.strip().startswith("ERROR"):
                found.append(line.strip())
                nxt = lines[i + 1].strip() if i + 1 < len(lines) else ""
                if nxt and not nxt.startswith("ERROR"):
                    found.append("    " + nxt)               # the .inp line SWMM quotes
        msg = f"SWMM couldn't {what} {self.inp_path}: {str(err).strip()}"
        if found:
            msg += f"\nfrom its report, {self.rpt_path}:\n" + "\n".join(found)
        return RuntimeError(msg)

    def _report_from_the_start(self) -> None:
        """SWMM keeps node, outfall and storage statistics only from its report's start (stats.c,
        stats_updateFlowStats). The volumes and loads built on them (node lateral inflow and flooding, storage
        losses, outfall loads) would leave out the days before it, so the report is moved to the start."""
        start = S.simulation_get_datetime(E.TimeProperty.START_DATE)
        report = S.simulation_get_datetime(E.TimeProperty.REPORT_DATE)
        if list(report) != list(start):
            warnings.warn(
                f"{Path(self.inp_path).name}: SWMM's report started {dt.datetime(*report)}, after the run's start "
                f"{dt.datetime(*start)}; it now starts with the run, so SWMM keeps, from the first step, the statistics "
                "the node, outfall and storage volumes come from (its report and output file cover the whole run)",
                stacklevel=3,
            )
            S.simulation_set_datetime(E.TimeProperty.REPORT_DATE, *start)

    def _read_objects(self) -> None:
        def ids(t):
            return [S.project_get_id(t, i) for i in range(S.project_get_count(t))]

        self._ids = {
            GRID_SUBCATCH: ids(E.ObjectType.SUBCATCH),
            GRID_NODE: ids(E.ObjectType.NODE),
            GRID_GAGE: ids(E.ObjectType.GAGE),
            GRID_LINK: ids(E.ObjectType.LINK),
            GRID_SYSTEM: ["system"],
        }
        # the gages of their own for added water come after the model's (added.py) and aren't offered
        hidden = set(self._added_gages)
        self._ids[GRID_GAGE] = [g for g in self._ids[GRID_GAGE] if g not in hidden]
        types = [S.node_get_type(i) for i in range(len(self._ids[GRID_NODE]))]
        self._outfalls = [i for i, t in enumerate(types) if t == E.NodeType.OUTFALL]
        self._storages = [i for i, t in enumerate(types) if t == E.NodeType.STORAGE]
        self._ids[GRID_OUTFALL] = [self._ids[GRID_NODE][i] for i in self._outfalls]
        self._ids[GRID_STORAGE] = [self._ids[GRID_NODE][i] for i in self._storages]
        self._n = {g: len(v) for g, v in self._ids.items()}
        # SWMM keeps node, outfall and storage statistics only in a model with links (stats.c, stats_open;
        # routing.c calls stats_updateFlowStats only then). Without links swmm-toolkit's getters for them read
        # unallocated memory and crash, so the volumes and loads built on them aren't offered.
        self._has_node_stats = self._n[GRID_LINK] > 0
        if not self._has_node_stats:
            warnings.warn(
                f"{self.inp_path.name} has no links, so SWMM keeps no node, outfall or storage statistics: "
                "node lateral inflow and flooding volumes, storage losses and outfall loads aren't available",
                stacklevel=4,
            )

        if self._storages and _inp.variable_step(self._sections):
            warnings.warn(
                f"{self.inp_path.name} routes with a variable step, so its storage units' own evaporation and "
                "seepage (storage-unit_water__time_integral_of_evaporation_volume_flow_rate, storage-unit_water__time_integral_of_exfiltration_volume_flow_rate) aren't what left "
                "them: SWMM sums each step's loss rate times that step, while a unit's volume loses the mean of the "
                "last step's rate and this one's. The system's terms (drainage-system_water__time_integral_of_evaporation_volume_flow_rate, "
                "drainage-system_water__time_integral_of_exfiltration_volume_flow_rate) are what left. Use a fixed routing step where a unit's "
                "own losses matter (docs/swmm-notes.md, Storage losses)",
                stacklevel=4,
            )

        for first, others, series in _inp.shared_rain_series(self._sections):
            warnings.warn(
                f"{self.inp_path.name}: rain gages {', '.join([first, *others])} read the same time series "
                f"{series}. SWMM reads it once, for {first}, and {', '.join(others)} take {first}'s rain, so rain set "
                f"on {first} through the API falls on {', '.join(others)} too, until each is set itself. Give each "
                "gage its own series to set them apart",
                stacklevel=4,
            )

        self.pollutants = ids(E.ObjectType.POLLUT)
        units = _inp.pollutant_units(self._sections)
        self._conc_units = []
        for p in self.pollutants:
            u = units.get(p)
            if u not in CONC_SI_UNITS:
                raise ValueError(f"pollutant {p!r}: concentration units {u!r} not read from {self.inp_path}")
            self._conc_units.append(u)
        slugs = [_slug(p) for p in self.pollutants]
        if len(set(slugs)) != len(slugs):
            raise ValueError(f"pollutant names {self.pollutants} collide once made into variable names")
        self._pslug = slugs

        u = self.units
        self._sub_area = np.array(
            [u.area(S.subcatch_get_parameter(i, E.SubcatchProperty.AREA)) for i in range(self._n[GRID_SUBCATCH])]
        )
        self._total_area_ft2 = sum(
            u.area_internal(S.subcatch_get_parameter(i, E.SubcatchProperty.AREA))
            for i in range(self._n[GRID_SUBCATCH])
        )
        coords = _inp.coordinates(self._sections)
        self._xy = {}
        for g, kind in ((GRID_SUBCATCH, "subcatchment"), (GRID_NODE, "node"), (GRID_GAGE, "gage")):
            self._xy[g] = np.array([coords[kind].get(n, (math.nan, math.nan)) for n in self._ids[g]]).reshape(-1, 2)
        self._xy[GRID_OUTFALL] = self._xy[GRID_NODE][self._outfalls].reshape(-1, 2)
        self._xy[GRID_STORAGE] = self._xy[GRID_NODE][self._storages].reshape(-1, 2)
        self._xy[GRID_LINK] = np.full((self._n[GRID_LINK], 2), math.nan)
        self._xy[GRID_SYSTEM] = np.full((1, 2), math.nan)

    # ---------------------------------------------------------- the variables
    def _define_vars(self) -> None:
        u = self.units
        v = self._vars = {}                 # an instance initialized again starts from no variables
        nsub, nnode, ngage, nlink = (self._n[g] for g in (GRID_SUBCATCH, GRID_NODE, GRID_GAGE, GRID_LINK))

        def sub(result, conv):
            return lambda: np.array([conv(S.subcatch_get_result(i, result)) for i in range(nsub)])

        def node(result, conv, idx=None):
            def f():
                ii = range(nnode) if idx is None else idx
                return np.array([conv(S.node_get_result(i, result)) for i in ii])
            return f

        def link(result, conv):
            return lambda: np.array([conv(S.link_get_result(i, result)) for i in range(nlink)])

        R = E.SubcatchResult
        v["subcatchment__area"] = _Var(GRID_SUBCATCH, "m2", lambda: self._sub_area.copy())
        rain_rate = sub(R.RAIN, u.rain_rate)
        if self._add is not None:
            # SWMM's rain on a subcatchment opened for added water is its gage's rain and the water; the water is apart
            def precip():
                return rain_rate() - self._added_applied
        else:
            precip = rain_rate
        v["subcatchment_water__precipitation_leq-volume_flux"] = _Var(GRID_SUBCATCH, "m s-1", precip)
        if self._add is not None:
            v[INPUT_ADDED] = _Var(GRID_SUBCATCH, "m s-1", lambda: self._added_rate.copy())
        v["subcatchment_water__evaporation_volume_flux"] = _Var(GRID_SUBCATCH, "m s-1", sub(R.EVAPORATION, u.evap_rate))
        v["subcatchment_water__infiltration_volume_flux"] = _Var(GRID_SUBCATCH, "m s-1", sub(R.INFILTRATION, u.rain_rate))
        v["subcatchment_water__runon_volume_flow_rate"] = _Var(GRID_SUBCATCH, "m3 s-1", sub(R.RUNON, u.flow))
        v["subcatchment_water__runoff_volume_flow_rate"] = _Var(GRID_SUBCATCH, "m3 s-1", sub(R.RUNOFF, u.flow))

        if self._gw is not None:
            v["subcatchment_aquifer_sat-zone_top__elevation"] = _Var(GRID_SUBCATCH, "m", self._water_table)
            v["subcatchment_aquifer_water__volume"] = _Var(GRID_SUBCATCH, "m3", self._aquifer_volume)
            v[INPUT_DEEP_FLUX] = _Var(GRID_SUBCATCH, "m s-1", lambda: self._deep[INPUT_DEEP_FLUX].copy())
            v[INPUT_LEAKANCE] = _Var(GRID_SUBCATCH, "s-1", lambda: self._deep[INPUT_LEAKANCE].copy())
            v[INPUT_BOTTOM_HEAD] = _Var(GRID_SUBCATCH, "m", lambda: self._deep[INPUT_BOTTOM_HEAD].copy())

        N = E.NodeResult
        v["node_water__depth"] = _Var(GRID_NODE, "m", node(N.DEPTH, u.length))
        v["node_water__hydraulic_head"] = _Var(GRID_NODE, "m", node(N.HEAD, u.length))
        v["node_water__volume"] = _Var(GRID_NODE, "m3", node(N.VOLUME, u.volume))
        v["node_water~incoming__volume_flow_rate"] = _Var(GRID_NODE, "m3 s-1", node(N.TOTAL_INFLOW, u.flow))
        v["node_water~incoming~lateral__volume_flow_rate"] = _Var(GRID_NODE, "m3 s-1", node(N.LATERAL_INFLOW, u.flow))
        v["node_water~outgoing__volume_flow_rate"] = _Var(GRID_NODE, "m3 s-1", node(N.TOTAL_OUTFLOW, u.flow))
        v["node_water__flooding_volume_flow_rate"] = _Var(GRID_NODE, "m3 s-1", node(N.FLOOD, u.flow))
        v[INPUT_INFLOW] = _Var(GRID_NODE, "m3 s-1", lambda: self._inflow.copy())
        if self._ramp_on:
            v[INFLOW_RAMP] = _Var(GRID_NODE, "s", lambda: self._ramp.copy())

        v["outfall_water__volume_flow_rate"] = _Var(
            GRID_OUTFALL, "m3 s-1", node(N.TOTAL_INFLOW, u.flow, self._outfalls)
        )
        # a pollutant's quantity follows its units in the .inp: mass (MG/L, UG/L) or number (#/L)
        for p, (slug, cu) in enumerate(zip(self._pslug, self._conc_units)):
            q = CONC_QUANTITY[cu]
            v[f"outfall_water_{slug}__{q}_concentration"] = _Var(
                GRID_OUTFALL, CONC_SI_UNITS[cu], self._outfall_conc(p)
            )
            v[f"outfall_water_{slug}__{q}_flow_rate"] = _Var(
                GRID_OUTFALL, CONC_SI_UNITS[cu].replace(" m-3", " s-1"), self._outfall_load_rate(p)
            )

        v["storage-unit_water__volume"] = _Var(GRID_STORAGE, "m3", node(N.VOLUME, u.volume, self._storages))
        v["storage-unit_water__depth"] = _Var(GRID_STORAGE, "m", node(N.DEPTH, u.length, self._storages))
        v[INPUT_WITHDRAWAL] = _Var(GRID_STORAGE, "m3 s-1", lambda: self._wd_asked.copy())
        v[INPUT_FLOOR] = _Var(GRID_STORAGE, "m", lambda: self._wd_floor.copy())

        def rain():
            # a set value is held until set again; elsewhere, the gage's rain at the last runoff step
            own = np.array([u.rain_rate(S.raingage_get_precipitation(i, E.RainResult.TOTAL)) for i in range(ngage)])
            return np.where(self._rain_set, self._rain, own)

        v[INPUT_RAIN] = _Var(GRID_GAGE, "m s-1", rain)

        L = E.LinkResult
        v["link_water__volume_flow_rate"] = _Var(GRID_LINK, "m3 s-1", link(L.FLOW, u.flow))
        v["link_water__depth"] = _Var(GRID_LINK, "m", link(L.DEPTH, u.length))
        v["link_water__volume"] = _Var(GRID_LINK, "m3", link(L.VOLUME, u.volume))

        v["drainage-system_water__volume"] = _Var(GRID_SYSTEM, "m3", lambda: np.array([self._routing_storage()]))
        v["land_surface_water__volume"] = _Var(GRID_SYSTEM, "m3", lambda: np.array([self._surface_storage()[0]]))
        v["land_surface_snowpack__liquid-equivalent_volume"] = _Var(
            GRID_SYSTEM, "m3", lambda: np.array([self._surface_storage()[1]])
        )

        # cumulative quantities: (snapshot key, grid, the since-start total's name, units)
        cum = [
            ("sub.precip", GRID_SUBCATCH, "subcatchment_water__time_integral_of_precipitation_leq-volume_flow_rate", "m3"),
            ("sub.runon", GRID_SUBCATCH, "subcatchment_water__time_integral_of_runon_volume_flow_rate", "m3"),
            ("sub.evap", GRID_SUBCATCH, "subcatchment_water__time_integral_of_evaporation_volume_flow_rate", "m3"),
            ("sub.infil", GRID_SUBCATCH, "subcatchment_water__time_integral_of_infiltration_volume_flow_rate", "m3"),
            ("sub.runoff", GRID_SUBCATCH, "subcatchment_water__time_integral_of_runoff_volume_flow_rate", "m3"),
            ("node.total", GRID_NODE, "node_water~incoming__time_integral_of_volume_flow_rate", "m3"),
            ("out.volume", GRID_OUTFALL, "outfall_water__time_integral_of_volume_flow_rate", "m3"),
            ("stor.withdrawn", GRID_STORAGE, "storage-unit_water__time_integral_of_withdrawal_volume_flow_rate", "m3"),
            ("sys.withdrawn", GRID_SYSTEM, "drainage-system_water__time_integral_of_withdrawal_volume_flow_rate", "m3"),
        ]
        if self._add is not None:
            cum += [
                ("sub.added", GRID_SUBCATCH, "subcatchment_water~added__time_integral_of_volume_flow_rate", "m3"),
                ("surf.added", GRID_SYSTEM, "land_surface_water~added__time_integral_of_volume_flow_rate", "m3"),
            ]
        if self._gw is not None:
            cum += [
                ("sub.gw.deep", GRID_SUBCATCH, "subcatchment_aquifer_water__time_integral_of_deep_percolation_volume_flow_rate", "m3"),
                ("sub.gw.lat", GRID_SUBCATCH, "subcatchment_aquifer_water~outgoing~lateral__time_integral_of_volume_flow_rate", "m3"),
            ]
        if self._has_node_stats:
            cum += [
                ("node.lateral", GRID_NODE, "node_water~incoming~lateral__time_integral_of_volume_flow_rate", "m3"),
                ("node.flood", GRID_NODE, "node_water__time_integral_of_flooding_volume_flow_rate", "m3"),
                ("stor.evap", GRID_STORAGE, "storage-unit_water__time_integral_of_evaporation_volume_flow_rate", "m3"),
                ("stor.exfil", GRID_STORAGE, "storage-unit_water__time_integral_of_exfiltration_volume_flow_rate", "m3"),
            ]
        for key, _, name in _ROUTING_TERMS:
            cum.append((f"sys.{key}", GRID_SYSTEM, name, "m3"))
        for key, _, name in _RUNOFF_TERMS:
            cum.append((f"surf.{key}", GRID_SYSTEM, name, "m3"))
        for p, (slug, cu) in enumerate(zip(self._pslug, self._conc_units)):
            q = CONC_QUANTITY[cu]
            cum.append((f"sub.load.{p}", GRID_SUBCATCH, f"subcatchment_water_{slug}__time_integral_of_washoff_{q}_flow_rate",
                        LOAD_SI_UNITS[cu]))
        for p, (slug, cu) in enumerate(zip(self._pslug, self._conc_units)):
            if not self._has_node_stats:
                break
            cum.append((f"out.load.{p}", GRID_OUTFALL, f"outfall_water_{slug}__time_integral_of_{CONC_QUANTITY[cu]}_flow_rate",
                        LOAD_SI_UNITS[cu]))
        for key, grid, total, units in cum:
            for w in WINDOWS:
                if w == LAST_UPDATE and not self._track_last_update:
                    continue
                v[windowed(total, w)] = _Var(grid, units, cumulative=key, window=w)

        # a variable on a grid with no objects (no subcatchments, no storage units, no gages) isn't offered:
        # BMI has no zero-length variables
        for name in [n for n, var in v.items() if self._n[var.grid] == 0]:
            del v[name]

    def _outfall_conc(self, p):
        cu = self._conc_units[p]

        def f():
            return np.array(
                [self.units.concentration(S.node_get_pollutant(i, E.NodePollutant.QUALITY)[p], cu) for i in self._outfalls]
            )
        return f

    def _outfall_load_rate(self, p):
        cu = self._conc_units[p]

        def f():
            q = np.array([self.units.flow(S.node_get_result(i, E.NodeResult.TOTAL_INFLOW)) for i in self._outfalls])
            c = np.array(
                [self.units.concentration(S.node_get_pollutant(i, E.NodePollutant.QUALITY)[p], cu) for i in self._outfalls]
            )
            return q * c
        return f

    # ------------------------------------------------- cumulative bookkeeping
    def _routing_storage(self) -> float:
        # the toolkit hands over the routing totals' storage unconverted (ft3)
        return self.units.internal_volume(S.system_get_routing_totals().finalStorage)

    def _surface_storage(self) -> tuple[float, float]:
        t = S.system_get_runoff_totals()
        a = self._total_area_ft2
        if a == 0.0:                  # no subcatchments: SWMM's depths are 0/0
            return 0.0, 0.0
        return self.units.depth_over_area(t.finalStorage, a), self.units.depth_over_area(t.finalSnowCover, a)

    def _snapshot(self) -> dict[str, np.ndarray]:
        """Every cumulative quantity now, in SI."""
        u = self.units
        snap: dict[str, np.ndarray] = {}
        nsub = self._n[GRID_SUBCATCH]
        st = [S.subcatch_get_stats(i) for i in range(nsub)]
        snap["sub.precip"] = np.array([u.depth(s.precip) for s in st]) * self._sub_area
        if self._add is not None:
            # SWMM books the added water as its rain; it is booked apart here, and the precipitation is the gage's
            snap["sub.precip"] = snap["sub.precip"] - self._added_vol
            snap["sub.added"] = self._added_vol.copy()
        snap["sub.runon"] = np.array([u.volume(s.runon) for s in st])
        snap["sub.evap"] = np.array([u.volume(s.evap) for s in st])
        snap["sub.infil"] = np.array([u.volume(s.infil) for s in st])
        snap["sub.runoff"] = np.array([u.volume(s.runoff) for s in st])
        if self.pollutants and nsub:
            w = [S.subcatch_get_pollutant(i, E.SubcatchPollutant.TOTAL_LOAD) for i in range(nsub)]
            for p, cu in enumerate(self._conc_units):
                snap[f"sub.load.{p}"] = np.array([u.subcatchment_load(w[i][p], cu) for i in range(nsub)])
        if self._gw is not None:
            deep, lat = np.zeros(nsub), np.zeros(nsub)
            for j in self._gw_idx:
                g, a = self._gw.gw(int(j)), self._gw.area(int(j))
                deep[j] = u.internal_volume(g.stats.deepFlow * a)
                lat[j] = u.internal_volume(g.stats.latFlow * a)
            snap["sub.gw.deep"], snap["sub.gw.lat"] = deep, lat
            t = self._gw.totals()
            for key in ("infil", "upperEvap", "lowerEvap", "lowerPerc", "gwater"):
                snap[f"gw.{key}"] = np.array([u.internal_volume(getattr(t, key))])
            snap["gw.initStorage"] = np.array([u.internal_volume(t.initStorage)])
            snap["gw.storage"] = np.array([self._aquifer_volume().sum()])
        nn = self._n[GRID_NODE]
        total = np.array([u.volume(S.node_get_total_inflow(i)) for i in range(nn)])
        snap["node.total"] = total
        snap["out.volume"] = total[self._outfalls]
        snap["stor.withdrawn"] = self._withdrawn.copy()
        snap["sys.withdrawn"] = np.array([self._withdrawn.sum()])
        if self._has_node_stats:
            ns = [S.node_get_stats(i) for i in range(nn)]
            snap["node.lateral"] = np.array([u.volume(s.totLatFlow) for s in ns])
            snap["node.flood"] = np.array([u.volume(s.volFlooded) for s in ns])
            ss = [S.storage_get_stats(i) for i in self._storages]
            snap["stor.evap"] = np.array([u.volume(s.evapLosses) for s in ss])
            snap["stor.exfil"] = np.array([u.volume(s.exfilLosses) for s in ss])
        rt = S.system_get_routing_totals()
        for key, *_ in _ROUTING_TERMS:
            snap[f"sys.{key}"] = np.array([u.volume(getattr(rt, key))])
        # SWMM books a negative lateral flow as the system's outflow (massbal.c); the withdrawals are taken out of it
        # and booked as their own term, so the outflow is what left through the outfalls
        snap["sys.outflow"] = snap["sys.outflow"] - self._withdrawn.sum()
        snap["sys.storage"] = np.array([u.internal_volume(rt.finalStorage)])
        snap["sys.initStorage"] = np.array([u.internal_volume(rt.initStorage)])
        snap["sys.pctError"] = np.array([rt.pctError])
        ro = S.system_get_runoff_totals()
        a = self._total_area_ft2

        def surf(key):
            # with no subcatchments SWMM's runoff depths are 0/0; there is no land surface
            return np.array([u.depth_over_area(getattr(ro, key), a) if a > 0.0 else 0.0])

        for key, *_ in _RUNOFF_TERMS:
            snap[f"surf.{key}"] = surf(key)
        if self._add is not None:
            snap["surf.added"] = np.array([self._added_vol.sum()])
            snap["surf.rainfall"] = snap["surf.rainfall"] - snap["surf.added"]
        for key in ("initStorage", "finalStorage", "initSnowCover", "finalSnowCover"):
            snap[f"surf.{key}"] = surf(key)
        snap["surf.pctError"] = np.array([ro.pctError])
        if self.pollutants and self._has_node_stats:
            os_ = [S.outfall_get_stats(i) for i in self._outfalls]
            for p, cu in enumerate(self._conc_units):
                if cu == "#/L":
                    loads = [u.load_internal(u.count_from_log(o.get_totalLoad(p)), cu) for o in os_]
                else:
                    loads = [u.load(o.get_totalLoad(p), cu) for o in os_]
                snap[f"out.load.{p}"] = np.array(loads)
        return snap

    def _now(self) -> dict[str, np.ndarray]:
        if self._cache is None:
            self._cache = self._snapshot()
        return self._cache

    def mark(self) -> None:
        """Start the ``since-mark_time_integral_of_`` totals from now (a ledger day's start)."""
        self._check_open()
        self._mark_snap = self._now()

    def continuity(self) -> dict[str, dict[str, float]]:
        """SWMM's runoff, flow routing and (where the model has aquifers) groundwater continuity since the run's
        start, in m3. With added water the land surface has ``added_water`` beside ``precipitation``, which is then
        the gages' rain alone.

        The terms are SWMM's own totals (``system_get_runoff_totals`` and
        ``system_get_routing_totals``), converted exactly. ``residual`` is what
        is left when the inflows, outflows and storage change are summed;
        ``swmm_error_pct`` is SWMM's continuity error as it computes it.
        """
        self._check_open()
        n = self._now()
        s0 = self._start_snap

        def g(k):
            return float(n[k][0] - s0[k][0])

        surf = {name: g(f"surf.{key}") for key, name, _ in _RUNOFF_TERMS}
        surf["initial_stored"] = float(n["surf.initStorage"][0])
        surf["final_stored"] = float(n["surf.finalStorage"][0])
        surf["initial_snow"] = float(n["surf.initSnowCover"][0])
        surf["final_snow"] = float(n["surf.finalSnowCover"][0])
        if self._add is not None:
            surf["added_water"] = g("surf.added")
        surf["residual"] = (
            surf["precipitation"] + surf.get("added_water", 0.0) + surf["runon"] + surf["initial_stored"] + surf["initial_snow"]
            - surf["evaporation"] - surf["infiltration"] - surf["runoff"] - surf["lid_drain"]
            - surf["snow_removal"] - surf["final_stored"] - surf["final_snow"]
        )
        surf["swmm_error_pct"] = float(n["surf.pctError"][0])
        rout = {name: g(f"sys.{key}") for key, name, _ in _ROUTING_TERMS}
        rout["initial_stored"] = float(n["sys.initStorage"][0])
        rout["final_stored"] = float(n["sys.storage"][0])
        # what the storage units' withdrawals took, out of SWMM's outflow (where it books them) and booked apart
        rout["withdrawal"] = g("sys.withdrawn")
        rout["residual"] = (
            rout["dry_weather_inflow"] + rout["wet_weather_inflow"] + rout["groundwater_inflow"]
            + rout["rdii_inflow"] + rout["external_inflow"] + rout["initial_stored"]
            - rout["outflow"] - rout["flooding"] - rout["evaporation"] - rout["exfiltration"]
            - rout["withdrawal"] - rout["final_stored"]
        )
        rout["swmm_error_pct"] = float(n["sys.pctError"][0])
        out = {"land_surface": surf, "drainage_system": rout}
        if self._gw is not None:
            aq = {name: g(f"gw.{key}") for key, name in _GW_TERMS}
            aq["initial_stored"] = float(n["gw.initStorage"][0])
            aq["final_stored"] = float(n["gw.storage"][0])
            aq["residual"] = (
                aq["infiltration"] + aq["initial_stored"] - aq["upper_evaporation"] - aq["lower_evaporation"]
                - aq["deep_percolation"] - aq["lateral_outflow"] - aq["final_stored"]
            )
            # SWMM's own formula (massbal.c, massbal_getGwaterError); it keeps the value only at the run's end
            inflow = aq["infiltration"] + aq["initial_stored"]
            aq["swmm_error_pct"] = 100.0 * aq["residual"] / inflow if inflow > 0.0 else 0.0
            out["aquifers"] = aq
        return out

    # ------------------------------------------------------------------- time
    def update(self) -> None:
        """One SWMM routing step."""
        self._check_open()
        if self._t >= self._end:
            raise RuntimeError("the run has reached its end")
        if self._track_last_update:
            self._before = self._now()
        if self._add is not None:
            # a routing step's length, the runoff clock stopping with it (added water)
            self._added_until(min(self._t + self._route_step, self._end))
            return
        if self._withdrawing():
            self._withdrawal_step(self._route_step)
            return
        before = self._t if self._steps is None else self._steps.routing_time() / 1000.0
        days = S.swmm_step()
        self._advance(days)
        if self._ramp_pending.any():
            after = self._t if self._steps is None else self._steps.routing_time() / 1000.0
            self._ramp_took(after - before)

    def update_until(self, time: float) -> None:
        """Run to ``time`` (seconds since the start), landing on it exactly.

        SWMM's last routing step is cut short to land on ``time``, so a day's
        end is a step's end and the drainage system's volumes split exactly
        there. ``time`` must be a whole number of seconds from now.
        """
        self._check_open()
        if time > self._end + 1e-6:
            raise ValueError(f"time {time} s is past the run's end, {self._end} s")
        stride = time - self._t
        if stride < -1e-6:
            raise ValueError(f"time {time} s is before the current time {self._t} s")
        if stride <= 1e-6:
            return
        n = round(stride)
        if abs(stride - n) > 1e-6:
            if abs(self._t - round(self._t)) > 1e-6:
                # swmm_stride counts whole seconds from now, and swmm-toolkit has no call to end a step elsewhere
                raise ValueError(
                    f"update_until can't land on {time} s from {self._t} s: SWMM strides whole seconds from now, and "
                    "update() left the clock off a whole second (a variable routing step, or a fixed one that isn't "
                    "whole seconds). Times a whole number of seconds from now still work; to land on whole seconds "
                    "(midnights, say), step with update_until throughout rather than update()"
                )
            raise ValueError(f"update_until moves in whole seconds; {stride} s from now isn't one")
        if self._track_last_update:
            self._before = self._now()
        if self._add is not None:
            self._added_until(time)
        elif self._withdrawing():  # a routing step at a time, each unit's withdrawal held to what it has
            while time - self._t > 1e-6:
                self._withdrawal_step(min(self._route_step, time - self._t))
        elif self._ramp_pending.any() and self._steps is not None:
            self._timed_until(time)       # a variable step: the first one alone, timed
        else:
            days = S.swmm_stride(int(n))
            self._advance(days)
            if self._ramp_pending.any():  # a fixed step, cut where the stride is shorter; unknown if it varies
                self._ramp_took(math.nan if self._variable else min(self._route_step, float(n)))
        if abs(self._t - time) > 1e-3:
            raise RuntimeError(f"SWMM stopped at {self._t} s, not {time} s")
        self._t = float(time)

    # ------------------------------------------------------------ withdrawals
    def _withdrawing(self) -> bool:
        return bool(np.any(self._wd_asked > 0) or np.any(self._wd_now > 0))

    def _withdrawal_step(self, dt: float) -> None:
        """One routing step with the storage units' withdrawals (docs/swmm-notes.md, Withdrawals from a storage
        unit): each unit's rate is what was asked while its depth is above its minimum, set as a negative lateral
        inflow; what it took is booked as SWMM moves its volume, the mean of the last step's rate and this one's times
        the step. So a rate is held to what the unit holds less the last rate's half step still to come, and leaves
        its own half step in the unit: V/dt - q_last/2, never below zero (a unit can then always afford the ramp
        out, and never gives water it doesn't hold)."""
        u = self.units
        q = np.zeros_like(self._wd_asked)
        for k, i in enumerate(self._storages):
            if self._wd_asked[k] > 0:
                depth = u.length(S.node_get_result(i, E.NodeResult.DEPTH))
                if depth > self._wd_floor[k]:
                    volume = u.volume(S.node_get_result(i, E.NodeResult.VOLUME))
                    q[k] = min(self._wd_asked[k], max(0.0, volume / dt - 0.5 * self._wd_now[k]))
            if q[k] != self._wd_now[k]:
                S.node_set_total_inflow(int(i), u.to_flow(-float(q[k])))
        n = int(round(dt))
        if abs(dt - n) > 1e-6 or n < 1:
            raise RuntimeError(f"a withdrawal step of {dt} s: SWMM strides whole seconds")
        days = S.swmm_stride(n)
        self._withdrawn += 0.5 * (self._wd_now + q) * dt
        self._wd_now = q
        self._advance(days)
        if self._ramp_pending.any():      # a withdrawal's step is one fixed routing step
            self._ramp_took(dt)

    def _advance(self, days: float) -> None:
        if self._add is not None:            # the run may stop short of its end (_added_until)
            self._t = self._add.routing_time() / 1000.0
        else:
            self._t = self._end if days <= 0.0 else days * 86400.0
        self._cache = None

    # ------------------------------------------------------------ added water
    def _added_until(self, time: float) -> None:
        """Run to ``time`` (s) with water added on subcatchments (added.py): in pieces, each ending at ``time`` or at
        the next change of a watered subcatchment's own gage, SWMM's runoff clock ending with its routing clock; over
        a piece each such subcatchment's gage gives its own gage's rain and the water set."""
        c = self._add
        u = self.units
        target = min(time * 1000.0, self._end_ms)
        while c.routing_time() < target - 1e-6:
            now = c.routing_time()
            if abs(c.runoff_time() - now) > 1e-6:
                raise RuntimeError(f"SWMM's runoff clock is at {c.runoff_time() / 1000.0} s and its routing clock at "
                                   f"{now / 1000.0} s; added water needs them together")
            date = c.date(now)
            for k in range(self._n[GRID_GAGE]):       # as runoff_execute will, in order (co-gages)
                c.set_gage_state(k, date)
            stop = target
            own: dict[int, float] = {}
            for j, k, h in self._add_own:
                if k >= 0 and k not in own:
                    own[k] = S.raingage_get_precipitation(k, E.RainResult.TOTAL)
                    nxt = c.next_change(k, date)
                    if nxt > now + 1.5:
                        stop = min(stop, nxt)
                S.raingage_set_precipitation(h, own.get(k, 0.0) + u.to_rain_rate(float(self._added_rate[j])))
            c.total = stop                           # runoff_execute ends its step here
            try:
                if self._withdrawing():
                    while c.routing_time() < stop - 1e-6:
                        self._withdrawal_step(min(self._route_step, (stop - c.routing_time()) / 1000.0))
                else:
                    if self._ramp_pending.any():
                        if self._steps is not None:        # a variable step: the piece's first one alone, timed
                            self._first_step(stop)
                        else:
                            self._ramp_took(math.nan if self._variable
                                            else min(self._route_step, (stop - now) / 1000.0))
                    left = (stop - c.routing_time()) / 1000.0
                    if left > 1e-9:
                        S.swmm_stride(max(1, math.ceil(left - 1e-9)))
            finally:
                c.total = self._end_ms
            ran = (c.routing_time() - now) / 1000.0
            if ran <= 0.0:
                raise RuntimeError(f"SWMM didn't advance from {now / 1000.0} s")
            self._added_vol += self._added_rate * self._sub_area * ran
            self._added_applied = self._added_rate.copy()
        self._t = c.routing_time() / 1000.0
        self._cache = None

    def next_midnight(self) -> float:
        """The time (s) of the next calendar midnight, or the run's end if sooner."""
        self._check_initialized()
        now = self.start_datetime + dt.timedelta(seconds=self._t)
        nxt = dt.datetime.combine(now.date() + dt.timedelta(days=1), dt.time())
        return min((nxt - self.start_datetime).total_seconds(), self._end)

    def get_current_time(self) -> float:
        self._check_initialized()
        return self._t

    def get_start_time(self) -> float:
        return 0.0

    def get_end_time(self) -> float:
        self._check_initialized()
        return self._end

    def get_time_step(self) -> float:
        self._check_initialized()
        return self._route_step

    def get_time_units(self) -> str:
        self._check_initialized()
        return f"s since {self.start_datetime:%Y-%m-%d %H:%M:%S}"

    # ---------------------------------------------------------------- finish
    def finalize(self) -> None:
        """End the run; SWMM writes its report (continuity tables included) and closes."""
        global _active
        if not self._open:
            return
        try:
            S.swmm_end()
            if self._write_report:
                S.swmm_report()
        finally:
            S.swmm_close()
            self._drop_copy()
            self._open = False
            _active = None

    def _check_open(self):
        if not self._open:
            raise RuntimeError("the model isn't open; call initialize() first")

    def _check_initialized(self):
        if not self._initialized:
            raise RuntimeError("the model isn't initialized; call initialize() first")

    # -------------------------------------------------------------- metadata
    def get_component_name(self) -> str:
        return self._name

    def get_output_var_names(self) -> tuple[str, ...]:
        return tuple(self._vars)

    def get_input_var_names(self) -> tuple[str, ...]:
        return tuple(n for n in _INPUTS if n in self._vars)

    def get_input_item_count(self) -> int:
        return len(self.get_input_var_names())

    def get_output_item_count(self) -> int:
        return len(self._vars)

    def _var(self, name: str) -> _Var:
        self._check_initialized()
        try:
            return self._vars[name]
        except KeyError:
            raise KeyError(f"no variable {name!r}") from None

    def get_var_grid(self, name: str) -> int:
        return self._var(name).grid

    def get_var_units(self, name: str) -> str:
        return self._var(name).units

    def get_var_type(self, name: str) -> str:
        self._var(name)
        return "float64"

    def get_var_itemsize(self, name: str) -> int:
        self._var(name)
        return 8

    def get_var_nbytes(self, name: str) -> int:
        return 8 * self.get_grid_size(self.get_var_grid(name))

    def get_var_location(self, name: str) -> str:
        self._var(name)
        return "node"

    def object_ids(self, grid: int) -> list[str]:
        """The SWMM names of a grid's points, in order."""
        self._check_initialized()
        return list(self._ids[grid])

    def get_object_index(self, name: str, object_id: str) -> int:
        """Index of a SWMM object (by its name in the .inp) on a variable's grid."""
        return self._ids[self.get_var_grid(name)].index(object_id)

    # ---------------------------------------------------------------- values
    def _values(self, name: str) -> np.ndarray:
        self._check_open()
        var = self._var(name)
        if var.read is not None:
            return np.asarray(var.read(), dtype=np.float64)
        now = self._now()[var.cumulative]
        base = {SINCE_START: self._start_snap, SINCE_MARK: self._mark_snap, LAST_UPDATE: self._before}[var.window]
        return now - base[var.cumulative]

    def get_value(self, name: str, dest: np.ndarray) -> np.ndarray:
        return _fill(name, dest, self._values(name))

    def get_value_ptr(self, name: str) -> np.ndarray:
        raise NotImplementedError("SWMM's values aren't held in Python arrays; use get_value")

    def get_value_at_indices(self, name: str, dest: np.ndarray, inds: np.ndarray) -> np.ndarray:
        self._check_open()
        return _fill(name, dest, self._values(name)[self._indices(name, inds)])

    def _indices(self, name: str, inds) -> np.ndarray:
        """A variable's indices, checked whole before any is used: integers, each a point of its grid."""
        a = np.atleast_1d(np.asarray(inds))
        if a.size == 0:
            return a.astype(np.intp)
        if a.dtype.kind not in "iu":
            # a boolean mask would be read as the indices 0 and 1
            raise TypeError(f"{name}: indices must be integers, not {a.dtype}")
        n = self.get_grid_size(self.get_var_grid(name))
        bad = a[(a < 0) | (a >= n)]
        if bad.size:
            raise IndexError(f"{name}: indices {bad.tolist()} are outside its grid's 0 to {n - 1}")
        return a.astype(np.intp)

    def set_value(self, name: str, src: np.ndarray) -> None:
        self._check_open()
        self.set_value_at_indices(name, np.arange(self.get_grid_size(self.get_var_grid(name))), src)

    def set_value_at_indices(self, name: str, inds: np.ndarray, src: np.ndarray) -> None:
        """Set an input; it holds from the next step until set again.

        ``node_water~incoming~external__volume_flow_rate`` (m3 s-1, not negative)
        is added to any inflow the .inp gives the node. Read back what entered with
        ``drainage-system_water~incoming~external__time_integral_of_volume_flow_rate`` or the node's
        ``node_water~incoming~lateral__time_integral_of_volume_flow_rate``.
        ``atmosphere_water__precipitation_leq-volume_flux`` (m s-1) replaces the
        gage's own rain from then on, for the rest of the run.
        ``subcatchment_water~added__volume_flux`` (m s-1 over the subcatchment, on
        the subcatchments opened by ``added_water``) is added to the rain its gage
        gives it, from the time it is set until set again; read back what it put
        on with ``subcatchment_water~added__time_integral_of_volume_flow_rate`` (docs/swmm-notes.md).
        ``subcatchment_aquifer_water__deep_percolation_volume_flux`` (m s-1, positive down),
        ``subcatchment_aquifer_bottom__leakance`` (s-1) and
        ``subcatchment_aquifer_bottom_water__hydraulic_head`` (m) replace a subcatchment aquifer's deep percolation,
        from then on, with flux + leakance x (water table - head), which SWMM computes and books at each runoff
        step; read back what it booked with ``subcatchment_aquifer_water__time_integral_of_deep_percolation_volume_flow_rate``
        (docs/swmm-notes.md, Aquifers).
        ``storage-unit_water__withdrawal_volume_flow_rate`` (m3 s-1) is taken from a
        storage unit while it is above ``storage-unit_water__withdrawal_threshold_depth``
        (m), stepped a routing step at a time; read back what it took with
        ``storage-unit_water__time_integral_of_withdrawal_volume_flow_rate`` (docs/swmm-notes.md).
        """
        self._check_open()
        if name not in self.get_input_var_names():
            raise KeyError(f"{name!r} isn't an input; inputs are {self.get_input_var_names()}")
        # everything is checked before SWMM is given any value, so a bad call sets nothing
        inds = self._indices(name, inds)
        try:
            src = np.broadcast_to(np.asarray(src, dtype=np.float64), inds.shape)
        except ValueError:
            raise ValueError(f"{name}: {np.size(src)} values for {inds.size} indices") from None
        if not np.all(np.isfinite(src)):
            raise ValueError(f"{name}: values must be finite")
        if name == INPUT_INFLOW and np.any(src < 0):
            # SWMM takes a negative inflow from the node whether or not the node holds that water; at a dry node
            # the water taken doesn't exist and the routing balance is off by it (docs/swmm-notes.md)
            raise ValueError(f"{name}: inflow can't be negative")
        if name == INPUT_RAIN and np.any(src < 0):
            raise ValueError(f"{name}: rain can't be negative")
        if name == INPUT_ADDED:
            if np.any(src < 0):
                raise ValueError(f"{name}: water added can't be negative")
            shut = [self._ids[GRID_SUBCATCH][j] for j, x in zip(inds, src) if x != 0 and not self._added_on[j]]
            if shut:
                raise ValueError(f"{name}: subcatchments {shut} aren't opened for added water (added_water)")
        if name in (INPUT_WITHDRAWAL, INPUT_FLOOR, INPUT_LEAKANCE) and np.any(src < 0):
            raise ValueError(f"{name}: can't be negative")
        if name in (INPUT_DEEP_FLUX, INPUT_LEAKANCE):
            none = [self._ids[GRID_SUBCATCH][j] for j, x in zip(inds, src) if x != 0 and not self._gw.has[j]]
            if none:
                raise ValueError(f"{name}: subcatchments {none} have no aquifer")
        if name == INPUT_WITHDRAWAL and np.any(src > 0):
            if _inp.variable_step(self._sections) or abs(self._route_step - round(self._route_step)) > 1e-9:
                raise ValueError(f"{name}: a withdrawal is stepped with SWMM's routing step, which must be fixed "
                                 "(VARIABLE_STEP 0) and whole seconds")
            busy = [self._ids[GRID_STORAGE][k] for k, q in zip(inds, src)
                    if q > 0 and self._inflow[self._storages[k]] > 0]
            if busy:
                raise ValueError(f"{name}: storage units {busy} have an external inflow set; SWMM books a node's "
                                 "lateral flow net, so the two can't be told apart")
        if name == INPUT_INFLOW and np.any(src > 0):
            busy = [self._ids[GRID_NODE][i] for i, q in zip(inds, src)
                    if q > 0 and i in self._storages and self._wd_asked[self._storages.index(i)] > 0]
            if busy:
                raise ValueError(f"{name}: storage units {busy} have a withdrawal set; SWMM books a node's lateral "
                                 "flow net, so the two can't be told apart")
        if name == INPUT_WITHDRAWAL:
            self._wd_asked[inds] = src
        elif name == INPUT_FLOOR:
            self._wd_floor[inds] = src
        elif name in _DEEP_INPUTS:
            old = self._deep[name][inds].copy()
            self._deep[name][inds] = src
            mine = inds[np.array([self._gw.has[j] for j in inds], dtype=bool)] if inds.size else inds
            try:
                self._set_deep(mine)
            except BaseException:
                self._deep[name][inds] = old
                raise
        elif name == INPUT_ADDED:
            self._added_rate[inds] = src             # from the next piece SWMM runs (_added_until)
        elif name == INPUT_INFLOW:
            for i, q in zip(inds, src):
                S.node_set_total_inflow(int(i), self.units.to_flow(float(q)))
                self._inflow[i] = q
                self._inflow_set[i] = True
                self._ramp_pending[i] = True     # SWMM ramps to it over its next routing step
        elif name == INPUT_RAIN:
            for i, r in zip(inds, src):
                S.raingage_set_precipitation(int(i), self.units.to_rain_rate(float(r)))
                self._rain[i] = r
                self._rain_set[i] = True
        else:
            raise KeyError(f"{name!r} isn't an input; inputs are {self.get_input_var_names()}")
        self._cache = None

    # ----------------------------------------------------------------- grids
    def get_grid_type(self, grid: int) -> str:
        return "scalar" if grid == GRID_SYSTEM else "points"

    def get_grid_rank(self, grid: int) -> int:
        return 0 if grid == GRID_SYSTEM else 2

    def get_grid_size(self, grid: int) -> int:
        self._check_initialized()
        return self._n[grid]

    def get_grid_node_count(self, grid: int) -> int:
        return self.get_grid_size(grid)

    def get_grid_x(self, grid: int, x: np.ndarray) -> np.ndarray:
        """Map x in the .inp's own map units ([COORDINATES], [POLYGONS] centroids); NaN where absent."""
        self._check_initialized()
        x[:] = self._xy[grid][:, 0]
        return x

    def get_grid_y(self, grid: int, y: np.ndarray) -> np.ndarray:
        self._check_initialized()
        y[:] = self._xy[grid][:, 1]
        return y

    def get_grid_z(self, grid: int, z: np.ndarray) -> np.ndarray:
        raise NotImplementedError("points have no z")

    def get_grid_shape(self, grid, shape):
        raise NotImplementedError("unstructured points")

    def get_grid_spacing(self, grid, spacing):
        raise NotImplementedError("unstructured points")

    def get_grid_origin(self, grid, origin):
        raise NotImplementedError("unstructured points")

    def get_grid_edge_count(self, grid):
        raise NotImplementedError("points have no edges")

    def get_grid_face_count(self, grid):
        raise NotImplementedError("points have no faces")

    def get_grid_edge_nodes(self, grid, edge_nodes):
        raise NotImplementedError("points have no edges")

    def get_grid_face_edges(self, grid, face_edges):
        raise NotImplementedError("points have no faces")

    def get_grid_face_nodes(self, grid, face_nodes):
        raise NotImplementedError("points have no faces")

    def get_grid_nodes_per_face(self, grid, nodes_per_face):
        raise NotImplementedError("points have no faces")


def _fill(name: str, dest: np.ndarray, values: np.ndarray) -> np.ndarray:
    """Copy a variable's values into ``dest``, which must be float64 and hold exactly as many: an integer dest
    would truncate them, and numpy would spread one value over a larger dest."""
    if not isinstance(dest, np.ndarray) or dest.dtype != np.float64:
        kind = dest.dtype if isinstance(dest, np.ndarray) else type(dest).__name__
        raise TypeError(f"{name}: dest must be a float64 array, the variable's type, not {kind}")
    if dest.size != values.size:
        raise ValueError(f"{name}: dest holds {dest.size} values; there are {values.size}")
    dest[...] = values.reshape(dest.shape)
    return dest


# SWMM's routing totals (attribute, continuity term, variable name)
_DS = "drainage-system_water"
_ROUTING_TERMS = (
    ("dwInflow", "dry_weather_inflow", f"{_DS}~incoming~dry-weather__time_integral_of_volume_flow_rate"),
    ("wwInflow", "wet_weather_inflow", f"{_DS}~incoming~wet-weather__time_integral_of_volume_flow_rate"),
    ("gwInflow", "groundwater_inflow", f"{_DS}~incoming~groundwater__time_integral_of_volume_flow_rate"),
    ("iiInflow", "rdii_inflow", f"{_DS}~incoming~rdii__time_integral_of_volume_flow_rate"),
    ("exInflow", "external_inflow", f"{_DS}~incoming~external__time_integral_of_volume_flow_rate"),
    ("flooding", "flooding", f"{_DS}__time_integral_of_flooding_volume_flow_rate"),
    ("outflow", "outflow", f"{_DS}~outgoing__time_integral_of_volume_flow_rate"),
    ("evapLoss", "evaporation", f"{_DS}__time_integral_of_evaporation_volume_flow_rate"),
    ("seepLoss", "exfiltration", f"{_DS}__time_integral_of_exfiltration_volume_flow_rate"),
)
# SWMM's groundwater totals (attribute, continuity term)
_GW_TERMS = (
    ("infil", "infiltration"),
    ("upperEvap", "upper_evaporation"),
    ("lowerEvap", "lower_evaporation"),
    ("lowerPerc", "deep_percolation"),
    ("gwater", "lateral_outflow"),
)


def _num(x: float) -> str:
    """A number as SWMM's expression parser reads it: no exponent, a negative one as (0 - x)."""
    t = f"{abs(x):.15f}".rstrip("0").rstrip(".") or "0"
    return f"(0 - {t})" if x < 0 else t


# SWMM's runoff totals (attribute, continuity term, variable name)
_LS = "land_surface_water__time_integral_of_"
_RUNOFF_TERMS = (
    ("rainfall", "precipitation", f"{_LS}precipitation_leq-volume_flow_rate"),
    ("runon", "runon", f"{_LS}runon_volume_flow_rate"),
    ("evap", "evaporation", f"{_LS}evaporation_volume_flow_rate"),
    ("infil", "infiltration", f"{_LS}infiltration_volume_flow_rate"),
    ("runoff", "runoff", f"{_LS}runoff_volume_flow_rate"),
    ("drains", "lid_drain", f"{_LS}lid-drain_volume_flow_rate"),
    ("snowRemoved", "snow_removal", f"{_LS}snow-removal_volume_flow_rate"),
)
