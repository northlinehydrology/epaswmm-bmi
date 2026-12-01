"""A small campus model written in any of SWMM's six flow units.

The same physical model in every unit system: its parameters are held in SI
here and converted, with exact factors, to the U.S. units SWMM expects when
FLOW_UNITS is CFS, GPM or MGD. Three days, two storms (the second across
midnight), and every term of SWMM's water balance in play:

- three subcatchments (a roof, a lawn over an aquifer, a parking lot), Horton
  infiltration and evaporation;
- groundwater from the lawn's aquifer into a junction;
- a storage pond with evaporation and seepage, and an initial depth (its
  shape is TABULAR: SWMM 5.2.4's seepage through the bottom of a FUNCTIONAL,
  CYLINDRICAL, CONICAL or PYRAMIDAL unit takes the bottom area in user units
  as if it were ft2, so an SI model seeps differently from the same U.S. one;
  see docs/swmm-notes.md);
- a pipe too small for the roof's peak, so a junction floods;
- dry weather flow with a pollutant, and two outfalls;
- two pollutants (TSS in mg/L with buildup, decay and groundwater
  concentration; TP in ug/L as an event mean concentration).
"""

from __future__ import annotations

from pathlib import Path

FT = 0.3048
IN = 0.0254
HA_PER_AC = 0.40468564224
CFS = FT ** 3
FLOW_PER_CMS = {
    "CMS": 1.0,
    "LPS": 1000.0,
    "MLD": 86.4,
    "CFS": 1.0 / CFS,
    "GPM": 60.0 / (231 * IN ** 3),        # U.S. gallons
    "MGD": 86400.0 / (231 * IN ** 3) / 1e6,
}
KG_HA_TO_LB_AC = 1.0 / 0.45359237 * HA_PER_AC     # kg/ha -> lb/ac


