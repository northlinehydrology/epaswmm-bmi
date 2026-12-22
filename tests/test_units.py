"""Unit conversion, for each of SWMM's six flow units."""

from __future__ import annotations

import numpy as np
import pytest

from epaswmm_bmi import INPUT_INFLOW, INPUT_RAIN
from epaswmm_bmi.units import FT3, Units

from conftest import FLOW_UNITS, value

# m3 s-1 in one of each flow unit, exactly (U.S. gallon = 231 in3)
GAL = 231 * 0.0254 ** 3
EXACT = {
    "CFS": FT3,
    "GPM": GAL / 60.0,
    "MGD": 1e6 * GAL / 86400.0,
    "CMS": 1.0,
    "LPS": 1e-3,
    "MLD": 1e3 / 86400.0,
}
# SWMM's own flow factors (swmm5.c Qcf): user units per cfs
QCF = {"CFS": 1.0, "GPM": 448.831, "MGD": 0.64632, "CMS": 0.02832, "LPS": 28.317, "MLD": 2.4466}


@pytest.mark.parametrize("units", FLOW_UNITS)
def test_flow_is_swmms_internal_cfs_made_exact(units):
    u = Units(units)
    # one cfs inside SWMM, as SWMM reports it in this model's units
    assert u.flow(QCF[units]) == pytest.approx(FT3, rel=1e-15)
    # SWMM's own factor is close to the exact one (within its rounding)
    assert u.flow(1.0) == pytest.approx(EXACT[units], rel=1.2e-4)
    # setting q m3/s puts exactly q into SWMM
    for q in (0.0, 1e-4, 0.37, 12.5):
        assert u.flow(u.to_flow(q)) == pytest.approx(q, rel=1e-15, abs=1e-300)


@pytest.mark.parametrize("units", FLOW_UNITS)
def test_depth_length_area_volume(units):
    u = Units(units)
    if u.is_si:
        assert u.length(1.0) == pytest.approx(1.0, rel=1e-15)
        assert u.depth(1.0) == pytest.approx(1e-3, rel=1e-15)
        assert u.rain_rate(3.6) == pytest.approx(1e-6, rel=1e-15)              # mm/hr
        assert u.evap_rate(86.4) == pytest.approx(1e-6, rel=1e-15)             # mm/day
        assert u.area(1.0) == pytest.approx(1e4, rel=1e-6)                     # ha (SWMM: 0.92903e-5)
        assert u.volume(0.02832) == pytest.approx(FT3, rel=1e-15)              # SWMM's m3 is 1/0.02832 ft3
    else:
        assert u.length(1.0) == pytest.approx(0.3048, rel=1e-15)
        assert u.depth(1.0) == pytest.approx(0.0254, rel=1e-15)
        assert u.rain_rate(1.0) == pytest.approx(0.0254 / 3600, rel=1e-15)     # in/hr
        assert u.evap_rate(1.0) == pytest.approx(0.0254 / 86400, rel=1e-15)    # in/day
        assert u.area(1.0) == pytest.approx(4046.8564224, rel=4e-5)            # ac (SWMM: 2.2956e-5)
        assert u.volume(1.0) == pytest.approx(FT3, rel=1e-15)


def test_loads_and_concentrations():
    for units in ("CMS", "CFS"):
        u = Units(units)
        # 1 mg/L in 1 ft3 is 28.316846592 mg
        internal = 1.0
        swmm = internal * 28.317 * (1e-6 if u.is_si else 2.203e-6)
        assert u.load(swmm, "MG/L") == pytest.approx(28.316846592e-6, rel=1e-12)
        assert u.load(swmm / 1000.0, "UG/L") == pytest.approx(28.316846592e-9, rel=1e-12)
    assert Units.load_internal(1.0, "#/L") == pytest.approx(28.316846592, rel=1e-15)
    assert Units.concentration(1.0, "MG/L") == 1e-3
    assert Units.concentration(1.0, "UG/L") == 1e-6
    assert Units.concentration(1.0, "#/L") == 1e3


def test_unknown_units():
    with pytest.raises(ValueError):
        Units("M3S")


def test_set_inflow_is_the_same_water_in_every_unit(run):
    """0.01 m3/s set at a node enters as the same volume whatever the model's units."""
    got = {}
    for u in FLOW_UNITS:
        m = run(u)
        i = m.get_object_index(INPUT_INFLOW, "J3")
        m.set_value_at_indices(INPUT_INFLOW, np.array([i]), np.array([0.01]))
        m.update_until(86400)
        got[u] = value(m, "drainage-system_water~incoming~external__time_integral_of_volume_flow_rate")[0]
        np.testing.assert_allclose(value(m, INPUT_INFLOW)[i], 0.01)
    # SWMM steps it in as a trapezoid from zero: half a 30 s step short of 864 m3
    for u, v in got.items():
        assert v == pytest.approx(864.0 - 0.01 * 30 / 2, rel=1e-12), u


def test_set_rain_is_the_same_water_in_every_unit(run):
    """10 mm/hr for two hours over 6.5 ha is 1300 m3, whatever the model's units."""
    got = {}
    for u in FLOW_UNITS:
        m = run(u, rain_api=True)
        r = 10.0 / 1000.0 / 3600.0
        m.set_value(INPUT_RAIN, np.array([r]))
        np.testing.assert_allclose(value(m, INPUT_RAIN), [r], rtol=1e-12)
        m.update_until(7200)
        m.set_value(INPUT_RAIN, np.array([0.0]))
        m.update_until(86400)
        area = value(m, "subcatchment__area").sum()
        got[u] = (value(m, "land_surface_water__time_integral_of_precipitation_leq-volume_flow_rate")[0], area)
    for u, (v, area) in got.items():
        assert v == pytest.approx(0.02 * area, rel=1e-9), u
        # areas differ by SWMM's rounded acre (2.2956e-5 ft2 per acre is 3.7e-5 off)
        assert area == pytest.approx(65000.0, rel=4e-5), u


@pytest.mark.parametrize("gage_type", ["INTENSITY", "VOLUME", "CUMULATIVE"])
@pytest.mark.parametrize("units", ["CMS", "CFS"])
def test_set_rain_is_the_same_on_every_gage_type(tmp_path, gage_type, units):
    """Rain set through the API is a rate whatever the gage's own format: 10 mm/h for 2 h is 20 mm on each."""
    from epaswmm_bmi import SwmmBmi
    from models import campus_inp

    p = tmp_path / "m.inp"
    p.write_text(campus_inp(units, rain_api=True).replace("RG1 INTENSITY 0:15", f"RG1 {gage_type} 0:15"))
    m = SwmmBmi()
    m.initialize(str(p))
    try:
        m.set_value(INPUT_RAIN, np.array([10.0 / 1000.0 / 3600.0]))
        m.update_until(7200)
        m.set_value(INPUT_RAIN, np.array([0.0]))
        m.update_until(86400)
        depth = value(m, "subcatchment_water__time_integral_of_precipitation_leq-volume_flow_rate") / value(m, "subcatchment__area")
        np.testing.assert_allclose(depth, 0.020, rtol=1e-9)
    finally:
        m.finalize()
