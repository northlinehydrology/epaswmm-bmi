"""Every check, on models the wrapper wasn't written around.

Seven public models (tests/data/README.md): EPA's examples and pyswmm's test
models, which bring kinematic wave, pumps, weirs, street inlets, LIDs, a model
with no links and one with no subcatchments, in CFS, CMS and MGD. And the
campus in winter (tests/models.py, features_inp), which turns on what none of
them has: snow with plowing, RDII, a bioretention underdrain to a node, and a
pump under a control rule, in both routing methods.

For each model: SWMM's balance against its own report, the residual against
SWMM's own error, daily volumes against the run's totals, objects against the
system, and outfall loads against SWMM's outfall table.
"""

from __future__ import annotations

import re
import shutil
import warnings
from pathlib import Path

import numpy as np
import pytest

from epaswmm_bmi import SwmmBmi
from epaswmm_bmi.units import CONC_QUANTITY, FT3

from conftest import finite, report_continuity
from models import write_features

DATA = Path(__file__).parent / "data"
PUBLIC = sorted(p.name for p in DATA.glob("*.inp"))
FEATURES = [("CMS", "DYNWAVE"), ("CMS", "KINWAVE"), ("CFS", "DYNWAVE"), ("CFS", "KINWAVE")]
GAL = 0.003785411784

