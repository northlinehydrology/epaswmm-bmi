"""Stepping, and update_until landing on day boundaries."""

from __future__ import annotations

import numpy as np
import pytest
from swmm.toolkit import solver as S

from conftest import value

DAY = 86400.0


def _clock(m):
    """SWMM's own clock, seconds since the start."""
    y, mo, d, h, mi, s = S.simulation_get_current_datetime()
    import datetime as dt

    return (dt.datetime(y, mo, d, h, mi, s) - m.start_datetime).total_seconds()


def test_time_interface(run):
    m = run("CMS")
    assert m.get_time_units() == "s since 2026-06-01 00:00:00"
    assert m.get_start_time() == 0.0
    assert m.get_end_time() == 3 * DAY
    assert m.get_time_step() == 30.0
    m.update()
    assert m.get_current_time() == pytest.approx(30.0, abs=1e-9)
    assert m.next_midnight() == DAY


@pytest.mark.parametrize("variable_step", [0.0, 0.75])
def test_update_until_lands_on_midnight(run, variable_step):
    """A 37 s routing step (or a variable one) doesn't divide a day; the day still ends on midnight."""
    m = run("CFS", routing_step=37.0, variable_step=variable_step)
    days = 0
    while m.get_current_time() < m.get_end_time():
        m.update_until(m.next_midnight())
        days += 1
        assert m.get_current_time() == days * DAY
        assert _clock(m) == pytest.approx(days * DAY, abs=1.0)
        # SWMM's elapsed time is exactly on the day: one more step moves off it by a whole step
    assert days == 3


def test_step_by_step_equals_by_day_when_the_step_divides_the_day(run):
    """With a 30 s step, update() 8640 times a day and update_until(day) are the same run."""
    m = run("CMS")
    while m.get_current_time() < m.get_end_time():
        m.update()
    a = m.continuity()
    o_a = value(m, "outfall_water__time_integral_of_volume_flow_rate")
    m = run("CMS")
    while m.get_current_time() < m.get_end_time():
        m.update_until(m.next_midnight())
    b = m.continuity()
    o_b = value(m, "outfall_water__time_integral_of_volume_flow_rate")
    assert a == b
    np.testing.assert_array_equal(o_a, o_b)


def test_last_update_volumes(run):
    """A last-update_ total is the last update's volume; steps add up to the day."""
    m = run("LPS")
    m.mark()
    total = np.zeros(2)
    for _ in range(2880):                       # one day of 30 s steps
        m.update()
        total += value(m, "outfall_water__last-update_time_integral_of_volume_flow_rate")
    assert m.get_current_time() == pytest.approx(DAY, abs=1e-6)
    np.testing.assert_allclose(total, value(m, "outfall_water__since-mark_time_integral_of_volume_flow_rate"), rtol=1e-12)
    after_day_1 = value(m, "outfall_water__time_integral_of_volume_flow_rate")
    m.update_until(2 * DAY)
    np.testing.assert_allclose(
        value(m, "outfall_water__last-update_time_integral_of_volume_flow_rate"),
        value(m, "outfall_water__time_integral_of_volume_flow_rate") - after_day_1,
        rtol=1e-12,
    )


def test_drainage_volumes_split_exactly_at_midnight(run):
    """The drainage side's daily split is the flow integrated up to midnight, step by step.

    SWMM integrates the drainage system's volumes as a trapezoid over each
    routing step (massbal_updateRoutingTotals, half a step at each end). The
    day's outfall volume read after update_until(midnight) equals that sum over
    the day's 37 s steps taken one at a time, the last cut short at midnight.
    """
    m = run("CMS", routing_step=37.0)
    q_old = value(m, "outfall_water__volume_flow_rate")
    vol = np.zeros(2)
    t = 0.0
    n = 0
    while t < DAY:
        m.update_until(min(t + 37.0, DAY))
        dt_ = m.get_current_time() - t
        t = m.get_current_time()
        q = value(m, "outfall_water__volume_flow_rate")
        vol += 0.5 * (q_old + q) * dt_
        q_old = q
        n += 1
    assert t == DAY and n == 2336             # 2335 whole steps and one of 5 s
    np.testing.assert_allclose(vol, value(m, "outfall_water__time_integral_of_volume_flow_rate"), rtol=1e-11)


