# epaswmm-bmi

[![PyPI](https://img.shields.io/pypi/v/epaswmm-bmi)](https://pypi.org/project/epaswmm-bmi/)
[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.24705699.svg)](https://doi.org/10.5281/zenodo.24705699)
[![test](https://github.com/northlinehydrology/epaswmm-bmi/actions/workflows/test.yml/badge.svg)](https://github.com/northlinehydrology/epaswmm-bmi/actions/workflows/test.yml)
[![nightly](https://github.com/northlinehydrology/epaswmm-bmi/actions/workflows/nightly.yml/badge.svg)](https://github.com/northlinehydrology/epaswmm-bmi/actions/workflows/nightly.yml)

A Basic Model Interface ([BMI 2.0](https://bmi.readthedocs.io), CSDMS) for EPA SWMM 5, the Storm Water Management
Model. It runs on [swmm-toolkit](https://github.com/pyswmm/swmm-python)'s solver, the one
[pyswmm](https://github.com/pyswmm/pyswmm) uses.

**epaswmm-bmi is not affiliated with or endorsed by the U.S. Environmental Protection Agency.** It is named for EPA
SWMM so that people looking for that model can find and install it, and it will be renamed if EPA asks.

The wrapper does four things for a model that has to be coupled to others:

- **SI units.** Every value goes in and out in SI, converted with exact factors from whatever the model's
  FLOW_UNITS are (CFS, GPM, MGD, CMS, LPS or MLD).
- **Volumes as well as rates.** Each term of SWMM's water balance is available per object and for the whole
  system, three ways: since the run's start, since a mark, and over the last update.
- **Pollutant loads.** Outfall concentrations and loads, as masses.
- **Stepping that lands.** `update_until` lands exactly on a time, so a day's volumes split at midnight.

With these, a driver that steps several models one day at a time, such as
[Basin Ledger](https://github.com/northlinehydrology/basinledger), can book SWMM's daily water and loads in a ledger
that must conserve.

**Status:** 0.6.0, released 2026-12-22 ([PyPI](https://pypi.org/project/epaswmm-bmi/), [Zenodo](https://doi.org/10.5281/zenodo.24705699)). It works with SWMM 5.2.4 as built in swmm-toolkit 0.17.0
([COMPATIBILITY.md](COMPATIBILITY.md)). CI runs it on Linux, macOS and Windows, with these checks:

- the suite: 189 tests, run on a three-day test campus written in all six flow units, the same campus in winter
  (snow, RDII, an LID, a pump under a control rule), and seven public models (EPA's examples and pyswmm's test
  models);
- CSDMS's BMI conformance tests, on the campus and on each public model;
- the wheel installed on its own.

[docs/swmm-notes.md](docs/swmm-notes.md) covers the SWMM behaviour it accounts for, including two bugs in
swmm-toolkit 0.17.0 that the wrapper works around.

## Why

SWMM is the standard model for urban drainage: roofs and paving, pipes, ponds, outfalls, at time steps of seconds
to minutes. A basin model works in days and square kilometres. To nest a site inside a basin, the two must exchange
water and mass:

- the outfall's water and loads into the stream;
- the infiltration into the aquifer below.

The exchange has to conserve. That takes volumes integrated the way SWMM integrates them, split at the same instant
the basin model's day ends, in units both sides agree on. SWMM's own APIs give instantaneous rates in the model's
units, and cumulative totals in a mix of units (some converted, some not), on two clocks (runoff and routing).

## What it shows

From `examples/tour.py`, on the test campus: three subcatchments, a pond, two outfalls and two storms, the second
across midnight.

![Figure 1. Two outfalls at every 30 s routing step, split into days at midnight](https://raw.githubusercontent.com/northlinehydrology/epaswmm-bmi/main/docs/figures/tour-outfalls.png)

*Each outfall's flow at every routing step SWMM takes, and the day's volume as a ledger books it: `mark()` at
midnight, `update_until` the next midnight, then the outfall volume since the mark. The second storm runs across
midnight, so its water is split exactly at 48 h.*

The same run a day at a time, in m³ (TSS in kg). Every number is a day's volume or load since the mark:

| Day | Rain | Infiltration | Evaporation | Dry weather + groundwater in | Outfalls | Flooded | Pond seepage | TSS out (kg) |
|---|---|---|---|---|---|---|---|---|
| 1 | 5,200 | 1,249 | 98 | 365 | 4,319 | 244 | 52 | 169.1 |
| 2 | 569 | 243 | 13 | 405 | 561 | 0 | 4 | 50.4 |
| 3 | 731 | 312 | 60 | 438 | 935 | 0 | 14 | 59.2 |

Over the run, the land surface's residual is −0.37 m³ and the drainage system's −0.60 m³: SWMM's own continuity
errors, −0.006% and −0.010%, which the wrapper reproduces rather than adds to.

```bash
uv run --group examples python examples/tour.py     # the figure and the table
```

## How it works

```mermaid
flowchart LR
  subgraph PY["Your Python code"]
    D["driver: mark(), update_until(midnight),<br/>get_value(...__since-mark_time_integral_of_...), set_value()"]
    B["SwmmBmi<br/>(BMI 2.0, bmipy)"]
    D --> B
  end
  subgraph TK["swmm-toolkit 0.17 (SWMM 5.2.4, in process)"]
    S["swmm_step / swmm_stride"]
    G["results, stats, continuity totals"]
    I["node inflow, gage rain"]
  end
  B -- "SI to the model's units, exactly" --> I
  B --> S
  G -- "the model's units to SI, exactly" --> B
```

- **Units.** SWMM computes in U.S. units internally (ft, s, ft3) and converts on the way in and out with factors it
  rounds (a cubic metre is 1/0.02832 ft3). The wrapper undoes SWMM's own factor, back to the internal value, and
  converts that to SI exactly (`units.py`). A value set reaches SWMM as exactly what was set.
- **Volumes.** At each update the wrapper reads SWMM's cumulative totals and keeps three baselines: the run's start,
  the last `mark()`, and the state before the last update. The volumes are SWMM's own sums, never the wrapper's
  integral of rates, so they agree with SWMM's continuity report.
- **Stepping.** `update()` is one SWMM routing step. `update_until(t)` calls `swmm_stride`, which cuts SWMM's last
  routing step so the run lands exactly on `t`.

## Install

```bash
pip install epaswmm-bmi            # or: uv add epaswmm-bmi
```

It needs Python 3.11 or later. swmm-toolkit brings SWMM as a wheel for Linux, macOS and Windows, so no compiler is
needed. The development version comes from GitHub:

```bash
pip install "epaswmm-bmi @ git+https://github.com/northlinehydrology/epaswmm-bmi"
```

On macOS, if Python is killed on import after swmm-toolkit is installed, ad-hoc sign its libraries:

```bash
for f in .venv/lib/python3.*/site-packages/swmm/toolkit/*.{so,dylib}; do codesign --force -s - "$f"; done
```

### From a source checkout

For development and the tests, with [uv](https://docs.astral.sh/uv/):

```bash
git clone https://github.com/northlinehydrology/epaswmm-bmi && cd epaswmm-bmi
uv sync
uv run pytest                                  # the suite, a few seconds
uv run python tools/bmi_conformance.py         # CSDMS's BMI conformance tests
uv run python tools/check_wheel.py             # the wheel, installed alone, against the suite
```

## Using it

An `.inp` file is the config:

```python
import numpy as np
from epaswmm_bmi import SwmmBmi

m = SwmmBmi()
m.initialize("campus.inp")
print(m.get_time_units())                  # s since 2026-06-01 00:00:00

out = np.empty(m.get_grid_size(m.get_var_grid("outfall_water__time_integral_of_volume_flow_rate")))
while m.get_current_time() < m.get_end_time():
    m.mark()                               # the day starts here
    m.update_until(m.next_midnight())      # SWMM's own steps, the last cut at midnight
    m.get_value("outfall_water__since-mark_time_integral_of_volume_flow_rate", out)   # m3 per outfall, this day
m.finalize()                               # SWMM writes its report
```

Or a TOML file, to put the report and output files elsewhere:

```toml
inp = "campus.inp"
run_dir = "runs/a"      # campus.rpt and campus.out go here
report = true           # SWMM's report at finalize (the default)
last_update = true      # false drops the last-update_ totals (see Performance)
inflow_ramp = true      # with a variable routing step: time the step after each set inflow (Inflow at a node)
```

`examples/daily.py` runs the test campus a day at a time and prints each day's water:

```bash
uv run python examples/daily.py CFS
```

### Putting water in

```python
from epaswmm_bmi import INPUT_INFLOW, INPUT_RAIN

j = m.get_object_index(INPUT_INFLOW, "J3")
m.set_value_at_indices(INPUT_INFLOW, np.array([j]), np.array([day_volume / 86400.0]))   # m3/s
m.mark(); m.update_until(m.next_midnight())
took = np.empty(1)
m.get_value("drainage-system_water~incoming~external__since-mark_time_integral_of_volume_flow_rate", took)          # what SWMM took
```

**Inflow at a node** (`node_water~incoming~external__volume_flow_rate`, m3/s):

- It is added to any inflow the `.inp` gives the node, and holds until set again.
- It can't be negative. SWMM takes a negative inflow from the node whether or not the node holds that water, so at
  a dry node it makes water; the wrapper refuses it, as it refuses negative rain.
- SWMM ramps a change in over one routing step, so a day's volume differs from the rate times the day by half a
  step times the change. The difference comes back when the rate changes again.
- Book what SWMM took, not what was set. Where the set inflow is all of the system's external inflow, that is
  `drainage-system_water~incoming~external__time_integral_of_volume_flow_rate`. Where the `.inp` has `[INFLOWS]` of
  its own, or several inflows are set and each is booked apart, it is each rate times the time less its change times
  half of `node_water~incoming~external__ramp_duration`: the length of the routing step that followed the set (s; NaN
  until a node's inflow is set and SWMM has stepped). SWMM's total less the set inflows' part is then the `.inp`'s
  own.
- With a fixed routing step the ramp is the step (shorter where an `update_until` ends sooner) and is always
  offered. With a variable step it is offered with `inflow_ramp` (`SwmmBmi(inflow_ramp=True)`, or the TOML), on
  swmm-toolkit 0.17.0 on Linux and macOS: the wrapper takes the first routing step after a set alone and reads its
  length from SWMM's clock, then strides on. The routing steps are the ones a single stride takes. SWMM's runoff
  clock ends with its routing clock at that `update_until`'s time, as it does with `added_water`, so beside added
  water the run is the same to the bit, and otherwise a runoff step that would have crossed that time ends there
  (docs/swmm-notes.md, The step a set inflow ramps over). Not offered where the model reports averages
  (`[REPORT] AVERAGES YES`).
- SWMM takes a node's whole external inflow under 1e-5 cfs (2.83e-7 m3/s) as none. Hold such water back and set it
  once it adds up to more.

**A withdrawal from a storage unit** (`storage-unit_water__withdrawal_volume_flow_rate`, m3/s, and
`storage-unit_water__withdrawal_threshold_depth`, m; docs/swmm-notes.md, Withdrawals from a storage unit):

- The rate asked is taken while the unit's depth is above its minimum, never more than it holds (less the half step
  SWMM's change of rate still has to come), and
  holds until set again. A unit at its minimum gives nothing, so no water is made.
- While any unit is withdrawing, the model steps one routing step at a time (a fixed step of whole seconds), each
  step's rate set as a negative lateral flow.
- What was taken is `storage-unit_water__time_integral_of_withdrawal_volume_flow_rate` (and `drainage-system_water__time_integral_of_withdrawal_volume_flow_rate`), booked as SWMM
  moves the water: the mean of the last step's rate and this one's, times the step. SWMM books it as the system's
  outflow; the wrapper takes it out of the outflow (which stays what left through the outfalls) and books it as its
  own term in `continuity()`.
- A unit can't have an inflow and a withdrawal set at once: SWMM books a node's lateral flow net.

**Rain at a gage** (`atmosphere_water__precipitation_leq-volume_flux`, m/s):

- It replaces the gage's own series from then on, and holds until set again.
- Two gages that name the same `TIMESERIES` are one gage to SWMM: rain set on the first also falls on the second,
  until the second is set itself. The wrapper warns at `initialize`, naming them. Give each gage its own series.

**Water added on a subcatchment** (`subcatchment_water~added__volume_flux`, m/s over the subcatchment;
docs/swmm-notes.md, Water added on a subcatchment):

```python
m = SwmmBmi(added_water=["LAWN"])         # or added_water = ["LAWN"] in the TOML; True for every subcatchment
m.initialize("campus.inp")
m.set_value_at_indices(INPUT_ADDED, np.array([m.get_object_index(INPUT_ADDED, "LAWN")]), np.array([3e-3 / 3600]))
m.update_until(8 * 3600)
```

- It is added to the rain the subcatchment's gage gives it, on its parts and LIDs as rain is, from the time it is
  set until set again.
- It is booked apart: `subcatchment_water~added__time_integral_of_volume_flow_rate`, `land_surface_water~added__time_integral_of_volume_flow_rate` and `added_water` in
  `continuity()`; the precipitation stays the gages' rain.
- Only on the subcatchments named in `added_water`. SWMM then runs on a copy of the `.inp` with a gage of its own
  for each, and its runoff clock stops wherever the wrapper steps to (a runoff step crossing it is cut), which makes
  the run slightly different from SWMM's alone (3e-5 of one outfall's volume on the campus).
- Not with snow: a model with air temperatures that doesn't ignore snowmelt is refused. Linux and macOS, swmm-toolkit
  0.17.0, as for the aquifers.

### Same model, any units

The test model, written in each of the six flow units, gives the same SI balance to about 1e-4. The difference is
SWMM's: it read each version's inputs with differently rounded factors. Setting 0.01 m3/s at a node puts the same
water into all six, to 1e-12.

## Variables

Names are CSDMS Standard Names (object, `__`, quantity), and since 0.6.0 they are the names the other Northline
wrappers use for the same quantity (a gage's rain is `atmosphere_water__precipitation_leq-volume_flux` in each). The
CSDMS registry was last changed in 2016, so all but that one are new names, built by its rules.
[docs/standard-names.md](docs/standard-names.md) lists each variable with its units, its status against the
registry, the closest registry name and the SWMM value behind it, and gives the 0.5.0 name each replaced.

Grids are point sets, one per kind of SWMM object, in the order of the `.inp`. `object_ids(grid)` gives the names,
and `get_object_index(var, name)` gives a name's index. `get_grid_x` and `get_grid_y` give the `.inp`'s map
coordinates, or NaN where it has none.

| Grid | Objects |
|---|---|
| 0 | subcatchments |
| 1 | nodes, all kinds |
| 2 | outfalls |
| 3 | storage units |
| 4 | rain gages |
| 5 | links |
| 6 | the system (one value) |

**Rates and states** (instantaneous, at the current time):

| Variable | Grid | Units |
|---|---|---|
| `subcatchment__area` | 0 | m2 |
| `subcatchment_water__precipitation_leq-volume_flux` | 0 | m s-1 |
| `subcatchment_water__evaporation_volume_flux` | 0 | m s-1 |
| `subcatchment_water__infiltration_volume_flux` | 0 | m s-1 |
| `subcatchment_water__runon_volume_flow_rate`, `..._runoff_volume_flow_rate` | 0 | m3 s-1 |
| `subcatchment_water~added__volume_flux` (input; with `added_water`) | 0 | m s-1 |
| `subcatchment_aquifer_sat-zone_top__elevation` (NaN without an aquifer) | 0 | m |
| `subcatchment_aquifer_water__volume` (water held in the aquifer) | 0 | m3 |
| `subcatchment_aquifer_water__deep_percolation_volume_flux` (input), `subcatchment_aquifer_bottom__leakance` (input), `subcatchment_aquifer_bottom_water__hydraulic_head` (input) | 0 | m s-1, s-1, m |
| `node_water__depth`, `node_water__hydraulic_head` | 1 | m |
| `node_water__volume` | 1 | m3 |
| `node_water~incoming__volume_flow_rate`, `node_water~incoming~lateral__volume_flow_rate`, `node_water~outgoing__volume_flow_rate`, `node_water__flooding_volume_flow_rate` | 1 | m3 s-1 |
| `node_water~incoming~external__volume_flow_rate` (input) | 1 | m3 s-1 |
| `node_water~incoming~external__ramp_duration` (a fixed step, or `inflow_ramp`; NaN until set) | 1 | s |
| `outfall_water__volume_flow_rate` | 2 | m3 s-1 |
| `outfall_water_<pollutant>__mass_concentration` (`__number_concentration` for a count pollutant) | 2 | kg m-3 (count m-3) |
| `outfall_water_<pollutant>__mass_flow_rate` (`__number_flow_rate`; flow times concentration) | 2 | kg s-1 (count s-1) |
| `storage-unit_water__volume`, `storage-unit_water__depth` | 3 | m3, m |
| `storage-unit_water__withdrawal_volume_flow_rate` (input), `storage-unit_water__withdrawal_threshold_depth` (input) | 3 | m3 s-1, m |
| `atmosphere_water__precipitation_leq-volume_flux` (input) | 4 | m s-1 |
| `link_water__volume_flow_rate`, `link_water__depth`, `link_water__volume` | 5 | m3 s-1, m, m3 |
| `drainage-system_water__volume` (nodes and links) | 6 | m3 |
| `land_surface_water__volume`, `land_surface_snowpack__liquid-equivalent_volume` | 6 | m3 |

**Volumes and masses.** Each is a time integral of a rate, and comes three ways:

- `..._water__time_integral_of_...`: since the run's start;
- `..._water__since-mark_time_integral_of_...`: since the last `mark()`;
- `..._water__last-update_time_integral_of_...`: over the last `update()` or `update_until()`; dropped by
  `last_update=False`.

The table gives the since-start names. `epaswmm_bmi.windowed(name, SINCE_MARK)` (or `LAST_UPDATE`) gives the others.

| Variable | Grid | Units |
|---|---|---|
| `subcatchment_water__time_integral_of_{precipitation_leq-volume,runon_volume,evaporation_volume,infiltration_volume,runoff_volume}_flow_rate` | 0 | m3 |
| `subcatchment_water~added__time_integral_of_volume_flow_rate` (with `added_water`) | 0 | m3 |
| `subcatchment_aquifer_water__time_integral_of_deep_percolation_volume_flow_rate`, `subcatchment_aquifer_water~outgoing~lateral__time_integral_of_volume_flow_rate` (0 without an aquifer) | 0 | m3 |
| `node_water~incoming__time_integral_of_volume_flow_rate`, `node_water~incoming~lateral__time_integral_of_volume_flow_rate`, `node_water__time_integral_of_flooding_volume_flow_rate` | 1 | m3 |
| `outfall_water__time_integral_of_volume_flow_rate` | 2 | m3 |
| `subcatchment_water_<pollutant>__time_integral_of_washoff_mass_flow_rate` (`..._washoff_number_flow_rate` for a count pollutant) | 0 | kg (count) |
| `outfall_water_<pollutant>__time_integral_of_mass_flow_rate` (`..._number_flow_rate` for a count pollutant) | 2 | kg (count) |
| `storage-unit_water__time_integral_of_{evaporation,exfiltration,withdrawal}_volume_flow_rate` | 3 | m3 |
| `drainage-system_water~incoming~{dry-weather,wet-weather,groundwater,rdii,external}__time_integral_of_volume_flow_rate`, `drainage-system_water~outgoing__time_integral_of_volume_flow_rate`, `drainage-system_water__time_integral_of_{flooding,evaporation,exfiltration,withdrawal}_volume_flow_rate` | 6 | m3 |
| `land_surface_water__time_integral_of_{precipitation_leq-volume,runon_volume,evaporation_volume,infiltration_volume,runoff_volume,lid-drain_volume,snow-removal_volume}_flow_rate` | 6 | m3 |
| `land_surface_water~added__time_integral_of_volume_flow_rate` (with `added_water`) | 6 | m3 |

`<pollutant>` is the pollutant's name in lower case, with any run of other characters made a hyphen (`TSS` becomes
`tss`). A pollutant's names follow its units in the `.inp`: a pollutant in MG/L or UG/L is a mass
(`mass_concentration`, `mass_flow_rate`, kg), and a count pollutant in #/L is a number of organisms
(`number_concentration`, `number_flow_rate`, count). So `outfall_water_tss__mass_concentration` and
`outfall_water_ecoli__number_concentration` sit side by side in a model with both.

`continuity()` returns SWMM's runoff and routing continuity since the start, in m3:

- every term SWMM's report lists;
- the residual those terms leave;
- SWMM's own error percentage.

The tests check that the residual over the inflow is SWMM's error, to 1e-9. A model with aquifers adds their
continuity (`aquifers`: infiltration, upper and lower zone evaporation, deep percolation, lateral outflow, the
initial and final stored water, and the residual).

**Aquifers.** The aquifer variables are offered where a model has `[GROUNDWATER]` and swmm-toolkit is 0.17.0 on
Linux or macOS. They are read and set through SWMM's internal symbols, which no public API reaches
([docs/swmm-notes.md](docs/swmm-notes.md), Aquifers). Setting any of the three deep percolation inputs replaces that
aquifer's deep percolation for the rest of the run with

    flux + leakance x (water table - head)    (m s-1, positive down)

which SWMM computes and books at each runoff step. A head above the water table sends water up into the aquifer.
Read back what SWMM booked with `subcatchment_aquifer_water__time_integral_of_deep_percolation_volume_flow_rate`.

## Performance

`tools/time_large.py` times a chain of 500 subcatchments, 500 junctions and 500 pipes over two days (dynamic wave,
variable step, one pollutant), on an Apple silicon Mac:

| Run | Time |
|---|---|
| SWMM alone, two days | 2.77 s |
| The wrapper a day at a time (`mark`, `update_until(midnight)`, read the day's volumes) | 2.79 s |
| The first 6 hours, 721 steps by `update()`: SWMM alone | 0.07 s |
| ... the wrapper | 1.26 s |
| ... the wrapper with `last_update=False` | 0.08 s |

A day at a time costs nothing that matters: the wrapper reads SWMM's totals twice a day. Stepping by `update()`, it
reads them before every step, so the `last-update_time_integral_of_` totals are there. `SwmmBmi(last_update=False)` (or
`last_update = false` in the TOML) drops them and stops the reads.

## Strengths

- **The same numbers as SWMM's report.** The volumes are SWMM's own totals, converted exactly. The tests compare
  them with SWMM's continuity report in all six flow units, within the report's printed precision.
- **Nothing lost at a day's end.** The drainage side splits exactly at midnight, with SWMM's last routing step cut
  there. Every variable's daily volumes sum to the run's total, to 1e-12.
- **No extra cost for a day.** `update_until` takes SWMM's own steps (seconds or minutes) inside the day, and the
  wrapper reads SWMM's totals once at each end.
- **Per-object volumes add up to the system totals,** so a ledger can book either.

## Weaknesses and limits

- **One model per process.** swmm-toolkit holds the model in global memory. A second open model is refused. Run
  several SWMM sites in several processes.
- **Two clocks.** Subcatchment volumes (rain, infiltration, evaporation, runoff) come from SWMM's runoff clock,
  which can be ahead of the routing clock by up to one runoff step. They split at midnight exactly only when the
  runoff steps land on midnight: WET_STEP and DRY_STEP divide a day, and rain and evaporation change on that grid.
  Otherwise up to one runoff step moves into the next day; nothing is lost. See
  [docs/swmm-notes.md](docs/swmm-notes.md).
- **Cut steps.** With a variable routing step, or a fixed one that doesn't divide the interval, cutting the last step
  at the target makes a slightly different run of the same model than an uncut one. With a fixed step that divides
  the day, it's the same run, bit for bit.
- **Aquifers through SWMM's internals.** No public API reads or sets SWMM's aquifers. The wrapper reads its structs
  with ctypes, copied from SWMM 5.2.4, and checks them against the API each time a model opens. So the aquifer
  variables need swmm-toolkit 0.17.0 exactly, and aren't offered on Windows, whose `swmm5.dll` exports only the API.
  See [docs/groundwater-hooks.md](docs/groundwater-hooks.md).
- **Added water through a gage of its own.** SWMM has no hook to add water to a subcatchment's rain, so each
  subcatchment opened for it gets a gage of its own in a copy of the `.inp`, its rain set to its gage's plus the
  water, and the runoff clock stops at every time stepped to. It can't be added after SWMM's snow split, so models
  that split snow are refused.
- **Upward exchange stops below the surface.** An upward deep flux tapers to nothing 0.15 m below the surface [A]:
  SWMM's upper zone, thinner than that, makes water. A fast fill still makes some, during the fill: 0.4% of the
  exchange at a leakance of 1e-6 s-1, 39% at 1e-5 s-1 (35 m a day upward). `continuity()["aquifers"]["residual"]`
  shows it.
- **Pinned.** Tied to swmm-toolkit 0.17.x. Some of SWMM's totals come back from the toolkit unconverted, and the
  wrapper relies on knowing which.
- **Models without links.** SWMM keeps no node, outfall or storage statistics for them, and swmm-toolkit's calls
  for them crash. The wrapper skips those calls and leaves out the variables built on them, with a warning.
- **Not offered yet:** quality at nodes other than outfalls; LID-level results; saving and restoring state.
- **`get_value_ptr` isn't supported.** SWMM's values aren't held in Python arrays.

## Gotchas

- **SWMM's report differs slightly from the wrapper,** where SWMM's rounded factors show:
  - an SI model's m3 and hectare-metre figures are 0.011% high;
  - a U.S. model's loads in pounds are 0.074% low;
  - a U.S. model's areas are 0.0037% larger inside SWMM than the acres given.
- **Seepage bug in SI models.** SWMM 5.2.4 gives a FUNCTIONAL, CYLINDRICAL, CONICAL or PYRAMIDAL storage unit too
  small a seepage bottom area in an SI model. Use a TABULAR curve, or U.S. units ([docs/swmm-notes.md](docs/swmm-notes.md)).
- **Different integrations.** Outfall loads are summed as flow times concentration at the end of each step. Volumes
  are summed as trapezoids. A day's load over its volume is close to, not exactly, a flow-weighted mean.
- **The report starts with the run.** Several volumes and loads come from statistics SWMM keeps only from its
  report's start, so the wrapper moves a later `REPORT_START_DATE` to the run's start, with a warning.
- **Storage losses with a variable step are short.** SWMM sums a storage unit's losses as each step's rate times
  that step, while the unit's volume loses the mean of the last step's rate and this one's. With a variable routing
  step the unit's own evaporation and seepage come out short (7.4% for seepage in the test campus); the system's
  terms are what left. `initialize` warns; use a fixed routing step where a unit's own losses matter
  ([docs/swmm-notes.md](docs/swmm-notes.md)).
- **`get_value` fills a float64 array of the variable's size.** Another dtype or size is refused rather than cast.
- **Paths up to 259 bytes.** SWMM cuts a longer file path, so the wrapper refuses an `.inp`, report or output path
  past that. A deep `run_dir` is the usual cause.
- **ASCII paths on Windows.** SWMM opens files by the Windows code page, not UTF-8, so a path with a character
  outside ASCII (`Bärenbach`, `été`) is refused there unless Windows' UTF-8 code page is on. Other systems take any name.
- **Integer seconds.** `update_until` needs whole seconds from the current time. After `update()` with a variable
  routing step the clock is off whole seconds, and `update_until` can't reach a midnight again: step by
  `update_until` throughout when the ledger needs midnights.
- **Times are seconds since the model's start.** `start_datetime` and `next_midnight()` help with calendar days.

## Coupling to Basin Ledger

[docs/basinledger-coupling.md](docs/basinledger-coupling.md) proposed how SWMM nests as a site model in Basin
Ledger:

- SWMM replaces the surface model on a campus footprint;
- it steps at its own minutes up to each day's end;
- each outfall's volume and loads enter the receiving channel as one ledger exchange;
- infiltration goes to MODFLOW 6 cells.

Basin Ledger has since built this as nested sites (`[[sites]]`, `basinledger[swmm]`; see its
[README](https://github.com/northlinehydrology/basinledger#readme)). The note's proposed demo on a campus in the
Plaster Creek example has not been built.

## Tests

```bash
uv run pytest
```

CI runs on Ubuntu, macOS 15 and Windows:

- on every push (`.github/workflows/test.yml`): the suite, CSDMS's BMI conformance tests on the campus in U.S. and
  SI units and on each public model, the examples, and the wheel installed alone into a new environment and run
  against the suite;
- nightly (`.github/workflows/nightly.yml`): every push check again on uv.lock's dependencies, the newest release of
  every dependency on Python 3.11 and 3.14, and the newest swmm-toolkit past the pin, as an early warning.

The conformance run (`tools/bmi_conformance.py`) is bmi-tester's stages 1 to 3 (938 checks), less three that
don't know BMI 2.0's `points` grid type.

The test model (`tests/models.py`) is a small campus written in any flow unit, from the same SI parameters:

- three subcatchments with Horton infiltration;
- a lawn over an aquifer that feeds a junction;
- a pond with evaporation, seepage and an initial depth;
- a junction that floods;
- dry-weather flow with a pollutant;
- two outfalls;
- two pollutants (TSS in mg/L, TP in µg/L);
- two storms, the second across midnight.

Every term of SWMM's water balance is non-zero.

Two more sets of models, so the tests aren't only on a model written for them:

- **The campus in winter** (`features_inp`): snow with plowing, RDII, a bioretention cell with an underdrain, a pump
  under a control rule, and an E. coli count pollutant, in dynamic and kinematic wave, CMS and CFS.
- **Seven public models** in `tests/data`: EPA's Examples 1 to 3 and the street-inlet example from swmm-toolkit's
  tests, and three of pyswmm's test models (sources and licenses in `tests/data/README.md`). Between them they bring
  kinematic wave, pumps, weirs, street inlets, LIDs, MGD units, a model with no links and one with no
  subcatchments.

| File | Checks |
|---|---|
| `test_balance.py` | The run's balance against SWMM's continuity report, in all six flow units. The residual reproduces SWMM's error. Objects sum to system totals. Six-unit agreement. Daily volumes sum to the run's. Rates times area and step sum to the volumes. Storage losses against the system's terms, with a fixed and a variable step |
| `test_units.py` | Each conversion. A set inflow and set rain are the same water in all six units. Set rain is the same depth on INTENSITY, VOLUME and CUMULATIVE gages |
| `test_stepping.py` | Midnight landings with a 37 s step and with a variable step. Step-by-step equals day-by-day. Drainage volumes split exactly at midnight. The runoff clock. Bad times |
| `test_inflow_ramp.py` | The step a set inflow ramps over: the routing step with a fixed step (37 s, a cut stride, one step, beside a withdrawal); with a variable step, timed, and SWMM's external inflow is the rates set less their changes times half of it to 1e-9 through the storms, where the routing step in its place is off; the timed run is the stride's own steps to the bit (beside added water, the same run); an inflow under SWMM's tolerance enters nothing; TOML; refusals |
| `test_quality.py` | Loads equal flow times concentration summed over the steps, to 1e-11. Loads against SWMM's outfall table |
| `test_models.py` | On the winter campus and the seven public models: the balance against SWMM's report, the residual against SWMM's error, daily sums, objects against the system, outfall and washoff loads against SWMM's tables, no variables on empty grids, and models without links |
| `test_bmi.py` | Every variable reads. Grids, indices, errors, TOML config, inputs that hold. Inputs and indices checked before anything is set. A model SWMM refuses, or a failed `initialize`, leaves SWMM closed. Names outside ASCII, gages sharing a series, long paths, calls before `initialize` |
| `test_withdrawal.py` | A tank's withdrawal stops at its minimum depth within a step; what was taken is the volume lost, SWMM's own booking of it, and kept out of the outflow; the balance is off by SWMM's error as without it; a withdrawal ends after one step's ramp; a dry unit gives nothing; a rate far above what a unit holds gives no more than it has; step by step equals to a time; since a mark; refusals |
| `test_added_water.py` | Water set each hour is the run a gage of its own with the water in its series gives, to 1e-9, in CMS and CFS and on a subcatchment with LIDs; a set at any time is the rate times the area and time; booked apart, the precipitation the same depth everywhere; since-mark sums; the land surface closes; reruns the same to the byte; the model's gages and files; TOML; beside a withdrawal; refusals |
| `test_release.py` | The version agrees across `pyproject.toml`, the package, `CITATION.cff`, the changelog and this README's status line |

## Prior work

[eWaterCycle's swmm-bmi](https://github.com/eWaterCycle/swmm-bmi) (Apache-2.0) is an earlier BMI for SWMM on
pyswmm, about 300 lines, and we read it as a reference. It gives instantaneous rates (subcatchment runoff, node
depth and flooding, link flow, precipitation), with node inflow and rain as inputs. It labels flows and depths in SI
but passes SWMM's values through unconverted, so a CFS model's flows are reported in cfs under an m3 s-1 label. It
has no volumes, groundwater, quality or tests. epaswmm-bmi was written separately and takes no code from it.

Thanks also to:

- the pyswmm and swmm-toolkit developers, whose toolkit API this runs on;
- EPA, for SWMM and its open source;
- Erukubami, Farnum and Voter (2026), whose
  [Bowers Beach SWMM to MODFLOW 6 coupling](https://www.hydroshare.org/resource/967c100072ac412589ccfd26e57b7975/)
  showed which groundwater hooks such a coupling needs.

## AI use

epaswmm-bmi was designed and directed by Andrew Sommerlot and built with an AI coding assistant (Claude, by
Anthropic), which wrote most of the code, tests and documentation under his direction and review.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) and the [code of conduct](CODE_OF_CONDUCT.md). Supported swmm-toolkit
versions and how a new one is added are in [COMPATIBILITY.md](COMPATIBILITY.md).

## Citing, license

BSD 3-Clause (see LICENSE), copyright Andrew Sommerlot. SWMM itself is public domain software from EPA; swmm-toolkit
and pyswmm carry their own licenses. To cite it, use the DOI for all versions,
[10.5281/zenodo.24705699](https://doi.org/10.5281/zenodo.24705699); details are in [CITATION.cff](CITATION.cff).
