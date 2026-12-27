# Changelog

## 0.7.0 (2026-12-27)

- New: `node_water~incoming~external__ramp_duration` (s, per node), the length of the routing step that followed a
  node's last set inflow. SWMM brings a set inflow in over that step, so over a time after the set it takes in the
  rate times the time less the change of rate times half the ramp. With it a coupler books what SWMM took of each
  inflow it set where SWMM's one external inflow total holds more: the `.inp`'s own `[INFLOWS]`, or several set
  inflows booked apart. NaN until a node's inflow is set and SWMM has stepped.
  - With a fixed routing step it is the step (shorter where a stride ends sooner), always offered; the stepping is
    as before.
  - With a variable step it is offered with `inflow_ramp` (the constructor or the TOML), on swmm-toolkit 0.17.0 on
    Linux and macOS: the first routing step after a set is taken alone and timed from SWMM's clock
    (`NewRoutingTime`), then the run strides on. The routing steps are the ones a single stride takes. SWMM's
    runoff clock ends with its routing clock at that `update_until`'s time (`TotalDuration` lowered for it), as with
    `added_water`: beside added water the run is the same to the bit; otherwise a runoff step that would have
    crossed that time ends there. Not offered with `[REPORT] AVERAGES YES`. Without `inflow_ramp` nothing changes.
  - Checked on the campus through its storms with Courant factors 0.75 and 0.1: SWMM's external inflow is the rates
    set less their changes times half the ramp to 1e-9, period by period (docs/swmm-notes.md, The step a set inflow
    ramps over).
- Notes: SWMM takes a node's external inflow under 1e-5 cfs as none, and reads an `[INFLOWS]` series one routing
  step late (docs/swmm-notes.md, How SWMM integrates).

## 0.6.0 (2026-12-22)

- Renamed: the variables are CSDMS Standard Names, the same ones the other Northline wrappers use for the same
  quantity. 120 of 139 names change, with no aliases; docs/standard-names.md lists each old and new name.
  - Totals are time integrals of a rate, with the window as a prefix: `..._water__time_integral_of_...` since the
    start, `since-mark_time_integral_of_` and `last-update_time_integral_of_` in place of the `_since_mark` and
    `_last_update` suffixes. `epaswmm_bmi.windowed(name, SINCE_MARK)` gives another window's name.
  - Inflow and outflow go on the object (`node_water~incoming__volume_flow_rate`,
    `drainage-system_water~incoming~rdii__...`), water put in is `~added`, `storage_water` is `storage-unit_water`,
    `drainage_system_water` is `drainage-system_water`, a gage's rain is
    `atmosphere_water__precipitation_leq-volume_flux`, and an aquifer's water table is
    `subcatchment_aquifer_sat-zone_top__elevation`.
