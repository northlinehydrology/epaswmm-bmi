"""The step a set inflow ramps over (docs/swmm-notes.md): SWMM brings an inflow set at a node in over the routing
step that follows, and ``node_water~incoming~external__ramp_duration`` is that step's length. With it a coupler knows
what SWMM took of each inflow it set, whatever the routing step: the rate times the time, less the change of rate
times half the ramp."""

from __future__ import annotations

import warnings
from pathlib import Path

import numpy as np
import pytest

from epaswmm_bmi import INFLOW_RAMP, INPUT_ADDED, INPUT_INFLOW, INPUT_WITHDRAWAL, SwmmBmi
from epaswmm_bmi import added as A

from conftest import value
from models import campus_inp

EXTERNAL = "drainage-system_water~incoming~external__since-mark_time_integral_of_volume_flow_rate"
HOUR, DAY = 3600.0, 86400.0
NODES = ("J2", "J3")
timed = pytest.mark.skipif(bool(A.steps_library()[1]), reason=f"SWMM's clock isn't reached: {A.steps_library()[1]}")


@pytest.fixture(autouse=True)
def _close():
    """A failed test leaves no model open for the next (swmm-toolkit holds one at a time)."""
    yield
    from epaswmm_bmi import bmi
    if bmi._active is not None:
        bmi._active.finalize()


def _open(folder: Path, text: str, name: str = "model", **kw) -> SwmmBmi:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}.inp"
    path.write_text(text)
    m = SwmmBmi(**kw)
    m.initialize(str(path))
    return m


def _rates(n: int, seed: int = 7) -> np.ndarray:
    """A rate for each of the two nodes in each of n periods (m3 s-1); two periods repeat the last one's."""
    q = np.random.default_rng(seed).uniform(0.0, 0.03, (n, len(NODES)))
    q[3] = q[2]
    q[n - 2] = 0.0
    return q


def _run(m: SwmmBmi, period: float, water=None, clocks_together: bool = False):
    """Set the nodes' rates at each period's start and run to its end, then close the model. Per period: SWMM's
    external inflow, what the ramp says SWMM took of the rates set, the ramp (NaN where it isn't offered), and every
    other output's value at the period's end. ``clocks_together``: each stride with SWMM's TotalDuration lowered to
    its end, so SWMM's runoff clock ends there with its routing clock."""
    c = A.Steps() if clocks_together else None
    offered = INFLOW_RAMP in m.get_output_var_names()
    idx = np.array([m.get_object_index(INPUT_INFLOW, n) for n in NODES])
    n = int(round(m.get_end_time() / period))
    rates, last = _rates(n), np.zeros(len(NODES))
    out = []
    for k in range(n):
        m.mark()
        m.set_value_at_indices(INPUT_INFLOW, idx, rates[k])
        if water is not None:
            m.set_value_at_indices(INPUT_ADDED, np.array([1]), np.array([water(k)]))
        if c is None:
            m.update_until((k + 1) * period)
        else:                                               # the stride itself, SWMM told the run ends at its end
            from epaswmm_bmi.bmi import S
            run_end, c.total = c.total, (k + 1) * period * 1000.0
            S.swmm_stride(int(period))
            c.total = run_end
            assert c.routing_time() == (k + 1) * period * 1000.0
            m._t, m._cache = (k + 1) * period, None
        ramp = value(m, INFLOW_RAMP)[idx] if offered else np.full(len(NODES), np.nan)
        assert not offered or (ramp[0] == ramp[1] and np.isfinite(ramp[0]))
        took = float((rates[k] * period - (rates[k] - last) * ramp[0] / 2.0).sum())
        state = {v: value(m, v) for v in m.get_output_var_names() if v != INFLOW_RAMP}
        out.append((value(m, EXTERNAL)[0], took, float(ramp[0]), state))
        last = rates[k]
    m.finalize()
    return out


def _same(a: list, b: list, but: str = "no name has this") -> None:
    for k, ((_, _, _, x), (_, _, _, y)) in enumerate(zip(a, b)):
        for v in x:
            if but in v:
                continue
            assert np.array_equal(x[v], y[v], equal_nan=True), f"period {k}: {v}"


