"""Water added on subcatchments during the run, as rain is, through the symbols swmm-toolkit's ``libswmm5`` exports
(docs/swmm-notes.md, Water added on a subcatchment).

SWMM gives a subcatchment the rain of its gage, read at each runoff step inside ``subcatch_getRunoff``; nothing
outside the solver can add to it there. So each subcatchment opened for added water gets a gage of its own: the run
opens a copy of the .inp with one extra gage per such subcatchment (``_BMIADD<k>``, after the model's own gages, so
theirs keep their indices), and before the first step the subcatchment is pointed at it (``Subcatch[j].gage``). That
gage's rain is set through swmm-toolkit's API to its own gage's rain plus the water, and the run is held to stop
wherever either changes:

- the wrapper steps SWMM in pieces, each ending at the next time asked (``update_until``) or at the next change of a
  watered subcatchment's own gage (``gage_getNextRainDate``), whichever is sooner;
- each piece ends SWMM's runoff clock with its routing clock, by lowering ``TotalDuration`` to the piece's end for the
  piece (``runoff_execute`` cuts its step there), so a set takes effect from the time it is made;
- at a piece's start each gage is brought to that time as ``runoff_execute`` would (``gage_setState``), and the
  subcatchment's gage gets its own gage's rain then plus the water.

Within a piece the water and the gage's rain are constant, so the subcatchment's rain is the two added, step by step,
and the water's volume is its rate times the subcatchment's area and the piece.

Like the aquifer hooks (groundwater.py), this holds only for the swmm-toolkit versions in ``groundwater.VERIFIED``;
elsewhere the input isn't offered.
"""

from __future__ import annotations

import ctypes as C
import math

from . import groundwater as _gw

PREFIX = "_BMIADD"
SERIES = "_BMIADD_ZERO"


def _library() -> tuple[C.CDLL | None, str]:
    lib = _gw._LIB
    if lib is None:
        return None, _gw.WHY_NOT
    try:
        for sym in ("TotalDuration", "NewRunoffTime", "NewRoutingTime", "StartDateTime", "gage_setState",
                    "gage_getNextRainDate", "getDateTime", "Subcatch"):
            getattr(lib, sym)
    except AttributeError as e:
        return None, f"libswmm5 doesn't export the symbols added water needs ({e})"
    lib.gage_setState.argtypes = [C.c_int, C.c_double]
    lib.gage_setState.restype = None
    lib.gage_getNextRainDate.argtypes = [C.c_int, C.c_double]
    lib.gage_getNextRainDate.restype = C.c_double
    lib.getDateTime.argtypes = [C.c_double]
    lib.getDateTime.restype = C.c_double
    return lib, ""


_LIB, WHY_NOT = _library()


def gage_lines(n: int, taken: set[str]) -> tuple[list[str], str]:
    """Names for ``n`` gages of their own and the zero series they read until set, none of them in ``taken``."""
    prefix, series = PREFIX, SERIES
    while any(f"{prefix}{k}" in taken for k in range(n)) or series in taken:
        prefix, series = prefix + "_", series + "_"
    return [f"{prefix}{k}" for k in range(n)], series


def run_copy(text: str, names: list[str], series: str) -> str:
    """The .inp text with a gage per name, reading a zero series. The sections are appended: SWMM reads a section's
    lines wherever its header appears, and counts and names every object before it reads any."""
    lines = ["", "[RAINGAGES]"] + [f"{g} INTENSITY 0:01 1.0 TIMESERIES {series}" for g in names]
    # the series' one value is long before any run, so the gage's own dates never cut SWMM's runoff steps
    # (runoff_getTimeStep, gage_getNextRainDate) once its rain is set through the API
    lines += ["", "[TIMESERIES]", f"{series} 01/01/1900 00:00 0", ""]
    return text.rstrip("\n") + "\n" + "\n".join(lines)


def steps_library() -> tuple[C.CDLL | None, str]:
    """libswmm5 with the three values a routing step taken alone needs (``Steps``), or None and why not."""
    lib = _gw._LIB
    if lib is None:
        return None, _gw.WHY_NOT
    try:
        for sym in ("TotalDuration", "NewRoutingTime", "RouteStep"):
            getattr(lib, sym)
    except AttributeError as e:
        return None, f"libswmm5 doesn't export SWMM's clock ({e})"
    return lib, ""


class Steps:
    """SWMM's routing clock, its duration and its routing step on the model swmm-toolkit has open, for a routing step
    taken alone and timed (docs/swmm-notes.md, The step a set inflow ramps over). Milliseconds since the start, as
    SWMM keeps them; the step in seconds."""

    def __init__(self):
        lib, why = steps_library()
        if lib is None:
            raise RuntimeError(why)
        self._total = C.c_double.in_dll(lib, "TotalDuration")
        self._routing = C.c_double.in_dll(lib, "NewRoutingTime")
        self._route = C.c_double.in_dll(lib, "RouteStep")

    @property
    def total(self) -> float:
        return self._total.value

    @total.setter
    def total(self, ms: float) -> None:
        self._total.value = ms

    @property
    def route(self) -> float:
        return self._route.value

    @route.setter
    def route(self, seconds: float) -> None:
        self._route.value = seconds

    def routing_time(self) -> float:
        return self._routing.value


class Clock:
    """SWMM's clocks and the gage calls on the model swmm-toolkit has open. Milliseconds since the start, as SWMM
    keeps them."""

    def __init__(self, ids: list[str], areas_ft2: list[float]):
        if _LIB is None:
            raise RuntimeError(WHY_NOT)
        self._lib = _LIB
        self._sub = C.POINTER(_gw.TSubcatch).in_dll(_LIB, "Subcatch")
        self._total = C.c_double.in_dll(_LIB, "TotalDuration")
        self._runoff = C.c_double.in_dll(_LIB, "NewRunoffTime")
        self._routing = C.c_double.in_dll(_LIB, "NewRoutingTime")
        self._start = C.c_double.in_dll(_LIB, "StartDateTime")
        for j, (name, a) in enumerate(zip(ids, areas_ft2)):
            s = self._sub[j]
            got = s.ID.decode("utf-8", "surrogateescape") if s.ID else None
            if got != name or not math.isclose(s.area, a, rel_tol=1e-9, abs_tol=1e-9):
                raise RuntimeError(f"SWMM's subcatchment {j} reads as {got!r}, {s.area} ft2 through the structs and "
                                   f"{name!r}, {a} ft2 through the API: the struct copy doesn't match this solver")

    def gage_of(self, j: int) -> int:
        return int(self._sub[j].gage)

    def point(self, j: int, gage: int) -> None:
        """Give subcatchment j its rain from another gage."""
        self._sub[j].gage = gage

    @property
    def total(self) -> float:
        return self._total.value

    @total.setter
    def total(self, ms: float) -> None:
        self._total.value = ms

    def runoff_time(self) -> float:
        return self._runoff.value

    def routing_time(self) -> float:
        return self._routing.value

    def date(self, ms: float) -> float:
        """The date SWMM's runoff step starting at ms reads its rain at (getDateTime)."""
        return self._lib.getDateTime(ms)

    def set_gage_state(self, k: int, date: float) -> None:
        self._lib.gage_setState(k, date)

    def next_change(self, k: int, date: float) -> float:
        """When gage k's rain next changes after date, in ms since the start (rounded to the ms), or inf."""
        d = self._lib.gage_getNextRainDate(k, date)
        ms = round((d - self._start.value) * 86400000.0)
        return float(ms) if ms > 0 else math.inf
