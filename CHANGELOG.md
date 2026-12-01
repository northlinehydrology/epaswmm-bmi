# Changelog

## 0.1.0 (2026-11-30)

First version.

- `SwmmBmi`: SWMM 5.2.4 (swmm-toolkit 0.17) under BMI 2.0, every value in SI.
- Rates and states for subcatchments, nodes, outfalls, storage units, gages and links.
- Volumes, three ways each (since the start, since a mark, over the last update): per subcatchment, node, outfall
  and storage unit, and SWMM's runoff and routing continuity terms. Also `continuity()`.
- Outfall concentrations, mass flow rates and loads, per pollutant.
- Node inflow and gage rain as inputs.
- `update_until` lands exactly on a time.
- Subcatchment washoff loads per pollutant (`subcatchment_water_<pollutant>__washoff_mass`), undoing swmm-toolkit
  0.17.0's double conversion of them.
- `last_update=False`, for stepping by `update()` as fast as SWMM alone.
- Models without links (no statistics in SWMM; the toolkit's calls for them crash) and without subcatchments run;
  grids with no objects get no variables.
- Tested on seven public models (EPA's examples, pyswmm's test models) and a winter campus with snow, RDII, an LID,
  a pump under a control rule and a count pollutant, as well as the campus in all six flow units.
- A tour with a figure (`examples/tour.py`), and a timing tool (`tools/time_large.py`).
- Tested on Linux, macOS and Windows in CI, with CSDMS's BMI conformance tests, and with the wheel installed on
  its own; a nightly run on the newest dependencies and the newest swmm-toolkit.
- Notes on SWMM behaviour the wrapper accounts for, findings on groundwater hooks, and a design note for nesting
  SWMM in Basin Ledger.
