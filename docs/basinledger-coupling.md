# A nested site in Basin Ledger: design note and a demo

*Proposed November 30, 2026. Basin Ledger has since built nested SWMM sites (`[[sites]]`, `basinledger[swmm]`);
the demo proposed here has not been built. Basin Ledger's README describes what it does now.*

[Basin Ledger](https://github.com/northlinehydrology/basinledger) steps a basin's surface model (SWAT+, or a
NextGen replay), MODFLOW 6 and water users together, one day at a time. Each crossing of a model boundary goes into a
daily ledger twice, as sent and as received, and must conserve. This note proposes how SWMM, through this package,
nests inside that as a site model: a campus, at minute steps, inside a basin at daily steps.

## What SWMM owns

SWMM owns the campus footprint's surface water: rain on roofs, paving and lawns; infiltration; evaporation; the pipes,
ponds and outfalls. It owns them from the run's first day. Each flux has one owner (Basin Ledger's "one owner per
process" rule), so the surface model gives up the footprint.

**In SWAT+.** Build the footprint as its own routing unit, from the same delineation as the rest of the basin.

- **The baseline** keeps it, as the land is today.
- **A campus scenario** removes that routing unit's HRUs from the run's copy of the project and adds SWMM in their
  place. Basin Ledger already edits a run's copy (the pass-through aquifers, `no_transmission_loss`), so this is one
  more such edit, made before the run, not through BMI. The footprint's own aquifer goes with it.
- **The area check** is Basin Ledger's recharge rule applied to the footprint. SWMM's subcatchment area plus the
  area left in SWAT+ equals the basin's area, to 1e-6. Build the SWMM model in SI units: a U.S. model's areas are
  0.0037% larger inside SWMM than the acres it gives (`swmm-notes.md`).

**In a NextGen replay** (Plaster Creek today), nothing can be removed from a finished run. The footprint's share of
its catchment's output is taken off the replayed flows afterward, as the example already does for depletion:

- the footprint's share is its area over the catchment's, times the catchment's runoff (`Q_OUT`);
- SWMM's outfall volume is added at the flowpath the outfall drains to;
- CFE's percolation under the footprint is replaced by SWMM's infiltration.

There's no feedback, as with every replay.

## The day

Day *d* in the driver, with SWMM placed beside the water users (before the surface model, so the surface model gets
the campus's water the same day):

1. **Forcing.** At setup, write SWMM's rain gage and evaporation series from the study's one forcing: hourly
   precipitation, and daily potential evaporation, at the footprint. A daily check is booked: SWMM's precipitation
   since the mark (`land_surface_water__since-mark_time_integral_of_precipitation_leq-volume_flow_rate`) equals the forcing's depth on the
   footprint times SWMM's area. It catches a gage that reads the wrong series or the wrong units. Rain can instead be
   set hour by hour through `atmosphere_water__precipitation_leq-volume_flux`, for a forcing produced during the run.
2. **Inputs.** Set any of the day's water from other models with `node_water~incoming~external__volume_flow_rate`: a
   user's return to the storm system, or a water main break. Set the day's volume over 86,400 s.
3. **Run.** `mark()`, then `update_until(next_midnight())`. SWMM takes its own routing steps (seconds to minutes) and
   the last one is cut to end at midnight.
4. **Read and book** the day's volumes and masses since the mark:

   | Account | Read from epaswmm-bmi | Goes to |
   |---|---|---|
   | Outfall water | `outfall_water__since-mark_time_integral_of_volume_flow_rate`, per outfall | The channel the outfall drains to: a SWAT+ point source for day *d* (volume / 86,400 s), or added to a replayed flowpath |
   | Outfall loads | `outfall_water_<species>__since-mark_time_integral_of_mass_flow_rate` (`number_flow_rate` for a count pollutant) | The same point source's loads, species by species, as masses, never concentrations |
   | Flooding | `node_water__since-mark_time_integral_of_flooding_volume_flow_rate` | The same channel as overland flow, the same day; or kept in SWMM by running with ALLOW_PONDING YES. Never dropped |
   | Infiltration | `subcatchment_water__since-mark_time_integral_of_infiltration_volume_flow_rate` | MODFLOW 6 recharge on the cells under each subcatchment, by an area map whose areas equal SWMM's |
   | Pond seepage | `storage-unit_water__since-mark_time_integral_of_exfiltration_volume_flow_rate` | MODFLOW 6 recharge on the cells under each pond |
   | Water set in | `drainage-system_water~incoming~external__since-mark_time_integral_of_volume_flow_rate` | Received, against what step 2 sent. The half routing step SWMM takes to ramp a change in is water in transit, not a loss (`swmm-notes.md`) |
   | Evaporation | `subcatchment_water__since-mark_time_integral_of_evaporation_volume_flow_rate`, `storage-unit_water__since-mark_time_integral_of_evaporation_volume_flow_rate` | Out of the basin, booked |

   One account per outfall carries both volume and loads, so "the outfall volume and loads enter the channel" is a
   single exchange in the ledger, sent by SWMM and received by the channel.
5. **SWMM's own balance.** Each day, the change in `continuity()`'s residuals since the mark is SWMM's own error for
   that day. It is recorded, and a day over a tolerance is a warning. SWMM's continuity is its own; the ledger
   doesn't correct it.

**Constituents.** Each SWMM pollutant maps to a receiving model's species by a stated rule, for example TSS to SWAT+
sediment, or TP split between soluble and organic phosphorus by a fraction marked [A]. A pollutant with no
counterpart is booked as leaving the basin at the outfall, so its mass still closes.

## Infiltration to MODFLOW

**The upper bound, buildable now.** The footprint's subcatchments have no SWMM aquifer (no `[GROUNDWATER]`), and the
whole day's infiltration becomes MODFLOW recharge. It needs nothing beyond this package. But SWMM without an aquifer
has no soil evaporation, so this recharge is an upper bound. It is fair for roofs and paving, whose pervious area is
small, and high for lawns. Label it [A] in a study, with a sensitivity range.

**Better, with groundwater hooks** (`groundwater-hooks.md`):

- The SWMM aquifer's upper zone takes the infiltration and its evaporation.
- Its deep percolation is the recharge, set each day as a head-dependent leakage against MODFLOW's head under the
  subcatchment.
- SWMM's lateral groundwater flow is off (`A1 = A2 = A3 = 0`), because MODFLOW's drains and rivers own groundwater
  drainage.
- MODFLOW gets the deep percolation SWMM booked.

This needs the ctypes route on a pinned swmm-toolkit, or a patched one.

**Timing.** Infiltration is on SWMM's runoff clock, which can lead midnight by one runoff step. Choose WET_STEP and
DRY_STEP that divide a day; otherwise up to one step's infiltration lands in the next day. The total still
conserves, because the ledger books what SWMM booked.

## Checks at start-up

A run stops before its first day if any of these fails:

- The footprint's area check, as above.
- Flooding has a route: ALLOW_PONDING YES, or an outfall channel for flooded water.
- With MODFLOW coupled, no footprint subcatchment has a SWMM aquifer whose lateral flow is on.
- Every outfall maps to a channel, and every subcatchment and storage unit to recharge cells.
- The forcing series written into SWMM covers the run.

A warning, not a stop: WET_STEP or DRY_STEP doesn't divide a day.

## Where it runs

swmm-toolkit holds one model per process. MODFLOW 6's `libmf6` holds one too, but they are separate libraries, so
one SWMM site can share Basin Ledger's process. Several sites need a process each, behind the same BMI calls (a small
worker per site). The Basin Ledger app's "nested site" workflow would own the steps:

