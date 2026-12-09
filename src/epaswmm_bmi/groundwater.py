"""SWMM's aquifers during a run, through the symbols swmm-toolkit's ``libswmm5`` exports (docs/groundwater-hooks.md).

No public API of swmm-toolkit 0.17.0 reads or sets a subcatchment's aquifer. Its ``libswmm5`` exports SWMM's internal
functions and globals, so this module reads them with ctypes, on copies of SWMM 5.2.4's structs (``objects.h`` at
the OpenWaterAnalytics commit ``ebbce38``, the solver in swmm-toolkit 0.17.0):

- each subcatchment's aquifer state and its own cumulative totals (``TGroundwater.stats``: deep percolation and
  lateral outflow, as depths over the subcatchment, the same terms SWMM books in ``GwaterTotals``);
- SWMM's groundwater totals (``GwaterTotals``);
- the deep percolation's flow expression, replaced during the run (``gwater_readFlowExpression`` with ``DEEP``, as
  the ``[GWF]`` section's own lines are read), so SWMM computes and books the deep flux itself at every runoff step.

The structs are a copy, so they hold only for the swmm-toolkit versions in ``VERIFIED``. Elsewhere the hooks aren't
loaded and the aquifer variables aren't offered. Every model opened is checked once more: each subcatchment's name and
area read through the structs must match swmm-toolkit's API, and each aquifer's water table must match SWMM's own
``gwater_getState``; a mismatch refuses the hooks.
"""

from __future__ import annotations

import ctypes as C
import math
import sys
from importlib import metadata
from pathlib import Path

VERIFIED = ("0.17.0",)


class TSubarea(C.Structure):
    _fields_ = [
        ("routeTo", C.c_int), ("fOutlet", C.c_double), ("N", C.c_double), ("fArea", C.c_double),
        ("dStore", C.c_double), ("alpha", C.c_double), ("inflow", C.c_double), ("runoff", C.c_double),
        ("depth", C.c_double),
    ]


class TGWaterStats(C.Structure):
    _fields_ = [(n, C.c_double) for n in (
        "infil", "evap", "latFlow", "deepFlow", "avgUpperMoist", "finalUpperMoist", "avgWaterTable",
        "finalWaterTable", "maxFlow")]


class TGroundwater(C.Structure):
    _fields_ = [("aquifer", C.c_int), ("node", C.c_int)] + [(n, C.c_double) for n in (
        "surfElev", "a1", "b1", "a2", "b2", "a3", "fixedDepth", "nodeElev", "bottomElev", "waterTableElev",
        "upperMoisture", "theta", "lowerDepth", "oldFlow", "newFlow", "evapLoss", "maxInfilVol")] + [
        ("stats", TGWaterStats)]


class TSubcatch(C.Structure):
    _fields_ = [
        ("ID", C.c_char_p), ("rptFlag", C.c_int), ("gage", C.c_int), ("outNode", C.c_int),
        ("outSubcatch", C.c_int), ("infilModel", C.c_int), ("infil", C.c_int), ("subArea", TSubarea * 3),
        ("width", C.c_double), ("area", C.c_double), ("fracImperv", C.c_double), ("slope", C.c_double),
        ("curbLength", C.c_double), ("initBuildup", C.c_void_p), ("landFactor", C.c_void_p),
        ("groundwater", C.POINTER(TGroundwater)), ("gwLatFlowExpr", C.c_void_p), ("gwDeepFlowExpr", C.c_void_p),
        ("snowpack", C.c_void_p), ("nPervPattern", C.c_int), ("dStorePattern", C.c_int), ("infilPattern", C.c_int),
        ("lidArea", C.c_double), ("rainfall", C.c_double), ("evapLoss", C.c_double), ("infilLoss", C.c_double),
        ("runon", C.c_double), ("oldRunoff", C.c_double), ("newRunoff", C.c_double), ("oldSnowDepth", C.c_double),
        ("newSnowDepth", C.c_double), ("oldQual", C.c_void_p), ("newQual", C.c_void_p),
        ("pondedQual", C.c_void_p), ("concPonded", C.c_void_p), ("totalLoad", C.c_void_p),
        ("surfaceBuildup", C.c_void_p),
    ]


class TGwaterTotals(C.Structure):
    _fields_ = [(n, C.c_double) for n in (
        "infil", "upperEvap", "lowerEvap", "lowerPerc", "gwater", "initStorage", "finalStorage", "pctError")]