def campus_inp(
    flow_units: str = "CMS",
    *,
    variable_step: float = 0.0,
    routing_step: float = 30.0,
    days: int = 3,
    pollutants: bool = True,
    rain_api: bool = False,
) -> str:
    """The campus model as .inp text in the given FLOW_UNITS."""
    us = flow_units in ("CFS", "GPM", "MGD")
    m = (lambda x: x / FT) if us else (lambda x: x)            # length
    mm = (lambda x: x / 25.4) if us else (lambda x: x)          # depth, rain rate
    ha = (lambda x: x / HA_PER_AC) if us else (lambda x: x)     # land area
    m2 = (lambda x: x / FT ** 2) if us else (lambda x: x)       # surface area
    kgha = (lambda x: x * KG_HA_TO_LB_AC) if us else (lambda x: x)
    q = lambda cms: cms * FLOW_PER_CMS[flow_units]              # noqa: E731
    # groundwater flow coefficient (cms/ha per m, or cfs/ac per ft), B1 = 1
    a1 = (lambda x: x * 0.3048 * 43560.0 / 3048.0) if us else (lambda x: x)
    # EXP washoff coefficient: (rain rate)^-C2 per hour
    wash = (lambda c1, c2: c1 * 25.4 ** c2) if us else (lambda c1, c2: c1)

    def f(x):
        return repr(float(x))

    rain = []
    for k in range(days * 24 * 4 + 1):
        h = k / 4.0
        if 6.0 <= h <= 10.0:                   # day 1: 80 mm, peak 40 mm/hr at 08:00
            r = 40.0 * (1.0 - abs(h - 8.0) / 2.0)
        elif 46.0 <= h <= 50.0:                # 22:00 day 2 to 02:00 day 3: 20 mm
            r = 10.0 * (1.0 - abs(h - 48.0) / 2.0)
        else:
            r = 0.0
        day, rem = divmod(k, 96)
        hh, qq = divmod(rem, 4)
        rain.append(f"TS1 06/{1 + day:02d}/2026 {hh:02d}:{qq * 15:02d} {f(mm(r))}")

    end = f"06/{1 + days:02d}/2026"
    s = f"""[TITLE]
campus test model ({flow_units})

[OPTIONS]
FLOW_UNITS           {flow_units}
INFILTRATION         HORTON
FLOW_ROUTING         DYNWAVE
LINK_OFFSETS         DEPTH
MIN_SLOPE            0
ALLOW_PONDING        NO
SKIP_STEADY_STATE    NO
START_DATE           06/01/2026
START_TIME           00:00:00
REPORT_START_DATE    06/01/2026
REPORT_START_TIME    00:00:00
END_DATE             {end}
END_TIME             00:00:00
SWEEP_START          01/01
SWEEP_END            12/31
DRY_DAYS             3
REPORT_STEP          00:15:00
WET_STEP             00:01:00
DRY_STEP             00:15:00
ROUTING_STEP         {f(routing_step)}
INERTIAL_DAMPING     PARTIAL
NORMAL_FLOW_LIMITED  BOTH
FORCE_MAIN_EQUATION  H-W
VARIABLE_STEP        {f(variable_step)}
LENGTHENING_STEP     0
MIN_SURFAREA         {f(m2(1.167))}
MAX_TRIALS           8
HEAD_TOLERANCE       {f(m(0.0015))}
SYS_FLOW_TOL         5
LAT_FLOW_TOL         5
MINIMUM_STEP         0.5
THREADS              1

[EVAPORATION]
CONSTANT         {f(mm(5.0))}
DRY_ONLY         NO

[RAINGAGES]
RG1 INTENSITY 0:15 1.0 TIMESERIES TS1

[SUBCATCHMENTS]
ROOF RG1 J1  {f(ha(2.0))} 100 {f(m(200))} 1.0 0
LAWN RG1 J2  {f(ha(3.0))} 15  {f(m(250))} 2.0 0
LOT  RG1 ST1 {f(ha(1.5))} 85  {f(m(150))} 1.5 0

[SUBAREAS]
ROOF 0.012 0.15 {f(mm(1.27))} {f(mm(5.08))} 25 OUTLET
LAWN 0.012 0.15 {f(mm(1.27))} {f(mm(5.08))} 25 OUTLET
LOT  0.012 0.15 {f(mm(1.27))} {f(mm(5.08))} 25 OUTLET

[INFILTRATION]
ROOF {f(mm(76.2))} {f(mm(6.35))} 4 7 0
LAWN {f(mm(76.2))} {f(mm(6.35))} 4 7 0
LOT  {f(mm(76.2))} {f(mm(6.35))} 4 7 0

[AQUIFERS]
AQ1 0.45 0.10 0.25 {f(mm(12.7))} 10 0 0.35 {f(m(4.5))} {f(mm(0.254))} {f(m(85.0))} {f(m(93.5))} 0.30

[GROUNDWATER]
LAWN AQ1 J2 {f(m(100.0))} {f(a1(4.4e-4))} 1 0 0 0 0 *

[JUNCTIONS]
J1 {f(m(96.0))} {f(m(2.0))} 0 0 0
J2 {f(m(92.0))} {f(m(2.5))} 0 0 0
J3 {f(m(91.0))} {f(m(3.0))} 0 0 0

[OUTFALLS]
OUT1 {f(m(89.0))} FREE NO
OUT2 {f(m(90.5))} FREE NO

[STORAGE]
ST1 {f(m(93.0))} {f(m(3.0))} {f(m(0.5))} TABULAR SC1 0 1.0 {f(mm(101.6))} {f(mm(1.27))} 0.3

[CURVES]
SC1 Storage {f(m(0.0))} {f(m2(800.0))}
SC1         {f(m(3.0))} {f(m2(800.0))}

[CONDUITS]
C1 J1  J3   {f(m(120))} 0.013 0 0 0 0
C2 J2  OUT2 {f(m(80))}  0.013 0 0 0 0
C3 ST1 J3   {f(m(60))}  0.013 0 0 0 0
C4 J3  OUT1 {f(m(100))} 0.013 0 0 0 0

[XSECTIONS]
C1 CIRCULAR {f(m(0.25))} 0 0 0 1
C2 CIRCULAR {f(m(0.45))} 0 0 0 1
C3 CIRCULAR {f(m(0.25))} 0 0 0 1
C4 CIRCULAR {f(m(0.90))} 0 0 0 1

[DWF]
J1 FLOW {f(q(0.002))}
"""
    if pollutants:
        s += f"""J1 TSS 80

[POLLUTANTS]
TSS MG/L 0  2.0 0 0.5 NO * 0 0 0
TP  UG/L 20 50  0 0   NO * 0 0 0

[LANDUSES]
urban 0 0 0

[COVERAGES]
ROOF urban 100
LAWN urban 100
LOT  urban 100

[LOADINGS]
ROOF TSS {f(kgha(10.0))}
LOT  TSS {f(kgha(15.0))}

[BUILDUP]
urban TSS EXP {f(kgha(40.0))} 0.5 0 AREA
urban TP  NONE 0 0 0 AREA

[WASHOFF]
urban TSS EXP {f(wash(0.08, 1.5))} 1.5 0 0
urban TP  EMC 150 0 0 0
"""
    if not rain_api:
        s += "\n[TIMESERIES]\n" + "\n".join(rain) + "\n"
    else:
        # the gage's series is all zero; the coupling sets the rain
        s += f"\n[TIMESERIES]\nTS1 06/01/2026 00:00 0\nTS1 {end} 00:00 0\n"
    s += "\n[REPORT]\nINPUT NO\nCONTROLS NO\nSUBCATCHMENTS ALL\nNODES ALL\nLINKS ALL\n"
    return s


