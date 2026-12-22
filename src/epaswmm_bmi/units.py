"""SWMM's units and their conversion to SI.

SWMM computes in U.S. units internally (feet, seconds, cubic feet) whatever the
model's FLOW_UNITS. It converts its inputs to those units when it reads them and
converts back when it reports, with the factors in its own ``swmm5.c`` (``Ucf``
and ``Qcf``). Several of those factors are rounded: a cubic metre is taken as
0.02832 ft3 rather than 0.028316846592, a litre per second as 1/28.317 cfs, an
acre as 1/2.2956e-5 ft2.

The internal value is the exact one. In a CMS model, 10 mm of rain on one hectare
is held as 3531.47 ft3, which is 100.000 m3; SWMM's own report converts it back
with 0.02832 and prints 100.011 m3. So this module undoes SWMM's own factor first
(back to the internal U.S. value) and then converts to SI with exact factors.
For a U.S. model nothing changes but the last step. For an SI model, the values
the wrapper gives are up to 0.011% below the volumes in SWMM's report, which is
the report's rounding, not the model's.

Every quantity the wrapper reads or sets is converted here and nowhere else.
"""

from __future__ import annotations

from dataclasses import dataclass

# Exact SI values of SWMM's internal units.
FT = 0.3048                      # m per ft (exact by definition)
FT2 = FT * FT                    # m2 per ft2
FT3 = FT * FT * FT               # m3 per ft3 = 0.028316846592
L_PER_FT3 = FT3 * 1000.0         # litres per ft3 = 28.316846592
MG_TO_KG = 1.0e-6

FLOW_UNITS = ("CFS", "GPM", "MGD", "CMS", "LPS", "MLD")
US_FLOW_UNITS = ("CFS", "GPM", "MGD")
SI_FLOW_UNITS = ("CMS", "LPS", "MLD")

# SWMM's own factors, copied from swmm5.c (SWMM 5.2.4, the solver in swmm-toolkit
# 0.17.0). Index 0 is the U.S. unit system, 1 is SI. Each converts SWMM's internal
# value to the model's user units: user = internal * factor.
_UCF = {
    "RAINFALL": (43200.0, 1097280.0),       # in/hr, mm/hr   per ft/s
    "RAINDEPTH": (12.0, 304.8),             # in, mm         per ft
    "EVAPRATE": (1036800.0, 26334720.0),    # in/day, mm/day per ft/s
    "LENGTH": (1.0, 0.3048),                # ft, m          per ft
    "LANDAREA": (2.2956e-5, 0.92903e-5),    # ac, ha         per ft2
    "VOLUME": (1.0, 0.02832),               # ft3, m3        per ft3
    "MASS": (2.203e-6, 1.0e-6),             # lb, kg         per mg
    "GWFLOW": (43560.0, 3048.0),            # cfs/ac, cms/ha per ft/s
}
# Flow units per cfs, in the order of FLOW_UNITS.
_QCF = dict(zip(FLOW_UNITS, (1.0, 448.831, 0.64632, 0.02832, 28.317, 2.4466)))
# SWMM's litres per ft3 (consts.h), used in its pollutant loads.
SWMM_L_PER_FT3 = 28.317

# Concentration units SWMM allows, and kg m-3 (or count m-3) per unit.
CONC_TO_SI = {"MG/L": 1.0e-3, "UG/L": 1.0e-6, "#/L": 1.0e3}
CONC_SI_UNITS = {"MG/L": "kg m-3", "UG/L": "kg m-3", "#/L": "count m-3"}
LOAD_SI_UNITS = {"MG/L": "kg", "UG/L": "kg", "#/L": "count"}
# What a pollutant's variables measure, by its units: a mass, or a number of organisms (count).
CONC_QUANTITY = {"MG/L": "mass", "UG/L": "mass", "#/L": "number"}
# swmm-toolkit's ConcUnits order: MG, UG, COUNT, NONE.
CONC_UNITS_BY_CODE = ("MG/L", "UG/L", "#/L", "NONE")


