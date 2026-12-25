from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import pytest

from epaswmm_bmi import SwmmBmi

from models import write_campus

FLOW_UNITS = ("CMS", "LPS", "MLD", "CFS", "GPM", "MGD")


@pytest.fixture
def run(tmp_path):
    """run(flow_units, **model options) -> an initialized SwmmBmi, finalized after the test."""
    opened: list[SwmmBmi] = []

    def make(flow_units="CMS", **kw):
        for m in opened:
            m.finalize()
        path = write_campus(tmp_path, flow_units, **kw)
        m = SwmmBmi()
        m.initialize(str(path))
        opened.append(m)
        return m

    yield make
    for m in opened:
        m.finalize()


# NaN where a subcatchment has no aquifer (the water table), or until set (the head under an aquifer; the step a
# node's set inflow ramped over)
NAN_WITHOUT_AQUIFER = ("subcatchment_aquifer_sat-zone_top__elevation",)
NAN_UNTIL_SET = ("subcatchment_aquifer_bottom_water__hydraulic_head", "node_water~incoming~external__ramp_duration")


def finite(m: SwmmBmi, name: str, v: np.ndarray) -> bool:
    """A variable's values are all numbers, but for the aquifer variables that are NaN by design."""
    if name in NAN_UNTIL_SET:
        return True
    if name in NAN_WITHOUT_AQUIFER:
        return bool(np.all(np.isfinite(v) == np.array(m._gw.has)))
    return bool(np.all(np.isfinite(v)))


def value(m: SwmmBmi, name: str) -> np.ndarray:
    out = np.empty(m.get_grid_size(m.get_var_grid(name)))
    return m.get_value(name, out)


def report_continuity(rpt: Path) -> dict[str, dict[str, tuple[float, ...]]]:
    """SWMM's continuity tables from a report: block -> label -> the numbers printed."""
    text = rpt.read_text()
    out: dict[str, dict[str, tuple[float, ...]]] = {}
    for block in ("Runoff Quantity Continuity", "Flow Routing Continuity", "Groundwater Continuity"):
        i = text.find(block)
        if i < 0:
            continue
        rows = {}
        for line in text[i:].splitlines()[2:]:
            mm = re.match(r"\s+([A-Za-z][A-Za-z ()%]*?)\s*\.+\s+(.*)$", line)
            if not mm:
                break
            rows[mm.group(1).strip()] = tuple(float(x) for x in mm.group(2).split())
        out[block] = rows
    return out
