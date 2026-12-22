"""The BMI interface itself."""

from __future__ import annotations

import os
import shutil
import subprocess

import numpy as np
import pytest

from epaswmm_bmi import INPUT_INFLOW, INPUT_RAIN, SwmmBmi
from epaswmm_bmi import bmi as bmimod
from epaswmm_bmi import inp as inpmod
from epaswmm_bmi.bmi import GRID_GAGE, GRID_NODE, GRID_OUTFALL, GRID_STORAGE, GRID_SUBCATCH, GRID_SYSTEM

from conftest import finite, value
from models import campus_inp, write_campus


def test_every_variable_reads(run):
    m = run("CMS")
    m.update_until(8 * 3600)                    # into the first storm
    names = m.get_output_var_names()
    assert len(names) == len(set(names))
    assert set(m.get_input_var_names()) <= set(names)
    for n in names:
        g = m.get_var_grid(n)
        v = value(m, n)
        assert v.shape == (m.get_grid_size(g),), n
        assert finite(m, n, v), n
        assert m.get_var_units(n), n
        assert m.get_var_type(n) == "float64"
        assert m.get_var_nbytes(n) == 8 * v.size
        assert m.get_var_location(n) == "node"
    assert m.get_output_item_count() == len(names)


def test_grids_and_objects(run):
    m = run("CMS")
    assert m.object_ids(GRID_SUBCATCH) == ["ROOF", "LAWN", "LOT"]
    assert m.object_ids(GRID_NODE) == ["J1", "J2", "J3", "OUT1", "OUT2", "ST1"]
    assert m.object_ids(GRID_OUTFALL) == ["OUT1", "OUT2"]
    assert m.object_ids(GRID_STORAGE) == ["ST1"]
    assert m.object_ids(GRID_GAGE) == ["RG1"]
    assert m.get_grid_type(GRID_SYSTEM) == "scalar" and m.get_grid_size(GRID_SYSTEM) == 1
    assert m.get_grid_type(GRID_NODE) == "points"
    assert m.get_object_index(INPUT_INFLOW, "J3") == 2
    x = np.empty(3)
    assert np.all(np.isnan(m.get_grid_x(GRID_SUBCATCH, x)))   # the test model has no map
    np.testing.assert_allclose(value(m, "subcatchment__area"), [2e4, 3e4, 1.5e4], rtol=1e-6)
    np.testing.assert_allclose(value(m, "storage-unit_water__volume"), [400.0], rtol=1e-3)


def test_value_at_indices(run):
    m = run("CFS")
    m.update_until(9 * 3600)
    full = value(m, "node_water~incoming__volume_flow_rate")
    out = np.empty(2)
    m.get_value_at_indices("node_water~incoming__volume_flow_rate", out, np.array([4, 0]))
    np.testing.assert_array_equal(out, full[[4, 0]])


def test_errors(run, tmp_path):
    m = run("CMS")
    with pytest.raises(KeyError):
        m.get_var_units("no_such_variable")
    with pytest.raises(KeyError):
        m.set_value("node_water__depth", np.zeros(6))
    with pytest.raises(ValueError):
        m.set_value(INPUT_RAIN, np.array([-1.0]))
    with pytest.raises(ValueError):
        m.set_value(INPUT_INFLOW, np.full(6, np.nan))
    with pytest.raises(NotImplementedError):
        m.get_value_ptr("node_water__depth")
    other = SwmmBmi()
    with pytest.raises(RuntimeError, match="already open"):
        other.initialize(str(write_campus(tmp_path / "b", "CFS")))


def test_toml_config_and_report(tmp_path):
    inp = write_campus(tmp_path / "model", "MGD")
    cfg = tmp_path / "run.toml"
    # a literal TOML string, so a Windows path's backslashes stay as they are
    cfg.write_text(f"inp = '{inp}'\nrun_dir = 'out/a'\n")
    m = SwmmBmi()
    m.initialize(str(cfg))
    try:
        assert m.rpt_path == (tmp_path / "out" / "a" / "campus_mgd.rpt").resolve()
        m.update_until(m.get_end_time())
    finally:
        m.finalize()
    assert "Flow Routing Continuity" in m.rpt_path.read_text()
    m.finalize()                                 # twice is fine