- build the site model from a pack's defaults;
- read it back;
- run the area and balance checks;
- audit the coupled run.

## Demo: a campus in the Plaster Creek example

The proposed Microsoft campus in Gaines Charter Township, Kent County, Michigan, drains to the headwaters of Plaster
Creek (HUC12 040500060505), inside Basin Ledger's Plaster Creek example. It uses public data only.

**The site.**

- 7147 Patterson Ave SE and adjoining parcels, between 68th St SE and 76th St SE.
- About 414 acres in total, of which about 356 are owned (WOOD TV, March 18, 2026).
- About 104 acres in the rezoning request (Gaines Township Planning Commission packet, April 15, 2026).
- No site plan is public. The layout is an assumption: the rezoning parcels as the footprint [A], 50% impervious
  (40–60%) [A], ponds sized to the county's detention standard [A, to be cited from the Kent County Drain
  Commissioner's rules].

**The water.** The site lies in Plaster Creek's E. coli and sediment/biota TMDL watersheds (EGLE, 2002). Its draft
conditions put it on Byron-Gaines utility water with no groundwater withdrawal, so its stormwater is its main local
water effect.

**Data.**

| What | Source |
|---|---|
| Rain | The hourly forcing the example's NextGen run used (NWM v3 retrospective, AORC), at the footprint: the study's one forcing |
| Design storms, for a check | NOAA Atlas 14 |
| Soils, for Green-Ampt parameters | SSURGO |
| Slopes | 3DEP |
| Land cover before | Annual NLCD |
| Parcels | Kent County's parcel layer |
| Loads | Event mean concentrations for TSS and TP from the National Stormwater Quality Database, by land use [A] |

**Runs, each the length of the example's period:**

1. **Baseline:** the footprint as NextGen has it today.
2. **Campus, no controls:** SWMM, with roofs and paving piped straight to the outfall.
3. **Campus, county detention:** ponds with orifice outlets sized to the standard.
4. **Campus, detention plus infiltration:** an infiltration practice (SWMM LID) on the parking areas.

**What it would show.**

- The creek's daily flow below the outfall, and peaks from SWMM's own minute-step outfall series.
- Days above a flow threshold.
- The change in recharge under the footprint, and MODFLOW's base flow to the nearest reaches. The screening model
  has 250 m cells, so this is coarse; Basin Ledger's quadtree grids (DISV) can refine around the site.
- TSS and TP loads to Plaster Creek, set against the TMDL.
- The ledger closing every day across SWMM, the replay and MODFLOW 6.

**What it needs in Basin Ledger:**

- a `[[sites]]` table for SWMM components;
- the footprint's share taken off a replay (and, for SWAT+, the routing-unit removal);
- outfall-to-channel and infiltration-to-recharge accounts;
- the start-up checks above;
- a SWMM worker process.

The SWMM side is this package as it stands. The demo can start on the upper-bound recharge and move to the
groundwater hooks when they exist.

**Limits.**

- A NextGen replay gives no feedback: the campus's water doesn't change the replayed flows upstream of the outfall.
- The campus layout is assumed.
- The recharge is an upper bound until the groundwater hooks are in.
- The groundwater model is screening, not calibrated.
- The Plaster Creek SWAT+ project, which would carry water quality through the creek, doesn't exist yet.