def test_with_a_fixed_step_it_is_the_routing_step(tmp_path):
    """Offered without asking, NaN until a node's inflow is set and SWMM has stepped, the routing step after."""
    m = _open(tmp_path, campus_inp("CMS", pollutants=False))
    assert INFLOW_RAMP in m.get_output_var_names() and INFLOW_RAMP not in m.get_input_var_names()
    assert m.get_var_units(INFLOW_RAMP) == "s" and m.get_var_location(INFLOW_RAMP) == "node"
    assert np.isnan(value(m, INFLOW_RAMP)).all()
    j3 = m.get_object_index(INPUT_INFLOW, "J3")
    m.set_value_at_indices(INPUT_INFLOW, np.array([j3]), np.array([0.02]))
    assert np.isnan(value(m, INFLOW_RAMP)).all()            # SWMM hasn't stepped yet
    m.update_until(HOUR)
    ramp = value(m, INFLOW_RAMP)
    assert ramp[j3] == 30.0 and np.isnan(np.delete(ramp, j3)).all()
    # a stride shorter than the routing step is one step of its length
    j2 = m.get_object_index(INPUT_INFLOW, "J2")
    m.set_value_at_indices(INPUT_INFLOW, np.array([j2]), np.array([0.01]))
    m.mark()
    m.update_until(HOUR + 7.0)
    ramp = value(m, INFLOW_RAMP)
    assert ramp[j2] == 7.0 and ramp[j3] == 30.0
    assert value(m, EXTERNAL)[0] == pytest.approx(0.02 * 7.0 + 0.01 * 7.0 / 2.0, rel=1e-12)
    # and a single step is itself
    m.set_value_at_indices(INPUT_INFLOW, np.array([j3]), np.array([0.0]))
    m.update()
    assert value(m, INFLOW_RAMP)[j3] == 30.0


@pytest.mark.parametrize("flow_units", ["CMS", "CFS"])
def test_fixed_step_what_swmm_took(tmp_path, flow_units):
    """Each period's external inflow is the rates set times the period, less their change times half the ramp."""
    m = _open(tmp_path, campus_inp(flow_units, pollutants=False, routing_step=37.0))
    got = _run(m, 6 * HOUR)
    assert len(got) == 12
    for ext, took, ramp, _ in got:
        assert ramp == 37.0
        assert ext == pytest.approx(took, rel=1e-10, abs=1e-9)


def test_with_a_variable_step_it_is_asked_for(tmp_path):
    m = _open(tmp_path, campus_inp("CMS", pollutants=False, variable_step=0.75))
    assert INFLOW_RAMP not in m.get_output_var_names()      # the step isn't known, and SWMM steps as it does alone


@timed
@pytest.mark.parametrize("courant", [0.75, 0.1])
def test_variable_step_what_swmm_took(tmp_path, courant):
    """With a variable step the first routing step after a set is taken alone and timed, and what SWMM took of the
    rates set is exact with it: SWMM's external inflow, period by period, through the storms."""
    m = _open(tmp_path, campus_inp("CMS", pollutants=False, variable_step=courant), inflow_ramp=True)
    assert INFLOW_RAMP in m.get_output_var_names()
    got = _run(m, 6 * HOUR)
    for ext, took, ramp, _ in got:
        assert 0.0 < ramp <= 30.0
        assert ext == pytest.approx(took, rel=1e-9, abs=1e-9)
    ramps = [r for _, _, r, _ in got]
    assert min(ramps) < 29.0, "the step never varied, so the test shows nothing"
    # with the routing step in the ramp's place the same sum is off by more than the check allows
    off = max(abs(ext - took) for ext, took, _, _ in _run_as_fixed(got))
    assert off > 1e-4


def _run_as_fixed(got: list) -> list:
    """The periods' sums with the routing step (30 s) in place of each ramp."""
    rates, last, out = _rates(len(got)), np.zeros(len(NODES)), []
    for k, (ext, _, _, _) in enumerate(got):
        out.append((ext, float((rates[k] * 6 * HOUR - (rates[k] - last) * 30.0 / 2.0).sum()), 30.0, None))
        last = rates[k]
    return out


@timed
@pytest.mark.parametrize("courant", [0.75, 0.1])
def test_timing_the_step_is_the_same_run(tmp_path, courant):
    """The first step alone and then a stride is the stride's own steps: every output the same to the bit at each
    period's end as the run that strides there with SWMM's runoff clock ending at the stride's end too. That is the
    one thing timing changes (the rest strides from a time that isn't whole seconds, so TotalDuration is lowered
    for it): against the run stepped as SWMM does alone, whose runoff clock may lead, the volumes agree closely."""
    text = campus_inp("CMS", variable_step=courant)
    timed_run = _run(_open(tmp_path / "a", text, inflow_ramp=True), 6 * HOUR)
    together = _run(_open(tmp_path / "b", text), 6 * HOUR, clocks_together=True)
    assert len(timed_run) == len(together) == 12 and not np.isnan(timed_run[0][2]) and np.isnan(together[0][2])
    _same(timed_run, together, but="last-update_")          # the stride above went round update_until's reading
    alone = _run(_open(tmp_path / "c", text), 6 * HOUR)
    out = "outfall_water__time_integral_of_volume_flow_rate"
    assert timed_run[-1][3][out] == pytest.approx(alone[-1][3][out], rel=1e-6)