def test_toml_config_is_read_as_utf8(tmp_path):
    """TOML is UTF-8; read as text it took the platform's encoding (cp1252 on Windows)."""
    inp = write_campus(tmp_path / "model", "CMS")
    cfg = tmp_path / "run.toml"
    cfg.write_bytes(f"inp = '{inp.as_posix()}'\nrun_dir = 'sortie/\u00e9t\u00e9'\n".encode("utf-8"))
    m = SwmmBmi()
    if bmimod._windows_code_page() not in (None, 65001):    # SWMM couldn't open the folder; the name still read right
        with pytest.raises(ValueError, match="sortie.\u00e9t\u00e9"):
            m.initialize(str(cfg))
        return
    m.initialize(str(cfg))
    try:
        assert m.rpt_path.parent.name == "\u00e9t\u00e9"
    finally:
        m.finalize()


@pytest.mark.parametrize("cp", [1252, 932])
def test_a_path_outside_ascii_refused_on_a_windows_code_page(tmp_path, monkeypatch, cp):
    """SWMM's fopen reads the UTF-8 path in the Windows code page, so the file would be another name; refused
    before SWMM opens anything."""
    monkeypatch.setattr(bmimod, "_windows_code_page", lambda: cp)
    inp = write_campus(tmp_path / "B\u00e4renbach", "CMS")
    with pytest.raises(ValueError, match=f"code page \\(cp{cp}\\).*input file"):
        SwmmBmi().initialize(str(inp))
    ascii_inp = write_campus(tmp_path / "plain", "CMS")
    cfg = tmp_path / "run.toml"
    cfg.write_bytes(f"inp = '{ascii_inp.as_posix()}'\nrun_dir = 'r\u00e9sultats'\n".encode("utf-8"))
    with pytest.raises(ValueError, match="the report would"):
        SwmmBmi().initialize(str(cfg))


@pytest.mark.skipif(bmimod._windows_code_page() not in (None, 65001), reason="needs a UTF-8 code page or not Windows")
def test_a_path_outside_ascii_opens_where_the_code_page_is_utf8(tmp_path, monkeypatch):
    monkeypatch.setattr(bmimod, "_windows_code_page", lambda: 65001)
    m = SwmmBmi()
    m.initialize(str(write_campus(tmp_path / "B\u00e4renbach", "CMS")))
    m.finalize()


def test_inflow_holds_until_set_again(run):
    m = run("CMS", pollutants=False)
    j = m.get_object_index(INPUT_INFLOW, "J3")
    m.set_value_at_indices(INPUT_INFLOW, np.array([j]), np.array([0.02]))
    m.mark()
    m.update_until(86400)
    day1 = value(m, "drainage-system_water~incoming~external__since-mark_time_integral_of_volume_flow_rate")[0]
    m.mark()
    m.update_until(2 * 86400)
    day2 = value(m, "drainage-system_water~incoming~external__since-mark_time_integral_of_volume_flow_rate")[0]
    assert day2 == pytest.approx(0.02 * 86400, rel=1e-12)    # held all day
    assert day1 == pytest.approx(0.02 * 86400 - 0.02 * 15, rel=1e-12)  # ramped in over the first step
    m.set_value_at_indices(INPUT_INFLOW, np.array([j]), np.array([0.0]))
    m.mark()
    m.update_until(3 * 86400)
    day3 = value(m, "drainage-system_water~incoming~external__since-mark_time_integral_of_volume_flow_rate")[0]
    assert day3 == pytest.approx(0.02 * 15, rel=1e-12)       # ramped out over the first step
    # the water set entered the node and the system, and nothing else did
    assert day1 + day2 + day3 == pytest.approx(0.02 * 2 * 86400, rel=1e-12)


def test_inp_reader(tmp_path):
    p = tmp_path / "x.inp"
    p.write_text(
        "[POLLUTANTS]\n;;comment\nTSS MG/L 0 0\n\"E coli\" #/L 0 0 ; trailing\n"
        "[COORDINATES]\nJ1 10 20\n[POLYGONS]\nS1 0 0\nS1 2 0\nS1 2 2\nS1 0 2\n[SYMBOLS]\nRG1 5 5\n"
    )
    s = inpmod.read_sections(p)
    assert inpmod.pollutant_units(s) == {"TSS": "MG/L", "E coli": "#/L"}
    c = inpmod.coordinates(s)
    assert c["node"]["J1"] == (10.0, 20.0)
    assert c["subcatchment"]["S1"] == (1.0, 1.0)
    assert c["gage"]["RG1"] == (5.0, 5.0)