RUNOFF_ROWS = {
    "Initial LID Storage": "initial_stored",
    "Initial Snow Cover": "initial_snow",
    "Total Precipitation": "precipitation",
    "Evaporation Loss": "evaporation",
    "Infiltration Loss": "infiltration",
    "Surface Runoff": "runoff",
    "LID Drainage": "lid_drain",
    "Snow Removed": "snow_removal",
    "Final Snow Cover": "final_snow",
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


def _value(m, name):
    out = np.empty(m.get_grid_size(m.get_var_grid(name)))
    return m.get_value(name, out)


@pytest.fixture(params=[f"public:{n}" for n in PUBLIC] + [f"features:{u}:{r}" for u, r in FEATURES])
def model_path(request, tmp_path):
    kind, *rest = request.param.split(":")
    if kind == "public":
        path = tmp_path / rest[0]
        shutil.copy(DATA / rest[0], path)
        return path
    return write_features(tmp_path, rest[0], routing=rest[1])


def _run(path: Path):
    """Run day by day; return the model (finalized), the run's continuity and what the checks need."""
    m = SwmmBmi()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")              # the no-links warning, tested below
        m.initialize(str(path))
    out = {"sums": {}, "totals": {}}
    try:
        since = [n for n in m.get_output_var_names() if "__since-mark_" in n]
        sums = {n: 0.0 for n in since}
        days = 0
        while m.get_current_time() < m.get_end_time():
            m.mark()
            m.update_until(m.next_midnight())
            days += 1
            for n in since:
                sums[n] = sums[n] + _value(m, n)
        out["days"] = days
        out["sums"] = sums
        out["totals"] = {n: _value(m, n.replace("__since-mark_", "__")) for n in since}
        out["values"] = {n: _value(m, n) for n in m.get_output_var_names()
                         if "__since-mark_" not in n and "__last-update_" not in n}
        out["finite"] = {n: finite(m, n, v) for n, v in out["values"].items()}
        out["continuity"] = m.continuity()
        out["area_ft2"] = m._total_area_ft2
        out["outfalls"] = m.object_ids(2)
        out["pollutants"] = list(m.pollutants)
        out["conc_units"] = list(m._conc_units)
        out["subcatchments"] = m.object_ids(0)
        out["has_node_stats"] = m._has_node_stats
        out["inlets"] = "[INLETS]" in path.read_text()
    finally:
        m.finalize()
    return m, out


def test_balance_against_report(model_path):
    m, out = _run(model_path)
    c = out["continuity"]
    rep = report_continuity(m.rpt_path)

    if "Runoff Quantity Continuity" in rep:
        rows = rep["Runoff Quantity Continuity"]
        depth_m3 = (1.0 / (304.8 if m.units.is_si else 12.0)) * out["area_ft2"] * FT3
        checked = 0
        for label, key in RUNOFF_ROWS.items():
            if label in rows:
                printed = rows[label][1] * depth_m3
                got = c["land_surface"][key]
                assert abs(got - printed) <= 0.0005 * depth_m3 + 1e-9 * abs(printed), (label, got, printed)
                checked += 1
        assert checked >= 5
        assert c["land_surface"]["swmm_error_pct"] == pytest.approx(rows["Continuity Error (%)"][0], abs=6e-4)
    else:
        assert out["area_ft2"] == 0.0                     # no subcatchments, no runoff table
        assert all(v == 0.0 for k, v in c["land_surface"].items() if k != "swmm_error_pct")

    rows = rep["Flow Routing Continuity"]
    big = 1e6 * (1e-3 if m.units.is_si else GAL)
    for label, key in ROUTING_ROWS.items():
        printed = rows[label][1] * big
        got = c["drainage_system"][key]
        assert abs(got - printed) <= 0.0005 * big + 1e-5 * abs(printed), (label, got, printed)
    assert c["drainage_system"]["swmm_error_pct"] == pytest.approx(rows["Continuity Error (%)"][0], abs=6e-4)


def _swmm_error(residual, inflow):
    """SWMM's continuity error from a residual, as massbal.c computes it: an imbalance under 1 ft3 is TINY."""
    if abs(residual) < FT3:
        return 1e-6
    return 100 * residual / inflow


def test_residual_is_swmms_error(model_path):
    _, out = _run(model_path)
    s, r = out["continuity"]["land_surface"], out["continuity"]["drainage_system"]
    inflow = s["precipitation"] + s["runon"] + s["initial_stored"] + s["initial_snow"]
    if inflow > 0:
        assert _swmm_error(s["residual"], inflow) == pytest.approx(s["swmm_error_pct"], rel=1e-9, abs=1e-12)
    inflow = (r["initial_stored"] + r["wet_weather_inflow"] + r["rdii_inflow"] + max(r["dry_weather_inflow"], 0)
              + max(r["groundwater_inflow"], 0) + max(r["external_inflow"], 0))
    assert _swmm_error(r["residual"], inflow) == pytest.approx(r["swmm_error_pct"], rel=1e-9, abs=1e-12)


def test_daily_volumes_sum_to_the_run(model_path):
    _, out = _run(model_path)
    assert out["days"] >= 1
    for n, s in out["sums"].items():
        np.testing.assert_allclose(s, out["totals"][n], rtol=1e-12, atol=1e-9, err_msg=n)
    for n, ok in out["finite"].items():
        assert ok, n


def test_objects_add_up_to_the_system(model_path):
    _, out = _run(model_path)
    s, r = out["continuity"]["land_surface"], out["continuity"]["drainage_system"]
    # a grid with no objects has no variables: its sum is zero
    v = _Zeros(out["values"])
    assert v["subcatchment_water__time_integral_of_precipitation_leq-volume_flow_rate"].sum() == pytest.approx(s["precipitation"], rel=1e-9, abs=1e-6)
    # a subcatchment's runoff includes its LIDs' underdrain flow, wherever the drain goes; the system's
    # runoff total books that water apart, as LID drainage (docs/swmm-notes.md)
    assert v["subcatchment_water__time_integral_of_runoff_volume_flow_rate"].sum() == pytest.approx(s["runoff"] + s["lid_drain"],
                                                                          rel=1e-9, abs=1e-6)
    # SWMM's system outflow is what leaves at outfalls and at nodes with nowhere to send it
    assert v["outfall_water__time_integral_of_volume_flow_rate"].sum() <= r["outflow"] * (1 + 1e-9) + 1e-6
    if out["has_node_stats"] and not out["inlets"]:
        # nodes' flooding is summed at each step's end, the system's as a trapezoid: they agree closely, not
        # exactly. With street inlets, flooded water re-enters and only the nodes count it (docs/swmm-notes.md)
        assert v["node_water__time_integral_of_flooding_volume_flow_rate"].sum() == pytest.approx(r["flooding"], rel=1e-5, abs=1e-6)
        # storage units' losses are summed at each step's end too (stats.c), the system's as a trapezoid
        assert v["storage-unit_water__time_integral_of_evaporation_volume_flow_rate"].sum() == pytest.approx(r["evaporation"], rel=1e-4, abs=1e-6)
        assert v["storage-unit_water__time_integral_of_exfiltration_volume_flow_rate"].sum() == pytest.approx(r["exfiltration"], rel=1e-4, abs=1e-6)


def test_loads_against_outfall_table(model_path):
    m, out = _run(model_path)
    if not out["pollutants"] or not out["has_node_stats"]:
        pytest.skip("no pollutants, or no outfall statistics in a model without links")
    text = m.rpt_path.read_text()
    block = text[text.index("Outfall Loading Summary"):]
    to_kg = 1.0 if m.units.is_si else 1e-6 / 2.203e-6       # SWMM's own pounds (docs/swmm-notes.md)
    for k, name in enumerate(out["outfalls"]):
        row = re.search(rf"^\s+{re.escape(name)}\s+(\d.*)$", block, re.M).group(1).split()
        for p, pol in enumerate(out["pollutants"]):
            q = CONC_QUANTITY[out["conc_units"][p]]
            got = out["values"][f"outfall_water_{_slug(pol)}__time_integral_of_{q}_flow_rate"][k]
            _check_printed(got, float(row[4 + p]), out["conc_units"][p], to_kg, (name, pol))


def test_washoff_against_report(model_path):
    """Each subcatchment's washoff load against SWMM's washoff table.

    swmm-toolkit 0.17.0 returns these converted twice (docs/swmm-notes.md); the wrapper undoes it.
    """
    m, out = _run(model_path)
    if not out["pollutants"] or not out["subcatchments"]:
        pytest.skip("no pollutants or no subcatchments")
    text = m.rpt_path.read_text()
    block = text[text.index("Subcatchment Washoff Summary"):]
    to_kg = 1.0 if m.units.is_si else 1e-6 / 2.203e-6
    for k, name in enumerate(out["subcatchments"]):
        row = re.search(rf"^\s+{re.escape(name)}\s+(-?\d.*)$", block, re.M).group(1).split()
        for p, pol in enumerate(out["pollutants"]):
            q = CONC_QUANTITY[out["conc_units"][p]]
            got = out["values"][f"subcatchment_water_{_slug(pol)}__time_integral_of_washoff_{q}_flow_rate"][k]
            _check_printed(got, float(row[p]), out["conc_units"][p], to_kg, (name, pol))


def _check_printed(got, printed, conc_units, to_kg, what):
    """A load against SWMM's table: kg (or lb) to three decimals, or a count's log10 to three."""
    if conc_units == "#/L":
        if printed == 0.0:
            assert got == 0.0, what
        else:
            assert np.log10(got) == pytest.approx(printed, abs=0.0006), what
    else:
        printed *= to_kg
        assert got == pytest.approx(printed, abs=0.0005 * to_kg + 1e-5 * printed), what


class _Zeros(dict):
    def __missing__(self, key):
        return np.zeros(0)


def _slug(p):
    return re.sub(r"[^a-z0-9]+", "-", p.lower()).strip("-")


def test_model_without_links_says_so(tmp_path):
    shutil.copy(DATA / "epa_Example2.inp", tmp_path / "x.inp")
    m = SwmmBmi()
    with pytest.warns(UserWarning, match="no links"):
        m.initialize(str(tmp_path / "x.inp"))
    try:
        names = m.get_output_var_names()
        assert "node_water__time_integral_of_flooding_volume_flow_rate" not in names
        assert "outfall_water__time_integral_of_volume_flow_rate" in names
        m.update_until(m.get_end_time())
        assert _value(m, "outfall_water__time_integral_of_volume_flow_rate")[0] > 0
    finally:
        m.finalize()


def test_no_variables_on_empty_grids(tmp_path):
    """A model with no subcatchments offers no subcatchment variables, and no rain input without gages."""
    shutil.copy(DATA / "epa_Example3.inp", tmp_path / "x.inp")
    m = SwmmBmi()
    m.initialize(str(tmp_path / "x.inp"))
    try:
        names = m.get_output_var_names()
        assert not [n for n in names if n.startswith(("subcatchment", "storage-unit_water")) and
                    m.get_grid_size(m.get_var_grid(n)) == 0]
        assert all(m.get_grid_size(m.get_var_grid(n)) > 0 for n in names)
        assert set(m.get_input_var_names()) <= set(names)
        assert ("subcatchment_water__time_integral_of_runoff_volume_flow_rate" in names) == (m.get_grid_size(0) > 0)
    finally:
        m.finalize()
