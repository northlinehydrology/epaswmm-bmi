"""Withdrawals from a storage unit (docs/swmm-notes.md, Withdrawals from a storage unit): a rate asked of a unit is
taken while the unit is above its minimum depth, never more than it holds, booked as SWMM moves the water, and kept
out of the system's outflow; the routing balance closes as without it."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from epaswmm_bmi import INPUT_FLOOR, INPUT_INFLOW, INPUT_WITHDRAWAL, SwmmBmi

TANK = """[OPTIONS]
FLOW_UNITS CMS
FLOW_ROUTING DYNWAVE
START_DATE 01/01/2010
START_TIME 00:00:00
REPORT_START_DATE 01/01/2010
REPORT_START_TIME 00:00:00
END_DATE 01/05/2010
END_TIME 00:00:00
ROUTING_STEP 15
VARIABLE_STEP {variable}
REPORT_STEP 01:00:00

[JUNCTIONS]
J1 0.0 2.0 0 0 0

[OUTFALLS]
OUT1 -1.0 FREE NO

[STORAGE]
ST1 1.0 3.0 {depth} TABULAR BOWL 0 0

[CURVES]
BOWL Storage 0.0 100.0
BOWL         3.0 100.0

[WEIRS]
W1 ST1 J1 TRANSVERSE 2.5 1.84 NO 0 0 NO

[CONDUITS]
C1 J1 OUT1 50 0.013 0 0 0 0

[XSECTIONS]
W1 RECT_OPEN 1 1 0 0
C1 CIRCULAR 0.5 0 0 0 1
"""


@pytest.fixture
def tank(tmp_path):
    """tank(depth=1.0, variable=0) -> an initialized SwmmBmi of a 100 m2 tank, finalized after the test."""
    opened: list[SwmmBmi] = []

    def make(depth=1.0, variable=0):
        for m in opened:
            m.finalize()
        inp = tmp_path / f"tank{len(opened)}.inp"
        inp.write_text(TANK.format(depth=depth, variable=variable))
        m = SwmmBmi()
        m.initialize(str(inp))
        opened.append(m)
        return m

    yield make
    for m in opened:
        m.finalize()


def v(m, name):
    return m.get_value(name, np.empty(m.get_grid_size(m.get_var_grid(name))))


def _set(m, name, x):
    m.set_value_at_indices(name, np.array([m.get_object_index(name, "ST1")]), np.array([x]))


def test_a_withdrawal_stops_at_the_minimum_depth(tank):
    m = tank()
    assert INPUT_WITHDRAWAL in m.get_input_var_names() and INPUT_FLOOR in m.get_input_var_names()
    v0 = v(m, "storage-unit_water__volume")[0]
    _set(m, INPUT_FLOOR, 0.2)
    _set(m, INPUT_WITHDRAWAL, 0.001)
    m.mark()
    m.update_until(12 * 3600)
    taken = v(m, "storage-unit_water__time_integral_of_withdrawal_volume_flow_rate")[0]
    # the first step takes the mean of no rate and the rate (SWMM's volume update), then the rate
    assert taken == pytest.approx(0.001 * (12 * 3600 - 7.5), rel=1e-12)
    assert v(m, "storage-unit_water__since-mark_time_integral_of_withdrawal_volume_flow_rate")[0] == taken
    assert v(m, "drainage-system_water__time_integral_of_withdrawal_volume_flow_rate")[0] == taken
    m.update_until(48 * 3600)
    depth = v(m, "storage-unit_water__depth")[0]
    assert 0.2 - 0.001 * 15 / 100 <= depth <= 0.2       # at its floor, short of it by at most one step's water
    taken = v(m, "storage-unit_water__time_integral_of_withdrawal_volume_flow_rate")[0]
    assert v0 - v(m, "storage-unit_water__volume")[0] == pytest.approx(taken, rel=2e-4)  # SWMM's own routing error
    c = m.continuity()["drainage_system"]
    assert c["withdrawal"] == taken and c["outflow"] == pytest.approx(0.0, abs=1e-9)   # nothing left by the weir
    assert abs(c["residual"]) < 2e-4 * taken
    assert v(m, INPUT_WITHDRAWAL)[0] == 0.001 and v(m, INPUT_FLOOR)[0] == 0.2


def test_a_withdrawal_is_kept_out_of_the_outflow(tank):
    """With water leaving over the weir too: the outflow is what the outfall got, and the routing balance is off by
    SWMM's own error on the weir (0.3% here), as without the withdrawal."""
    res = {}
    for q in (0.0, 0.002):
        m = tank(depth=2.9)
        if q:
            _set(m, INPUT_WITHDRAWAL, q)
        m.update_until(24 * 3600)
        c = m.continuity()["drainage_system"]
        assert c["outflow"] == pytest.approx(v(m, "outfall_water__time_integral_of_volume_flow_rate")[0], rel=1e-6, abs=1e-6)
        res[q] = c
    assert res[0.002]["withdrawal"] > 100.0 and res[0.0]["withdrawal"] == 0.0
    assert abs(res[0.002]["residual"] - res[0.0]["residual"]) < 2e-4 * res[0.002]["withdrawal"]


