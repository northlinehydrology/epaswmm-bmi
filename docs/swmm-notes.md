# SWMM behaviour the wrapper accounts for

These notes cover SWMM 5.2.4 as built in swmm-toolkit 0.17.0 (the OpenWaterAnalytics solver, commit `ebbce38`).
Each item was found while building the wrapper, and the tests hold most of them.

## Units

SWMM computes internally in U.S. units (ft, s, ft3), whatever the model's FLOW_UNITS. It converts inputs when it
reads them and outputs when it reports, using the factors in `swmm5.c` (`Ucf`, `Qcf`), `consts.h` (`LperFT3`) and
`landuse.c` (`mcf`). Several of those factors are rounded:

| Factor | SWMM | Exact | Effect |
|---|---|---|---|
| m3 per ft3 (`Ucf[VOLUME]`, SI) | 0.02832 | 0.028316846592 | An SI model's m3 and hectare-metre figures in SWMM's report are 0.011% above the internal volume |
| cms per cfs (`Qcf[CMS]`) | 0.02832 | 0.028316846592 | A flow given in CMS enters SWMM 0.011% low (0.002 cms is held as 0.0019998 m3/s) |
| L/s per cfs (`Qcf[LPS]`), litres per ft3 (`LperFT3`) | 28.317 | 28.316846592 | 5.4 parts per million |
| MLD per cfs (`Qcf[MLD]`) | 2.4466 | 2.4465755 | 10 parts per million |
| acres per ft2 (`Ucf[LANDAREA]`, U.S.) | 2.2956e-5 | 2.2956841e-5 | A U.S. model's areas are 0.0037% larger inside SWMM than the acres given |
| lb per mg (`Ucf[MASS]`, U.S.) | 2.203e-6 | 2.2046226e-6 | Pollutant loads in a U.S. model's report, in pounds, are 0.074% low |

The wrapper takes the internal value as the true one: it undoes SWMM's factor and converts to SI with exact
factors (`units.py`). So:

- A U.S. and an SI version of the same model agree to about 1e-4 in the wrapper. They aren't quite the same model,
  because SWMM read their inputs with different rounding (`test_cross_unit_agreement`).
- A volume or load the wrapper reports can differ from SWMM's report by the amounts in the table. The tests compare
  against the report with SWMM's own factors where the report used them.
- A value set through the wrapper reaches SWMM exactly: 0.01 m3/s set at a node is the same water in all six flow
  units (`test_set_inflow_is_the_same_water_in_every_unit`).

## What the toolkit's totals are in

The toolkit's getters convert differently, and some don't convert at all:

- `system_get_routing_totals()`:
  - inflows, outflows and losses are in ft3 (U.S.) or m3 (SI);
  - `initStorage`, `finalStorage` and `reacted` are copied unconverted, in ft3, for every model.
- `system_get_runoff_totals()`: every term is a depth (in or mm) over the total subcatchment area.
- `subcatch_get_stats()`:
  - `precip` is a depth;
  - `runon`, `evap`, `infil` and `runoff` are volumes.
- `node_get_total_inflow()` starts from the node's initial volume (`massbal.c`, `NodeInflow[j] = Node[j].newVolume`).
  The wrapper subtracts the value at the start.
