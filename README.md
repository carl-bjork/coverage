# Coverage — free-field SPL coverage simulation

Free-field SPL coverage simulator: inverse-square decay plus constant-directivity
horn attenuation (90° x 40° pattern), speakers summed incoherently (coherently
below 250 Hz in band mode). No room reflections are modeled.

The product is the **NiceGUI web app** (`app.py`). The command-line frontend
(`coverage_sim.py`) and the model-comparison script (`compare_speakers.py`)
were **retired at point-source ship** (ticket 13, scope decision 2026-12-21;
decision record: `docs/spec/issues/11-cli-tests-migration.md`) — both remain
recoverable from git history. `engine.py` stays as the importable simulation
engine the app calls in-process.

The spec / wayfinder map lives in **`docs/spec/map.md`** (decision tickets in
`docs/spec/issues/`); implementation status in `docs/tickets/`. This README,
WORK_ITEMS.md and REVIEW.md are kept as historical record of why the physics
decisions were made.

## Setup

```bash
uv sync                          # runtime + dev dependencies, per uv.lock
.venv/bin/pre-commit install     # activate the commit gate (once per clone)
```

## Web app

```bash
uv run python app.py             # or: .venv/bin/python app.py
```

One command starts the NiceGUI server and opens a browser tab (default port
8080; override with `COVERAGE_PORT`, avoid 8765/8766). `COVERAGE_PRESETS_DIR`
overrides the Model library location (default `presets/`).

Point-source ship state: Project file I/O (create/open/save through
server-side file-browser dialogs), floor-plan canvas + numeric Source
editing, Runs with heatmaps and the decision-metric catalog, band sweeps,
explicit per-Source auto-aim, the Compare tab (small multiples + difference
map), persisted run records in `results/`, and the preset library editor.
Line arrays are deferred to the pinned tickets 07/08 effort.

## Project files and examples

Project files (`format_version: 1`, schema in `coverage_app/project.py`) are
fully self-describing: Venue (polygon floor plan + one ear height), Audience
polygon, Receivers, and per-Variant Sources with all simulation settings.
Loudspeaker Models live as JSON files in `presets/` and are referenced by
name from Sources.

Ready-to-open examples live in **`examples/`**:

- `examples/project_example.json` — 4 point sources, two per short side
- `examples/project_example_single.json` — 2 point sources, one per short side

Both were migrated from the old CLI configs (`config_example*.json`) by the
one-time script **`scripts/migrate_config.py`** — the old-key → new-schema
mapping (including dropped fields like `auto_aim.enabled`) is documented in
its docstring. Run it as
`.venv/bin/python scripts/migrate_config.py OLD_CONFIG.json OUTPUT_PROJECT.json`.
There is no permanent compatibility layer for the old format.

## Results

A Run evaluates a Variant in process and produces an in-memory Result
(coverage map + Metric values); automatic re-simulations during editing are
ephemeral. The Simulate button additionally writes a persisted run record
(map PNG, per-point CSV, metrics) to `results/` — see
`coverage_app/records.py`. Metrics include the decision figures (worst-seat
power solve, coverage/headroom at rated power, uniformity, std dev,
within-±3/6 dB percentages).

## Tests

```bash
.venv/bin/python -m pytest tests/
```

Development standards (linting, type checking, testing scope, commit and
branching rules, local pre-commit gate — there is no CI) live in **AGENTS.md**;
tool configs live in `pyproject.toml` / `.pre-commit-config.yaml` (set up in
ticket `docs/tickets/01-engine-module.md`).

The suite pins verified-correct behavior (IEC 61672 weightings, inverse-square
law, incoherent/coherent summation, geometry helpers, directivity invariants,
calibration) and the P0 fixes from `WORK_ITEMS.md` (WI-01…WI-05), plus the app
workflows (integration tests) and the config migration script
(`tests/test_migrate_config.py`).

## Model notes / limitations

- Free-field only: walls, floor and ceiling reflections are ignored, so real
  rooms will have somewhat higher SPL, especially near boundaries and at low
  frequencies.
- Directivity is approximated: the nominal pattern angles are the **-6 dB
  points** — attenuation reaches -6 dB at the pattern edge on each axis
  (~0 dB on-axis, quadratic inside the pattern, steeper beyond the edge),
  axes summed and floored at -30 dB. A 360° pattern = omnidirectional.
- `avg_db` is the **energetic average** 10·log10(mean(10^(L/10))); the
  arithmetic mean of dB values is kept as `mean_of_db` for reference only.
- Presets carry datasheet sensitivity/power plus **continuous and peak max
  SPL**. Note: RCF's quoted "max SPL" (e.g. 133 dB for the C5215-W MKIII) is
  the **peak** figure (at 2000 W peak); continuous max is 127 dB (500 W AES).
  Headroom is calculated against continuous. JBL quotes continuous/peak
  explicitly. See the comments in `presets/*.json` for per-model sources and
  unverified entries (C3115, VEXO115, COMPACT C 45).
- In band mode, per-Source headroom is reported as `n/a` because per-band max
  SPL is not modeled yet (WI-11 in WORK_ITEMS.md).
- Input is validated (WI-13): Sources must be inside the Venue including the
  ceiling, ear height within the Venue, grid step > 0, auto-aim pitch range
  within 0–90°.
- A warning is printed when grid points come within 1 m of a Source — the
  inverse-square model is invalid in the near field.
- `max_spl_at_farthest_point_db` is directivity-aware (map value at the
  farthest point plus headroom), not the old distance-only formula.
- Optional `air_absorption_db_per_m` adds air absorption (default 0 = off).
- Summation (WI-11): coherent complex pressure sum with propagation phase in
  band mode below 250 Hz by default (comb filtering appears naturally);
  incoherent power sum otherwise, including broadband. Override with the
  Variant's `summation` setting. Calibration remains exact in both modes.
- LF rolloff (WI-11): 4th-order high-pass anchored at each preset's published
  −10 dB point (`lf_f10_hz`, from datasheets; VEXO 115 and C3115 flagged as
  uncertain in the preset comments).
- Band-mode headroom uses optional per-preset `band_max_spl_db`
  (`{freq_hz: unweighted dB SPL}`, fill from measurements); without data it
  stays `n/a`. LF band runs (< 200 Hz) print caveats: room modes and boundary
  reinforcement (+3–6 dB near walls/floor) are not modeled.
