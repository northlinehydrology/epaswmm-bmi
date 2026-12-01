"""CSDMS's BMI conformance tests (bmi-tester) on SwmmBmi, run on the test campus.

    uv run python tools/bmi_conformance.py [FLOW_UNITS | path/to/model.inp]

Runs bmi-tester's stages 1 to 3 (info, time, variables, values and grids) with pytest directly; its `bmi-test`
command doesn't load its own fixtures under current pytest. Three tests are left out because bmi-tester 0.5.10
doesn't know the `points` grid type that BMI 2.0 defines (bmi.readthedocs.io, Model grids), which every SWMM object
grid here is: `test_get_grid_type` checks against a list without it, and `test_grid_x` and `test_grid_y` size
their arrays only for unstructured and rectilinear grids. The point grids' coordinates are checked in this
package's own tests.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LEFT_OUT = ("test_get_grid_type", "test_grid_x", "test_grid_y")


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    arg = argv[0] if argv else "CMS"
    import bmi_tester

    sys.path.insert(0, str(ROOT / "tests"))
    from models import write_campus

    tests = Path(bmi_tester.__file__).parent / "_tests"
    with tempfile.TemporaryDirectory(prefix="epaswmm-bmi-conformance-", ignore_cleanup_errors=True) as tmp:
        if arg.lower().endswith(".inp"):
            shutil.copy(arg, Path(tmp) / "campus.inp")
        else:
            write_campus(Path(tmp), arg, name="campus.inp")
        env = dict(os.environ, BMITEST_CLASS="epaswmm_bmi:SwmmBmi", BMITEST_INPUT_FILE="campus.inp",
                   BMI_VERSION_STRING="2.0")
        cmd = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
               f"--confcutdir={tests}", f"--rootdir={tests}",
               "-k", " and ".join(f"not {t}" for t in LEFT_OUT),
               *(str(tests / s) for s in ("stage_1", "stage_2", "stage_3"))]
        print(f"bmi-tester {bmi_tester.__version__}, stages 1-3, {arg}; left out: {', '.join(LEFT_OUT)}",
              flush=True)
        return subprocess.run(cmd, cwd=tmp, env=env).returncode


if __name__ == "__main__":
    sys.exit(main())