- `outfall_get_stats().totalLoad` is in lb or kg (pounds by SWMM's rounded factor). For a count pollutant it is the
  log10 of the internal value.
- Calling `system_get_routing_totals()` or `system_get_runoff_totals()` during a run also recomputes SWMM's
  continuity error and final storage. That is harmless: SWMM computes both again at the end.

- `subcatch_get_pollutant(TOTAL_LOAD)` is converted twice, a bug in swmm-toolkit 0.17.0. SWMM keeps a
  subcatchment's washoff load already in lb or kg (`surfqual.c`: concentration times volume times `mcf`), and its
  washoff table prints that. The toolkit multiplies it by `LperFT3 * mcf` again (`toolkit.c`, `SM_SUBCTOTALLOAD`),
  about 3.5e4 times too large in an SI model and 3.6e5 in a U.S. one. The wrapper divides that back out
  (`Units.subcatchment_load`) and checks the result against the washoff table (`test_washoff_against_report`).
- **Count pollutants (#/L).** SWMM returns loads as log10 through its `LOG10` macro, which leaves 0 as 0. So a load
  read back as 0 is taken as no load. A load of exactly one count would read the same.

There is no toolkit call for the quality routing totals or for the groundwater totals (see `groundwater-hooks.md`).
There is none for a pollutant's units or for map coordinates either; the wrapper reads those two from the `.inp`.

## How SWMM integrates

- **Drainage system volumes** (routing totals, node inflow volumes, outfall volumes) are trapezoids over each
  routing step. `routing_execute` calls `massbal_updateRoutingTotals` for half a step with the previous step's rates
  and again for half a step with the new ones (`test_drainage_volumes_split_exactly_at_midnight`).
- **Outfall loads** are rectangles: `inflow * concentration * step`, with both values from the end of the step
  (`stats_updateNodeStats`). So an outfall's load over a day, divided by its volume, is close to but not exactly a
  flow-weighted mean concentration (`test_loads_are_concentration_times_flow_integrated`).
- **An inflow set at a node** ramps in over the next routing step, as a trapezoid from the old rate. A day's volume
  differs from the rate times the day by half a step times the change. The change comes back when the rate changes
  again, so the run's total is exact (`test_inflow_holds_until_set_again`). A ledger books what SWMM took, read back
  from `drainage-system_water~incoming~external__since-mark_time_integral_of_volume_flow_rate`. The half-step difference is water in transit.
  That total holds the `.inp`'s own `[INFLOWS]` too, in one sum; what SWMM took of each inflow set is told apart by
  the ramp's length (The step a set inflow ramps over, below).
- **An `[INFLOWS]` time series** is read at each routing step's start and taken as the inflow at its end
  (`routing_execute` takes `currentDate` from `NewRoutingTime` before the clock moves), so the series is booked one routing step late:
  a step up at midnight enters over the day's first step. A constant rate is exact.
- **A node's external inflow under 1e-5 cfs** (`FLOW_TOL`; 2.83e-7 m3/s, 0.024 m3 a day) is taken as none
  (`addExternalInflows`: the `.inp`'s inflow and the set one are added first). A coupler holds such water back and
  sets it once it adds up to more (`test_an_inflow_under_swmms_tolerance_enters_nothing`).

- **A negative inflow set at a node** is taken from the node whether or not the node holds that water. At a dry node
  the water taken doesn't exist. In the test campus, −0.05 m3/s at the dry junction J3 for the first 4 hours gave the
  node −719 m3 of lateral inflow, the system 0 m3 of external inflow, and a routing balance 460 m3 short (SWMM's
  error −100%). The wrapper refuses negative inflow (`test_negative_inflow_is_refused`).

## Withdrawals from a storage unit (Dec 2, 2026)

A negative inflow is taken from a node whether or not the node holds the water (above), so the wrapper refuses one
on `node_water~incoming~external__volume_flow_rate`. A withdrawal from a storage unit is its own input
(`storage-unit_water__withdrawal_volume_flow_rate`, with `storage-unit_water__withdrawal_threshold_depth`), taken step by step:

- **Held to what the unit has.** While any unit withdraws, the wrapper steps one routing step at a time. Before each
  step it reads the unit's depth and volume. Above the minimum depth the rate is what was asked, held to the volume less
  the last rate's half step still to come, leaving its own half step in the unit (V/dt - q_last/2); at or below it,
  nothing. A first cap of V/dt alone let a unit asked far more than it held give 7.5 m3 from 5 (the ramp out of the
  capped rate took water that wasn't there); found in the 0.3.0 hardening pass, it now gives 5.0000 m3 of the
  4.9994 SWMM holds, within SWMM's own routing error (1e-4). It sets that rate as the node's negative lateral flow.
  A unit stops
  at its minimum, short by at most one step's water: in a 100 m2 tank at 0.001 m3/s and 15 s steps, 0.00015 m. A
  minimum above zero keeps the unit off dry, where SWMM would make the water. A unit with nothing to give gives
  nothing, and the balance closes to the digit.
- **What SWMM does with it.** SWMM moves a storage unit's volume by the mean of the last step's net flow and this
  one's times the step, so a rate's first step takes half of it and its last step after it ends the other half. It
  books the water as the system's outflow (massbal.c), though nothing left through an outfall. The wrapper books what
  it set the same way and finds SWMM's outflow larger by exactly that, to 1e-9 m3 over 80 m3. So it takes the
  withdrawals out of `drainage-system_water~outgoing__time_integral_of_volume_flow_rate`, which stays what left through the outfalls, and books
  them as `storage-unit_water__time_integral_of_withdrawal_volume_flow_rate` and `drainage-system_water__time_integral_of_withdrawal_volume_flow_rate`, and as `withdrawal`
  among the routing terms of `continuity()`.
- **The balance.** In the tank, the volume lost was 80.001 m3 against 80.010 taken: SWMM's own routing error,
  1e-4 of the water, the same as any flow out of a unit. With a weir draining the tank too, the routing balance is off
  by SWMM's error on the weir, 0.93 m3 with the withdrawal and without it (`tests/test_withdrawal.py`).
- **Limits.** A fixed routing step of whole seconds (the steps must land where the wrapper books them). Storage units
  only: a junction holds almost no water, so a withdrawal from it would be a withdrawal from what passes. A unit
  can't have an inflow and a withdrawal set at once, since SWMM books a node's lateral flow net. Stepping a step at a
  time costs Python's call per step: the test campus's 60 days took 3.2 s withdrawing against 1.3 s without.

## Aquifers (Dec 9, 2026)

SWMM's aquifers have no getter or setter in swmm-toolkit 0.17.0 (docs/groundwater-hooks.md). Its `libswmm5` exports
SWMM's internal functions and globals, so `groundwater.py` reads them with ctypes, on copies of SWMM 5.2.4's
`TSubcatch`, `TGroundwater` and `TGwaterTotals` (`objects.h` at OWA commit `ebbce38`).

- **Guarded.** The hooks load only with swmm-toolkit 0.17.0. On each model opened, every subcatchment's name and area
  read through the structs must equal the API's, and every aquifer's water table must equal SWMM's own
  `gwater_getState`, or the model doesn't open. Windows' `swmm5.dll` exports only the API, so there the aquifer
  variables aren't offered.
- **What is read.** The water table and stored water (`gwater_getState`, `gwater_getVolume`). Each aquifer's own
  cumulative deep percolation and lateral outflow (`TGroundwater.stats`, depths over the subcatchment), times its
  area. The deep percolation sums to SWMM's `GwaterTotals.lowerPerc` to 1e-12, since SWMM adds the same product to
  both. The lateral outflow per subcatchment is SWMM's new flow times each runoff step. The system's total is the
  mean of the step's old and new flow, so the two differ by the change in flow over half a step. On the test campus
  that was 0.2%.
- **What is set.** The deep percolation, as SWMM's own `DEEP` expression (the `[GWF]` section), rewritten with
  `gwater_readFlowExpression` whenever an input changes: flux + leakance x (HGW + bottom - head), in the model's user
  units. SWMM evaluates it inside its integration of the two zones, so the flux follows the water table within a
  step, caps a downward flux at what the lower zone holds, and books what flowed. A value set at midnight takes effect
  from the next runoff step. SWMM already computed the step under way, so the first day after a change books a little
  of the old flux (0.2% on the test campus, with 15-minute dry steps). Pass on what was booked, not what was set.
- **Upward, near the surface.** SWMM's lower zone rises by the net inflow over the upper zone's moisture deficit.
  Once the water table is millimetres from the surface, evaporation from the upper zone drives its moisture below the
  wilting point, which SWMM resets, and water is made. On the test lawn, a head 5 m above the surface at a leakance of
  1e-6 s-1 filled it to the surface and made 4,244 m3, 15% of the exchange (SWMM's groundwater error, -2.4%). So the
  upward flux tapers to nothing between 0.30 and 0.15 m below the surface [A]. Water made, over six days:

  | Leakance (s-1) | Head (m) | Exchange (m3, up) | Made (m3) | Share | SWMM's groundwater error |
  |---|---|---|---|---|---|
  | 1e-7 | 105 | 14,216 | 4 | 0.03% | -0.002% |
  | 1e-6 | 105 | 31,916 | 130 | 0.4% | -0.07% |
  | 1e-5 | 150 | 23,401 | 9,193 | 39% | -5.3% |

  At 1e-5 s-1 the flux is about 4e-4 m s-1 (35 m a day). The fill overshoots the taper on the first day and makes
  the water then. After that the aquifer holds steady and makes nothing. A coupling with leakances that high needs a
  shorter exchange than a day, or a thicker upper zone. The aquifers' residual in `continuity()` shows what was made.

## Water added on a subcatchment (Dec 16, 2026)

Asked by Basin Ledger (its docs/requests.md, epaswmm-bmi 1): water from a town's lawn watering, known only during
the run, put on a subcatchment as rain is. Measured on the campus with 3 mm an hour on LAWN from 04:00 to 08:00,
0.4.0's inputs didn't do it exactly. The gage's rain set through the API applies from SWMM's next runoff step, and
the runoff clock had run 9 minutes past 04:00, so the first hour put 82.9 of its 97.5 m3 on the land. An outfall
routed onto LAWN put 678 of 720 m3 on it as runon, and SWMM booked the rest as its own continuity error.

`subcatchment_water~added__volume_flux` (m s-1 over the subcatchment) does it exactly, on the subcatchments named by
`added_water` (`added.py`):

- **A gage of its own.** SWMM reads a subcatchment's rain from its gage inside `subcatch_getRunoff`, which nothing
  outside the solver reaches. So SWMM opens a copy of the .inp, written beside it (SWMM reads the files an .inp names
  from its folder) and deleted at `finalize`, with one more gage per such subcatchment (`_BMIADD<k>`, after the
  model's gages, so theirs keep their indices; its zero series dated 1900, so its own dates never cut a runoff step).
  Before the first step each subcatchment is pointed at its gage (`Subcatch[j].gage`, through the struct copy the
  aquifer hooks use). Those gages aren't on the gage grid.
- **Its rain.** At each stop the wrapper brings every gage to that time as `runoff_execute` will (`gage_setState`,
  in order, for co-gages), reads the subcatchment's own gage's rain, and sets its gage to that rain plus the water,
  through swmm-toolkit's API. So the subcatchment's rain is its gage's and the water, on its parts and its LIDs, held
  in depression storage, infiltrated, evaporated and run off by SWMM as rain.
- **Stops.** The wrapper steps SWMM in pieces, each ending at the next time asked or at the next change of a watered
  subcatchment's own gage (`gage_getNextRainDate`), whichever is sooner. For each piece it lowers `TotalDuration` to
  the piece's end, so `runoff_execute` ends its step there (it cuts a step at the run's end) and the runoff clock
  stops with the routing clock. A value set is then the water from that time, with nothing computed past it.
- **Booking.** Over a piece the water and the gage's rain are constant, so the water is its rate times the
  subcatchment's area (SWMM's) and the piece: `subcatchment_water~added__time_integral_of_volume_flow_rate` and
  `land_surface_water~added__time_integral_of_volume_flow_rate` (with its `since-mark_` and `last-update_` windows). SWMM books it as its rain, so the
  wrapper takes it out of `subcatchment_water__time_integral_of_precipitation_leq-volume_flow_rate` and of the land surface's precipitation (and the
  rate's), which stay the gages' rain alone, and gives it its own term in `continuity()` (`added_water`). SWMM's own
  error percentage counts it as rain, as it should.
- **Restarts.** The run is deterministic: the same sets at the same times give the same run to the byte, so a
  coupling that replays its sets from the start replays the water.

Checked (tests/test_added_water.py): water set each hour on LAWN gives every subcatchment's precipitation,
evaporation, infiltration and runoff, and both outfalls, as a gage of its own carrying its series plus the water
does, to 1e-9 (CMS and CFS); on the winter campus's lawn with bioretention cells too. 3 mm an hour from 04:07 to
07:53, set by `update()` and `update_until`, put exactly the rate times the area and the time on; the precipitation
is the same depth on every subcatchment.

**The cost.** The runoff clock stops at every time the run is stepped to, which SWMM alone doesn't do: a runoff step
crossing it is cut there. With no water at all the run is then a slightly different run of the same model: on the
campus, 20 days stepped hourly or daily, one outfall's volume differed by 3.3e-5 and the infiltration not at all. On
the winter campus the runoff steps land on the hours, and the runs were the same to the byte. Without `added_water`
nothing changes.

**Not built.**

- **Snow.** The water goes through its gage, so SWMM's snow split takes it too: below the dividing temperature it
  would fall as snow, scaled by the gage's snow catch factor. A model with air temperatures that doesn't ignore
  snowmelt is refused. Adding the water after the split needs a hook inside `getNetPrecip` (`subcatch.c`), a
  change to the solver.
- **`IGNORE_RAINFALL YES`** sets every gage's rain to 0, the water's gages too, and is refused.
- **Windows and other swmm-toolkit versions,** as for the aquifers.

## The step a set inflow ramps over (Dec 25, 2026)

Asked by Basin Ledger for a site whose `.inp` has `[INFLOWS]` of its own and takes other water at its nodes: SWMM
books both in one total (`massbal`'s external inflow), so what it took of the water set has to be computed, and with
a variable routing step that needs the length of one step.

- **What SWMM takes.** A rate set at a node before a step of length h is the node's inflow at that step's end, and
  SWMM books the mean of the step's old and new rates. Over a time T after the set it takes in
  `q1 * T - (q1 - q0) * h / 2`. `node_water~incoming~external__ramp_duration` is h, per node: the routing step that
  followed its last set.
- **A fixed step.** h is `ROUTING_STEP`, or the stride's length where an `update_until` (or a piece of added water,
  or the run) ends sooner. Nothing is measured and the stepping doesn't change.
- **A variable step.** SWMM picks each step from the flow at its start (`dynwave_getRoutingStep`), inside
  `swmm_stride`, and swmm-toolkit reports none of them. With `inflow_ramp` the wrapper takes the first step after a
  set with `swmm_step` and reads `NewRoutingTime` before and after (whole milliseconds, as SWMM floors a variable
  step). The rest of the way goes by `swmm_stride`.
- **The same steps.** `swmm_stride` is a loop of `swmm_step` under a routing duration of its own
  (`RoutingDuration`, not exported), which it sets from `TotalDuration` and the stride's seconds as it starts, and
  back to `TotalDuration` as it ends. So before the step alone the wrapper lowers `TotalDuration` to the target and
  strides 0 seconds, which runs no step (`NewRoutingTime` is not below the duration) and leaves `RoutingDuration`
  at the target; a stride shorter than `ROUTING_STEP` caps `RouteStep` at its whole seconds, and the wrapper does
  the same for its step. After the last stride it puts `TotalDuration` back and strides 0 seconds again, so
  `update()` still steps. The steps are then the ones a single stride takes
  (`test_timing_the_step_is_the_same_run`: every output the same to the bit).
- **What changes.** The rest strides from a time that isn't whole seconds, and only `TotalDuration` ends a stride
  there. `runoff_execute` cuts its step at `TotalDuration` too, so a runoff step that would have crossed the target
  ends on it (Two clocks). Beside added water every piece already ends that way, and the run is the same to the
  bit (`test_beside_added_water`). Otherwise it is a slightly different run of the same model, as a cut routing
  step is; over the test campus's three days each outfall's volume agrees to 1e-6.
- **The stride of 0 seconds** calls `saveResults` once more. With point results that saves nothing (the reporting
  time has passed the clock). With `[REPORT] AVERAGES YES` it would add the current state to the averages a second
  time, so the ramp isn't offered there, with a warning.
- **Checked** against SWMM's external inflow on the campus through its storms, with a Courant factor of 0.75 and of
  0.1: period by period the rates set less their changes times half the ramp are SWMM's total to 1e-9, where the
  routing step in the ramp's place is off by more than 1e-4 m3 (`test_variable_step_what_swmm_took`).
- **Not timed:** a variable step without `inflow_ramp` (the variable isn't offered), and on Windows or another
  swmm-toolkit version, as for the aquifers. A withdrawal needs a fixed step, so its step is the ramp.

## Per-object totals against the system's

The objects' volumes add up to the system's terms, with these exceptions. Each is SWMM's own bookkeeping, held by
`tests/test_models.py`:

- **Runoff and LIDs.** A subcatchment's runoff total (`subcatch_get_stats().runoff`) includes its LIDs'
  underdrain flow, wherever the drain goes. The system's runoff total books that water apart, as "LID Drainage". So
  the subcatchments' runoff sums to the system's runoff plus its LID drainage.
- **Flooding.** A node's flooded volume (`NodeStats.volFlooded`) is summed as overflow times step, at each step's
  end. The system's flooding loss is a trapezoid. Over a run they agree to a few parts per million. With street
  inlets, flooded water re-enters the system, so the nodes count flooding the system never loses.
- **Storage losses.** SWMM computes a storage unit's evaporation and seepage rates, L, once per routing step
  (node.c, `storage_getLosses`), and three things integrate them:
  - the unit's own statistics (`StorageStats`, what `storage-unit_water__time_integral_of_*_volume_flow_rate` reads) add L[k] dt[k], each step's
    rate times that step;
  - the unit's volume, under dynamic wave, changes by the mean of the last step's net inflow and this one's, losses
    included (dynwave.c, `dV = 0.5 * (oldNetInflow + newNetInflow) * dt`), so it loses 0.5 (L[k-1] + L[k]) dt[k];
  - the system's terms book each step's rate half over that step and half over the next (routing.c,
    `massbal_updateRoutingTotals(routingStep/2.)` at both ends of `routing_execute`), which sums to the same as the
    volume's, step for step.

  With a fixed step all three are equal. With a variable step the unit's own sum is not what left: in the test
  campus with `VARIABLE_STEP 0.75`, the pond's seepage was 69.8 m3 by its own sum and 75.4 m3 by the system's term,
  7.4% apart, and its evaporation 0.013% apart; in Basin Ledger's synthetic campus 59.2 and 61.2 m3, 3.3% apart.
  Rebuilding the volume's loss step by step gives the system's term to 1e-9
  (`test_what_left_the_storage_units_is_the_systems_term`), and with the system's terms the routing balance is off
  only SWMM's own error (−1.2 m3 over the run), against +4.3 m3 with the unit's sum in its place.
  `test_storage_losses_against_the_system` pins the gap. The system's terms are what left; they also hold conduits'
  evaporation (open channels) and seepage (`[LOSSES]`), so they can't be split back into units. swmm-toolkit shows no
  single step inside `swmm_stride`, so the wrapper can't rebuild a unit's loss under `update_until`: with a variable
  step a unit's own losses are short, and `initialize` warns. Where they matter (a pond's seepage to an aquifer
  model), route with a fixed step.
- **Outflow.** The outfalls' volumes sum to no more than the system's outflow. SWMM also counts water leaving at a
  node with nowhere to send it.

For a ledger: book a node's or a unit's share from these, and the system's total from the continuity terms.

## Models SWMM doesn't keep statistics for

- **Before the report starts.** SWMM keeps node, outfall and storage statistics only from `REPORT_START_DATE` and
  `REPORT_START_TIME` (`stats_updateFlowStats` returns before then). A report starting after the run would leave the
  days before it out of node lateral inflow and flooding volumes, storage losses and outfall loads (in the test campus
  with the report a day late, the first day's flooding read as zero). The wrapper moves the report's start to the run's
  before SWMM starts, with a warning; SWMM's report and output file then cover the whole run.

- **No links.** SWMM allocates node, outfall and storage statistics only when a model has links (`stats.c`,
  `stats_open`), and updates them only then (`routing.c`). Without links, swmm-toolkit 0.17.0's `node_get_stats`,
  `storage_get_stats` and `outfall_get_stats` read unallocated memory and crash the process (a segmentation fault;
  EPA's Example 2 has no links). The wrapper doesn't call them in such a model, and leaves out the variables built on
  them, with a warning: node lateral inflow and flooding volumes, storage losses, and outfall loads. Outfall volumes
  still come from SWMM's mass balance, which is kept.
- **No subcatchments.** The runoff totals are depths over the total subcatchment area, 0/0 with none. The wrapper
  gives zeros. SWMM's report has no runoff table then.
- **Empty grids.** A grid with no objects (no subcatchments, storage units or gages) gets no variables, since BMI
  has no zero-length variable. bmi-tester checks it.

## SWMM's continuity error

SWMM computes its error as 100 × (1 − outflow / inflow), except that an imbalance under 1 ft3 is reported as
`TINY` (1e-6 %) (`massbal_getRunoffError`, `massbal_getFlowError`). The wrapper's `continuity()` passes SWMM's
figure on as it is; its residual is the actual imbalance.

## Two clocks

SWMM computes runoff ahead of routing. Before each routing step, `execRouting` runs runoff steps until the runoff
clock reaches or passes the routing step's end. Routing then interpolates the runoff. So:

- **Drainage system volumes** are on the routing clock. `update_until` cuts SWMM's last routing step so the step
  ends on the target time, and they split exactly there.
- **Subcatchment and land surface volumes** (precipitation, infiltration, evaporation, runoff) are on the runoff
  clock. At a day's end they include runoff computed up to the runoff clock, which can lead midnight by up to one
  runoff step (WET_STEP while wet, DRY_STEP while dry). Nothing is lost; the lead moves into the next day.
- **When the two clocks agree.** If WET_STEP and DRY_STEP divide a day, and rain and evaporation change on times
  those steps land on, runoff steps land on midnight and the two clocks agree there
  (`test_runoff_clock_leads_by_at_most_one_runoff_step`). SWMM also cuts a runoff step at the next rain or
  evaporation change (`runoff_getTimeStep`), which can move it off that grid.
- **Reading the runoff clock.** swmm-toolkit has no call for it. The library exports `NewRunoffTime`, so a check by
  ctypes is possible.

## Stepping

- **Landing on a time.** `swmm_stride(n)` sets the routing duration to now + n seconds, which cuts the last routing
  step to land there. `update_until` uses it, so a ledger day ends on a step's end whatever the routing step.
- **Same run or not.** With a fixed routing step that divides the interval, the run is the same as one stepped
  without strides: `test_step_by_step_equals_by_day_when_the_step_divides_the_day` checks it bit for bit. With a
  variable step, or a step that doesn't divide the day, the cut steps make it a slightly different run of the same
  model. SWMM's continuity holds either way.
- **Whole seconds.** `swmm_stride` takes them, so `update_until` does too. They are counted from SWMM's clock, so
  once `update()` has left the clock off a whole second (a variable routing step, or a fixed one that isn't whole
  seconds), no stride lands on a whole second again, and swmm-toolkit has no call to end a step anywhere else.
  `update_until` then refuses a target that isn't a whole number of seconds away and says why
  (`test_update_until_after_update_off_whole_seconds`). A coupling that needs midnights steps by `update_until`
  throughout.

## A bug in SWMM 5.2.4: seepage from FUNCTIONAL and shaped storage units in SI models

The bug is in `exfil_initState` (`exfil.c`, lines 135 and 147 in both the EPA and OWA sources):

- **The cause.** It sets a storage unit's bottom area for seepage to `Storage[k].a0` for FUNCTIONAL, CYLINDRICAL,
  CONICAL and PYRAMIDAL shapes. `a0` is still in user units there (ft2 or m2); `storage_getSurfArea` converts it only
  when it uses it. The TABULAR branch converts its bottom area (`/= UCF(LENGTH) * UCF(LENGTH)`).
- **What it does.** In an SI model, a FUNCTIONAL unit seeps through a bottom 10.76 times too small, and through banks
  correspondingly larger. In the test campus, it changed the pond's seepage by 6% between the CMS and CFS versions of
  the same model.
- **Workarounds.** U.S. units, or a TABULAR storage curve, avoid it.
- **Status.** Not yet reported upstream.

## Practicalities

- **One model per process.** swmm-toolkit keeps the model in global memory, so the wrapper refuses a second model
  while one is open. pyswmm has the same limit. Several SWMM sites run in several processes.
- **Long paths.** SWMM keeps a file's path to 259 bytes (`MAXFNAME`, `consts.h`) and cuts a longer one. With the
  output file's path at 260 bytes, SWMM wrote `m.ou` in the same folder rather than `m.out`. The wrapper refuses an
  input, report or output path past 259 bytes at `initialize` (`test_paths_longer_than_swmm_keeps_are_refused`).
- **Names outside ASCII.** SWMM reads an `.inp` as bytes. swmm-toolkit hands back object names decoded as UTF-8,
  with any bytes that aren't UTF-8 kept as surrogate escapes: `MES_é` in a Latin-1 file comes back as
  `'MES_\udce9'`. The wrapper reads the `.inp` the same way, so the names it takes from the file (pollutant units,
  coordinates) match the toolkit's. To look up such an object, use the name as `object_ids()` gives it.
- **Rain set through the API.** It switches the gage to API rain (`RAIN_API`) for the rest of the run; the gage's
  own series is no longer read. A value set holds until set again.
- **Gages that share a time series.** SWMM makes a gage that names the same `TIMESERIES` as an earlier gage its
  co-gage (`gage.c`, `gage_validate`; names match without case): the series is read once, for the first gage, and
  the later one takes the first's rain. That holds for rain set through the API too: rain set on the first gage
  falls on both, until the later gage is set itself (`test_gages_sharing_a_series_are_named`). swmm-toolkit can't
  undo it, so the wrapper warns at `initialize`, naming the gages. Giving each gage its own series sets them apart.
- **macOS after a reinstall.** If Python is killed on import after swmm-toolkit is reinstalled, ad-hoc sign its
  bundled libraries:

  ```bash
  for f in .venv/lib/python3.*/site-packages/swmm/toolkit/*.{so,dylib}; do codesign --force -s - "$f"; done
  ```

- **Quality continuity.** SWMM's own quality routing continuity can be off by a few percent; the test campus's TSS
  was −2.4% in SWMM's report. The wrapper passes on the loads SWMM booked at the outfalls. It doesn't correct
  SWMM's balance.
