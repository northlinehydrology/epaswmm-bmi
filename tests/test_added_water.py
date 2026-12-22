"""Water added on subcatchments during the run, as rain is (added.py; docs/swmm-notes.md, Water added on a subcatchment)."""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import pytest

from epaswmm_bmi import INPUT_ADDED, SwmmBmi
from epaswmm_bmi import added as A

from conftest import value
from models import campus_inp, features_inp

pytestmark = pytest.mark.skipif(bool(A.WHY_NOT), reason=f"added water not offered: {A.WHY_NOT}")

HOUR = 3600.0
ROOF, LAWN, LOT = 0, 1, 2
MM_H = 1e-3 / 3600.0                       # 1 mm/hr in m s-1
SUB_VOLUMES = ("precipitation", "evaporation", "infiltration", "runoff")
SUB_TOTAL = {k: f"subcatchment_water__time_integral_of_{k}_{'leq-' if k == 'precipitation' else ''}volume_flow_rate"
             for k in SUB_VOLUMES}


@pytest.fixture(autouse=True)
def _close():
    """A failed test leaves no model open for the next (swmm-toolkit holds one at a time)."""
    yield
    from epaswmm_bmi import bmi
    if bmi._active is not None:
        bmi._active.finalize()


def _water(h: float) -> float:
    """3 mm/hr from 04:00 to 08:00 each day (mm/hr)."""
    return 3.0 if 4.0 <= h % 24.0 < 8.0 else 0.0


def _with_own_gage(text: str, sub: str, depth_mm_h) -> str:
    """The .inp with ``sub`` on a gage of its own, its series RG1's plus the water as a depth rate (the study's way)."""
    per_mm = 1.0 / 25.4 if re.search(r"FLOW_UNITS\s+(CFS|GPM|MGD)", text) else 1.0
    rows = []
    for line in text.splitlines():
        if line.startswith("TS1 "):
            _, date, time, r = line.split()
            hh, mi = (int(x) for x in time.split(":"))
            day = int(date.split("/")[1]) - 1
            rows.append(f"TSW {date} {time} {float(r) + depth_mm_h(day * 24 + hh + mi / 60.0) * per_mm!r}")
    text = text.replace("RG1 INTENSITY 0:15 1.0 TIMESERIES TS1",
                        "RG1 INTENSITY 0:15 1.0 TIMESERIES TS1\nRGW INTENSITY 0:15 1.0 TIMESERIES TSW")
    text = re.sub(rf"^{sub} RG1 ", f"{sub} RGW ", text, flags=re.M)
    return text.replace("[TIMESERIES]\n", "[TIMESERIES]\n" + "\n".join(rows) + "\n", 1)


def _open(folder: Path, text: str, **kw) -> SwmmBmi:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "model.inp"
    path.write_text(text)
    m = SwmmBmi(**kw)
    m.initialize(str(path))
    return m


def _hourly(m: SwmmBmi, water=None) -> None:
    while m.get_current_time() < m.get_end_time():
        if water is not None:
            h = m.get_current_time() / HOUR
            m.set_value_at_indices(INPUT_ADDED, np.array([LAWN]), np.array([water(h) * MM_H]))
        m.update_until(m.get_current_time() + HOUR)


def _subs(m: SwmmBmi) -> dict[str, np.ndarray]:
    return {k: value(m, SUB_TOTAL[k]) for k in SUB_VOLUMES}


@pytest.mark.parametrize("flow_units", ["CMS", "CFS"])
def test_same_as_a_gage_of_its_own(tmp_path, flow_units):
    """Water set each hour lands as the same water in the .inp's series would: every subcatchment's volumes, the
    outfalls and the land surface's terms, to rounding; it is booked apart from the precipitation."""
    text = campus_inp(flow_units)
    m = _open(tmp_path / "set", text, added_water=["LAWN"])
    _hourly(m, _water)
    got, added, area = _subs(m), value(m, "subcatchment_water~added__time_integral_of_volume_flow_rate"), value(m, "subcatchment__area")
    out = value(m, "outfall_water__time_integral_of_volume_flow_rate")
    land = m.continuity()["land_surface"]
    m.finalize()

    f = _open(tmp_path / "file", _with_own_gage(text, "LAWN", _water))
    _hourly(f)
    want, out_f, land_f = _subs(f), value(f, "outfall_water__time_integral_of_volume_flow_rate"), f.continuity()["land_surface"]
    f.finalize()

    assert added.tolist() == [0.0, pytest.approx(3 * 4 * 3.0e-3 * area[LAWN], rel=1e-12), 0.0]
    np.testing.assert_allclose(got["precipitation"] + added, want["precipitation"], rtol=1e-12)
    # the precipitation is the gage's rain alone: the same depth on every subcatchment
    depth = got["precipitation"] / area
    np.testing.assert_allclose(depth, depth[0], rtol=1e-12)
    for k in SUB_VOLUMES[1:]:
        np.testing.assert_allclose(got[k], want[k], rtol=1e-9, atol=1e-9)
    np.testing.assert_allclose(out, out_f, rtol=1e-9)
    assert land["added_water"] == pytest.approx(added.sum(), rel=1e-12)
    assert land["precipitation"] + land["added_water"] == pytest.approx(land_f["precipitation"], rel=1e-12)
    assert land["residual"] == pytest.approx(land_f["residual"], abs=1e-6 * land_f["precipitation"])


