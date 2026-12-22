"""Pollutant concentrations and loads at the outfalls."""

from __future__ import annotations

import re

import numpy as np
import pytest

from conftest import value

DAY = 86400.0


def test_variables(run):
    m = run("CMS")
    names = m.get_output_var_names()
    for p in ("tss", "tp"):
        for v in (f"outfall_water_{p}__mass_concentration", f"outfall_water_{p}__mass_flow_rate",
                  f"outfall_water_{p}__time_integral_of_mass_flow_rate", f"outfall_water_{p}__since-mark_time_integral_of_mass_flow_rate"):
            assert v in names
    assert m.get_var_units("outfall_water_tss__mass_concentration") == "kg m-3"
    assert m.get_var_units("outfall_water_tss__mass_flow_rate") == "kg s-1"
    assert m.get_var_units("outfall_water_tp__time_integral_of_mass_flow_rate") == "kg"


@pytest.mark.parametrize("units", ["CMS", "CFS"])
def test_loads_are_concentration_times_flow_integrated(run, units):
    """The cumulative outfall load is the sum of q * c * dt over the routing steps.

    SWMM books an outfall's load at the end of each routing step as
    inflow * concentration * step (stats_updateNodeStats), so the sum over steps
    of the flow and concentration read after each step is the load, to rounding.
    The routing step here is 37 s and update_until cuts the last one at midnight.
    """
    m = run(units, routing_step=37.0)
    loads = {p: np.zeros(2) for p in ("tss", "tp")}
    t = 0.0
    while t < DAY:
        m.update_until(min(t + 37.0, DAY))
        dt_ = m.get_current_time() - t
        t = m.get_current_time()
        q = value(m, "outfall_water__volume_flow_rate")
        for p in loads:
            c = value(m, f"outfall_water_{p}__mass_concentration")
            np.testing.assert_allclose(value(m, f"outfall_water_{p}__mass_flow_rate"), q * c, rtol=1e-14)
            loads[p] += q * c * dt_
            np.testing.assert_allclose(
                value(m, f"outfall_water_{p}__last-update_time_integral_of_mass_flow_rate"), q * c * dt_, rtol=1e-9, atol=1e-15
            )
    for p, load in loads.items():
        got = value(m, f"outfall_water_{p}__time_integral_of_mass_flow_rate")
        assert np.all(got > 0), p
        np.testing.assert_allclose(load, got, rtol=1e-11, err_msg=p)


@pytest.mark.parametrize("units", ["MLD", "MGD"])
def test_loads_match_swmm_report(run, units):
    """The run's outfall loads, against SWMM's outfall loading table."""
    m = run(units)
    m.update_until(m.get_end_time())
    got = {p: value(m, f"outfall_water_{p}__time_integral_of_mass_flow_rate") for p in ("tss", "tp")}
    m.finalize()
    text = m.rpt_path.read_text()
    block = text[text.index("Outfall Loading Summary"):]
    # SWMM prints pounds as mg * 2.203e-6 (its rounded factor, 0.07% under the
    # true 2.20462e-6), so its pounds are taken back to mg with its own factor
    to_kg = 1.0 if m.units.is_si else 1e-6 / 2.203e-6
    for k, name in enumerate(("OUT1", "OUT2")):
        row = re.search(rf"^\s+{name}\s+(.*)$", block, re.M).group(1).split()
        # Flow Freq, Avg Flow, Max Flow, Total Volume, then one load per pollutant
        tss, tp = float(row[4]) * to_kg, float(row[5]) * to_kg
        assert got["tss"][k] == pytest.approx(tss, abs=0.0005 * to_kg + 1e-5 * tss), name
        assert got["tp"][k] == pytest.approx(tp, abs=0.0005 * to_kg + 1e-5 * tp), name


def test_cross_unit_loads(run):
    """The same model in CMS and CFS: loads agree to SWMM's input rounding."""
    out = {}
    for u in ("CMS", "CFS"):
        m = run(u)
        m.update_until(m.get_end_time())
        out[u] = value(m, "outfall_water_tp__time_integral_of_mass_flow_rate")
    np.testing.assert_allclose(out["CMS"], out["CFS"], rtol=1e-3)