def test_negative_inflow_is_refused(run):
    """SWMM takes a negative inflow from a node whether or not the node holds the water, so it would make water."""
    m = run("CMS", pollutants=False)
    j = m.get_object_index(INPUT_INFLOW, "J3")
    with pytest.raises(ValueError, match=INPUT_INFLOW):
        m.set_value_at_indices(INPUT_INFLOW, np.array([j]), np.array([-0.05]))
    with pytest.raises(ValueError, match=INPUT_INFLOW):
        m.set_value(INPUT_INFLOW, np.array([0.01, 0.01, np.nan, 0.01, 0.01, 0.01]))
    # nothing was set, not even the valid values before the bad one
    with pytest.raises(ValueError, match=INPUT_INFLOW):
        m.set_value_at_indices(INPUT_INFLOW, np.array([0, j]), np.array([0.01, -0.01]))
    np.testing.assert_array_equal(value(m, INPUT_INFLOW), np.zeros(6))
    m.update_until(4 * 3600)
    assert value(m, "drainage-system_water~incoming~external__time_integral_of_volume_flow_rate")[0] == 0.0
    assert value(m, "node_water~incoming~lateral__time_integral_of_volume_flow_rate")[j] == 0.0


def _open_files() -> set[str] | None:
    """The files this process holds open, where the platform can say (Linux, macOS); None elsewhere."""
    if os.path.isdir("/proc/self/fd"):
        out = set()
        for fd in os.listdir("/proc/self/fd"):
            try:
                out.add(os.path.realpath(os.readlink(f"/proc/self/fd/{fd}")))
            except OSError:
                pass
        return out
    if shutil.which("lsof"):
        r = subprocess.run(["lsof", "-Fn", "-p", str(os.getpid())], capture_output=True, text=True)
        return {os.path.realpath(line[1:]) for line in r.stdout.splitlines() if line.startswith("n/")}
    return None


@pytest.mark.parametrize(
    "broken, says",
    [
        (("C4 J3  OUT1", "C4 J3  NOPE"), ["ERROR 209: undefined object NOPE", "C4 J3  NOPE"]),
        (("REPORT_START_DATE    06/01/2026", "REPORT_START_DATE    07/01/2026"), ["ERROR 193"]),
    ],
    ids=["undefined-node", "report-after-end"],
)
def test_a_model_swmm_refuses_is_closed_and_its_errors_shown(tmp_path, broken, says):
    """SWMM's errors from its report are in the message, its files are let go, and the next model opens."""
    p = tmp_path / "broken" / "m.inp"
    p.parent.mkdir()
    p.write_text(campus_inp("CMS").replace(*broken))
    with pytest.raises(RuntimeError) as e:
        SwmmBmi().initialize(str(p))
    for text in says:
        assert text in str(e.value)
    held = _open_files()
    if held is not None:
        assert not {str(f.resolve()) for f in p.parent.iterdir()} & held
    for f in p.parent.iterdir():
        f.unlink()                               # on Windows, fails while SWMM holds the file
    m = SwmmBmi()
    m.initialize(str(write_campus(tmp_path / "good", "CMS")))
    try:
        m.update_until(3600)
    finally:
        m.finalize()


def test_a_failed_initialize_closes_swmm(tmp_path):
    """An error after SWMM has started (here, pollutant names that make the same variable name) closes it."""
    import re

    text = re.sub(r"\bTP\b", "T-P", re.sub(r"\bTSS\b", "T_P", campus_inp("CMS")))
    bad = write_campus(tmp_path / "a", "CMS")
    bad.write_text(text)
    m = SwmmBmi()
    with pytest.raises(ValueError, match="collide"):
        m.initialize(str(bad))
    assert not m._open
    with pytest.raises(RuntimeError, match="isn't open"):
        m.update()
    other = SwmmBmi()
    other.initialize(str(write_campus(tmp_path / "b", "CMS")))   # not refused as "already open"
    try:
        other.update_until(3600)
    finally:
        other.finalize()
    m.finalize()                                 # nothing to do