def test_on_a_subcatchments_lids(tmp_path):
    """On a subcatchment with bioretention cells the water lands on the cells as rain does: the run is the one a gage
    of its own gives (the winter campus, snowmelt ignored)."""
    text = features_inp("CMS").replace("THREADS              1", "THREADS              1\nIGNORE_SNOWMELT      YES")
    m = _open(tmp_path / "set", text, added_water=["LAWN"])
    _hourly(m, _water)
    got, out = _subs(m), value(m, "outfall_water__time_integral_of_volume_flow_rate")
    drain = m.continuity()["land_surface"]["lid_drain"]
    m.finalize()
    f = _open(tmp_path / "file", _with_own_gage(text, "LAWN", _water))
    _hourly(f)
    want, out_f = _subs(f), value(f, "outfall_water__time_integral_of_volume_flow_rate")
    drain_f = f.continuity()["land_surface"]["lid_drain"]
    f.finalize()
    for k in SUB_VOLUMES[1:]:
        np.testing.assert_allclose(got[k], want[k], rtol=1e-9, atol=1e-9)
    np.testing.assert_allclose(out, out_f, rtol=1e-9)
    assert drain > 0 and drain == pytest.approx(drain_f, rel=1e-9)


def test_applies_from_the_time_set(tmp_path):
    """A set at any time, by update_until or update(), is the water from then: the volume is the rate times the
    area and the time, on dry steps (15 minutes) too, and the gage's rain on the subcatchment is unchanged."""
    m = _open(tmp_path, campus_inp("CMS", days=1), added_water=["LAWN"])
    rate = 3.0 * MM_H
    area = value(m, "subcatchment__area")
    m.update_until(4 * HOUR + 7 * 60)                  # 04:07, in a dry runoff step
    m.set_value_at_indices(INPUT_ADDED, np.array([LAWN]), np.array([rate]))
    m.mark()
    for _ in range(10):                                # ten routing steps of 30 s
        m.update()
    assert m.get_current_time() == pytest.approx(4 * HOUR + 12 * 60)
    assert value(m, "subcatchment_water~added__since-mark_time_integral_of_volume_flow_rate")[LAWN] == pytest.approx(rate * area[LAWN] * 300, rel=1e-12)
    m.update_until(7 * HOUR + 53 * 60)
    m.set_value_at_indices(INPUT_ADDED, np.array([LAWN]), np.array([0.0]))
    m.update_until(m.get_end_time())
    added = value(m, "subcatchment_water~added__time_integral_of_volume_flow_rate")
    assert added[LAWN] == pytest.approx(rate * area[LAWN] * (3 * HOUR + 46 * 60), rel=1e-12)
    depth = value(m, "subcatchment_water__time_integral_of_precipitation_leq-volume_flow_rate") / area
    np.testing.assert_allclose(depth, depth[0], rtol=1e-12)
    m.finalize()


def test_since_mark_and_the_land_surface(tmp_path):
    """Daily since-mark volumes sum to the run's; the land surface closes with the water as its own term, as it
    does without it."""
    m = _open(tmp_path / "a", campus_inp("CMS"), added_water=True)
    days = []
    while m.get_current_time() < m.get_end_time():
        m.mark()
        for _ in range(24):
            h = m.get_current_time() / HOUR
            m.set_value(INPUT_ADDED, np.array([0.0, _water(h), 1.0 if 20 <= h % 24 else 0.0]) * MM_H)
            m.update_until(m.get_current_time() + HOUR)
        days.append(value(m, "subcatchment_water~added__since-mark_time_integral_of_volume_flow_rate"))
    total = value(m, "subcatchment_water~added__time_integral_of_volume_flow_rate")
    np.testing.assert_allclose(np.sum(days, axis=0), total, rtol=1e-12)
    assert value(m, "land_surface_water~added__time_integral_of_volume_flow_rate")[0] == pytest.approx(total.sum(), rel=1e-12)
    land = m.continuity()["land_surface"]
    m.finalize()
    b = _open(tmp_path / "b", campus_inp("CMS"))
    b.update_until(b.get_end_time())
    base = b.continuity()["land_surface"]
    b.finalize()
    assert land["precipitation"] == pytest.approx(base["precipitation"], rel=1e-12)
    assert abs(land["residual"]) < 1e-4 * (land["precipitation"] + land["added_water"])
    assert abs(land["swmm_error_pct"]) < 0.01


