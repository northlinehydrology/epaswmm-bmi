"""The water balance over a run, against SWMM's own continuity report."""

from __future__ import annotations

import numpy as np
import pytest

from epaswmm_bmi.units import FT3

from conftest import FLOW_UNITS, report_continuity, value

GAL = 0.003785411784  # m3 per U.S. gallon

RUNOFF_ROWS = {
    "Total Precipitation": "precipitation",
    "Evaporation Loss": "evaporation",
    "Infiltration Loss": "infiltration",
    "Surface Runoff": "runoff",
    "Final Storage": "final_stored",
}
ROUTING_ROWS = {
    "Dry Weather Inflow": "dry_weather_inflow",
    "Wet Weather Inflow": "wet_weather_inflow",
    "Groundwater Inflow": "groundwater_inflow",
    "RDII Inflow": "rdii_inflow",
    "External Inflow": "external_inflow",
    "External Outflow": "outflow",
    "Flooding Loss": "flooding",
    "Evaporation Loss": "evaporation",
    "Exfiltration Loss": "exfiltration",
    "Initial Stored Volume": "initial_stored",
    "Final Stored Volume": "final_stored",
}


def _run_to_end(m):
    while m.get_current_time() < m.get_end_time():
        m.mark()
        m.update_until(m.next_midnight())
    return m.continuity()


@pytest.mark.parametrize("units", FLOW_UNITS)
def test_balance_matches_swmm_report(run, units):
    m = run(units)
    c = _run_to_end(m)
    area_ft2 = m._total_area_ft2
    m.finalize()
    rep = report_continuity(m.rpt_path)

    # runoff: the depth column (in or mm, three decimals) over the total area
    depth_m3 = (1.0 / (12.0 if not m.units.is_si else 304.8)) * area_ft2 * FT3
    rows = rep["Runoff Quantity Continuity"]
    assert set(RUNOFF_ROWS) <= set(rows)
    for label, key in RUNOFF_ROWS.items():
        printed = rows[label][1] * depth_m3
        tol = 0.0005 * depth_m3 + 1e-9 * abs(printed)
        assert abs(c["land_surface"][key] - printed) <= tol, (label, c["land_surface"][key], printed)

    # routing: the 10^6 gal or 10^6 L column (three decimals)
    big = 1e6 * (GAL if not m.units.is_si else 1e-3)
    rows = rep["Flow Routing Continuity"]
    assert set(ROUTING_ROWS) <= set(rows)
    for label, key in ROUTING_ROWS.items():
        printed = rows[label][1] * big
        tol = 0.0005 * big + 1e-5 * abs(printed)
        assert abs(c["drainage_system"][key] - printed) <= tol, (label, c["drainage_system"][key], printed)

    # the report's continuity errors are SWMM's, which the wrapper passes on
    assert c["land_surface"]["swmm_error_pct"] == pytest.approx(rows_err(rep, "Runoff Quantity Continuity"), abs=6e-4)
    assert c["drainage_system"]["swmm_error_pct"] == pytest.approx(rows_err(rep, "Flow Routing Continuity"), abs=6e-4)


def rows_err(rep, block):
    return rep[block]["Continuity Error (%)"][0]


@pytest.mark.parametrize("units", ("CMS", "CFS"))
def test_balance_closes_to_swmms_own_error(run, units):
    """The terms the wrapper gives leave exactly the residual SWMM reports as its error."""
    m = run(units)
    c = _run_to_end(m)
    s = c["land_surface"]
    inflow = s["precipitation"] + s["runon"] + s["initial_stored"] + s["initial_snow"]
    assert 100.0 * s["residual"] / inflow == pytest.approx(s["swmm_error_pct"], rel=1e-9, abs=1e-12)
    r = c["drainage_system"]
    inflow = (
        r["initial_stored"] + r["wet_weather_inflow"] + r["rdii_inflow"]
        + max(r["dry_weather_inflow"], 0) + max(r["groundwater_inflow"], 0) + max(r["external_inflow"], 0)
    )
    assert 100.0 * r["residual"] / inflow == pytest.approx(r["swmm_error_pct"], rel=1e-9, abs=1e-12)
    # every term is in play in this model
    for k in ("dry_weather_inflow", "wet_weather_inflow", "groundwater_inflow", "flooding", "outflow",
              "evaporation", "exfiltration", "initial_stored"):
        assert r[k] > 1.0, k
    assert abs(r["residual"]) < 1e-3 * r["outflow"]


def test_objects_add_up_to_the_system(run):
    """Per-object volumes sum to SWMM's system totals, so a ledger can take either."""
    m = run("CFS")
    c = _run_to_end(m)
    s, r = c["land_surface"], c["drainage_system"]
    for var, total in [
        ("subcatchment_water__precipitation_volume", s["precipitation"]),
        ("subcatchment_water__evaporation_volume", s["evaporation"]),
        ("subcatchment_water__infiltration_volume", s["infiltration"]),
        ("subcatchment_water__runoff_volume", s["runoff"]),
        ("node_water__flooding_volume", r["flooding"]),
        ("outfall_water__outflow_volume", r["outflow"]),
        ("storage_water__evaporation_volume", r["evaporation"]),
        ("storage_water__exfiltration_volume", r["exfiltration"]),
    ]:
        assert value(m, var).sum() == pytest.approx(total, rel=1e-9), var
    # lateral inflow to the nodes: runoff, dry weather and groundwater flow
    lat = value(m, "node_water__lateral_inflow_volume").sum()
    expect = r["wet_weather_inflow"] + r["dry_weather_inflow"] + r["groundwater_inflow"]
    assert lat == pytest.approx(expect, rel=1e-6)


def test_cross_unit_agreement(run):
    """The same model in all six flow units gives the same SI balance.

    SWMM reads each unit system with its own rounded factors (a cubic metre per
    second is 1/0.02832 cfs; an acre 1/2.2956e-5 ft2), so the six models aren't
    quite the same model; they agree to about 1e-4.
    """
    out = {}
    for u in FLOW_UNITS:
        out[u] = _run_to_end(run(u))
    ref = out["CMS"]
    for u, c in out.items():
        for part in ("land_surface", "drainage_system"):
            for k, x in c[part].items():
                if k in ("residual", "swmm_error_pct"):
                    continue
                assert x == pytest.approx(ref[part][k], rel=3e-4, abs=1e-6), (u, part, k)


def test_daily_volumes_sum_to_the_run(run):
    """Volumes since each day's mark add up to the run's totals, every variable."""
    m = run("GPM")
    names = [n for n in m.get_output_var_names() if n.endswith("_since_mark")]
    sums = {n: 0.0 for n in names}
    while m.get_current_time() < m.get_end_time():
        m.mark()
        m.update_until(m.next_midnight())
        for n in names:
            sums[n] = sums[n] + value(m, n)
    for n in names:
        total = value(m, n.removesuffix("_since_mark"))
        np.testing.assert_allclose(sums[n], total, rtol=1e-12, atol=1e-9, err_msg=n)
