# Changelog

## 0.1.0 (unreleased)

First version.

- `SwmmBmi`: SWMM 5.2.4 (swmm-toolkit 0.17) under BMI 2.0, every value in SI.
- Rates and states for subcatchments, nodes, outfalls, storage units, gages and links.
- Volumes, three ways each (since the start, since a mark, over the last update): per subcatchment, node, outfall
  and storage unit, and SWMM's runoff and routing continuity terms. Also `continuity()`.
- Outfall concentrations, mass flow rates and loads, per pollutant.
- Node inflow and gage rain as inputs.
- `update_until` lands exactly on a time.
- Tested on Linux, macOS and Windows in CI, with CSDMS's BMI conformance tests, and with the wheel installed on
  its own; a nightly run on the newest dependencies and the newest swmm-toolkit.
- Notes on SWMM behaviour the wrapper accounts for, findings on groundwater hooks, and a design note for nesting
  SWMM in Basin Ledger.