- A count pollutant (#/L) is named by its units: `outfall_water_<pollutant>__number_concentration` (count m-3),
  `__number_flow_rate` (count s-1), and the time integrals of the number flow rates (count). Up to 0.5.0 it had the
  mass names with count units. Mass pollutants keep the mass names.

## 0.5.0 (2026-12-18)

- Water added on a subcatchment during the run, as rain is (`subcatchment_water__added_volume_flux`, m s-1 over the
  subcatchment; docs/swmm-notes.md, Water added on a subcatchment), on the subcatchments named by `added_water` (the
  constructor or the TOML), on swmm-toolkit 0.17.0 on Linux and macOS. Each gets a gage of its own in a copy of the
  .inp, its rain set to its own gage's rain plus the water; the run stops at every change of either, and SWMM's
  runoff clock stops with its routing clock (`TotalDuration` lowered for each piece), so a set applies from the time
  it is made. The water lands on the subcatchment's parts and LIDs as rain does: water set each hour gives the run a
  gage carrying it in its series gives, to 1e-9. It is booked apart (`subcatchment_water__added_volume*`,
  `land_surface_water__added_volume*`, `added_water` in `continuity()`'s land surface), and the precipitation stays
  the gages' rain. A model with air temperatures that doesn't ignore snowmelt is refused: the water would go through
  SWMM's snow split. Without `added_water` nothing changes.

## 0.4.0 (2026-12-09)

- SWMM's aquifers, read and set during the run (docs/swmm-notes.md, Aquifers), on swmm-toolkit 0.17.0 on Linux and
  macOS. Each subcatchment's water table (`subcatchment_aquifer_water_table__elevation`) and stored water
  (`subcatchment_aquifer_water__volume`). Its deep percolation and lateral outflow as volumes
  (`subcatchment_aquifer_water__{deep_percolation,lateral_outflow}_volume*`); the deep percolation sums to SWMM's
  groundwater total to 1e-12. The aquifers' continuity is in `continuity()`. A deep percolation is set as flux +
  leakance x (water table - head) (`subcatchment_aquifer_water__deep_percolation_volume_flux`,
  `subcatchment_aquifer_bottom__leakance`, `subcatchment_aquifer_bottom_water__hydraulic_head`), positive down or up,
  computed and booked by SWMM at each runoff step. An upward flux tapers to nothing 0.15 m below the surface [A],
  where SWMM's thin upper zone makes water. The hooks read SWMM's internal structs, checked against the API on every
  model opened. They aren't offered with another swmm-toolkit version, or on Windows.

## 0.3.0 (2026-12-03)

- A withdrawal from a storage unit (`storage_water__withdrawal_volume_flow_rate`, held to what the unit has above
  `storage_water__withdrawal_minimum_depth`; docs/swmm-notes.md, Withdrawals from a storage unit). While a unit
  withdraws the model steps a routing step at a time (a fixed step of whole seconds), each step's rate no more than the
  unit holds and nothing at its minimum depth, so no water is made. What it took is booked as SWMM moves it
  (`storage_water__withdrawal_volume*`, `drainage_system_water__withdrawal_volume*`) and taken out of the system's
  outflow, where SWMM books it, so the outflow stays what left through the outfalls and `continuity()` carries it as
  its own term. A unit can't have an inflow and a withdrawal at once.

## 0.2.1 (2026-12-02)

- With a variable routing step, a storage unit's own evaporation and seepage (`storage_water__*_volume`) are short of
  what left it, and `initialize` now warns. SWMM's unit statistics add each step's loss rate times that step; the
  unit's volume loses the mean of the last step's rate and this one's, as the system's terms book them. 0.2.0's notes
  called the unit's sum what left; a step-by-step rebuild shows the system's term is
  (`test_what_left_the_storage_units_is_the_systems_term`). With a fixed step they are equal.

## 0.2.0 (2026-12-02)

It refuses some calls 0.1.0 accepted: a negative inflow, a `get_value` array that isn't float64 of the
variable's size, and, on Windows, a path outside ASCII.

- A report starting after the run (`REPORT_START_DATE`) is moved to the run's start, with a warning. SWMM keeps node,
  outfall and storage statistics only from the report's start, so node lateral inflow and flooding volumes, storage
  losses and outfall loads were missing the days before it.
- A negative inflow set at a node is refused (`ValueError`, naming the variable), as negative rain already was.
  SWMM takes it from the node whether or not the node holds that water, so at a dry node it made water: −0.05 m3/s at
  a dry junction for 4 hours put the routing balance 460 m3 out.
- A model SWMM can't open or start raises a `RuntimeError` that carries the errors SWMM wrote to its report, with
  the line of the `.inp` at fault, rather than SWMM's error code alone ("ERROR 200: one or more errors in input
  file"). SWMM is closed first: a failed open used to keep the `.inp` and `.rpt` files open for the rest of the
  process.
- An error in `initialize` after SWMM has started (pollutant names that make the same variable name, units not
  read) ends and closes SWMM. It used to leave SWMM open, so the process refused every later model as "already
  open".
- The `.inp` is read with bytes that aren't UTF-8 kept as surrogate escapes, as swmm-toolkit returns object
  names. A pollutant named outside ASCII in a Latin-1 file failed to initialize ("concentration units not read"),
  and a node's coordinates weren't found.
- An instance initialized again, on another model, starts from that model's variables. It kept the first model's,
  so a pollutant variable from the first model was offered and failed when read.
- Indices to `set_value_at_indices` and `get_value_at_indices` are checked whole before any is used, and the error
  names the variable. Indices that aren't integers are refused (`TypeError`): a boolean mask was read as the
  indices 0 and 1. Indices outside the grid are refused (`IndexError`): one out of range used to raise swmm-toolkit's
  bare "Object index out of Bounds" after the indices before it had been set.
- Rain gages that name the same `TIMESERIES` are named in a warning at `initialize`. SWMM makes the later one a
  co-gage of the first, so rain set on the first through the API also falls on the later one until it is set
  itself.
- An `.inp`, report or output path longer than SWMM keeps (259 bytes, `MAXFNAME`) is refused at `initialize`.
  SWMM cut it, so the output file was written under another name.
- On Windows, a path with a character outside ASCII is refused at `initialize` unless the system code page is
  UTF-8. SWMM's `fopen` reads the path in the code page, so it opened another name (`ERROR 305: cannot open report
  file`).
- `update_until` after `update()` has left the clock off a whole second (a variable routing step) says why it can't
  land on the time asked and what does work. SWMM strides whole seconds from its clock and the toolkit has no call
  to end a step elsewhere, so it can't be made to land there.
- A TOML config is read as UTF-8, as TOML is. It was read in the platform's encoding, which on Windows is
  usually cp1252, so a path outside ASCII came out wrong.
- `get_value` and `get_value_at_indices` refuse a `dest` that isn't float64 (an integer one truncated the values)
  or doesn't hold exactly the values asked for (one value was spread over a larger `dest`).
- Before `initialize`, time, grid and variable calls and `set_value` raise "call initialize() first". They failed
  on a missing attribute, or named the variable as unknown. After `finalize` the model's metadata and last time can
  still be read.
- Notes: with a variable routing step, a storage unit's losses and the system's terms differ by several percent
  (seepage 3.3% apart in one campus, 7.4% in the test campus); the unit's sum is what left it. A test holds the
  test campus's gap.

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