def test_a_withdrawal_ends(tank):
    m = tank()
    _set(m, INPUT_WITHDRAWAL, 0.001)
    m.update_until(3600)
    _set(m, INPUT_WITHDRAWAL, 0.0)
    m.update_until(7200)
    # the last step's rate ramps out over one step: half a step's water more
    assert v(m, "storage-unit_water__time_integral_of_withdrawal_volume_flow_rate")[0] == pytest.approx(0.001 * 3600, rel=1e-12)
    assert not m._withdrawing()
    vol = v(m, "storage-unit_water__volume")[0]
    m.update_until(3 * 3600)
    assert v(m, "storage-unit_water__volume")[0] == pytest.approx(vol, abs=1e-9)


def test_withdrawal_refusals(tank):
    m = tank()
    for name in (INPUT_WITHDRAWAL, INPUT_FLOOR):
        with pytest.raises(ValueError, match="negative"):
            _set(m, name, -1.0)
    j = m.get_object_index(INPUT_INFLOW, "ST1")
    m.set_value_at_indices(INPUT_INFLOW, np.array([j]), np.array([0.01]))
    with pytest.raises(ValueError, match="external inflow set"):
        _set(m, INPUT_WITHDRAWAL, 0.001)
    m.set_value_at_indices(INPUT_INFLOW, np.array([j]), np.array([0.0]))
    _set(m, INPUT_WITHDRAWAL, 0.001)
    with pytest.raises(ValueError, match="withdrawal set"):
        m.set_value_at_indices(INPUT_INFLOW, np.array([j]), np.array([0.01]))
    m = tank(variable=0.75)
    with pytest.raises(ValueError, match="fixed"):
        _set(m, INPUT_WITHDRAWAL, 0.001)


def test_a_dry_unit_gives_nothing(tank):
    m = tank(depth=0.0)
    _set(m, INPUT_WITHDRAWAL, 0.001)
    m.update_until(6 * 3600)
    assert v(m, "storage-unit_water__time_integral_of_withdrawal_volume_flow_rate")[0] == 0.0
    c = m.continuity()["drainage_system"]
    assert abs(c["residual"]) < 1e-9


def test_step_by_step_is_the_same_as_to_a_time(tank):
    """update() a routing step at a time takes the same water as update_until over the same span."""
    a = tank()
    _set(a, INPUT_WITHDRAWAL, 0.002)
    a.update_until(3600)
    took_a, vol_a = v(a, "storage-unit_water__time_integral_of_withdrawal_volume_flow_rate")[0], v(a, "storage-unit_water__volume")[0]
    b = tank()
    _set(b, INPUT_WITHDRAWAL, 0.002)
    for _ in range(3600 // 15):
        b.update()
    assert b.get_current_time() == pytest.approx(3600.0)
    assert v(b, "storage-unit_water__time_integral_of_withdrawal_volume_flow_rate")[0] == pytest.approx(took_a, rel=1e-12)
    assert v(b, "storage-unit_water__volume")[0] == pytest.approx(vol_a, rel=1e-9)


def test_a_rate_above_what_the_unit_holds(tank):
    """Asked far more than a shallow unit holds with no minimum depth: it never takes more than it has, and no water
    is made."""
    m = tank(depth=0.05)                       # about 5 m3 in the tank
    v0 = v(m, "storage-unit_water__volume")[0]
    _set(m, INPUT_WITHDRAWAL, 10.0)            # 150 m3 a step asked
    m.update_until(600)
    took = v(m, "storage-unit_water__time_integral_of_withdrawal_volume_flow_rate")[0]
    assert 0.0 < took <= v0 * (1 + 2e-4)       # SWMM's own routing error; a cap of V/dt alone gave 7.5 m3 from 5
    assert v(m, "storage-unit_water__volume")[0] >= -1e-9
    assert abs(m.continuity()["drainage_system"]["residual"]) < 1e-3 * took


def test_withdrawn_since_a_mark(tank):
    m = tank()
    _set(m, INPUT_WITHDRAWAL, 0.001)
    m.update_until(3600)
    m.mark()
    m.update_until(7200)
    since = v(m, "storage-unit_water__since-mark_time_integral_of_withdrawal_volume_flow_rate")[0]
    assert since == pytest.approx(0.001 * 3600, rel=1e-12)
    assert v(m, "drainage-system_water__since-mark_time_integral_of_withdrawal_volume_flow_rate")[0] == since
