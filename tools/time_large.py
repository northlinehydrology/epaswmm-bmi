"""Time the wrapper against SWMM alone on a long chain of subcatchments, junctions and pipes.

    uv run python tools/time_large.py [N]      # N subcatchments, junctions and pipes (default 500)

Two days, dynamic wave with a variable step, one pollutant. Prints SWMM alone and the wrapper run a day at a time
(mark, update_until midnight, read a day's volume), and the first six hours stepped by update(), with and without
the last-update_ totals (README, Performance).
"""

from __future__ import annotations

import sys
import tempfile
import time
from pathlib import Path

import numpy as np
from swmm.toolkit import solver as S

from epaswmm_bmi import SwmmBmi


def chain_inp(n: int) -> str:
    """A chain of n subcatchments, each draining to its own junction on one trunk line to an outfall."""
    L = ["""[OPTIONS]
FLOW_UNITS CMS
INFILTRATION HORTON
FLOW_ROUTING DYNWAVE
START_DATE 06/01/2026
START_TIME 00:00:00
END_DATE 06/03/2026
END_TIME 00:00:00
REPORT_STEP 01:00:00
WET_STEP 00:01:00
DRY_STEP 00:15:00
ROUTING_STEP 30
VARIABLE_STEP 0.75
MIN_SURFAREA 1.167
THREADS 1

[RAINGAGES]
RG1 INTENSITY 0:15 1.0 TIMESERIES TS1

[SUBCATCHMENTS]"""]
    L += [f"S{i} RG1 J{i} 0.5 60 70 1.0 0" for i in range(n)]
    L += ["", "[SUBAREAS]"] + [f"S{i} 0.012 0.15 1.27 5.08 25 OUTLET" for i in range(n)]
    L += ["", "[INFILTRATION]"] + [f"S{i} 76.2 6.35 4 7 0" for i in range(n)]
    L += ["", "[JUNCTIONS]"] + [f"J{i} {100 - 0.05 * i:.3f} 3 0 0 0" for i in range(n)]
    L += ["", "[OUTFALLS]", f"OUT {100 - 0.05 * n - 0.1:.3f} FREE NO", "", "[CONDUITS]"]
    L += [f"C{i} J{i} {f'J{i + 1}' if i < n - 1 else 'OUT'} 50 0.013 0 0 0 0" for i in range(n)]
    L += ["", "[XSECTIONS]"] + [f"C{i} CIRCULAR {0.3 + 1.5 * i / n:.3f} 0 0 0 1" for i in range(n)]
    L += ["", "[POLLUTANTS]", "TSS MG/L 0 0 0 0 NO * 0 0 0", "", "[LANDUSES]", "urban 0 0 0", "", "[COVERAGES]"]
    L += [f"S{i} urban 100" for i in range(n)]
    L += ["", "[BUILDUP]", "urban TSS NONE 0 0 0 AREA", "", "[WASHOFF]", "urban TSS EMC 50 0 0 0", "",
          "[TIMESERIES]"]
    for k in range(2 * 96 + 1):
        h = k / 4
        d, rem = divmod(k, 96)
        hh, qq = divmod(rem, 4)
        L.append(f"TS1 06/{1 + d:02d}/2026 {hh:02d}:{qq * 15:02d} {20 * max(0.0, 1 - abs(h - 8) / 2)}")
    L += ["", "[REPORT]", "INPUT NO", "CONTROLS NO", ""]
    return "\n".join(L)


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    n = int(argv[0]) if argv else 500
    with tempfile.TemporaryDirectory(prefix="epaswmm-bmi-time-", ignore_cleanup_errors=True) as tmp:
        f = str(Path(tmp) / f"chain{n}.inp")
        Path(f).write_text(chain_inp(n))

        t = time.perf_counter()
        S.swmm_open(f, f + ".a.rpt", f + ".a.out")
        S.swmm_start(True)
        while S.swmm_stride(86400) > 0:
            pass
        S.swmm_end()
        S.swmm_close()
        alone = time.perf_counter() - t

        t = time.perf_counter()
        m = SwmmBmi()
        m.initialize(f)
        out = np.empty(1)
        while m.get_current_time() < m.get_end_time():
            m.mark()
            m.update_until(m.next_midnight())
            m.get_value("outfall_water__since-mark_time_integral_of_volume_flow_rate", out)
        m.finalize()
        by_day = time.perf_counter() - t

        steps = {}
        for last_update in (True, False):
            t = time.perf_counter()
            m = SwmmBmi(last_update=last_update)
            m.initialize(f)
            k = 0
            while m.get_current_time() < 6 * 3600:
                m.update()
                k += 1
            m.finalize()
            steps[last_update] = (time.perf_counter() - t, k)

        k = steps[True][1]
        t = time.perf_counter()
        S.swmm_open(f, f + ".b.rpt", f + ".b.out")
        S.swmm_start(True)
        for _ in range(k):
            S.swmm_step()
        S.swmm_end()
        S.swmm_close()
        alone_steps = time.perf_counter() - t

    print(f"{n} subcatchments, junctions and pipes, two days")
    print(f"  SWMM alone:                 {alone:6.2f} s")
    print(f"  wrapper, a day at a time:   {by_day:6.2f} s")
    print(f"  first 6 h, {k} steps by update():")
    print(f"    SWMM alone:               {alone_steps:6.2f} s")
    print(f"    wrapper:                  {steps[True][0]:6.2f} s")
    print(f"    wrapper, last_update off: {steps[False][0]:6.2f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
