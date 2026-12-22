"""Run the test campus one day at a time and print each day's water, as a ledger would book it.

    uv run python examples/daily.py [FLOW_UNITS]

The campus is the model in tests/models.py: three subcatchments, a pond, two
outfalls, two storms. Any of SWMM's six flow units gives the same SI numbers to
about 1e-4 (SWMM's own rounding when it reads the inputs).
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from models import write_campus  # noqa: E402

from epaswmm_bmi import SINCE_MARK, SwmmBmi, windowed  # noqa: E402


def day_values(m: SwmmBmi, name: str) -> np.ndarray:
    out = np.empty(m.get_grid_size(m.get_var_grid(name)))
    return m.get_value(windowed(name, SINCE_MARK), out)


def main(flow_units: str = "CMS") -> None:
    inp = write_campus(Path(__file__).parent / "runs", flow_units)
    m = SwmmBmi()
    m.initialize(str(inp))
    try:
        print(f"{'day':>4} {'rain':>8} {'infil':>8} {'evap':>7} {'OUT1':>8} {'OUT2':>8} {'flood':>7} {'TSS kg':>7}"
              "   (m3 unless marked)")
        day = 0
        while m.get_current_time() < m.get_end_time():
            m.mark()
            m.update_until(m.next_midnight())
            day += 1
            rain = day_values(m, "land_surface_water__time_integral_of_precipitation_leq-volume_flow_rate")[0]
            infil = day_values(m, "subcatchment_water__time_integral_of_infiltration_volume_flow_rate").sum()
            evap = day_values(m, "land_surface_water__time_integral_of_evaporation_volume_flow_rate")[0]
            out = day_values(m, "outfall_water__time_integral_of_volume_flow_rate")
            flood = day_values(m, "node_water__time_integral_of_flooding_volume_flow_rate").sum()
            tss = day_values(m, "outfall_water_tss__time_integral_of_mass_flow_rate").sum()
            print(f"{day:>4} {rain:8.1f} {infil:8.1f} {evap:7.1f} {out[0]:8.1f} {out[1]:8.1f} {flood:7.1f} {tss:7.2f}")
        c = m.continuity()
        print("\nrun totals (m3):")
        for part, terms in c.items():
            print(f"  {part}: " + ", ".join(f"{k} {v:.1f}" for k, v in terms.items() if k != "swmm_error_pct")
                  + f", SWMM's error {terms['swmm_error_pct']:.3f}%")
    finally:
        m.finalize()
    print(f"\nSWMM's report: {m.rpt_path}")


if __name__ == "__main__":
    main(*sys.argv[1:])