def test_runoff_clock_leads_by_at_most_one_runoff_step(run):
    """Subcatchment volumes come from SWMM's runoff clock, which may run ahead of the day.

    The model's runoff steps (1 min wet, 15 min dry) divide the day, so here
    they land on midnight too, and the day's infiltration is the same whether
    the day is run in one call or in 30 s steps.
    """
    m = run("CMS")
    m.update_until(DAY)
    a = value(m, "subcatchment_water__time_integral_of_infiltration_volume_flow_rate")
    m = run("CMS")
    for _ in range(2880):
        m.update()
    b = value(m, "subcatchment_water__time_integral_of_infiltration_volume_flow_rate")
    np.testing.assert_array_equal(a, b)


def test_bad_times(run):
    m = run("CMS")
    with pytest.raises(ValueError):
        m.update_until(4 * DAY)
    with pytest.raises(ValueError):
        m.update_until(10.5)
    m.update_until(DAY)
    with pytest.raises(ValueError):
        m.update_until(DAY - 30)
    m.update_until(DAY)                         # no-op
    assert m.get_current_time() == DAY
    m.update_until(m.get_end_time())
    with pytest.raises(RuntimeError):
        m.update()


def test_update_until_after_update_off_whole_seconds(run):
    """A variable step leaves update() off whole seconds. SWMM strides only whole seconds from there, so
    update_until can't reach a whole second again; the error says why and what does work."""
    m = run("CMS", variable_step=0.75)
    for _ in range(3):
        m.update()
    t = m.get_current_time()
    assert t != round(t)
    with pytest.raises(ValueError, match="update\\(\\) left the clock off a whole second"):
        m.update_until(m.next_midnight())
    m.update_until(t + 3600)                    # a whole number of seconds from now
    assert m.get_current_time() == t + 3600
    assert _clock(m) == pytest.approx(t + 3600, abs=1.0)


def test_without_last_update(tmp_path):
    """last_update=False: no last-update_ totals, and update() reads nothing from SWMM between steps."""
    from epaswmm_bmi import SwmmBmi
    from models import write_campus

    m = SwmmBmi(last_update=False)
    m.initialize(str(write_campus(tmp_path, "CMS")))
    try:
        names = m.get_output_var_names()
        assert not [n for n in names if "__last-update_" in n]
        assert "outfall_water__since-mark_time_integral_of_volume_flow_rate" in names
        snaps = 0
        real = m._snapshot

        def counting():
            nonlocal snaps
            snaps += 1
            return real()

        m._snapshot = counting
        for _ in range(100):
            m.update()
        assert snaps == 0
        m.update_until(DAY)
        assert snaps == 0
        assert value(m, "outfall_water__time_integral_of_volume_flow_rate")[0] > 0
        assert snaps == 1
    finally:
        m.finalize()


def test_report_start_moved_to_the_start(tmp_path):
    """A report starting a day late would leave the first day out of SWMM's node and outfall statistics."""
    import warnings as W

    from epaswmm_bmi import SwmmBmi
    from models import campus_inp

    full = SwmmBmi()
    full.initialize(str(_write(tmp_path / "a", campus_inp("CMS"))))
    try:
        full.update_until(DAY)
        want = value(full, "node_water__time_integral_of_flooding_volume_flow_rate").sum(), value(full, "outfall_water_tss__time_integral_of_mass_flow_rate").sum()
    finally:
        full.finalize()
    late = campus_inp("CMS").replace("REPORT_START_DATE    06/01/2026", "REPORT_START_DATE    06/02/2026")
    m = SwmmBmi()
    with W.catch_warnings(record=True) as caught:
        W.simplefilter("always")
        m.initialize(str(_write(tmp_path / "b", late)))
    try:
        assert any("report started" in str(w.message) for w in caught)
        m.update_until(DAY)
        got = value(m, "node_water__time_integral_of_flooding_volume_flow_rate").sum(), value(m, "outfall_water_tss__time_integral_of_mass_flow_rate").sum()
        assert want[0] > 0 and want[1] > 0
        assert got == pytest.approx(want, rel=1e-12)
    finally:
        m.finalize()


def _write(folder, text):
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / "m.inp"
    p.write_text(text)
    return p
