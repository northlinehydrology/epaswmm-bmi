"""Subcatchment aquifers: their state and totals, and a deep percolation set during the run (groundwater.py)."""

from __future__ import annotations

import numpy as np
import pytest

from epaswmm_bmi import INPUT_BOTTOM_HEAD, INPUT_DEEP_FLUX, INPUT_LEAKANCE, SINCE_MARK, SwmmBmi, windowed
from epaswmm_bmi import groundwater as G

from conftest import FLOW_UNITS, report_continuity, value
from models import campus_inp, write_campus

pytestmark = pytest.mark.skipif(bool(G.WHY_NOT), reason=f"aquifer hooks not loaded: {G.WHY_NOT}")

DAY = 86400.0
LAWN = 1                    # the campus's subcatchment over an aquifer
DEEP = "subcatchment_aquifer_water__time_integral_of_deep_percolation_volume_flow_rate"
LAT = "subcatchment_aquifer_water~outgoing~lateral__time_integral_of_volume_flow_rate"
WT = "subcatchment_aquifer_sat-zone_top__elevation"
VOL = "subcatchment_aquifer_water__volume"


def _days(m, each=None):
    while m.get_current_time() < m.get_end_time():
        m.mark()
        m.update_until(m.next_midnight())
        if each:
            each(m)


def _report_gw(m, rows=("Deep Percolation", "Groundwater Flow", "Final Storage")):
    block = report_continuity(m.rpt_path)["Groundwater Continuity"]
    return {r: block[r][-1] for r in rows}, block["Continuity Error (%)"][0]


@pytest.mark.parametrize("flow_units", FLOW_UNITS)
def test_totals_are_swmms(run, flow_units):
    """Each subcatchment's deep percolation sums to SWMM's groundwater total; the aquifers' continuity closes and
    matches SWMM's report."""
    m = run(flow_units)
    assert m.get_value(WT, np.empty(3))[[0, 2]].tolist() == [pytest.approx(np.nan, nan_ok=True)] * 2
    assert value(m, WT)[LAWN] == pytest.approx(93.5)
    _days(m)
    deep, lat = value(m, DEEP), value(m, LAT)
    assert deep[[0, 2]].tolist() == [0.0, 0.0] and lat[[0, 2]].tolist() == [0.0, 0.0]
    aq = m.continuity()["aquifers"]
    assert deep.sum() == pytest.approx(aq["deep_percolation"], rel=1e-12)
    # SWMM's per-subcatchment lateral total is the new flow times each step; its system total the step's mean
    assert lat.sum() == pytest.approx(aq["lateral_outflow"], rel=5e-3)
    assert value(m, VOL).sum() == pytest.approx(aq["final_stored"], rel=1e-12)
    assert abs(aq["residual"]) < 1e-5 * aq["initial_stored"]
    gwin = m.continuity()["drainage_system"]["groundwater_inflow"]
    assert gwin == pytest.approx(aq["lateral_outflow"], rel=1e-3)
    m.finalize()
    rep, err = _report_gw(m)
    assert abs(err) < 0.01
    assert aq["swmm_error_pct"] == pytest.approx(err, abs=0.0005)
    assert rep["Deep Percolation"] > 0


def test_a_day_at_a_time_is_one_run(tmp_path):
    out = []
    for daily in (False, True):
        m = SwmmBmi()
        m.initialize(str(write_campus(tmp_path / str(daily), "CMS")))
        if daily:
            _days(m)
        else:
            m.update_until(m.get_end_time())
        out.append((value(m, DEEP)[LAWN], value(m, LAT)[LAWN], value(m, WT)[LAWN]))
        m.finalize()
    assert out[1] == pytest.approx(out[0], rel=1e-9)


def test_no_aquifers_no_variables(tmp_path):
    text = campus_inp("CMS")
    i = text.index("[GROUNDWATER]")
    path = tmp_path / "dry.inp"
    path.write_text(text[:i] + text[text.index("[", i + 1):])
    m = SwmmBmi()
    m.initialize(str(path))
    try:
        assert not any("aquifer" in n for n in m.get_output_var_names())
        assert "aquifers" not in m.continuity()
    finally:
        m.finalize()