@pytest.mark.parametrize("encoding", ["latin-1", "utf-8"])
def test_names_outside_ascii(tmp_path, encoding):
    """A pollutant and a node named outside ASCII, in a Latin-1 file and a UTF-8 one.

    swmm-toolkit hands back names from a file that isn't UTF-8 with surrogate escapes; the wrapper reads the .inp
    the same way, so the pollutant's units and the node's coordinates are found.
    """
    import re

    text = re.sub(r"\bJ3\b", "J\u00e9", re.sub(r"\bTSS\b", "MES_\u00e9", campus_inp("CMS")))
    text += "\n[COORDINATES]\nJ\u00e9 10.0 20.0\n"
    p = tmp_path / "m.inp"
    p.write_bytes(text.encode(encoding))
    m = SwmmBmi()
    m.initialize(str(p))
    try:
        name = "\u00e9".encode(encoding).decode("utf-8", "surrogateescape")
        assert m.pollutants == ["MES_" + name, "TP"]
        assert m._conc_units == ["MG/L", "UG/L"]
        j = m.object_ids(GRID_NODE).index("J" + name)
        assert m.get_grid_x(GRID_NODE, np.empty(6))[j] == 10.0
        assert m.get_grid_y(GRID_NODE, np.empty(6))[j] == 20.0
        m.update_until(86400)
        assert value(m, "outfall_water_mes__time_integral_of_mass_flow_rate").sum() > 0
    finally:
        m.finalize()


def test_initialize_again_on_another_model(tmp_path):
    """One instance, initialized again on a model without pollutants, offers only that model's variables."""
    fresh = SwmmBmi()
    fresh.initialize(str(write_campus(tmp_path / "b", "CMS", pollutants=False)))
    want = fresh.get_output_var_names()
    fresh.finalize()
    m = SwmmBmi()
    m.initialize(str(write_campus(tmp_path / "a", "CMS")))
    assert "outfall_water_tss__time_integral_of_mass_flow_rate" in m.get_output_var_names()
    m.finalize()
    m.initialize(str(write_campus(tmp_path / "b", "CMS", pollutants=False)))
    try:
        assert m.get_output_var_names() == want
        m.update_until(3600)
        for n in m.get_output_var_names():
            assert finite(m, n, value(m, n)), n
    finally:
        m.finalize()


def test_indices_are_checked_before_anything_is_set(run):
    m = run("CMS")
    mask = np.zeros(6, dtype=bool)
    mask[5] = True
    with pytest.raises(TypeError, match=INPUT_INFLOW):
        m.set_value_at_indices(INPUT_INFLOW, mask, 0.01)          # would have set nodes 0 and 1
    with pytest.raises(TypeError, match=INPUT_INFLOW):
        m.set_value_at_indices(INPUT_INFLOW, np.array([0.0, 2.0]), 0.01)
    for bad in ([0, 99], [-1]):
        with pytest.raises(IndexError, match=INPUT_INFLOW):
            m.set_value_at_indices(INPUT_INFLOW, np.array(bad), 0.05)
    with pytest.raises(IndexError, match=INPUT_RAIN):
        m.set_value_at_indices(INPUT_RAIN, np.array([1]), 1e-6)
    with pytest.raises(ValueError, match=INPUT_INFLOW):
        m.set_value(INPUT_INFLOW, np.zeros(3))
    with pytest.raises(IndexError, match="node_water__depth"):
        m.get_value_at_indices("node_water__depth", np.empty(1), np.array([6]))
    np.testing.assert_array_equal(value(m, INPUT_INFLOW), np.zeros(6))
    m.update()
    # SWMM was given nothing: node J1 (index 0) has only its dry weather flow
    assert value(m, "drainage-system_water~incoming~external__time_integral_of_volume_flow_rate")[0] == 0.0
    m.set_value_at_indices(INPUT_INFLOW, [], [])                  # nothing to set
    m.set_value_at_indices(INPUT_INFLOW, [5], 0.01)              # a list of ints, one value for them all
    assert value(m, INPUT_INFLOW)[5] == 0.01


