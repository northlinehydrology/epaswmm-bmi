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
        ("subcatchment_water__time_integral_of_precipitation_leq-volume_flow_rate", s["precipitation"]),
        ("subcatchment_water__time_integral_of_evaporation_volume_flow_rate", s["evaporation"]),
        ("subcatchment_water__time_integral_of_infiltration_volume_flow_rate", s["infiltration"]),
        ("subcatchment_water__time_integral_of_runoff_volume_flow_rate", s["runoff"]),
        ("node_water__time_integral_of_flooding_volume_flow_rate", r["flooding"]),
        ("outfall_water__time_integral_of_volume_flow_rate", r["outflow"]),
        ("storage-unit_water__time_integral_of_evaporation_volume_flow_rate", r["evaporation"]),
        ("storage-unit_water__time_integral_of_exfiltration_volume_flow_rate", r["exfiltration"]),
    ]:
        assert value(m, var).sum() == pytest.approx(total, rel=1e-9), var
    # lateral inflow to the nodes: runoff, dry weather and groundwater flow
    lat = value(m, "node_water~incoming~lateral__time_integral_of_volume_flow_rate").sum()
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
    names = [n for n in m.get_output_var_names() if "__since-mark_" in n]
    sums = {n: 0.0 for n in names}
    while m.get_current_time() < m.get_end_time():
        m.mark()
        m.update_until(m.next_midnight())
        for n in names:
            sums[n] = sums[n] + value(m, n)
    for n in names:
        total = value(m, n.replace("__since-mark_", "__"))
        np.testing.assert_allclose(sums[n], total, rtol=1e-12, atol=1e-9, err_msg=n)


@pytest.mark.parametrize("units", ("CMS", "CFS"))
def test_rates_integrate_to_the_volumes(tmp_path, units):
    """A subcatchment's infiltration, evaporation and rain rate, times its area and the step, sum to its volume.

    With the runoff steps (WET_STEP, DRY_STEP) equal to the 30 s routing step, each update() is one runoff step,
    and SWMM holds the rates over it.
    """
    from epaswmm_bmi import SwmmBmi
    from models import campus_inp

    text = campus_inp(units).replace("WET_STEP             00:01:00", "WET_STEP             00:00:30")
    text = text.replace("DRY_STEP             00:15:00", "DRY_STEP             00:00:30")
    p = tmp_path / "m.inp"
    p.write_text(text)
    m = SwmmBmi()
    m.initialize(str(p))
    try:
        terms = ("infiltration", "evaporation", "precipitation")
        rates = {"infiltration": "infiltration_volume_flux", "evaporation": "evaporation_volume_flux",
                 "precipitation": "precipitation_leq-volume_flux"}
        flows = {"infiltration": "infiltration_volume", "evaporation": "evaporation_volume",
                 "precipitation": "precipitation_leq-volume"}
        summed = {k: np.zeros(3) for k in terms}
        area = value(m, "subcatchment__area")
        while m.get_current_time() < 12 * 3600:   # the first storm and the dry hours around it
            m.update()
            for k in terms:
                summed[k] += value(m, f"subcatchment_water__{rates[k]}") * area * 30.0
        for k in terms:
            vol = value(m, f"subcatchment_water__time_integral_of_{flows[k]}_flow_rate")
            assert vol.sum() > 0, k                 # the roof, all impervious, takes in none
            np.testing.assert_allclose(summed[k], vol, rtol=1e-12, err_msg=k)
    finally:
        m.finalize()


@pytest.mark.parametrize("variable_step", [0.0, 0.75])
def test_storage_losses_against_the_system(run, variable_step):
    """A storage unit's own losses against the system's terms (docs/swmm-notes.md, Storage losses).

    SWMM sums a unit's losses as each step's rate times that step (node.c, storage_getLosses); the unit's volume
    loses the mean of the last step's rate and this one's (dynwave.c), and the system's terms book each rate half
    over its step and half over the next (routing.c, routing_execute), which comes to the same. With a fixed step
    the three agree. With a variable step the unit's sum is short, and the gap is pinned here so a change in SWMM or
    the wrapper shows: in this campus the pond's seepage is 7.4% under (held to half a percentage point), its
    evaporation 0.013% under (held to 0.05%), and initialize warns.
    """
    if variable_step:
        with pytest.warns(UserWarning, match="variable step.*storage units"):
            m = run("CMS", variable_step=variable_step)
    else:
        m = run("CMS", variable_step=variable_step)
    r = _run_to_end(m)["drainage_system"]
    exfil = value(m, "storage-unit_water__time_integral_of_exfiltration_volume_flow_rate").sum() / r["exfiltration"] - 1.0
    evap = value(m, "storage-unit_water__time_integral_of_evaporation_volume_flow_rate").sum() / r["evaporation"] - 1.0
    if variable_step == 0.0:
        assert abs(exfil) < 1e-12 and abs(evap) < 1e-12
    else:
        assert exfil == pytest.approx(-0.0739, abs=0.005)
        assert evap == pytest.approx(-0.000135, abs=0.0005)


@pytest.mark.filterwarnings("ignore:.*variable step:UserWarning")
@pytest.mark.parametrize("variable_step", [0.0, 0.75])
def test_what_left_the_storage_units_is_the_systems_term(run, variable_step):
    """Step by step, what each unit lost by SWMM's dynamic-wave volume update, 0.5 (L[k-1] + L[k]) dt[k], with
    L[k] the unit's loss rate over step k (its own sum's increment over dt[k]), adds up to the system's term, not to
    the unit's own sum. The campus's conduits are closed and don't seep, so the system's terms are the pond's."""
    m = run("CMS", variable_step=variable_step)
    t0 = 0.0
    s0 = np.zeros(2)
    rate0 = np.zeros(2)
    left = np.zeros(2)
    while m.get_current_time() < m.get_end_time():
        m.update()
        t1 = m.get_current_time()
        s1 = np.array([value(m, "storage-unit_water__time_integral_of_evaporation_volume_flow_rate").sum(),
                       value(m, "storage-unit_water__time_integral_of_exfiltration_volume_flow_rate").sum()])
        rate = (s1 - s0) / (t1 - t0)
        left += 0.5 * (rate0 + rate) * (t1 - t0)
        t0, s0, rate0 = t1, s1, rate
    r = m.continuity()["drainage_system"]
    system = np.array([r["evaporation"], r["exfiltration"]])
    assert left == pytest.approx(system, rel=1e-9)
    if variable_step:
        assert s0[1] < 0.95 * system[1]           # the unit's own sum is the one that's short
    else:
        assert s0 == pytest.approx(system, rel=1e-12)
