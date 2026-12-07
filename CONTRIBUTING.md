# Contributing

epaswmm-bmi is a standalone BMI for EPA SWMM 5: any BMI framework or driver can use it. It was written so that a
SWMM site can be nested in a basin model and coupled through a daily ledger that must conserve, as
[Basin Ledger](https://github.com/northlinehydrology/basinledger) does. So the one promise it makes is: **every
volume and load it reports is SWMM's own total, in SI converted exactly, and they add up to SWMM's own balance.**
The rules below follow from that.

## Ways to contribute

- **Report a bug.** Open an issue with your swmm-toolkit version, platform and Python, what you ran and what
  happened. A small `.inp` that shows it is the most useful thing to attach.
- **Share a test model.** The tests run on a synthetic campus in two seasons (`tests/models.py`) and seven public
  models (`tests/data`). A real, public city or campus model, larger than these and with its own calibration, would
  widen them most. Groundwater (`[GROUNDWATER]`) on more than one subcatchment, and evaporation from a file or
  temperature series, aren't yet in any of them.
- **Ask for a variable.** Say what you want to read or set, which SWMM result or total holds it, and what you would
  check it against.
- **Pull requests** are welcome for fixes, variables, tests and documentation. For a larger change (a new
  swmm-toolkit, groundwater hooks), open an issue first.

## Rules for changes

1. **SWMM's numbers, not ours.** A volume is a difference of SWMM's own cumulative totals, never an integral of
   rates the wrapper computes. A new volume or load is checked against SWMM's report or totals over a whole run and
   summed day by day (`tests/test_balance.py`).
2. **Units in one place.** Every conversion goes through `units.py`: undo SWMM's own factor, then convert to SI
   exactly. A new quantity gets a unit test in each of the six flow units (`tests/test_units.py`).
3. **Inputs reach SWMM exactly,** and what SWMM took can be read back as a volume. A new input gets a test that the
   same water enters in every unit system.
4. **No patched SWMM in the package.** The wrapper runs on the swmm-toolkit wheel as published. Work that needs
   SWMM changed (the groundwater hooks, `docs/groundwater-hooks.md`) is proposed upstream, or kept apart and
   pinned, and said so.
5. **SWMM's behaviour is written down.** Anything SWMM does that a coupling has to know about (units, clocks,
   integration, bugs) goes in `docs/swmm-notes.md` with the source line it comes from and a test where one can hold
   it.
6. **Plain writing.** Documentation and comments say what the code does and why, plainly.

## Running the checks

```bash
uv sync
uv run pytest                              # a few seconds
uv run python tools/check_wheel.py         # the wheel, installed alone, against the suite
```

CI runs the same on Linux, macOS and Windows (`.github/workflows/test.yml`); the nightly checks are in
`.github/workflows/nightly.yml`.

## Releasing

A version bump is one change, made together:

1. `version` in `pyproject.toml` and `__version__` in `src/epaswmm_bmi/__init__.py`.
2. The README, checked against the code: the status line's version and test counts, the variables, the limits, the
   install notes, and anything the release changed.
3. The changelog's section for the version, from "unreleased" to the date. It becomes the GitHub release's notes.
4. `CITATION.cff`'s version and date, and `COMPATIBILITY.md` if the supported swmm-toolkit changed.

`tests/test_release.py` fails if the versions in these files disagree. Then push a tag `v<version>`.
`.github/workflows/publish.yml` checks the tag against the version, tests on all three platforms, publishes to PyPI
by trusted publishing, and makes the GitHub release.

## Conduct

Everyone taking part follows the [code of conduct](CODE_OF_CONDUCT.md).

## License of contributions

Everything here is under the BSD 3-Clause license. By opening a pull request you agree to license your
contribution that way.