def test_a_rerun_is_the_same_to_the_byte(tmp_path):
    """The same sets at the same times give the same run, so a restart that replays them is the unbroken run."""
    runs = []
    for k in range(2):
        m = _open(tmp_path / str(k), campus_inp("CMS", days=2), added_water=["LAWN"])
        _hourly(m, _water)
        runs.append({**_subs(m), "added": value(m, "subcatchment_water~added__time_integral_of_volume_flow_rate"),
                     "out": value(m, "outfall_water__time_integral_of_volume_flow_rate")})
        m.finalize()
    for key in runs[0]:
        assert runs[0][key].tobytes() == runs[1][key].tobytes(), key


def test_the_models_own_gages_and_files(tmp_path):
    """The gages of their own aren't offered, the model's gages keep their indices, and the run's copy of the .inp is
    gone once the model is finalized. Without added_water the input isn't offered."""
    m = _open(tmp_path / "a", campus_inp("CMS"), added_water=["LAWN", "LOT"])
    assert m.object_ids(4) == ["RG1"]
    assert INPUT_ADDED in m.get_input_var_names()
    copies = list((tmp_path / "a").glob(".model.added-water.*.inp"))
    assert len(copies) == 1
    assert m.rpt_path.name == "model.rpt"
    m.finalize()
    assert not copies[0].exists()
    b = _open(tmp_path / "b", campus_inp("CMS"))
    assert INPUT_ADDED not in b.get_input_var_names()
    assert "subcatchment_water~added__time_integral_of_volume_flow_rate" not in b.get_output_var_names()
    assert "added_water" not in b.continuity()["land_surface"]
    b.finalize()


def test_toml(tmp_path):
    (tmp_path / "model.inp").write_text(campus_inp("CMS", days=1))
    (tmp_path / "model.toml").write_text('inp = "model.inp"\nadded_water = ["LAWN"]\n')
    m = SwmmBmi()
    m.initialize(str(tmp_path / "model.toml"))
    m.set_value_at_indices(INPUT_ADDED, np.array([LAWN]), np.array([MM_H]))
    m.update_until(HOUR)
    assert value(m, "subcatchment_water~added__time_integral_of_volume_flow_rate")[LAWN] == pytest.approx(
        1e-3 * value(m, "subcatchment__area")[LAWN], rel=1e-12)
    m.finalize()


def test_refused(tmp_path):
    text = campus_inp("CMS", days=1)
    with pytest.raises(ValueError, match="no subcatchments"):
        _open(tmp_path / "a", text, added_water=["PARK"])
    with pytest.raises(ValueError, match="snow"):
        _open(tmp_path / "b", features_inp("CMS"), added_water=["LAWN"])
    with pytest.raises(ValueError, match="IGNORE_RAINFALL"):
        _open(tmp_path / "c", text.replace("THREADS              1", "THREADS 1\nIGNORE_RAINFALL YES"),
              added_water=["LAWN"])
    assert not list(tmp_path.rglob(".*.inp"))
    m = _open(tmp_path / "d", text, added_water=["LAWN"])
    with pytest.raises(ValueError, match="aren't opened"):
        m.set_value_at_indices(INPUT_ADDED, np.array([ROOF]), np.array([MM_H]))
    with pytest.raises(ValueError, match="negative"):
        m.set_value_at_indices(INPUT_ADDED, np.array([LAWN]), np.array([-MM_H]))
    m.set_value_at_indices(INPUT_ADDED, np.array([ROOF]), np.array([0.0]))     # a 0 is no water: allowed
    m.finalize()


def test_beside_a_withdrawal(tmp_path):
    """A storage unit's withdrawal and added water in one run: each booked, both balances closing."""
    m = _open(tmp_path, campus_inp("CMS", days=1), added_water=["LOT"])
    m.set_value("storage-unit_water__withdrawal_volume_flow_rate", np.array([0.002]))
    m.set_value_at_indices(INPUT_ADDED, np.array([LOT]), np.array([2.0 * MM_H]))
    m.update_until(m.get_end_time())
    assert value(m, "subcatchment_water~added__time_integral_of_volume_flow_rate")[LOT] == pytest.approx(
        2e-3 * value(m, "subcatchment__area")[LOT] * 24, rel=1e-12)
    c = m.continuity()
    assert c["drainage_system"]["withdrawal"] > 0
    assert abs(c["land_surface"]["residual"]) < 1e-4 * c["land_surface"]["precipitation"]
    m.finalize()


def test_every_variable_reads(tmp_path):
    from conftest import finite
    m = _open(tmp_path, campus_inp("CMS", days=1), added_water=True)
    m.set_value(INPUT_ADDED, np.full(3, MM_H))
    m.update_until(6 * HOUR)
    for name in m.get_output_var_names():
        assert finite(m, name, value(m, name)), name
    assert value(m, "subcatchment_water__precipitation_leq-volume_flux").tolist() == [0.0, 0.0, 0.0]
    m.finalize()