@timed
def test_update_takes_the_step_itself(tmp_path):
    """update() is one routing step: the ramp is its length, and update() still steps after a timed update_until."""
    m = _open(tmp_path, campus_inp("CMS", pollutants=False, variable_step=0.75), inflow_ramp=True)
    j3 = m.get_object_index(INPUT_INFLOW, "J3")
    m.set_value_at_indices(INPUT_INFLOW, np.array([j3]), np.array([0.02]))
    m.update_until(8 * HOUR)                                # into the storm
    first = value(m, INFLOW_RAMP)[j3]
    m.set_value_at_indices(INPUT_INFLOW, np.array([j3]), np.array([0.01]))
    t0 = m.get_current_time()
    m.update()
    step = m.get_current_time() - t0
    assert 0.0 < step <= 30.0
    assert value(m, INFLOW_RAMP)[j3] == pytest.approx(step, abs=1e-6) and first > 0.0
    m.update()                                              # nothing set: the ramp stays the last set's
    assert value(m, INFLOW_RAMP)[j3] == pytest.approx(step, abs=1e-6)


@pytest.mark.skipif(bool(A.WHY_NOT), reason=f"added water not offered: {A.WHY_NOT}")
@pytest.mark.parametrize("courant", [0.0, 0.75, 0.1])
def test_beside_added_water(tmp_path, courant):
    """With water added on a subcatchment the run goes in pieces that end SWMM's clocks together; the first step of
    the first piece after a set is the ramp, timed alone with a variable step, and the run is the same run."""
    text = campus_inp("CMS", variable_step=courant)
    water = lambda k: 2e-7 if k % 4 == 1 else 0.0           # noqa: E731
    got = _run(_open(tmp_path / "a", text, added_water=["LAWN"], inflow_ramp=True), 6 * HOUR, water=water)
    for ext, took, ramp, _ in got:
        assert ext == pytest.approx(took, rel=1e-9, abs=1e-9)
        assert ramp == 30.0 if courant == 0.0 else 0.0 < ramp <= 30.0
    if courant > 0.0:
        _same(got, _run(_open(tmp_path / "b", text, added_water=["LAWN"]), 6 * HOUR, water=water))


def test_beside_a_withdrawal(tmp_path):
    """A withdrawal steps a routing step at a time (a fixed step): the first is the ramp."""
    m = _open(tmp_path, campus_inp("CMS", pollutants=False))
    m.update_until(10 * HOUR)                               # the pond has water after the storm
    j3 = m.get_object_index(INPUT_INFLOW, "J3")
    m.set_value_at_indices(INPUT_WITHDRAWAL, np.array([0]), np.array([0.001]))
    m.set_value_at_indices(INPUT_INFLOW, np.array([j3]), np.array([0.02]))
    m.update_until(11 * HOUR)
    assert value(m, INFLOW_RAMP)[j3] == 30.0


@timed
def test_toml_and_what_is_refused(tmp_path):
    path = tmp_path / "model.inp"
    path.write_text(campus_inp("CMS", pollutants=False, variable_step=0.75))
    (tmp_path / "run.toml").write_text('inp = "model.inp"\ninflow_ramp = true\n')
    m = SwmmBmi()
    m.initialize(str(tmp_path / "run.toml"))
    assert INFLOW_RAMP in m.get_output_var_names()
    m.finalize()
    # averaged results would count a state twice: not offered, and said
    text = campus_inp("CMS", pollutants=False, variable_step=0.75).replace("[REPORT]\n", "[REPORT]\nAVERAGES YES\n")
    with pytest.warns(UserWarning, match="AVERAGES YES"):
        m = _open(tmp_path / "avg", text, inflow_ramp=True)
    assert INFLOW_RAMP not in m.get_output_var_names()
    m.finalize()
    # asked with a fixed step: nothing to time, nothing changes
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        m = _open(tmp_path / "fixed", campus_inp("CMS", pollutants=False), inflow_ramp=True)
    assert m._steps is None and INFLOW_RAMP in m.get_output_var_names()


def test_an_inflow_under_swmms_tolerance_enters_nothing(tmp_path):
    """SWMM takes a node's external inflow under 1e-5 cfs (2.83e-7 m3 s-1) as none (routing.c, FLOW_TOL): the ramp
    is the step, and what entered is nothing. A coupler holds such water back."""
    m = _open(tmp_path, campus_inp("CMS", pollutants=False))
    j3 = m.get_object_index(INPUT_INFLOW, "J3")
    tol = 1e-5 * 0.3048 ** 3
    for q, enters in ((0.9 * tol, False), (1.1 * tol, True)):
        m.mark()
        m.set_value_at_indices(INPUT_INFLOW, np.array([j3]), np.array([q]))
        m.update_until(m.get_current_time() + DAY)
        m.mark()
        m.update_until(m.get_current_time() + HOUR)         # past the ramp
        assert value(m, EXTERNAL)[0] == (pytest.approx(q * HOUR, rel=1e-9) if enters else 0.0)
        assert value(m, INFLOW_RAMP)[j3] == 30.0
