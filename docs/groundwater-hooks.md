# Groundwater hooks in SWMM's Python APIs

*November 30, 2026. Findings only. No patch was built. Since Dec 9, 2026 the wrapper uses the ctypes routes below for
reading the aquifers and setting their deep percolation (docs/swmm-notes.md, Aquifers).*

## The question

Coupling SWMM to MODFLOW 6 through a daily ledger needs two things during a run, between steps:

- **Read**, for each subcatchment: infiltration, and the state and flows of SWMM's aquifer (upper-zone moisture,
  water table, lateral groundwater flow to a node, deep percolation).
- **Set** whatever MODFLOW would drive: the water table, groundwater inflow to a node, deep percolation (the bottom
  boundary), and seepage from storage units.

We looked at three places:

- swmm-toolkit 0.17.0 and pyswmm 2.2.0, which this package uses. The solver is the OpenWaterAnalytics (OWA) fork at
  commit `ebbce38`, SWMM 5.2.4.
- EPA's own Python package, `epaswmm` 5.3.0.dev9 (PyPI, April 10, 2025).
- SWMM's C source.

## Answer

No public Python API for SWMM reads or sets the aquifer during a run, in either package.

- **Infiltration** can be read. That is what this package gives (`subcatchment_water__time_integral_of_infiltration_volume_flow_rate`).
- **Groundwater flow to the drainage system** can be read only as a system total
  (`drainage-system_water~incoming~groundwater__time_integral_of_volume_flow_rate`), or lumped into a node's lateral inflow.
- **Water table, moisture, deep percolation and per-subcatchment groundwater flow** have no getter. SWMM's output
  file holds some of them, but only after the run.
