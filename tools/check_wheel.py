"""Build the wheel and check it the way a user gets it: installed with nothing else into a new environment, away
from the source checkout, and run against the whole test suite.

    uv run python tools/check_wheel.py [--out dist]

The wheel is built by uv and installed by uv, with pytest, into a new virtual environment. The tests are copied to
a folder outside the checkout and run there with that environment's Python, so `import epaswmm_bmi` can only find
the installed wheel. On macOS the toolkit's libraries are ad-hoc signed first if the system would refuse them
(see README, Install). Prints the wheel's path.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=ROOT / "dist")
    a = ap.parse_args(argv)
    uv = shutil.which("uv")
    if uv is None:
        raise SystemExit("uv not found")

    a.out.mkdir(parents=True, exist_ok=True)
    before = set(a.out.glob("*.whl"))
    subprocess.run([uv, "build", "--wheel", "-o", str(a.out), str(ROOT)], check=True)
    wheel, = set(a.out.glob("*.whl")) - before
    print(f"built {wheel.name}")

    with tempfile.TemporaryDirectory(prefix="epaswmm-bmi-wheel-", ignore_cleanup_errors=True) as tmp:
        tmp = Path(tmp)
        venv = tmp / "venv"
        subprocess.run([uv, "venv", "-q", "--python", f"{sys.version_info.major}.{sys.version_info.minor}", str(venv)],
                       check=True)
        py = venv / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
        subprocess.run([uv, "pip", "install", "-q", "--python", str(py), str(wheel), "pytest"], check=True)
        _sign_if_refused(py, tmp)
        shutil.copytree(ROOT / "tests", tmp / "tests", ignore=shutil.ignore_patterns("runs", "__pycache__"))
        r = subprocess.run([str(py), "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests"], cwd=tmp)
        if r.returncode:
            return r.returncode
        where = subprocess.run([str(py), "-c", "import epaswmm_bmi; print(epaswmm_bmi.__file__)"],
                               cwd=tmp, capture_output=True, text=True, check=True).stdout.strip()
        if str(ROOT) in where:
            print(f"the tests imported the checkout, not the wheel: {where}", file=sys.stderr)
            return 1
        print(f"the tests ran on the installed wheel ({where})")
    print(wheel)
    return 0


def _sign_if_refused(py: Path, cwd: Path) -> None:
    """On macOS, ad-hoc sign swmm-toolkit's libraries if importing it gets Python killed (README, Install)."""
    if sys.platform != "darwin":
        return
    r = subprocess.run([str(py), "-c", "import swmm.toolkit.solver"], cwd=cwd)
    if r.returncode >= 0:
        return
    site = subprocess.run([str(py), "-c", "import sysconfig; print(sysconfig.get_paths()['purelib'])"],
                          capture_output=True, text=True, check=True).stdout.strip()
    libs = [p for p in (Path(site) / "swmm" / "toolkit").iterdir() if p.suffix in (".so", ".dylib")]
    print(f"importing swmm.toolkit was refused (signal {-r.returncode}); signing {len(libs)} libraries ad hoc")
    subprocess.run(["codesign", "--force", "-s", "-", *map(str, libs)], check=True)


if __name__ == "__main__":
    sys.exit(main())