@dataclass(frozen=True)
class Units:
    """Conversions between one model's user units and SI.

    ``flow_units`` is the model's FLOW_UNITS option. CFS, GPM and MGD make a
    U.S. model (acres, feet, inches); CMS, LPS and MLD make an SI model
    (hectares, metres, millimetres).
    """

    flow_units: str

    def __post_init__(self):
        if self.flow_units not in FLOW_UNITS:
            raise ValueError(f"unknown FLOW_UNITS {self.flow_units!r}; SWMM has {', '.join(FLOW_UNITS)}")

    @property
    def is_si(self) -> bool:
        return self.flow_units in SI_FLOW_UNITS

    def _ucf(self, kind: str) -> float:
        return _UCF[kind][1 if self.is_si else 0]

    # --- user units -> SI -------------------------------------------------
    def flow(self, q):
        """Flow in the model's FLOW_UNITS -> m3 s-1."""
        return q / _QCF[self.flow_units] * FT3

    def volume(self, v):
        """Volume in ft3 (U.S.) or m3 (SI) as SWMM reports it -> m3."""
        return v / self._ucf("VOLUME") * FT3

    def length(self, x):
        """Length in ft or m -> m."""
        return x / self._ucf("LENGTH") * FT

    def area(self, a):
        """Land area in acres or hectares -> m2."""
        return a / self._ucf("LANDAREA") * FT2

    def depth(self, d):
        """Rain depth in inches or millimetres -> m."""
        return d / self._ucf("RAINDEPTH") * FT

    def rain_rate(self, r):
        """Rainfall or infiltration rate in in/hr or mm/hr -> m s-1."""
        return r / self._ucf("RAINFALL") * FT

    def evap_rate(self, e):
        """Evaporation rate in in/day or mm/day -> m s-1."""
        return e / self._ucf("EVAPRATE") * FT

    def load(self, x, conc_units: str):
        """A pollutant load as SWMM reports it (lb or kg; counts) -> kg (counts).

        SWMM reports a load as internal * LperFT3 * mcf, with mcf = UCF(MASS)
        (divided by 1000 for UG/L, 1 for counts). Counts come back as log10.
        """
        if conc_units == "#/L":
            raise ValueError("pass counts through load_internal; the toolkit returns their log10")
        mcf = self._ucf("MASS") / (1000.0 if conc_units == "UG/L" else 1.0)
        internal = x / (SWMM_L_PER_FT3 * mcf)          # (concentration units) * ft3
        return self.load_internal(internal, conc_units)

    def subcatchment_load(self, x, conc_units: str):
        """A subcatchment's washoff load as swmm-toolkit 0.17.0 returns it -> kg (counts).

        SWMM keeps it already in lb or kg (``surfqual.c``: concentration x volume x mcf), and
        prints that in its washoff table. The toolkit's ``SM_SUBCTOTALLOAD`` multiplies it by
        LperFT3 * mcf again (``toolkit.c``), so that is undone here first. Counts come back as
        log10 of the same double-converted number.
        """
        if conc_units == "#/L":
            return self.count_from_log(x) / SWMM_L_PER_FT3
        mcf = self._ucf("MASS") / (1000.0 if conc_units == "UG/L" else 1.0)
        swmm_mass = x / (SWMM_L_PER_FT3 * mcf)         # lb or kg, as SWMM's report prints it
        return swmm_mass / self._ucf("MASS") * MG_TO_KG  # its mg (ug for UG/L, scaled the same way) -> kg

    @staticmethod
    def count_from_log(x):
        """SWMM's LOG10 of a count, back to the count. SWMM's LOG10 leaves 0 as 0 (macros.h)."""
        return 0.0 if x == 0.0 else 10.0 ** x

    @staticmethod
    def load_internal(internal, conc_units: str):
        """Concentration units times ft3 (SWMM's internal load) -> kg (counts)."""
        litres = internal * L_PER_FT3
        if conc_units == "MG/L":
            return litres * MG_TO_KG
        if conc_units == "UG/L":
            return litres * MG_TO_KG * 1.0e-3
        if conc_units == "#/L":
            return litres
        raise ValueError(f"no load for concentration units {conc_units!r}")

    @staticmethod
    def concentration(c, conc_units: str):
        """Concentration in mg/L, ug/L or #/L -> kg m-3 (count m-3)."""
        return c * CONC_TO_SI[conc_units]

    @staticmethod
    def internal_volume(v_ft3):
        """A volume SWMM hands over unconverted (ft3, in any model) -> m3."""
        return v_ft3 * FT3

    def depth_over_area(self, d, area_ft2: float):
        """A depth over an area, in user depth units and internal ft2 -> m3."""
        return d / self._ucf("RAINDEPTH") * area_ft2 * FT3

    def area_internal(self, a):
        """Land area in acres or hectares -> SWMM's internal ft2."""
        return a / self._ucf("LANDAREA")

    # --- SI -> user units -------------------------------------------------
    def to_flow(self, q_si):
        """m3 s-1 -> the model's FLOW_UNITS (so that SWMM holds exactly q_si)."""
        return q_si / FT3 * _QCF[self.flow_units]

    def to_length(self, x_si):
        """m -> ft or m."""
        return x_si / FT * self._ucf("LENGTH")

    def to_rain_rate(self, r_si):
        """m s-1 -> in/hr or mm/hr."""
        return r_si / FT * self._ucf("RAINFALL")