- **Setting:** nothing in the aquifer can be set. The only stand-in is a node's external inflow
  (`node_set_total_inflow`, this package's `node_water~incoming~external__volume_flow_rate`), which SWMM books as
  external inflow, not groundwater.

The stock 0.17.0 wheel can still reach these hooks without a rebuild. Its `libswmm5` exports SWMM's internal
functions and globals, so ctypes can call them. That route works, but it depends on struct layouts and an exact
version (below).

## The hooks, one by one

**A** = public API, **I** = indirect, **X** = absent. "ctypes" = calling symbols the installed
`swmm/toolkit/libswmm5.dylib` exports (`nm -gU` lists, among others, `_Subcatch`, `_GwaterTotals`,
`_NewRunoffTime`, `_gwater_getState`, `_gwater_setState`, `_gwater_getVolume`, `_gwater_readFlowExpression` and
`_massbal_updateGwaterTotals`). The Python binding links that same library, so ctypes sees the same model in memory.

| Hook | swmm-toolkit 0.17 / pyswmm 2.2 | epaswmm 5.3.0.dev9 | Where it is in SWMM |
|---|---|---|---|
| Infiltration per subcatchment | **A.** `subcatch_get_result(INFILTRATION)` gives the rate. `subcatch_get_stats().infil` gives the cumulative volume. | **A**, rate only (`swmm_getValue` with `swmm_SUBCATCH_INFIL`). | `Subcatch[j].infilLoss` includes LID infiltration. The same volume goes to the aquifer (`subcatch.c`, `gwater_getGroundwater`). |
| Lateral groundwater flow per subcatchment | **X.** A node's `LATERAL_INFLOW` lumps runoff, groundwater, dry weather, RDII and external inflow. The system total is `gwInflow`. **ctypes:** `gwater_getState(j, x)`, where `x[2]` is the flow per unit area. | **X.** | `gw->newFlow` (ft/s over the subcatchment). The cumulative is `gw->stats.latFlow`. |
| Deep percolation | **X.** **ctypes:** the system cumulative is `GwaterTotals.lowerPerc`. Per subcatchment, `gw->stats.deepFlow` is readable through a ctypes copy of the `TSubcatch`/`TGroundwater` structs. | **X.** | It is a file-static in `gwater.c` (`LowerLoss`), not stored per subcatchment. |
| Water table and upper-zone moisture | **X** (output file only). **ctypes:** `gwater_getState(j, x)`: `x[0]` is moisture, `x[1]` is water table elevation (ft). | **X.** | `gw->theta`, `gw->bottomElev + gw->lowerDepth`. |
| Set the water table | **X.** **ctypes:** `gwater_setState` works but books nothing. A test model's groundwater continuity error went from 0.008% to −7.14%. Booking the change with `massbal_updateGwaterTotals` brought it back to 0.012%. | **X.** | `gw->lowerDepth`. `maxInfilVol` must follow it. |
| Set groundwater inflow to a node | **I.** `node_set_total_inflow` is booked as external inflow, not groundwater. **ctypes:** `gwater_readFlowExpression` with `LAT` replaces the lateral-flow expression at run time. | **I.** A node lateral inflow setter, also booked as external. | `gw->newFlow`, `Node[n].newLatFlow`. |
| Set deep percolation (bottom boundary) | **X.** **ctypes:** `gwater_readFlowExpression` with `DEEP`, called once a day. The booked flux matched the set value, and continuity stayed at 0.004%. The expression may use the water table (`HGW`), so a head-dependent leakage against MODFLOW's head works. | **X.** | `LowerLoss` in `getFluxes` (`gwater.c`). |
| Storage-unit seepage | **Read only.** `storage_get_stats().exfilLosses` gives the volume. Seepage is Green-Ampt from the input file. | **X** for storage. Conduit seepage rate is settable. | Seepage leaves SWMM entirely. It is not linked to SWMM's aquifer. |

**How these were checked.** The ctypes routes were checked in a throwaway probe: a 10-day, one-subcatchment model
with an aquifer, stepped one day at a time on swmm-toolkit 0.17.0. The probe isn't in this repository. If a route is
adopted, it should come back as tests here.

The same probe showed a timing effect. A DEEP flux set at midnight took effect at the next runoff step, so part of
it landed in the next day. One day booked 0.000486 in/hr against 0.0005 set, and the next booked 0.002056 against
0.002. Nothing was lost; it was only shifted. A ledger should pass on what SWMM booked (differences of SWMM's
cumulative totals), not what was set. This package does the same for everything it exposes.

## Bowers Beach

Erukubami, Farnum and Voter (2026), [HydroShare 967c1000](https://www.hydroshare.org/resource/967c100072ac412589ccfd26e57b7975/),
coupled SWMM and MODFLOW 6 at Bowers Beach, Delaware, with daily exchange:

- subcatchment infiltration became MODFLOW recharge, one day later;
- groundwater drainage went into SWMM junctions;
- head-dependent sewer leakage went to MODFLOW's WEL package.

Their README says stock pyswmm lacks the groundwater hooks. The patched solver is on branch `modflow-coupling` of
github.com/Omowumieru/Stormwater-Management-Model, forked from AustinFarnum's fork and built on OWA develop. It adds
three calls to `toolkit.c`:

- `swmm_getGWaterState(i, *state)`: moisture, water table elevation, lateral flow and maximum infiltration volume;
- `swmm_setGWaterState(i, *state)`: a partial update, with −999 meaning "leave as is";
- `swmm_setGWaterEqn(i, "LAT"|"DEEP", expr)`: sets the flow expression at run time.

Their forks of swmm-python and pyswmm expose these as `gw_get_state`, `gw_set_state` and `gw_set_custom_eqns`, and as
`Subcatchment.gw_state` and `gw_eqn`.

What we noticed reading their diff:

- Setting the state books no mass balance. That is the −7% above.
- `maxInfilVol` is converted as a volume, though it is a depth.
- Lateral flow is returned per unit area, not as a flow.
- The getter fails on a subcatchment with no aquifer.
- The set state writes `oldFlow`, not `newFlow`.

None of it has been proposed upstream. Not verified: which of these calls their coupling loop actually uses. Their
30.7 MB bundle wasn't downloaded.

## The patch, if one is built

Put the logic in `gwater.c`, where `getFluxes`, `XTOL` and the file-statics live, and expose it from `toolkit.c`.
SWMM holds everything internally in ft, ft/s and ft3.

```c
typedef struct { double theta, wtElev, latFlow, deepFlow, evapRate; } SM_GWState;   // LENGTH, FLOW (x area), RAINFALL
typedef struct { double infil, evap, latFlow, deepFlow, external; } SM_GWTotals;    // VOLUME, cumulative

int swmm_getGWState (int j, SM_GWState *s);
int swmm_getGWTotals(int j, SM_GWTotals *t);
int swmm_setGWWaterTable(int j, double elev);           // booked, below
int swmm_setGWDeepFlux (int j, double rate, int on);    // on = 0 restores the input's own
int swmm_setGWFlowExpr (int j, int type, const char *expr);
```

Every call returns an error for a subcatchment without an aquifer. Inside SWMM:

1. **Store the deep loss.** Add `deepLoss`, `apiDeepFlux`, `apiDeepOn` and `extVol` to `TGroundwater`. Store
   `LowerLoss` per subcatchment after `getFluxes`.
2. **Override the deep flux.** In `getFluxes`, use the set value when `apiDeepOn`. Keep the cap on downward loss.
   Add a cap on upward flux at the room left in the aquifer, so the state clamp at `TotalDepth − XTOL` can't throw
   water away silently.
3. **Book a set water table.** `swmm_setGWWaterTable`:
   - clamps the depth;
   - recomputes `maxInfilVol`;
   - books the volume change as a new `GwaterTotals.external` term, which `massbal_getGwaterError` counts and the
     report prints;
   - leaves `oldFlow` and `newFlow` alone.
4. **Routing needs no change.** Its `gwInflow` already comes from `gw->oldFlow` and `newFlow`.
5. **Bindings.** SWIG renames and struct typemaps in swmm-python, as for `SM_SubcatchStats`. Bowers Beach's diff is a
   worked example.

## Which way to link, whichever route

- **Link by flux, not by overwriting state.** SWMM's deep percolation becomes a head-dependent leakage against
  MODFLOW's head for the day, through the DEEP expression or a deep-flux setter. MODFLOW gets the volume SWMM booked,
  as recharge. Each model closes its own balance by construction. Overwriting the water table needs the same volume
  taken out of MODFLOW, or the two models count that storage twice.
- **One owner for groundwater drainage.** Either SWMM's lateral-flow equation or MODFLOW's drains and rivers, never
  both. If MODFLOW owns it, set SWMM's `A1 = A2 = A3 = 0`.
- **Simplest first step, no hooks at all:** give the footprint's subcatchments no SWMM aquifer, and pass SWMM's
  infiltration to MODFLOW as recharge. It needs nothing beyond this package. It overstates recharge by the water that
  would evaporate from the soil, so treat it as an upper bound (see `basinledger-coupling.md`).

The ctypes route is enough for a study on a pinned swmm-toolkit 0.17.0, with a start-up check that the struct copy
reads what `gwater_getState` reads. A patch upstream is the lasting route.

## Status of the projects (as of November 30, 2026)

- **epaswmm (EPA).**
  - 5.3.0.dev0 to dev9 were published to PyPI; dev9 on April 10, 2025.
  - Its source is only on the `bug_fixes` branch of USEPA/Stormwater-Management-Model, last commit April 10, 2025.
  - It targets a new SWMM 5.3.0 API: generic `swmm_getValue`/`swmm_setValue` with property codes, plus
    `swmm_stride`. That API has an aquifer object type but no groundwater properties.
  - The repository was last pushed May 1, 2025, and community pull requests from Oct–Nov 2026 are unreviewed. It
    looks stalled.
- **pyswmm and swmm-toolkit.**
  - Active: pyswmm 2.2.0 came out October 1, 2026, with commits through mid-November 2026.
  - No groundwater getters or setters have been proposed or merged.
- **eWaterCycle `swmm-bmi`.** No groundwater support.
- **HydroCouple "OpenSWMM" (6.0.0-alpha).** An active C++ rewrite. It has a 2D groundwater mesh with head boundaries
  and its own ledger, but it is a different model from SWMM 5's lumped aquifer, and still alpha.