@pytest.mark.parametrize("flow_units", ("CMS", "CFS"))
def test_a_set_flux_is_what_swmm_books(run, flow_units):
    """A flux set at midnight is booked day by day as set, give or take the next runoff step (SWMM computed the step
    under way with the old value)."""
    m = run(flow_units)
    m.update_until(DAY)
    q = 2.0e-7
    m.set_value_at_indices(INPUT_DEEP_FLUX, np.array([LAWN]), np.array([q]))
    assert value(m, INPUT_DEEP_FLUX).tolist() == [0.0, q, 0.0]
    area = value(m, "subcatchment__area")[LAWN]
    booked = []
    _days(m, lambda m: booked.append(value(m, windowed(DEEP, SINCE_MARK))[LAWN]))
    assert booked[0] == pytest.approx(q * area * DAY, rel=0.01)
    assert booked[1] == pytest.approx(q * area * DAY, rel=1e-6)
    assert abs(m.continuity()["aquifers"]["residual"]) < 1e-5 * m.continuity()["aquifers"]["initial_stored"]


def test_head_dependent_both_ways(run):
    """flux = leakance x (water table - head): down under a low head, up under a high one, and the water table moves
    the way the water went."""
    for head, sign in ((90.0, 1), (105.0, -1)):
        m = run("CMS")
        k = 1.0e-7
        m.set_value_at_indices(INPUT_BOTTOM_HEAD, np.array([LAWN]), np.array([head]))
        m.set_value_at_indices(INPUT_LEAKANCE, np.array([LAWN]), np.array([k]))
        area = value(m, "subcatchment__area")[LAWN]
        rows = []

        def day(m, rows=rows):
            rows.append((value(m, windowed(DEEP, SINCE_MARK))[LAWN], value(m, WT)[LAWN]))

        wt0 = value(m, WT)[LAWN]
        _days(m, day)
        for (v, wt), wt_before in zip(rows, [wt0] + [r[1] for r in rows[:-1]]):
            assert np.sign(v) == sign
            rate = v / area / DAY
            lo, hi = sorted((k * (wt_before - head), k * (wt - head)))
            assert lo * 0.98 <= rate <= hi * 1.02
        aq = m.continuity()["aquifers"]
        assert abs(aq["residual"]) < 1e-4 * aq["initial_stored"]


def test_upward_flux_stops_below_the_surface(tmp_path):
    """A head above the surface fills the aquifer only to UPWARD_STOP_M below it, and the water balance holds."""
    from epaswmm_bmi.bmi import UPWARD_STOP_M

    m = SwmmBmi()
    m.initialize(str(write_campus(tmp_path, "CMS", days=4)))
    m.set_value_at_indices(INPUT_BOTTOM_HEAD, np.array([LAWN]), np.array([105.0]))
    m.set_value_at_indices(INPUT_LEAKANCE, np.array([LAWN]), np.array([1.0e-6]))
    _days(m)
    wt = value(m, WT)[LAWN]
    assert 100.0 - 2 * UPWARD_STOP_M < wt < 100.0 - 0.9 * UPWARD_STOP_M
    aq = m.continuity()["aquifers"]
    assert abs(aq["residual"]) < 0.01 * abs(aq["deep_percolation"])
    m.finalize()


def test_bad_values_are_refused_and_set_nothing(run):
    m = run("CMS")
    with pytest.raises(ValueError, match="no aquifer"):
        m.set_value(INPUT_DEEP_FLUX, np.array([1e-7, 1e-7, 0.0]))
    with pytest.raises(ValueError, match="negative"):
        m.set_value_at_indices(INPUT_LEAKANCE, np.array([LAWN]), np.array([-1e-7]))
    with pytest.raises(ValueError, match="set the head first"):
        m.set_value_at_indices(INPUT_LEAKANCE, np.array([LAWN]), np.array([1e-7]))
    assert value(m, INPUT_LEAKANCE).tolist() == [0.0, 0.0, 0.0]
    assert value(m, INPUT_DEEP_FLUX).tolist() == [0.0, 0.0, 0.0]
    # zeros on subcatchments without an aquifer are accepted, so a whole array can be set
    m.set_value(INPUT_DEEP_FLUX, np.array([0.0, 1e-8, 0.0]))


def test_another_swmm_toolkit_is_refused(monkeypatch):
    monkeypatch.setattr(G.metadata, "version", lambda name: "0.18.0")
    lib, why = G._library()
    assert lib is None and "0.18.0" in why


def test_volumes_are_m3(run):
    """The report's deep percolation (a depth over the aquifers' area) is the volume booked."""
    m = run("CMS")
    _days(m)
    deep = value(m, DEEP)[LAWN]
    area = value(m, "subcatchment__area")[LAWN]
    m.finalize()
    rep, _ = _report_gw(m)
    assert deep / area * 1000.0 == pytest.approx(rep["Deep Percolation"], abs=0.006)
