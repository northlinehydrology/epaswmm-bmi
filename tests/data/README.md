# Test models from elsewhere

Public SWMM models that someone else wrote. `tests/test_models.py` runs every check on each of them, so the wrapper
isn't tested only on models written for it.

| File | Source | What it brings |
|---|---|---|
| `epa_Example1.inp` | EPA's SWMM Example 1, as in swmm-toolkit 0.17.0's tests (`swmm-toolkit/tests/data/test_Example1.inp`) | 8 subcatchments, kinematic wave, a storage unit and a pump, TSS and lead with buildup and washoff (CFS) |
| `epa_Example2.inp` | EPA's SWMM example (titled "Example 5, a simple groundwater example"), as in swmm-toolkit 0.17.0's tests (`test_Example2.inp`) | a bioretention LID, and no links at all. The LID report file name was replaced by `*` so a run writes nothing outside its folder |
| `epa_Example3.inp` | swmm-toolkit 0.17.0's tests (`test_Example3.inp`) | no subcatchments: a storage unit filled by a time series inflow, with a pollutant (CMS) |
| `epa_inlet_drains.inp` | swmm-toolkit 0.17.0's tests (`test_inlet_drains.inp`) | street inlets and dynamic wave (CFS) |
| `pyswmm_full_features.inp` | pyswmm 2.2.0's tests (`model_full_features.inp`) | dynamic wave, a pump, a weir, a storage unit, dry weather and external inflows, flooding (CFS) |
| `pyswmm_lids.inp` | pyswmm 2.2.0's tests (`model_lids.inp`) | three LIDs on one subcatchment, with LID drainage and two pollutants (CFS) |
| `pyswmm_storage_pump_MGD.inp` | pyswmm 2.2.0's tests (`model_storage_pump_MGD.inp`) | storage and a pump in MGD, with a pollutant |

## Licenses

- **swmm-toolkit's test models** are U.S. Government work, not under copyright in the United States (swmm-toolkit's
  `LICENSE.md`).
- **pyswmm's test models** are under pyswmm's BSD 2-Clause license, copyright Bryant E. McDonnell and the pyswmm
  authors. The license is in `LICENSE-pyswmm.txt`.
