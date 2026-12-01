# swmm-toolkit versions

epaswmm-bmi runs on [swmm-toolkit](https://github.com/pyswmm/swmm-python)'s solver API, as published on PyPI, with
no patch. The wrapper relies on exactly what each toolkit getter returns: which totals SWMM converts to the model's
units and which it hands over unconverted, which are volumes and which depths, and how SWMM integrates them
(`docs/swmm-notes.md`). Those are read from the toolkit's source for each version, so a version is supported only
when that reading has been done and the full suite passes on it. `pyproject.toml` pins the supported range.

| swmm-toolkit | SWMM | Solver | Status | Tested on |
|---|---|---|---|---|
| 0.17.0 | 5.2.4 | OWA `ebbce38` (Jan 21, 2026) | **Supported** | CI on every push: Ubuntu, macOS 15 (Apple silicon) and Windows, Python from uv.lock; nightly on Python 3.11 and 3.14 with the newest dependencies. Locally: macOS 14 arm64, Python 3.13 |
| newer | | | Watched: the newest release on PyPI is tested nightly past the pin, as an early warning. Not supported until read and added here | nightly canary |
| 0.16.x and earlier | 5.2.x | | Not supported: not read | — |

## Policy

- A new swmm-toolkit is added when its getters and totals have been read against the solver source it pins
  (`toolkit.c`, `stats.c`, `massbal.c`, `swmm5.c`), `docs/swmm-notes.md` is updated for anything that changed, and
  the full suite passes on all three platforms. Then the pin in `pyproject.toml` moves.
- Two bugs in swmm-toolkit 0.17.0 are worked around (docs/swmm-notes.md): subcatchment loads converted twice, and
  statistics calls that crash in a model without links. A new toolkit is checked for both; if either is fixed, the
  workaround changes with the pin.
- The nightly canary runs the newest toolkit on PyPI past the pin. When it fails, the next toolkit needs work here
  before it is supported.
- EPA's own Python package, `epaswmm` (5.3.0.dev, PyPI), targets a different, newer SWMM API. It isn't supported;
  `docs/groundwater-hooks.md` describes it.

## Platforms

swmm-toolkit 0.17.0 publishes abi3 wheels with SWMM inside for Linux (x86-64 and ARM, glibc and musl), macOS
(Apple silicon and Intel) and Windows (x86-64), for Python 3.9 and later. epaswmm-bmi needs Python 3.11 or later.
CI covers Linux x86-64, macOS on Apple silicon and Windows x86-64. On macOS, a new environment can refuse to load
the toolkit's libraries until they are signed ad hoc (README, Install).