def write_campus(folder: Path, flow_units: str = "CMS", name: str | None = None, **kw) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (name or f"campus_{flow_units.lower()}.inp")
    path.write_text(campus_inp(flow_units, **kw))
    return path


def features_inp(flow_units: str = "CMS", *, routing: str = "DYNWAVE") -> str:
    """The campus in winter, with the SWMM features the campus alone leaves out.

    - snow: a temperature series from -8 to +9 C, snowpacks on the roof and the
      lot with plowing that removes snow from the system, so the first storm
      falls as snow and melts over the next two days;
    - RDII: a unit hydrograph putting rain-derived inflow into J2;
    - LID: bioretention cells on the lawn with an underdrain to J1;
    - a pump with a control rule draining the pond, whose outlet pipe becomes an
      overflow 1.5 m up;
    - E. coli, a pollutant counted rather than weighed (#/L);
    - kinematic-wave routing as an option.

    Written in CMS or CFS. Unlike campus_inp, the two versions aren't held to
    agree with each other (snowmelt and LID parameters don't convert cleanly
    enough to make one model), only each with its own report.
    """
    if flow_units not in ("CMS", "CFS"):
        raise ValueError("features_inp is written in CMS or CFS")
    us = flow_units == "CFS"
    m = (lambda x: x / FT) if us else (lambda x: x)
    mm = (lambda x: x / 25.4) if us else (lambda x: x)
    ha = (lambda x: x / HA_PER_AC) if us else (lambda x: x)
    m2 = (lambda x: x / FT ** 2) if us else (lambda x: x)
    temp = (lambda c: c * 9 / 5 + 32) if us else (lambda c: c)
    melt = (lambda x: x / 25.4 / 1.8) if us else (lambda x: x)        # mm/hr/C -> in/hr/F
    q = (lambda cms: cms / CFS) if us else (lambda cms: cms)

    def f(x):
        return repr(float(x))

    s = campus_inp(flow_units)
    s = s.replace("06/01/2026", "02/01/2026").replace("06/02/2026", "02/02/2026")
    s = s.replace("06/03/2026", "02/03/2026").replace("06/04/2026", "02/04/2026")
    s = s.replace("TS1 06/", "TS1 02/")
    s = s.replace("FLOW_ROUTING         DYNWAVE", f"FLOW_ROUTING         {routing}")
    # snowpacks on the roof and the lot (the subcatchment line's last column)
    s = s.replace(f"ROOF RG1 J1  {f(ha(2.0))} 100 {f(m(200))} 1.0 0", f"ROOF RG1 J1  {f(ha(2.0))} 100 {f(m(200))} 1.0 0 SP1")
    s = s.replace(f"LOT  RG1 ST1 {f(ha(1.5))} 85  {f(m(150))} 1.5 0", f"LOT  RG1 ST1 {f(ha(1.5))} 85  {f(m(150))} 1.5 0 SP1")
    # the pond's pipe becomes an overflow; a pump drains it
    s = s.replace(f"C3 ST1 J3   {f(m(60))}  0.013 0 0 0 0", f"C3 ST1 J3   {f(m(60))}  0.013 {f(m(1.5))} 0 0 0")
    # a count pollutant: E. coli as an event mean concentration
    s = s.replace("TP  UG/L 20 50  0 0   NO * 0 0 0", "TP  UG/L 20 50  0 0   NO * 0 0 0\nECOLI #/L 0 0 0 0 NO * 0 0 0")
    s = s.replace("urban TP  NONE 0 0 0 AREA", "urban TP  NONE 0 0 0 AREA\nurban ECOLI NONE 0 0 0 AREA")
    s = s.replace("urban TP  EMC 150 0 0 0", "urban TP  EMC 150 0 0 0\nurban ECOLI EMC 5000 0 0 0")

    temps = []
    for k in range(3 * 24 + 1):
        c = -8.0 + 17.0 * k / 72.0                    # -8 C to +9 C over the three days
        day, hh = divmod(k, 24)
        temps.append(f"TT 02/{1 + day:02d}/2026 {hh:02d}:00 {f(temp(c))}")

    s += f"""
[TEMPERATURE]
TIMESERIES TT
SNOWMELT {f(temp(1.0))} 0.5 0.6 {f(m(200.0))} 43.0 0

[SNOWPACKS]
SP1 PLOWABLE   {f(melt(0.05))} {f(melt(0.10))} {f(temp(0.0))} 0.1 0 0 0.5
SP1 IMPERVIOUS {f(melt(0.05))} {f(melt(0.10))} {f(temp(0.0))} 0.1 0 0 {f(mm(25.0))}
SP1 PERVIOUS   {f(melt(0.05))} {f(melt(0.10))} {f(temp(0.0))} 0.1 0 0 {f(mm(25.0))}
SP1 REMOVAL    {f(mm(10.0))} 0.5 0.0 0.0 0.0 0.0

[HYDROGRAPHS]
UH1 RG1
UH1 All Short  0.04 1.0 2.0
UH1 All Medium 0.02 4.0 6.0

[RDII]
J2 UH1 {f(ha(10.0))}

[LID_CONTROLS]
BR1 BC
BR1 SURFACE {f(mm(150))} 0.0 0.1 1.0 5
BR1 SOIL    {f(mm(450))} 0.5 0.2 0.1 {f(mm(50))} 10.0 {f(mm(90))}
BR1 STORAGE {f(mm(300))} 0.75 {f(mm(2.5))} 0
BR1 DRAIN   {f(3.0 / 25.4 ** 0.5 if us else 3.0)} 0.5 {f(mm(150))} 6 0 0

[LID_USAGE]
LAWN BR1 10 {f(m2(50.0))} 0 0 30 0 * J1 0

[PUMPS]
P1 ST1 J3 PC1 OFF 0 0

[CONTROLS]
RULE R1
IF NODE ST1 DEPTH > {f(m(1.0))}
THEN PUMP P1 STATUS = ON
ELSE PUMP P1 STATUS = OFF

[CURVES]
PC1 Pump3 {f(m(0.0))} {f(q(0.06))}
PC1       {f(m(3.0))} {f(q(0.03))}
PC1       {f(m(6.0))} {f(q(0.0))}

[TIMESERIES]
""" + "\n".join(temps) + "\n"
    return s


def write_features(folder: Path, flow_units: str = "CMS", name: str | None = None, **kw) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (name or f"features_{flow_units.lower()}_{kw.get('routing', 'DYNWAVE').lower()}.inp")
    path.write_text(features_inp(flow_units, **kw))
    return path