def test_gages_sharing_a_series_are_named(tmp_path):
    """SWMM makes a gage that reads another's series its co-gage: rain set on the first falls on both."""
    import warnings

    text = campus_inp("CMS", rain_api=True).replace(
        "RG1 INTENSITY 0:15 1.0 TIMESERIES TS1",
        "RG1 INTENSITY 0:15 1.0 TIMESERIES TS1\nRG2 INTENSITY 0:15 1.0 TIMESERIES ts1",   # SWMM ignores case
    ).replace("LOT  RG1 ST1", "LOT  RG2 ST1")
    p = tmp_path / "m.inp"
    p.write_text(text)
    m = SwmmBmi()
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        m.initialize(str(p))
    try:
        said = [str(w.message) for w in caught if "same time series" in str(w.message)]
        assert len(said) == 1 and "RG1, RG2" in said[0] and "TS1" in said[0]
        r = 10.0 / 1000.0 / 3600.0               # 10 mm/h
        m.set_value_at_indices(INPUT_RAIN, [0], [r])
        m.update_until(7200)                     # RG1 set: the rain falls on RG2's subcatchment too
        m.set_value(INPUT_RAIN, np.array([r, 0.0]))
        m.update_until(4 * 3600)                 # RG2 set itself: its own rain from then on
        m.set_value(INPUT_RAIN, np.zeros(2))
        m.update_until(86400)
        depth = value(m, "subcatchment_water__time_integral_of_precipitation_leq-volume_flow_rate") / value(m, "subcatchment__area")
        np.testing.assert_allclose(depth * 1000.0, [40.0, 40.0, 20.0], rtol=1e-9)   # ROOF, LAWN on RG1; LOT on RG2
    finally:
        m.finalize()


@pytest.mark.parametrize("length", [259, 260])
def test_paths_longer_than_swmm_keeps_are_refused(tmp_path, length):
    """SWMM keeps 259 bytes of a path (MAXFNAME): at 260 the output file was written elsewhere, under a cut name."""
    inp = write_campus(tmp_path / "model", "CMS")
    base = (tmp_path / "runs").resolve()
    room = length - len(str(base / "campus_cms.out").encode()) - 1
    run_dir = base / ("r" * room)                 # campus_cms.out in it is `length` bytes
    cfg = tmp_path / "run.toml"
    cfg.write_text(f"inp = '{inp}'\nrun_dir = '{run_dir}'\n")
    m = SwmmBmi()
    if length > 259:
        with pytest.raises(ValueError, match="MAXFNAME"):
            m.initialize(str(cfg))
        assert not run_dir.exists()               # refused before anything was made
        return
    m.initialize(str(cfg))
    try:
        assert len(str(m.out_path).encode()) == length
        m.update_until(3600)
    finally:
        m.finalize()
    assert m.out_path.exists()


def test_a_long_inp_path_is_refused(tmp_path):
    with pytest.raises(ValueError, match="MAXFNAME.*input file"):
        SwmmBmi().initialize(str(tmp_path.joinpath(*["d" * 50] * 6, "m.inp")))


def test_dest_must_match_the_variable(run):
    """An integer dest truncated the values; a dest of the wrong size had one value spread over it."""
    m = run("CMS")
    with pytest.raises(TypeError, match="subcatchment__area"):
        m.get_value("subcatchment__area", np.empty(3, dtype=int))
    with pytest.raises(TypeError, match="subcatchment__area"):
        m.get_value("subcatchment__area", np.empty(3, dtype=np.float32))
    with pytest.raises(ValueError, match="drainage-system_water__volume"):
        m.get_value("drainage-system_water__volume", np.empty(5))
    with pytest.raises(ValueError, match="subcatchment__area"):
        m.get_value("subcatchment__area", np.empty(4))
    with pytest.raises(ValueError, match="subcatchment__area"):
        m.get_value_at_indices("subcatchment__area", np.empty(3), np.array([0, 1]))
    np.testing.assert_allclose(m.get_value("subcatchment__area", np.empty(3)), [2e4, 3e4, 1.5e4], rtol=1e-6)


def test_before_initialize(tmp_path):
    """Before initialize, calls say so rather than fail on a missing attribute or name no variable."""
    m = SwmmBmi()
    calls = [
        m.get_current_time, m.get_end_time, m.get_time_step, m.get_time_units, m.next_midnight, m.update, m.mark,
        lambda: m.get_grid_size(GRID_NODE),
        lambda: m.get_grid_x(GRID_NODE, np.empty(6)),
        lambda: m.object_ids(GRID_NODE),
        lambda: m.get_var_units(INPUT_RAIN),
        lambda: m.set_value(INPUT_RAIN, np.array([1e-6])),
        lambda: m.set_value_at_indices(INPUT_INFLOW, np.array([0]), np.array([0.01])),
        lambda: m.get_value(INPUT_RAIN, np.empty(1)),
    ]
    for call in calls:
        with pytest.raises(RuntimeError, match="call initialize"):
            call()
    m.finalize()                                 # nothing to do
    # after finalize, the model's metadata and its last time can still be read
    m.initialize(str(write_campus(tmp_path, "CMS")))
    m.update()
    m.finalize()
    assert m.get_current_time() == 30.0 and m.get_grid_size(GRID_NODE) == 6
