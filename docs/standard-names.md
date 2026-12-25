# Standard names

Every variable name is a [CSDMS Standard Name](https://csdms.colorado.edu/wiki/CSDMS_Standard_Names): an object
part, two underscores, a quantity part (`node_water__depth`). The CSDMS registry
([csdms/standard_names_registry](https://github.com/csdms/standard_names_registry)) was last changed on 2016-08-03,
and has few names for urban drainage. So most names here are new, built by its rules rather than taken from the
list. The registry's `names.txt` at that commit is pinned in `tests/data/csdms_names.txt`.

Since 0.6.0 the names are the ones the other Northline wrappers (swatplus-bmi, hecras-bmi, hechms-bmi) use for the
same quantity, so a coupler can join them by name. The conventions:

- A total is a time integral of a rate (`time_integral_of_` on the quantity), and the rate follows the total's
  dimension: a volume integrates a `volume_flow_rate`, a mass a `mass_flow_rate`, a count a `number_flow_rate`.
- The window is a prefix on that: `time_integral_of_` alone is since the run's start,
  `since-mark_time_integral_of_` since the last `mark()`, and `last-update_time_integral_of_` over the last
  `update()` or `update_until()`. `epaswmm_bmi.windowed(name, SINCE_MARK)` turns a since-start name into another
  window's.
- Direction goes on the object: `node_water~incoming`, `node_water~outgoing`, a kind after a second `~`
  (`node_water~incoming~lateral`, `drainage-system_water~incoming~rdii`). Water put in from outside the model is
  `~added`.
- An object of more than one word is hyphenated (`storage-unit`, `drainage-system`). SWMM's own abbreviations `rdii`
  and `lid` stay.
- A gage's rain is the registry's `atmosphere_water__precipitation_leq-volume_flux`, as in the other wrappers. A
  water table is the registry's `sat-zone_top`.

`tests/test_standard_names.py` holds this table to the wrapper: every name passes the CSDMS grammar, the table lists
exactly the names the BMI returns (on the test campus, and on the campus in winter for a count pollutant), and each
row's status matches the pinned registry.

The columns:

- **in/out**: `in` is an input, which can also be read; `out` is an output only.
- **status**: `registry` if the name is on the pinned registry, `new` if it is built by the rules.
- **closest registry name**: for a new name, the registry name nearest in meaning, where one is close. It may differ
  in object, units or integration, so it is a pointer, not an equivalent.
- **model variable**: what the value is read from or written to. Calls are swmm-toolkit's solver API (`S.*` in
  `bmi.py`). `TGroundwater` and `gwater_*` are SWMM's internals, reached by `groundwater.py`. "wrapper" means the
  wrapper keeps the value itself.

`<pollutant>` stands for each pollutant's name in lower case, with any run of other characters made a hyphen
(`TSS` becomes `tss`). Pollutant names come from the model, so these are never on the registry.

A pollutant's quantity follows its units in the `.inp`. A pollutant in MG/L or UG/L is a mass:
`mass_concentration` (kg m-3), `mass_flow_rate` (kg s-1) and its totals (kg). A count pollutant in #/L (bacteria,
say) is a number of organisms: `number_concentration` (count m-3), `number_flow_rate` (count s-1) and its totals
(count). The table lists both forms of each; a model gives one or the other for each pollutant, so a model with TSS
in MG/L and E. coli in #/L has `outfall_water_tss__mass_concentration` and
`outfall_water_ecoli__number_concentration`. Up to 0.5.0 a count pollutant had the mass names with count units.

Some variables are offered only in some models (README, Variables): the aquifer variables where the model has
`[GROUNDWATER]` and the hooks load (not on Windows); the added water with `added_water`; a set inflow's ramp with a
fixed routing step, or with `inflow_ramp` (not on Windows with a variable step); node lateral inflow and
flooding totals, storage losses and outfall loads only in a model with links; the `last-update_` totals unless
`last_update=False`; nothing on a grid with no objects.

There are 148 names: 1 on the registry, 147 new.

| BMI name | in/out | units | status | closest registry name | model variable | meaning |
|---|---|---|---|---|---|---|
| `subcatchment__area` | out | m2 | new | `basin__area` | `subcatch_get_parameter(AREA)` | The subcatchment's area. |
| `subcatchment_water__precipitation_leq-volume_flux` | out | m s-1 | new | `atmosphere_water__precipitation_leq-volume_flux` | `subcatch_get_result(RAIN)` | Rain and snow (as liquid water) falling on the subcatchment, from its gage. Water added with `added_water` is not in it. |
| `subcatchment_water~added__volume_flux` | in | m s-1 | new |  | wrapper: rain of a gage of the subcatchment's own in a copy of the `.inp`, set with `raingage_set_precipitation` (`added.py`) | Water put on the subcatchment as rain is, per unit area, on top of its gage's rain. Only on subcatchments opened by `added_water`. |
| `subcatchment_water__evaporation_volume_flux` | out | m s-1 | new | `land_surface_water__evaporation_volume_flux` | `subcatch_get_result(EVAPORATION)` | Evaporation from the subcatchment's surface. |
| `subcatchment_water__infiltration_volume_flux` | out | m s-1 | new | `soil_surface_water__infiltration_volume_flux` | `subcatch_get_result(INFILTRATION)` | Infiltration into the subcatchment's soil. |
| `subcatchment_water__runon_volume_flow_rate` | out | m3 s-1 | new |  | `subcatch_get_result(RUNON)` | Runon onto the subcatchment from other subcatchments (and outfalls routed onto it). |
| `subcatchment_water__runoff_volume_flow_rate` | out | m3 s-1 | new | `land_surface_water__runoff_volume_flux` | `subcatch_get_result(RUNOFF)` | Runoff leaving the subcatchment. |
| `subcatchment_aquifer_sat-zone_top__elevation` | out | m | new | `soil_water_sat-zone_top_surface__elevation` | `gwater_getState`, water table elevation | Elevation of the water table in the subcatchment's aquifer. NaN where the subcatchment has no aquifer. |
| `subcatchment_aquifer_water__volume` | out | m3 | new |  | `gwater_getVolume` times the subcatchment's area | Water held in the subcatchment's aquifer, upper and lower zones. |
| `subcatchment_aquifer_water__deep_percolation_volume_flux` | in | m s-1 | new |  | `[GWF]` `DEEP` expression, rewritten with `gwater_readFlowExpression` | Set part of the aquifer's deep percolation, positive down. The deep flux is this plus leakance times (water table minus the head below). |
| `subcatchment_aquifer_bottom__leakance` | in | s-1 | new |  | `[GWF]` `DEEP` expression, rewritten with `gwater_readFlowExpression` | Leakance of the aquifer's bottom: deep flux per metre of head difference across it. |
| `subcatchment_aquifer_bottom_water__hydraulic_head` | in | m | new |  | `[GWF]` `DEEP` expression, rewritten with `gwater_readFlowExpression` | Hydraulic head of the water below the aquifer's bottom, which the head-dependent deep flux responds to. NaN until set. |
| `node_water__depth` | out | m | new |  | `node_get_result(DEPTH)` | Water depth at the node. |
| `node_water__hydraulic_head` | out | m | new |  | `node_get_result(HEAD)` | Hydraulic head at the node (invert elevation plus depth). |
| `node_water__volume` | out | m3 | new |  | `node_get_result(VOLUME)` | Water held at the node. |
| `node_water~incoming__volume_flow_rate` | out | m3 s-1 | new | `model_grid_cell_water~incoming__volume_flow_rate` | `node_get_result(TOTAL_INFLOW)` | All inflow to the node: lateral inflow plus inflow from links. |
| `node_water~incoming~lateral__volume_flow_rate` | out | m3 s-1 | new |  | `node_get_result(LATERAL_INFLOW)` | Lateral inflow to the node: runoff, groundwater, dry and wet weather, RDII and external inflow. |
| `node_water~outgoing__volume_flow_rate` | out | m3 s-1 | new | `model_grid_cell_water~outgoing__volume_flow_rate` | `node_get_result(TOTAL_OUTFLOW)` | Outflow from the node into its links. |
| `node_water__flooding_volume_flow_rate` | out | m3 s-1 | new |  | `node_get_result(FLOOD)` | Water overflowing the node (lost or ponded, as the model sets). |
| `node_water~incoming~external__volume_flow_rate` | in | m3 s-1 | new |  | `node_set_total_inflow` | Inflow put into the node, on top of any inflow the `.inp` gives it. Holds until set again. |
| `node_water~incoming~external__ramp_duration` | out | s | new | `model__time_step` | wrapper: the length of the routing step after the node's inflow was last set (`RouteStep`, or `NewRoutingTime` across a step taken alone) | How long SWMM took to bring the node's set inflow from its old rate to the new. Over a time after a set SWMM takes in the rate times the time, less the change of rate times half this. NaN until the node's inflow is set and SWMM has stepped. With a variable routing step, only with `inflow_ramp`. |
| `outfall_water__volume_flow_rate` | out | m3 s-1 | new | `basin_outlet_water_x-section__volume_flow_rate` | `node_get_result(TOTAL_INFLOW)` at the outfall | Water leaving the system through the outfall. |
| `outfall_water_<pollutant>__mass_concentration` | out | kg m-3 | new | `channel_water_sediment~suspended__mass_concentration` | `node_get_pollutant(QUALITY)` at the outfall | The pollutant's mass concentration in the outfall's water. A pollutant in MG/L or UG/L. |
| `outfall_water_<pollutant>__number_concentration` | out | count m-3 | new |  | `node_get_pollutant(QUALITY)` at the outfall | The pollutant's number concentration in the outfall's water. A count pollutant (#/L). |
| `outfall_water_<pollutant>__mass_flow_rate` | out | kg s-1 | new | `basin_outlet_water_sediment~suspended__mass_flow_rate` | outfall flow times `node_get_pollutant(QUALITY)` | The pollutant's load leaving through the outfall: flow times concentration. A pollutant in MG/L or UG/L. |
| `outfall_water_<pollutant>__number_flow_rate` | out | count s-1 | new |  | outfall flow times `node_get_pollutant(QUALITY)` | The organisms leaving through the outfall per second: flow times concentration. A count pollutant (#/L). |
| `storage-unit_water__volume` | out | m3 | new | `tank~storage~open-top_water__volume` | `node_get_result(VOLUME)` at the storage unit | Water held in the storage unit. |
| `storage-unit_water__depth` | out | m | new | `tank~storage~open-top_water__depth` | `node_get_result(DEPTH)` at the storage unit | Water depth in the storage unit. |
| `storage-unit_water__withdrawal_volume_flow_rate` | in | m3 s-1 | new |  | wrapper: a negative `node_set_total_inflow` at each routing step | Withdrawal asked of the storage unit. Taken while its depth is above the threshold depth, never more than it holds. Holds until set again. |
| `storage-unit_water__withdrawal_threshold_depth` | in | m | new |  | wrapper | Depth in the storage unit at or below which the withdrawal takes nothing. |
| `atmosphere_water__precipitation_leq-volume_flux` | in | m s-1 | registry |  | `raingage_get_precipitation(TOTAL)`; set with `raingage_set_precipitation` | The gage's rain. Once set it replaces the gage's own series until set again. |
| `link_water__volume_flow_rate` | out | m3 s-1 | new | `channel_water_x-section__volume_flow_rate` | `link_get_result(FLOW)` | Flow through the link. |
| `link_water__depth` | out | m | new |  | `link_get_result(DEPTH)` | Water depth in the link. |
| `link_water__volume` | out | m3 | new | `channel_water__volume` | `link_get_result(VOLUME)` | Water held in the link. |
| `drainage-system_water__volume` | out | m3 | new |  | `system_get_routing_totals().finalStorage` | Water held in the drainage system (nodes and links). |
| `land_surface_water__volume` | out | m3 | new |  | `system_get_runoff_totals().finalStorage` times the total subcatchment area | Water held on the land surface, all subcatchments. |
| `land_surface_snowpack__liquid-equivalent_volume` | out | m3 | new | `snowpack__liquid-equivalent_depth` | `system_get_runoff_totals().finalSnowCover` times the total subcatchment area | Snow on the land surface as liquid water, all subcatchments. |
| `subcatchment_water__time_integral_of_precipitation_leq-volume_flow_rate` | out | m3 | new | `atmosphere_water__domain_time_integral_of_precipitation_leq-volume_flux` | `subcatch_get_stats().precip` times area | Precipitation on the subcatchment, from its gage (added water not in it), since the run's start. |
| `subcatchment_water__since-mark_time_integral_of_precipitation_leq-volume_flow_rate` | out | m3 | new | `atmosphere_water__domain_time_integral_of_precipitation_leq-volume_flux` | `subcatch_get_stats().precip` times area | Precipitation on the subcatchment, from its gage (added water not in it), since the last `mark()`. |
| `subcatchment_water__last-update_time_integral_of_precipitation_leq-volume_flow_rate` | out | m3 | new | `atmosphere_water__domain_time_integral_of_precipitation_leq-volume_flux` | `subcatch_get_stats().precip` times area | Precipitation on the subcatchment, from its gage (added water not in it), over the last `update()` or `update_until()`. |
| `subcatchment_water__time_integral_of_runon_volume_flow_rate` | out | m3 | new |  | `subcatch_get_stats().runon` | Runon onto the subcatchment, since the run's start. |
| `subcatchment_water__since-mark_time_integral_of_runon_volume_flow_rate` | out | m3 | new |  | `subcatch_get_stats().runon` | Runon onto the subcatchment, since the last `mark()`. |
| `subcatchment_water__last-update_time_integral_of_runon_volume_flow_rate` | out | m3 | new |  | `subcatch_get_stats().runon` | Runon onto the subcatchment, over the last `update()` or `update_until()`. |
| `subcatchment_water__time_integral_of_evaporation_volume_flow_rate` | out | m3 | new | `land_surface_water__domain_time_integral_of_evaporation_volume_flux` | `subcatch_get_stats().evap` | Evaporation from the subcatchment, since the run's start. |
| `subcatchment_water__since-mark_time_integral_of_evaporation_volume_flow_rate` | out | m3 | new | `land_surface_water__domain_time_integral_of_evaporation_volume_flux` | `subcatch_get_stats().evap` | Evaporation from the subcatchment, since the last `mark()`. |
| `subcatchment_water__last-update_time_integral_of_evaporation_volume_flow_rate` | out | m3 | new | `land_surface_water__domain_time_integral_of_evaporation_volume_flux` | `subcatch_get_stats().evap` | Evaporation from the subcatchment, over the last `update()` or `update_until()`. |
| `subcatchment_water__time_integral_of_infiltration_volume_flow_rate` | out | m3 | new | `soil_surface_water__time_integral_of_infiltration_volume_flux` | `subcatch_get_stats().infil` | Infiltration on the subcatchment, since the run's start. |
| `subcatchment_water__since-mark_time_integral_of_infiltration_volume_flow_rate` | out | m3 | new | `soil_surface_water__time_integral_of_infiltration_volume_flux` | `subcatch_get_stats().infil` | Infiltration on the subcatchment, since the last `mark()`. |
| `subcatchment_water__last-update_time_integral_of_infiltration_volume_flow_rate` | out | m3 | new | `soil_surface_water__time_integral_of_infiltration_volume_flux` | `subcatch_get_stats().infil` | Infiltration on the subcatchment, over the last `update()` or `update_until()`. |
| `subcatchment_water__time_integral_of_runoff_volume_flow_rate` | out | m3 | new | `land_surface_water__domain_time_integral_of_runoff_volume_flux` | `subcatch_get_stats().runoff` | Runoff from the subcatchment, since the run's start. |
| `subcatchment_water__since-mark_time_integral_of_runoff_volume_flow_rate` | out | m3 | new | `land_surface_water__domain_time_integral_of_runoff_volume_flux` | `subcatch_get_stats().runoff` | Runoff from the subcatchment, since the last `mark()`. |
| `subcatchment_water__last-update_time_integral_of_runoff_volume_flow_rate` | out | m3 | new | `land_surface_water__domain_time_integral_of_runoff_volume_flux` | `subcatch_get_stats().runoff` | Runoff from the subcatchment, over the last `update()` or `update_until()`. |
| `node_water~incoming__time_integral_of_volume_flow_rate` | out | m3 | new |  | `node_get_total_inflow`, less its value at the start | All inflow to the node, since the run's start. |
| `node_water~incoming__since-mark_time_integral_of_volume_flow_rate` | out | m3 | new |  | `node_get_total_inflow`, less its value at the start | All inflow to the node, since the last `mark()`. |
| `node_water~incoming__last-update_time_integral_of_volume_flow_rate` | out | m3 | new |  | `node_get_total_inflow`, less its value at the start | All inflow to the node, over the last `update()` or `update_until()`. |
| `outfall_water__time_integral_of_volume_flow_rate` | out | m3 | new | `basin_outlet_water_x-section__time_integral_of_volume_flow_rate` | `node_get_total_inflow` at the outfall, less its value at the start | Water out through the outfall, since the run's start. |
| `outfall_water__since-mark_time_integral_of_volume_flow_rate` | out | m3 | new | `basin_outlet_water_x-section__time_integral_of_volume_flow_rate` | `node_get_total_inflow` at the outfall, less its value at the start | Water out through the outfall, since the last `mark()`. |
| `outfall_water__last-update_time_integral_of_volume_flow_rate` | out | m3 | new | `basin_outlet_water_x-section__time_integral_of_volume_flow_rate` | `node_get_total_inflow` at the outfall, less its value at the start | Water out through the outfall, over the last `update()` or `update_until()`. |
| `storage-unit_water__time_integral_of_withdrawal_volume_flow_rate` | out | m3 | new |  | wrapper: mean of each routing step's old and new rate times the step | Water withdrawn from the storage unit, since the run's start. |
| `storage-unit_water__since-mark_time_integral_of_withdrawal_volume_flow_rate` | out | m3 | new |  | wrapper: mean of each routing step's old and new rate times the step | Water withdrawn from the storage unit, since the last `mark()`. |
| `storage-unit_water__last-update_time_integral_of_withdrawal_volume_flow_rate` | out | m3 | new |  | wrapper: mean of each routing step's old and new rate times the step | Water withdrawn from the storage unit, over the last `update()` or `update_until()`. |
| `drainage-system_water__time_integral_of_withdrawal_volume_flow_rate` | out | m3 | new |  | wrapper: sum of the storage units' withdrawals | Water withdrawn from all storage units, since the run's start. |
| `drainage-system_water__since-mark_time_integral_of_withdrawal_volume_flow_rate` | out | m3 | new |  | wrapper: sum of the storage units' withdrawals | Water withdrawn from all storage units, since the last `mark()`. |
| `drainage-system_water__last-update_time_integral_of_withdrawal_volume_flow_rate` | out | m3 | new |  | wrapper: sum of the storage units' withdrawals | Water withdrawn from all storage units, over the last `update()` or `update_until()`. |
| `subcatchment_water~added__time_integral_of_volume_flow_rate` | out | m3 | new |  | wrapper: the rate set times area times the time run | Water added on the subcatchment with `added_water`, since the run's start. |
| `subcatchment_water~added__since-mark_time_integral_of_volume_flow_rate` | out | m3 | new |  | wrapper: the rate set times area times the time run | Water added on the subcatchment with `added_water`, since the last `mark()`. |
| `subcatchment_water~added__last-update_time_integral_of_volume_flow_rate` | out | m3 | new |  | wrapper: the rate set times area times the time run | Water added on the subcatchment with `added_water`, over the last `update()` or `update_until()`. |
| `land_surface_water~added__time_integral_of_volume_flow_rate` | out | m3 | new |  | wrapper: sum of the subcatchments' added water | Water added on all subcatchments with `added_water`, since the run's start. |
| `land_surface_water~added__since-mark_time_integral_of_volume_flow_rate` | out | m3 | new |  | wrapper: sum of the subcatchments' added water | Water added on all subcatchments with `added_water`, since the last `mark()`. |
| `land_surface_water~added__last-update_time_integral_of_volume_flow_rate` | out | m3 | new |  | wrapper: sum of the subcatchments' added water | Water added on all subcatchments with `added_water`, over the last `update()` or `update_until()`. |
| `subcatchment_aquifer_water__time_integral_of_deep_percolation_volume_flow_rate` | out | m3 | new |  | `TGroundwater.stats.deepFlow` times area | Deep percolation out of the subcatchment's aquifer, as SWMM booked it (0 without an aquifer), since the run's start. |
| `subcatchment_aquifer_water__since-mark_time_integral_of_deep_percolation_volume_flow_rate` | out | m3 | new |  | `TGroundwater.stats.deepFlow` times area | Deep percolation out of the subcatchment's aquifer, as SWMM booked it (0 without an aquifer), since the last `mark()`. |
| `subcatchment_aquifer_water__last-update_time_integral_of_deep_percolation_volume_flow_rate` | out | m3 | new |  | `TGroundwater.stats.deepFlow` times area | Deep percolation out of the subcatchment's aquifer, as SWMM booked it (0 without an aquifer), over the last `update()` or `update_until()`. |
| `subcatchment_aquifer_water~outgoing~lateral__time_integral_of_volume_flow_rate` | out | m3 | new |  | `TGroundwater.stats.latFlow` times area | Lateral groundwater outflow from the subcatchment's aquifer to its node (0 without an aquifer), since the run's start. |
| `subcatchment_aquifer_water~outgoing~lateral__since-mark_time_integral_of_volume_flow_rate` | out | m3 | new |  | `TGroundwater.stats.latFlow` times area | Lateral groundwater outflow from the subcatchment's aquifer to its node (0 without an aquifer), since the last `mark()`. |
| `subcatchment_aquifer_water~outgoing~lateral__last-update_time_integral_of_volume_flow_rate` | out | m3 | new |  | `TGroundwater.stats.latFlow` times area | Lateral groundwater outflow from the subcatchment's aquifer to its node (0 without an aquifer), over the last `update()` or `update_until()`. |
| `node_water~incoming~lateral__time_integral_of_volume_flow_rate` | out | m3 | new |  | `node_get_stats().totLatFlow` | Lateral inflow to the node, since the run's start. |
| `node_water~incoming~lateral__since-mark_time_integral_of_volume_flow_rate` | out | m3 | new |  | `node_get_stats().totLatFlow` | Lateral inflow to the node, since the last `mark()`. |
| `node_water~incoming~lateral__last-update_time_integral_of_volume_flow_rate` | out | m3 | new |  | `node_get_stats().totLatFlow` | Lateral inflow to the node, over the last `update()` or `update_until()`. |
| `node_water__time_integral_of_flooding_volume_flow_rate` | out | m3 | new |  | `node_get_stats().volFlooded` | Flooding at the node, since the run's start. |
| `node_water__since-mark_time_integral_of_flooding_volume_flow_rate` | out | m3 | new |  | `node_get_stats().volFlooded` | Flooding at the node, since the last `mark()`. |
| `node_water__last-update_time_integral_of_flooding_volume_flow_rate` | out | m3 | new |  | `node_get_stats().volFlooded` | Flooding at the node, over the last `update()` or `update_until()`. |
| `storage-unit_water__time_integral_of_evaporation_volume_flow_rate` | out | m3 | new |  | `storage_get_stats().evapLosses` | Evaporation from the storage unit, since the run's start. |
| `storage-unit_water__since-mark_time_integral_of_evaporation_volume_flow_rate` | out | m3 | new |  | `storage_get_stats().evapLosses` | Evaporation from the storage unit, since the last `mark()`. |
| `storage-unit_water__last-update_time_integral_of_evaporation_volume_flow_rate` | out | m3 | new |  | `storage_get_stats().evapLosses` | Evaporation from the storage unit, over the last `update()` or `update_until()`. |
| `storage-unit_water__time_integral_of_exfiltration_volume_flow_rate` | out | m3 | new |  | `storage_get_stats().exfilLosses` | Seepage out of the storage unit, since the run's start. |
| `storage-unit_water__since-mark_time_integral_of_exfiltration_volume_flow_rate` | out | m3 | new |  | `storage_get_stats().exfilLosses` | Seepage out of the storage unit, since the last `mark()`. |
| `storage-unit_water__last-update_time_integral_of_exfiltration_volume_flow_rate` | out | m3 | new |  | `storage_get_stats().exfilLosses` | Seepage out of the storage unit, over the last `update()` or `update_until()`. |
| `drainage-system_water~incoming~dry-weather__time_integral_of_volume_flow_rate` | out | m3 | new |  | `system_get_routing_totals().dwInflow` | Dry weather inflow to the drainage system, since the run's start. |
| `drainage-system_water~incoming~dry-weather__since-mark_time_integral_of_volume_flow_rate` | out | m3 | new |  | `system_get_routing_totals().dwInflow` | Dry weather inflow to the drainage system, since the last `mark()`. |
| `drainage-system_water~incoming~dry-weather__last-update_time_integral_of_volume_flow_rate` | out | m3 | new |  | `system_get_routing_totals().dwInflow` | Dry weather inflow to the drainage system, over the last `update()` or `update_until()`. |
| `drainage-system_water~incoming~wet-weather__time_integral_of_volume_flow_rate` | out | m3 | new |  | `system_get_routing_totals().wwInflow` | Wet weather inflow (runoff) to the drainage system, since the run's start. |
| `drainage-system_water~incoming~wet-weather__since-mark_time_integral_of_volume_flow_rate` | out | m3 | new |  | `system_get_routing_totals().wwInflow` | Wet weather inflow (runoff) to the drainage system, since the last `mark()`. |
| `drainage-system_water~incoming~wet-weather__last-update_time_integral_of_volume_flow_rate` | out | m3 | new |  | `system_get_routing_totals().wwInflow` | Wet weather inflow (runoff) to the drainage system, over the last `update()` or `update_until()`. |
| `drainage-system_water~incoming~groundwater__time_integral_of_volume_flow_rate` | out | m3 | new |  | `system_get_routing_totals().gwInflow` | Groundwater inflow to the drainage system, since the run's start. |
| `drainage-system_water~incoming~groundwater__since-mark_time_integral_of_volume_flow_rate` | out | m3 | new |  | `system_get_routing_totals().gwInflow` | Groundwater inflow to the drainage system, since the last `mark()`. |
| `drainage-system_water~incoming~groundwater__last-update_time_integral_of_volume_flow_rate` | out | m3 | new |  | `system_get_routing_totals().gwInflow` | Groundwater inflow to the drainage system, over the last `update()` or `update_until()`. |
| `drainage-system_water~incoming~rdii__time_integral_of_volume_flow_rate` | out | m3 | new |  | `system_get_routing_totals().iiInflow` | Rainfall-derived infiltration and inflow (RDII) to the drainage system, since the run's start. |
| `drainage-system_water~incoming~rdii__since-mark_time_integral_of_volume_flow_rate` | out | m3 | new |  | `system_get_routing_totals().iiInflow` | Rainfall-derived infiltration and inflow (RDII) to the drainage system, since the last `mark()`. |
| `drainage-system_water~incoming~rdii__last-update_time_integral_of_volume_flow_rate` | out | m3 | new |  | `system_get_routing_totals().iiInflow` | Rainfall-derived infiltration and inflow (RDII) to the drainage system, over the last `update()` or `update_until()`. |
| `drainage-system_water~incoming~external__time_integral_of_volume_flow_rate` | out | m3 | new |  | `system_get_routing_totals().exInflow` | External inflow to the drainage system (the `.inp`'s and any set), since the run's start. |
| `drainage-system_water~incoming~external__since-mark_time_integral_of_volume_flow_rate` | out | m3 | new |  | `system_get_routing_totals().exInflow` | External inflow to the drainage system (the `.inp`'s and any set), since the last `mark()`. |
| `drainage-system_water~incoming~external__last-update_time_integral_of_volume_flow_rate` | out | m3 | new |  | `system_get_routing_totals().exInflow` | External inflow to the drainage system (the `.inp`'s and any set), over the last `update()` or `update_until()`. |
| `drainage-system_water__time_integral_of_flooding_volume_flow_rate` | out | m3 | new |  | `system_get_routing_totals().flooding` | Flooding from the drainage system, since the run's start. |
| `drainage-system_water__since-mark_time_integral_of_flooding_volume_flow_rate` | out | m3 | new |  | `system_get_routing_totals().flooding` | Flooding from the drainage system, since the last `mark()`. |
| `drainage-system_water__last-update_time_integral_of_flooding_volume_flow_rate` | out | m3 | new |  | `system_get_routing_totals().flooding` | Flooding from the drainage system, over the last `update()` or `update_until()`. |
| `drainage-system_water~outgoing__time_integral_of_volume_flow_rate` | out | m3 | new | `basin_outlet_water_x-section__time_integral_of_volume_flow_rate` | `system_get_routing_totals().outflow`, less the withdrawals | Water out through all outfalls, since the run's start. |
| `drainage-system_water~outgoing__since-mark_time_integral_of_volume_flow_rate` | out | m3 | new | `basin_outlet_water_x-section__time_integral_of_volume_flow_rate` | `system_get_routing_totals().outflow`, less the withdrawals | Water out through all outfalls, since the last `mark()`. |
| `drainage-system_water~outgoing__last-update_time_integral_of_volume_flow_rate` | out | m3 | new | `basin_outlet_water_x-section__time_integral_of_volume_flow_rate` | `system_get_routing_totals().outflow`, less the withdrawals | Water out through all outfalls, over the last `update()` or `update_until()`. |
| `drainage-system_water__time_integral_of_evaporation_volume_flow_rate` | out | m3 | new |  | `system_get_routing_totals().evapLoss` | Evaporation from the drainage system, since the run's start. |
| `drainage-system_water__since-mark_time_integral_of_evaporation_volume_flow_rate` | out | m3 | new |  | `system_get_routing_totals().evapLoss` | Evaporation from the drainage system, since the last `mark()`. |
| `drainage-system_water__last-update_time_integral_of_evaporation_volume_flow_rate` | out | m3 | new |  | `system_get_routing_totals().evapLoss` | Evaporation from the drainage system, over the last `update()` or `update_until()`. |
| `drainage-system_water__time_integral_of_exfiltration_volume_flow_rate` | out | m3 | new |  | `system_get_routing_totals().seepLoss` | Seepage out of the drainage system, since the run's start. |
| `drainage-system_water__since-mark_time_integral_of_exfiltration_volume_flow_rate` | out | m3 | new |  | `system_get_routing_totals().seepLoss` | Seepage out of the drainage system, since the last `mark()`. |
| `drainage-system_water__last-update_time_integral_of_exfiltration_volume_flow_rate` | out | m3 | new |  | `system_get_routing_totals().seepLoss` | Seepage out of the drainage system, over the last `update()` or `update_until()`. |
| `land_surface_water__time_integral_of_precipitation_leq-volume_flow_rate` | out | m3 | new | `atmosphere_water__domain_time_integral_of_precipitation_leq-volume_flux` | `system_get_runoff_totals().rainfall` times total area | Precipitation on all subcatchments (added water not in it), since the run's start. |
| `land_surface_water__since-mark_time_integral_of_precipitation_leq-volume_flow_rate` | out | m3 | new | `atmosphere_water__domain_time_integral_of_precipitation_leq-volume_flux` | `system_get_runoff_totals().rainfall` times total area | Precipitation on all subcatchments (added water not in it), since the last `mark()`. |
| `land_surface_water__last-update_time_integral_of_precipitation_leq-volume_flow_rate` | out | m3 | new | `atmosphere_water__domain_time_integral_of_precipitation_leq-volume_flux` | `system_get_runoff_totals().rainfall` times total area | Precipitation on all subcatchments (added water not in it), over the last `update()` or `update_until()`. |
| `land_surface_water__time_integral_of_runon_volume_flow_rate` | out | m3 | new |  | `system_get_runoff_totals().runon` times total area | Runon onto subcatchments from outfalls, since the run's start. |
| `land_surface_water__since-mark_time_integral_of_runon_volume_flow_rate` | out | m3 | new |  | `system_get_runoff_totals().runon` times total area | Runon onto subcatchments from outfalls, since the last `mark()`. |
| `land_surface_water__last-update_time_integral_of_runon_volume_flow_rate` | out | m3 | new |  | `system_get_runoff_totals().runon` times total area | Runon onto subcatchments from outfalls, over the last `update()` or `update_until()`. |
| `land_surface_water__time_integral_of_evaporation_volume_flow_rate` | out | m3 | new | `land_surface_water__domain_time_integral_of_evaporation_volume_flux` | `system_get_runoff_totals().evap` times total area | Evaporation from all subcatchments, since the run's start. |
| `land_surface_water__since-mark_time_integral_of_evaporation_volume_flow_rate` | out | m3 | new | `land_surface_water__domain_time_integral_of_evaporation_volume_flux` | `system_get_runoff_totals().evap` times total area | Evaporation from all subcatchments, since the last `mark()`. |
| `land_surface_water__last-update_time_integral_of_evaporation_volume_flow_rate` | out | m3 | new | `land_surface_water__domain_time_integral_of_evaporation_volume_flux` | `system_get_runoff_totals().evap` times total area | Evaporation from all subcatchments, over the last `update()` or `update_until()`. |
| `land_surface_water__time_integral_of_infiltration_volume_flow_rate` | out | m3 | new | `soil_surface_water__domain_time_integral_of_infiltration_volume_flux` | `system_get_runoff_totals().infil` times total area | Infiltration on all subcatchments, since the run's start. |
| `land_surface_water__since-mark_time_integral_of_infiltration_volume_flow_rate` | out | m3 | new | `soil_surface_water__domain_time_integral_of_infiltration_volume_flux` | `system_get_runoff_totals().infil` times total area | Infiltration on all subcatchments, since the last `mark()`. |
| `land_surface_water__last-update_time_integral_of_infiltration_volume_flow_rate` | out | m3 | new | `soil_surface_water__domain_time_integral_of_infiltration_volume_flux` | `system_get_runoff_totals().infil` times total area | Infiltration on all subcatchments, over the last `update()` or `update_until()`. |
| `land_surface_water__time_integral_of_runoff_volume_flow_rate` | out | m3 | new | `land_surface_water__domain_time_integral_of_runoff_volume_flux` | `system_get_runoff_totals().runoff` times total area | Runoff from all subcatchments, since the run's start. |
| `land_surface_water__since-mark_time_integral_of_runoff_volume_flow_rate` | out | m3 | new | `land_surface_water__domain_time_integral_of_runoff_volume_flux` | `system_get_runoff_totals().runoff` times total area | Runoff from all subcatchments, since the last `mark()`. |
| `land_surface_water__last-update_time_integral_of_runoff_volume_flow_rate` | out | m3 | new | `land_surface_water__domain_time_integral_of_runoff_volume_flux` | `system_get_runoff_totals().runoff` times total area | Runoff from all subcatchments, over the last `update()` or `update_until()`. |
| `land_surface_water__time_integral_of_lid-drain_volume_flow_rate` | out | m3 | new |  | `system_get_runoff_totals().drains` times total area | Water from LID underdrains, since the run's start. |
| `land_surface_water__since-mark_time_integral_of_lid-drain_volume_flow_rate` | out | m3 | new |  | `system_get_runoff_totals().drains` times total area | Water from LID underdrains, since the last `mark()`. |
| `land_surface_water__last-update_time_integral_of_lid-drain_volume_flow_rate` | out | m3 | new |  | `system_get_runoff_totals().drains` times total area | Water from LID underdrains, over the last `update()` or `update_until()`. |
| `land_surface_water__time_integral_of_snow-removal_volume_flow_rate` | out | m3 | new |  | `system_get_runoff_totals().snowRemoved` times total area | Snow removed from the system by plowing, as liquid water, since the run's start. |
| `land_surface_water__since-mark_time_integral_of_snow-removal_volume_flow_rate` | out | m3 | new |  | `system_get_runoff_totals().snowRemoved` times total area | Snow removed from the system by plowing, as liquid water, since the last `mark()`. |
| `land_surface_water__last-update_time_integral_of_snow-removal_volume_flow_rate` | out | m3 | new |  | `system_get_runoff_totals().snowRemoved` times total area | Snow removed from the system by plowing, as liquid water, over the last `update()` or `update_until()`. |
| `subcatchment_water_<pollutant>__time_integral_of_washoff_mass_flow_rate` | out | kg | new |  | `subcatch_get_pollutant(TOTAL_LOAD)`, corrected for the toolkit's double conversion | The pollutant washed off the subcatchment, since the run's start. A pollutant in MG/L or UG/L. |
| `subcatchment_water_<pollutant>__time_integral_of_washoff_number_flow_rate` | out | count | new |  | `subcatch_get_pollutant(TOTAL_LOAD)`, corrected for the toolkit's double conversion | The organisms washed off the subcatchment, since the run's start. A count pollutant (#/L). |
| `subcatchment_water_<pollutant>__since-mark_time_integral_of_washoff_mass_flow_rate` | out | kg | new |  | `subcatch_get_pollutant(TOTAL_LOAD)`, corrected for the toolkit's double conversion | The pollutant washed off the subcatchment, since the last `mark()`. A pollutant in MG/L or UG/L. |
| `subcatchment_water_<pollutant>__since-mark_time_integral_of_washoff_number_flow_rate` | out | count | new |  | `subcatch_get_pollutant(TOTAL_LOAD)`, corrected for the toolkit's double conversion | The organisms washed off the subcatchment, since the last `mark()`. A count pollutant (#/L). |
| `subcatchment_water_<pollutant>__last-update_time_integral_of_washoff_mass_flow_rate` | out | kg | new |  | `subcatch_get_pollutant(TOTAL_LOAD)`, corrected for the toolkit's double conversion | The pollutant washed off the subcatchment, over the last `update()` or `update_until()`. A pollutant in MG/L or UG/L. |
| `subcatchment_water_<pollutant>__last-update_time_integral_of_washoff_number_flow_rate` | out | count | new |  | `subcatch_get_pollutant(TOTAL_LOAD)`, corrected for the toolkit's double conversion | The organisms washed off the subcatchment, over the last `update()` or `update_until()`. A count pollutant (#/L). |
| `outfall_water_<pollutant>__time_integral_of_mass_flow_rate` | out | kg | new |  | `outfall_get_stats().totalLoad` | The pollutant out through the outfall, since the run's start. A pollutant in MG/L or UG/L. |
| `outfall_water_<pollutant>__time_integral_of_number_flow_rate` | out | count | new |  | `outfall_get_stats().totalLoad` | The organisms out through the outfall, since the run's start. A count pollutant (#/L). |
| `outfall_water_<pollutant>__since-mark_time_integral_of_mass_flow_rate` | out | kg | new |  | `outfall_get_stats().totalLoad` | The pollutant out through the outfall, since the last `mark()`. A pollutant in MG/L or UG/L. |
| `outfall_water_<pollutant>__since-mark_time_integral_of_number_flow_rate` | out | count | new |  | `outfall_get_stats().totalLoad` | The organisms out through the outfall, since the last `mark()`. A count pollutant (#/L). |
| `outfall_water_<pollutant>__last-update_time_integral_of_mass_flow_rate` | out | kg | new |  | `outfall_get_stats().totalLoad` | The pollutant out through the outfall, over the last `update()` or `update_until()`. A pollutant in MG/L or UG/L. |
| `outfall_water_<pollutant>__last-update_time_integral_of_number_flow_rate` | out | count | new |  | `outfall_get_stats().totalLoad` | The organisms out through the outfall, over the last `update()` or `update_until()`. A count pollutant (#/L). |

## Renamed in 0.6.0

120 of the 0.5.0 names were renamed, with no aliases (0.5.0 name, then 0.6.0 name). The four pollutant
families with a count pollutant also take the number names above.

- `subcatchment_water__added_volume_flux` -> `subcatchment_water~added__volume_flux`
- `subcatchment_aquifer_water_table__elevation` -> `subcatchment_aquifer_sat-zone_top__elevation`
- `node_water__total_inflow_volume_flow_rate` -> `node_water~incoming__volume_flow_rate`
- `node_water__lateral_inflow_volume_flow_rate` -> `node_water~incoming~lateral__volume_flow_rate`
- `node_water__outflow_volume_flow_rate` -> `node_water~outgoing__volume_flow_rate`
- `node_water__external_inflow_volume_flow_rate` -> `node_water~incoming~external__volume_flow_rate`
- `outfall_water__outflow_volume_flow_rate` -> `outfall_water__volume_flow_rate`
- `storage_water__volume` -> `storage-unit_water__volume`
- `storage_water__depth` -> `storage-unit_water__depth`
- `storage_water__withdrawal_volume_flow_rate` -> `storage-unit_water__withdrawal_volume_flow_rate`
- `storage_water__withdrawal_minimum_depth` -> `storage-unit_water__withdrawal_threshold_depth`
- `rain_gage_water__precipitation_leq-volume_flux` -> `atmosphere_water__precipitation_leq-volume_flux`
- `drainage_system_water__stored_volume` -> `drainage-system_water__volume`
- `land_surface_water__stored_volume` -> `land_surface_water__volume`
- `land_surface_snow__stored_water_volume` -> `land_surface_snowpack__liquid-equivalent_volume`
- `subcatchment_water__precipitation_volume` -> `subcatchment_water__time_integral_of_precipitation_leq-volume_flow_rate`
- `subcatchment_water__precipitation_volume_since_mark` -> `subcatchment_water__since-mark_time_integral_of_precipitation_leq-volume_flow_rate`
- `subcatchment_water__precipitation_volume_last_update` -> `subcatchment_water__last-update_time_integral_of_precipitation_leq-volume_flow_rate`
- `subcatchment_water__runon_volume` -> `subcatchment_water__time_integral_of_runon_volume_flow_rate`
- `subcatchment_water__runon_volume_since_mark` -> `subcatchment_water__since-mark_time_integral_of_runon_volume_flow_rate`
- `subcatchment_water__runon_volume_last_update` -> `subcatchment_water__last-update_time_integral_of_runon_volume_flow_rate`
- `subcatchment_water__evaporation_volume` -> `subcatchment_water__time_integral_of_evaporation_volume_flow_rate`
- `subcatchment_water__evaporation_volume_since_mark` -> `subcatchment_water__since-mark_time_integral_of_evaporation_volume_flow_rate`
- `subcatchment_water__evaporation_volume_last_update` -> `subcatchment_water__last-update_time_integral_of_evaporation_volume_flow_rate`
- `subcatchment_water__infiltration_volume` -> `subcatchment_water__time_integral_of_infiltration_volume_flow_rate`
- `subcatchment_water__infiltration_volume_since_mark` -> `subcatchment_water__since-mark_time_integral_of_infiltration_volume_flow_rate`
- `subcatchment_water__infiltration_volume_last_update` -> `subcatchment_water__last-update_time_integral_of_infiltration_volume_flow_rate`
- `subcatchment_water__runoff_volume` -> `subcatchment_water__time_integral_of_runoff_volume_flow_rate`
- `subcatchment_water__runoff_volume_since_mark` -> `subcatchment_water__since-mark_time_integral_of_runoff_volume_flow_rate`
- `subcatchment_water__runoff_volume_last_update` -> `subcatchment_water__last-update_time_integral_of_runoff_volume_flow_rate`
- `node_water__total_inflow_volume` -> `node_water~incoming__time_integral_of_volume_flow_rate`
- `node_water__total_inflow_volume_since_mark` -> `node_water~incoming__since-mark_time_integral_of_volume_flow_rate`
- `node_water__total_inflow_volume_last_update` -> `node_water~incoming__last-update_time_integral_of_volume_flow_rate`
- `outfall_water__outflow_volume` -> `outfall_water__time_integral_of_volume_flow_rate`
- `outfall_water__outflow_volume_since_mark` -> `outfall_water__since-mark_time_integral_of_volume_flow_rate`
- `outfall_water__outflow_volume_last_update` -> `outfall_water__last-update_time_integral_of_volume_flow_rate`
- `storage_water__withdrawal_volume` -> `storage-unit_water__time_integral_of_withdrawal_volume_flow_rate`
- `storage_water__withdrawal_volume_since_mark` -> `storage-unit_water__since-mark_time_integral_of_withdrawal_volume_flow_rate`
- `storage_water__withdrawal_volume_last_update` -> `storage-unit_water__last-update_time_integral_of_withdrawal_volume_flow_rate`
- `drainage_system_water__withdrawal_volume` -> `drainage-system_water__time_integral_of_withdrawal_volume_flow_rate`
- `drainage_system_water__withdrawal_volume_since_mark` -> `drainage-system_water__since-mark_time_integral_of_withdrawal_volume_flow_rate`
- `drainage_system_water__withdrawal_volume_last_update` -> `drainage-system_water__last-update_time_integral_of_withdrawal_volume_flow_rate`
- `subcatchment_water__added_volume` -> `subcatchment_water~added__time_integral_of_volume_flow_rate`
- `subcatchment_water__added_volume_since_mark` -> `subcatchment_water~added__since-mark_time_integral_of_volume_flow_rate`
- `subcatchment_water__added_volume_last_update` -> `subcatchment_water~added__last-update_time_integral_of_volume_flow_rate`
- `land_surface_water__added_volume` -> `land_surface_water~added__time_integral_of_volume_flow_rate`
- `land_surface_water__added_volume_since_mark` -> `land_surface_water~added__since-mark_time_integral_of_volume_flow_rate`
- `land_surface_water__added_volume_last_update` -> `land_surface_water~added__last-update_time_integral_of_volume_flow_rate`
- `subcatchment_aquifer_water__deep_percolation_volume` -> `subcatchment_aquifer_water__time_integral_of_deep_percolation_volume_flow_rate`
- `subcatchment_aquifer_water__deep_percolation_volume_since_mark` -> `subcatchment_aquifer_water__since-mark_time_integral_of_deep_percolation_volume_flow_rate`
- `subcatchment_aquifer_water__deep_percolation_volume_last_update` -> `subcatchment_aquifer_water__last-update_time_integral_of_deep_percolation_volume_flow_rate`
- `subcatchment_aquifer_water__lateral_outflow_volume` -> `subcatchment_aquifer_water~outgoing~lateral__time_integral_of_volume_flow_rate`
- `subcatchment_aquifer_water__lateral_outflow_volume_since_mark` -> `subcatchment_aquifer_water~outgoing~lateral__since-mark_time_integral_of_volume_flow_rate`
- `subcatchment_aquifer_water__lateral_outflow_volume_last_update` -> `subcatchment_aquifer_water~outgoing~lateral__last-update_time_integral_of_volume_flow_rate`
- `node_water__lateral_inflow_volume` -> `node_water~incoming~lateral__time_integral_of_volume_flow_rate`
- `node_water__lateral_inflow_volume_since_mark` -> `node_water~incoming~lateral__since-mark_time_integral_of_volume_flow_rate`
- `node_water__lateral_inflow_volume_last_update` -> `node_water~incoming~lateral__last-update_time_integral_of_volume_flow_rate`
- `node_water__flooding_volume` -> `node_water__time_integral_of_flooding_volume_flow_rate`
- `node_water__flooding_volume_since_mark` -> `node_water__since-mark_time_integral_of_flooding_volume_flow_rate`
- `node_water__flooding_volume_last_update` -> `node_water__last-update_time_integral_of_flooding_volume_flow_rate`
- `storage_water__evaporation_volume` -> `storage-unit_water__time_integral_of_evaporation_volume_flow_rate`
- `storage_water__evaporation_volume_since_mark` -> `storage-unit_water__since-mark_time_integral_of_evaporation_volume_flow_rate`
- `storage_water__evaporation_volume_last_update` -> `storage-unit_water__last-update_time_integral_of_evaporation_volume_flow_rate`
- `storage_water__exfiltration_volume` -> `storage-unit_water__time_integral_of_exfiltration_volume_flow_rate`
- `storage_water__exfiltration_volume_since_mark` -> `storage-unit_water__since-mark_time_integral_of_exfiltration_volume_flow_rate`
- `storage_water__exfiltration_volume_last_update` -> `storage-unit_water__last-update_time_integral_of_exfiltration_volume_flow_rate`
- `drainage_system_water__dry_weather_inflow_volume` -> `drainage-system_water~incoming~dry-weather__time_integral_of_volume_flow_rate`
- `drainage_system_water__dry_weather_inflow_volume_since_mark` -> `drainage-system_water~incoming~dry-weather__since-mark_time_integral_of_volume_flow_rate`
- `drainage_system_water__dry_weather_inflow_volume_last_update` -> `drainage-system_water~incoming~dry-weather__last-update_time_integral_of_volume_flow_rate`
- `drainage_system_water__wet_weather_inflow_volume` -> `drainage-system_water~incoming~wet-weather__time_integral_of_volume_flow_rate`
- `drainage_system_water__wet_weather_inflow_volume_since_mark` -> `drainage-system_water~incoming~wet-weather__since-mark_time_integral_of_volume_flow_rate`
- `drainage_system_water__wet_weather_inflow_volume_last_update` -> `drainage-system_water~incoming~wet-weather__last-update_time_integral_of_volume_flow_rate`
- `drainage_system_water__groundwater_inflow_volume` -> `drainage-system_water~incoming~groundwater__time_integral_of_volume_flow_rate`
- `drainage_system_water__groundwater_inflow_volume_since_mark` -> `drainage-system_water~incoming~groundwater__since-mark_time_integral_of_volume_flow_rate`
- `drainage_system_water__groundwater_inflow_volume_last_update` -> `drainage-system_water~incoming~groundwater__last-update_time_integral_of_volume_flow_rate`
- `drainage_system_water__rdii_inflow_volume` -> `drainage-system_water~incoming~rdii__time_integral_of_volume_flow_rate`
- `drainage_system_water__rdii_inflow_volume_since_mark` -> `drainage-system_water~incoming~rdii__since-mark_time_integral_of_volume_flow_rate`
- `drainage_system_water__rdii_inflow_volume_last_update` -> `drainage-system_water~incoming~rdii__last-update_time_integral_of_volume_flow_rate`
- `drainage_system_water__external_inflow_volume` -> `drainage-system_water~incoming~external__time_integral_of_volume_flow_rate`
- `drainage_system_water__external_inflow_volume_since_mark` -> `drainage-system_water~incoming~external__since-mark_time_integral_of_volume_flow_rate`
- `drainage_system_water__external_inflow_volume_last_update` -> `drainage-system_water~incoming~external__last-update_time_integral_of_volume_flow_rate`
- `drainage_system_water__flooding_volume` -> `drainage-system_water__time_integral_of_flooding_volume_flow_rate`
- `drainage_system_water__flooding_volume_since_mark` -> `drainage-system_water__since-mark_time_integral_of_flooding_volume_flow_rate`
- `drainage_system_water__flooding_volume_last_update` -> `drainage-system_water__last-update_time_integral_of_flooding_volume_flow_rate`
- `drainage_system_water__outflow_volume` -> `drainage-system_water~outgoing__time_integral_of_volume_flow_rate`
- `drainage_system_water__outflow_volume_since_mark` -> `drainage-system_water~outgoing__since-mark_time_integral_of_volume_flow_rate`
- `drainage_system_water__outflow_volume_last_update` -> `drainage-system_water~outgoing__last-update_time_integral_of_volume_flow_rate`
- `drainage_system_water__evaporation_volume` -> `drainage-system_water__time_integral_of_evaporation_volume_flow_rate`
- `drainage_system_water__evaporation_volume_since_mark` -> `drainage-system_water__since-mark_time_integral_of_evaporation_volume_flow_rate`
- `drainage_system_water__evaporation_volume_last_update` -> `drainage-system_water__last-update_time_integral_of_evaporation_volume_flow_rate`
- `drainage_system_water__exfiltration_volume` -> `drainage-system_water__time_integral_of_exfiltration_volume_flow_rate`
- `drainage_system_water__exfiltration_volume_since_mark` -> `drainage-system_water__since-mark_time_integral_of_exfiltration_volume_flow_rate`
- `drainage_system_water__exfiltration_volume_last_update` -> `drainage-system_water__last-update_time_integral_of_exfiltration_volume_flow_rate`
- `land_surface_water__precipitation_volume` -> `land_surface_water__time_integral_of_precipitation_leq-volume_flow_rate`
- `land_surface_water__precipitation_volume_since_mark` -> `land_surface_water__since-mark_time_integral_of_precipitation_leq-volume_flow_rate`
- `land_surface_water__precipitation_volume_last_update` -> `land_surface_water__last-update_time_integral_of_precipitation_leq-volume_flow_rate`
- `land_surface_water__runon_volume` -> `land_surface_water__time_integral_of_runon_volume_flow_rate`
- `land_surface_water__runon_volume_since_mark` -> `land_surface_water__since-mark_time_integral_of_runon_volume_flow_rate`
- `land_surface_water__runon_volume_last_update` -> `land_surface_water__last-update_time_integral_of_runon_volume_flow_rate`
- `land_surface_water__evaporation_volume` -> `land_surface_water__time_integral_of_evaporation_volume_flow_rate`
- `land_surface_water__evaporation_volume_since_mark` -> `land_surface_water__since-mark_time_integral_of_evaporation_volume_flow_rate`
- `land_surface_water__evaporation_volume_last_update` -> `land_surface_water__last-update_time_integral_of_evaporation_volume_flow_rate`
- `land_surface_water__infiltration_volume` -> `land_surface_water__time_integral_of_infiltration_volume_flow_rate`
- `land_surface_water__infiltration_volume_since_mark` -> `land_surface_water__since-mark_time_integral_of_infiltration_volume_flow_rate`
- `land_surface_water__infiltration_volume_last_update` -> `land_surface_water__last-update_time_integral_of_infiltration_volume_flow_rate`
- `land_surface_water__runoff_volume` -> `land_surface_water__time_integral_of_runoff_volume_flow_rate`
- `land_surface_water__runoff_volume_since_mark` -> `land_surface_water__since-mark_time_integral_of_runoff_volume_flow_rate`
- `land_surface_water__runoff_volume_last_update` -> `land_surface_water__last-update_time_integral_of_runoff_volume_flow_rate`
- `land_surface_water__lid_drain_volume` -> `land_surface_water__time_integral_of_lid-drain_volume_flow_rate`
- `land_surface_water__lid_drain_volume_since_mark` -> `land_surface_water__since-mark_time_integral_of_lid-drain_volume_flow_rate`
- `land_surface_water__lid_drain_volume_last_update` -> `land_surface_water__last-update_time_integral_of_lid-drain_volume_flow_rate`
- `land_surface_water__snow_removal_volume` -> `land_surface_water__time_integral_of_snow-removal_volume_flow_rate`
- `land_surface_water__snow_removal_volume_since_mark` -> `land_surface_water__since-mark_time_integral_of_snow-removal_volume_flow_rate`
- `land_surface_water__snow_removal_volume_last_update` -> `land_surface_water__last-update_time_integral_of_snow-removal_volume_flow_rate`
- `subcatchment_water_<pollutant>__washoff_mass` -> `subcatchment_water_<pollutant>__time_integral_of_washoff_mass_flow_rate`
- `subcatchment_water_<pollutant>__washoff_mass_since_mark` -> `subcatchment_water_<pollutant>__since-mark_time_integral_of_washoff_mass_flow_rate`
- `subcatchment_water_<pollutant>__washoff_mass_last_update` -> `subcatchment_water_<pollutant>__last-update_time_integral_of_washoff_mass_flow_rate`
- `outfall_water_<pollutant>__outflow_mass` -> `outfall_water_<pollutant>__time_integral_of_mass_flow_rate`
- `outfall_water_<pollutant>__outflow_mass_since_mark` -> `outfall_water_<pollutant>__since-mark_time_integral_of_mass_flow_rate`
- `outfall_water_<pollutant>__outflow_mass_last_update` -> `outfall_water_<pollutant>__last-update_time_integral_of_mass_flow_rate`
