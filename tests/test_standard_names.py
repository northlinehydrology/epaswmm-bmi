"""Every variable name is a CSDMS Standard Name in form, and docs/standard-names.md lists each one with its status
against the CSDMS registry, pinned in tests/data/csdms_names.txt."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from epaswmm_bmi import SwmmBmi
from epaswmm_bmi import added as A
from epaswmm_bmi import groundwater as G

from models import write_campus, write_features

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs" / "standard-names.md"
REGISTRY = Path(__file__).resolve().parent / "data" / "csdms_names.txt"

# the CSDMS Standard Names grammar (the registry's README; the standard_names package)
CSN = re.compile(r"^[a-z]([a-zA-Z0-9~-]|_(?!_))*(__)[a-z0-9]([a-z0-9~-]|_(?!_))*[a-z0-9]$")
POLLUTANT = "<pollutant>"


def _registry() -> set[str]:
    lines = REGISTRY.read_text(encoding="utf-8").splitlines()
    return {s.strip() for s in lines if s.strip() and not s.startswith("#")}


@pytest.fixture(scope="module")
def bmi(tmp_path_factory):
    """Every name the BMI returns, on the campus with everything on that this platform offers, and on the campus in
    winter, which adds a count pollutant (E. coli, #/L): (outputs, inputs, units, pollutant slugs)."""
    folder = tmp_path_factory.mktemp("names")
    outs, ins, units, slugs = [], [], {}, []
    for write, kw in ((write_campus, {"added_water": None if A.WHY_NOT else True}), (write_features, {})):
        m = SwmmBmi(**kw)
        m.initialize(str(write(folder, "CMS")))
        try:
            got = m.get_output_var_names()
            outs += [n for n in got if n not in outs]
            ins += [n for n in m.get_input_var_names() if n not in ins]
            units.update({n: m.get_var_units(n) for n in got})
            slugs += [s for s in m._pslug if s not in slugs]
        finally:
            m.finalize()
    return outs, ins, units, slugs


def _generic(name: str, slugs: list[str]) -> str:
    for s in slugs:
        name = name.replace(f"_{s}__", f"_{POLLUTANT}__")
    return name


def _table() -> dict[str, dict[str, str]]:
    rows = {}
    for line in DOC.read_text(encoding="utf-8").splitlines():
        if not line.startswith("| `"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        assert len(cells) == 7, f"a row of {len(cells)} cells: {line}"
        name, io, units, status, closest, model, meaning = cells
        name = name.strip("`")
        assert name not in rows, f"{name} is listed twice"
        rows[name] = {"io": io, "units": units, "status": status, "closest": closest.strip("`"), "model": model,
                      "meaning": meaning}
    return rows


def test_registry_is_pinned():
    names = _registry()
    assert len(names) == 3066
    assert "atmosphere_water__precipitation_leq-volume_flux" in names
    assert "7f971e5a003bf97d597f96cab04a3418c3037202" in REGISTRY.read_text(encoding="utf-8")


def test_names_pass_the_grammar(bmi):
    outs, ins, _, _ = bmi
    assert set(ins) <= set(outs)
    bad = [n for n in outs if not CSN.match(n)]
    assert not bad, f"not CSDMS Standard Names in form: {bad}"


@pytest.mark.skipif(not DOC.exists(), reason="needs the source checkout")
def test_table_lists_exactly_the_names(bmi):
    outs, ins, units, slugs = bmi
    have = {_generic(n, slugs) for n in outs}
    rows = _table()
    # names this platform doesn't offer (README, Variables): the aquifers' and the added water's
    gated = {n for n in rows if (G.WHY_NOT and "_aquifer" in n) or (A.WHY_NOT and "~added" in n)}
    assert not have - set(rows), f"returned by the BMI, not in docs/standard-names.md: {sorted(have - set(rows))}"
    extra = set(rows) - have - gated
    assert not extra, f"in docs/standard-names.md, not returned by the BMI: {sorted(extra)}"
    for n in outs:
        row = rows[_generic(n, slugs)]
        assert row["io"] == ("in" if n in ins else "out"), n
        assert units[n] == row["units"].split(" (")[0], f"{n}: units {units[n]!r}, the table says {row['units']!r}"
        assert row["model"] and row["meaning"], n


@pytest.mark.skipif(not DOC.exists(), reason="needs the source checkout")
def test_status_matches_the_registry():
    registry = _registry()
    rows = _table()
    for name, row in rows.items():
        assert CSN.match(name.replace(POLLUTANT, "tss")), f"not a CSDMS Standard Name in form: {name}"
        want = "registry" if name in registry else "new"
        assert row["status"] == want, f"{name}: status {row['status']!r}, the registry says {want!r}"
        if row["closest"]:
            assert row["status"] == "new", f"{name} is on the registry; it needs no closest name"
            assert row["closest"] in registry, f"{name}: closest name {row['closest']!r} isn't on the registry"
    n_reg = sum(r["status"] == "registry" for r in rows.values())
    text = DOC.read_text(encoding="utf-8")
    assert f"There are {len(rows)} names: {n_reg} on the registry, {len(rows) - n_reg} new." in text


def test_a_pollutant_is_named_by_its_units(bmi):
    """A mass pollutant (MG/L, UG/L) has the mass names; a count pollutant (#/L) the number names, in count units."""
    outs, _, units, _ = bmi
    for p, q, conc, rate, total in (("tss", "mass", "kg m-3", "kg s-1", "kg"),
                                    ("ecoli", "number", "count m-3", "count s-1", "count")):
        other = "number" if q == "mass" else "mass"
        assert units[f"outfall_water_{p}__{q}_concentration"] == conc
        assert units[f"outfall_water_{p}__{q}_flow_rate"] == rate
        for w in ("", "since-mark_", "last-update_"):
            assert units[f"outfall_water_{p}__{w}time_integral_of_{q}_flow_rate"] == total
            assert units[f"subcatchment_water_{p}__{w}time_integral_of_washoff_{q}_flow_rate"] == total
        assert not [n for n in outs if n.startswith(f"outfall_water_{p}__") and f"{other}_" in n], p
        assert not [n for n in outs if n.startswith(f"subcatchment_water_{p}__") and f"{other}_" in n], p