def _library() -> tuple[C.CDLL | None, str]:
    """swmm-toolkit's libswmm5, or None and why not."""
    try:
        version = metadata.version("swmm-toolkit")
    except metadata.PackageNotFoundError:
        return None, "swmm-toolkit's version can't be read"
    if version not in VERIFIED:
        return None, (f"swmm-toolkit {version}: the aquifer hooks copy SWMM's structs as built in swmm-toolkit "
                      f"{', '.join(VERIFIED)}, and aren't used with another version")
    from swmm import toolkit
    folder = Path(toolkit.__file__).parent
    names = {"darwin": "libswmm5.dylib", "win32": "swmm5.dll"}.get(sys.platform, "libswmm5.so")
    path = folder / names
    if not path.exists():
        return None, f"no {names} in {folder}"
    try:
        lib = C.CDLL(str(path))
        for sym in ("Subcatch", "GwaterTotals", "gwater_getState", "gwater_getVolume", "gwater_readFlowExpression"):
            getattr(lib, sym)
    except (OSError, AttributeError) as e:
        # Windows' swmm5.dll exports only SWMM's API, not its internals
        return None, f"{path.name} doesn't export SWMM's groundwater internals ({e})"
    lib.gwater_getState.argtypes = [C.c_int, C.POINTER(C.c_double)]
    lib.gwater_getState.restype = None
    lib.gwater_getVolume.argtypes = [C.c_int]
    lib.gwater_getVolume.restype = C.c_double
    lib.gwater_readFlowExpression.argtypes = [C.POINTER(C.c_char_p), C.c_int]
    lib.gwater_readFlowExpression.restype = C.c_int
    return lib, ""


_LIB, WHY_NOT = _library()


class Hooks:
    """The aquifer hooks on the model swmm-toolkit has open. Internal units throughout (ft, ft2, ft/s)."""

    def __init__(self, ids: list[str], areas_ft2: list[float]):
        if _LIB is None:
            raise RuntimeError(WHY_NOT)
        self._lib = _LIB
        self._sub = C.POINTER(TSubcatch).in_dll(_LIB, "Subcatch")
        self._tot = TGwaterTotals.in_dll(_LIB, "GwaterTotals")
        self.n = len(ids)
        for j, (name, a) in enumerate(zip(ids, areas_ft2)):
            s = self._sub[j]
            got = s.ID.decode("utf-8", "surrogateescape") if s.ID else None
            if got != name or not math.isclose(s.area, a, rel_tol=1e-9, abs_tol=1e-9):
                raise RuntimeError(f"SWMM's subcatchment {j} reads as {got!r}, {s.area} ft2 through the structs and "
                                   f"{name!r}, {a} ft2 through the API: the struct copy doesn't match this solver")
        self.has = [bool(self._sub[j].groundwater) for j in range(self.n)]
        for j in self.indices():
            x = self.state(j)
            g = self._sub[j].groundwater.contents
            if not math.isclose(x[1], g.bottomElev + g.lowerDepth, rel_tol=1e-12, abs_tol=1e-9) or x[0] != g.theta:
                raise RuntimeError(f"subcatchment {ids[j]!r}: SWMM's gwater_getState and the struct copy disagree "
                                   "on its aquifer; the struct copy doesn't match this solver")

    def indices(self) -> list[int]:
        return [j for j, h in enumerate(self.has) if h]

    def state(self, j: int) -> tuple[float, float, float, float]:
        """SWMM's own gwater_getState: upper-zone moisture, water table elevation (ft), lateral flow (ft/s over the
        subcatchment), the infiltration the upper zone can take (ft)."""
        x = (C.c_double * 4)()
        self._lib.gwater_getState(j, x)
        return x[0], x[1], x[2], x[3]

    def gw(self, j: int) -> TGroundwater:
        return self._sub[j].groundwater.contents

    def area(self, j: int) -> float:
        return self._sub[j].area

    def volume(self, j: int) -> float:
        """Water held in the aquifer, ft (depth over the subcatchment)."""
        return self._lib.gwater_getVolume(j)

    def totals(self) -> TGwaterTotals:
        return self._tot

    def set_deep_expression(self, name: str, expr: str) -> None:
        """Replace a subcatchment's deep percolation expression (user units: in/hr or mm/hr, of the GWF variables),
        as SWMM reads a ``[GWF]`` line ``<name> DEEP <expr>``."""
        toks = (C.c_char_p * 3)(name.encode("utf-8", "surrogateescape"), b"DEEP", expr.encode("ascii"))
        err = self._lib.gwater_readFlowExpression(toks, 3)
        if err:
            raise RuntimeError(f"SWMM refused the deep percolation expression {expr!r} for {name!r} (error {err})")
