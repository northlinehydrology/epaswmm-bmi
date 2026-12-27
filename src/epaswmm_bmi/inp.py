"""The few things the wrapper needs from a SWMM input file that the toolkit doesn't give.

swmm-toolkit has no call for a pollutant's concentration units or for the map
coordinates of nodes, subcatchments and gages. Both are read here from the .inp
text. Nothing else is taken from the file; the model itself is SWMM's own reading.
"""

from __future__ import annotations

from pathlib import Path


def read_sections(path: str | Path) -> dict[str, list[list[str]]]:
    """Each [SECTION] of an .inp file as lists of tokens, comments dropped.

    Read as UTF-8 with bytes that aren't UTF-8 kept as surrogate escapes, which is how swmm-toolkit hands back
    object names: a name in a Latin-1 file then reads the same here as from the toolkit.
    """
    sections: dict[str, list[list[str]]] = {}
    current = None
    for raw in Path(path).read_text(encoding="utf-8", errors="surrogateescape").splitlines():
        line = raw.split(";", 1)[0].strip()
        if not line:
            continue
        if line.startswith("[") and "]" in line:
            current = line[1 : line.index("]")].strip().upper()
            sections.setdefault(current, [])
            continue
        if current is not None:
            sections[current].append(_tokens(line))
    return sections


def _tokens(line: str) -> list[str]:
    """Split on whitespace, keeping double-quoted names whole."""
    out, word, quoted = [], [], False
    for ch in line:
        if ch == '"':
            quoted = not quoted
        elif ch.isspace() and not quoted:
            if word:
                out.append("".join(word))
                word = []
        else:
            word.append(ch)
    if word:
        out.append("".join(word))
    return out


def variable_step(sections: dict[str, list[list[str]]]) -> bool:
    """Whether SWMM routes with a variable step: dynamic wave with VARIABLE_STEP above 0 (dynwave.c,
    dynwave_getRoutingStep; SWMM's default is 0, a fixed step)."""
    opts = {row[0].upper(): row[1] for row in sections.get("OPTIONS", []) if len(row) >= 2}
    try:
        courant = float(opts.get("VARIABLE_STEP", "0"))
    except ValueError:
        return False
    return opts.get("FLOW_ROUTING", "KINWAVE").upper() == "DYNWAVE" and courant > 0.0


def averaged_report(sections: dict[str, list[list[str]]]) -> bool:
    """Whether SWMM saves averaged results over each reporting step ([REPORT] AVERAGES YES; the default is NO)."""
    for row in sections.get("REPORT", []):
        if len(row) >= 2 and row[0].upper() == "AVERAGES":
            return row[1].upper() == "YES"
    return False


def pollutant_units(sections: dict[str, list[list[str]]]) -> dict[str, str]:
    """Pollutant name -> concentration units (MG/L, UG/L or #/L)."""
    out = {}
    for tok in sections.get("POLLUTANTS", []):
        if len(tok) >= 2:
            out[tok[0]] = tok[1].upper()
    return out


def shared_rain_series(sections: dict[str, list[list[str]]]) -> list[tuple[str, list[str], str]]:
    """Rain gages that read the same time series, as (first gage, later gages, series).

    SWMM makes each later gage a co-gage of the first (gage.c, gage_validate): the series is read once, for the
    first, and the others take its rain. Names are matched without case, as SWMM matches them.
    """
    groups: dict[str, list[str]] = {}
    series: dict[str, str] = {}
    for tok in sections.get("RAINGAGES", []):
        if len(tok) >= 6 and tok[4].upper() == "TIMESERIES":
            key = tok[5].upper()
            groups.setdefault(key, []).append(tok[0])
            series.setdefault(key, tok[5])
    return [(g[0], g[1:], series[k]) for k, g in groups.items() if len(g) > 1]


def coordinates(sections: dict[str, list[list[str]]]) -> dict[str, dict[str, tuple[float, float]]]:
    """Map coordinates in the model's own map units.

    Nodes from [COORDINATES], gages from [SYMBOLS], subcatchments as the mean of
    their [POLYGONS] vertices. A missing object has no entry.
    """
    out: dict[str, dict[str, tuple[float, float]]] = {"node": {}, "gage": {}, "subcatchment": {}}
    for tok in sections.get("COORDINATES", []):
        if len(tok) >= 3:
            out["node"][tok[0]] = (float(tok[1]), float(tok[2]))
    for tok in sections.get("SYMBOLS", []):
        if len(tok) >= 3:
            out["gage"][tok[0]] = (float(tok[1]), float(tok[2]))
    verts: dict[str, list[tuple[float, float]]] = {}
    for tok in sections.get("POLYGONS", []):
        if len(tok) >= 3:
            verts.setdefault(tok[0], []).append((float(tok[1]), float(tok[2])))
    for name, v in verts.items():
        out["subcatchment"][name] = (sum(p[0] for p in v) / len(v), sum(p[1] for p in v) / len(v))
    return out
