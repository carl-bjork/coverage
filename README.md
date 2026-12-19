# Coverage simulation — RCF C5215-W MKIII in a large room

Free-field SPL coverage simulator: inverse-square decay plus constant-directivity
horn attenuation (90° x 40° pattern), speakers summed incoherently. No room
reflections are modeled.

## Setup

```bash
uv sync                          # runtime + dev dependencies, per uv.lock
.venv/bin/pre-commit install     # activate the commit gate (once per clone)
```

## Web app (the product; the CLI below is being retired ticket-by-ticket)

```bash
uv run python app.py             # or: .venv/bin/python app.py
```

One command starts the NiceGUI server and opens a browser tab (default port
8080; override with `COVERAGE_PORT`, avoid 8765/8766). `COVERAGE_PRESETS_DIR`
overrides the Model library location (default `presets/`).

Current state (ticket 02): Project file I/O — create/open/save Project JSON
files through server-side file-browser dialogs, with form editing of the
Venue, Audience, Receivers and Variants (Sources + all simulation settings).
Project files (`format_version: 1`) are fully self-describing; loudspeaker
Models live as JSON files in `presets/` and are referenced by name from
Sources. Floor-plan canvas editing, Runs and heatmaps are later tickets.

## Run (legacy CLI)

```bash
.venv/bin/python coverage_sim.py config_example.json --outdir output
```

Flags: `--no-auto-aim` (use config pitch angles as-is), `--no-png`,
`--frequency-hz N` (simulate a single frequency band instead of broadband),
`--weighting A|C|none` (IEC 61672 frequency weighting; `"weighting": "A"` in config also works). With weighting, `target_spl_db` is interpreted in dB(A)/dB(C),
`--bands` (sweep octave bands 63 Hz-8 kHz: per-band maps in `band_*hz/`, plus
`bands_summary.csv` and `bands_overview.png`; custom list via `"frequency_bands"` in config).

Set `"frequency_hz": 63` in the config to simulate the bass band. The model then
applies a 4th-order (24 dB/oct) low-frequency rolloff anchored at each preset's
published −10 dB point (`lf_f10_hz`) and widens the dispersion toward
omnidirectional below ~125 Hz, both approximations of real vented-box/horn
behavior. In band mode below 250 Hz speakers are summed **coherently**
(complex pressure sum with propagation phase — comb filtering and +6 dB/doubling
appear naturally); `"summation": "auto" | "incoherent" | "coherent"` overrides
(default `auto`). LF band runs print caveats: room modes and boundary
reinforcement are not modeled.

## Comparing multiple speakers

`compare_speakers.py` runs every model in `COMPARE["models"]` x every layout in
`COMPARE["layouts"]` in the same room and writes one compiled PNG per combination
(metrics table + 63 Hz dB(A) map at rated power + calibrated broadband map) plus
`compare/comparison_table.csv` / `.md`. It uses the **same auto-aim sweep and
audience area** as `coverage_sim.py` (WI-07/WI-08). Add new models as presets in
`SPEAKER_PRESETS` in `coverage_sim.py`. Run: `.venv/bin/python compare_speakers.py`

## Output

Single-run mode writes to `--outdir` (default `output/`): terminal summary +
ASCII heatmap, `coverage_map.png`, `coverage_points.csv`, `summary.csv`.
`summary.csv` includes decision metrics (WI-09): `power_for_worst_seat_target_w`
(power so the quietest audience seat reaches the target), `coverage_at_rated_power_pct`
/ `min_db_at_rated_power` / `headroom_at_worst_seat_db` (at continuous rated
power; `n/a` in band mode), `std_db`, `within_pm3db_pct`, `within_pm6db_pct`.
All kept results live in `compare/` (see below).

## Config format

```json
{
  "room": { "length": 30.0, "width": 15.0, "height": 10.0 },
  "title": "Alternativ A: 2 högtalare per kortsida (4 st totalt)",  // optional figure title
  "listener_height": 1.2,
  "audience_area": { "x": [2.0, 28.0], "y": [0.0, 15.0] },  // optional: rectangle or list of rectangles; metrics, auto-aim and calibration apply to this area only
  "grid_step": 0.5,
  "target_spl_db": 85.0,
  "color_range_db": [70.0, 100.0],  // optional: fixed color scale for the PNG (default: target-20 .. target+15)
  "calibrate_avg_db": 85.0,   // optional: solve for amp power so avg SPL = this (overrides amp_power_w)
  "amp_power_w": 25.0,          // used when calibrate_avg_db is absent; defaults to the model's continuous rating (required when mixing models)
  "air_absorption_db_per_m": 0.0,  // optional: air absorption in dB/m (e.g. ~0.01 at 4 kHz, ~0.03 at 8 kHz, 20 °C / 50 % RH)
  "summation": "auto",              // optional: auto (coherent below 250 Hz in band mode) | incoherent | coherent
  "auto_aim": { "enabled": true, "pitch_min_deg": 0, "pitch_max_deg": 45, "pitch_step_deg": 1 },
  "speakers": [
    { "name": "W1", "model": "C5215-W MKIII",
      "position": [0.5, 3.75, 7.0], "yaw_deg": 0.0, "pitch_deg": 25.0 }
  ]
}
```

Coordinates: x along room length, y along width, z up, all in meters.
`yaw_deg`: 0 faces +x, 90 faces +y, 180 faces -x. `pitch_deg`: positive tilts
down. With `auto_aim.enabled`, each speaker's pitch is swept and the angle that
maximizes coverage >= `target_spl_db` is chosen (over the audience area when
`audience_area` is configured). Non-audience regions are shaded white in the PNG.

## Tests

```bash
.venv/bin/python -m pytest tests/
```

Development standards (linting, type checking, testing scope, commit and
branching rules, local pre-commit gate — there is no CI) live in **AGENTS.md**;
tool configs live in `pyproject.toml` / `.pre-commit-config.yaml` (set up in
ticket `docs/tickets/01-engine-module.md`).

The suite pins verified-correct behavior (IEC 61672 weightings, inverse-square
law, incoherent power summation, geometry helpers, directivity invariants,
calibration) and the P0 fixes from `WORK_ITEMS.md` (WI-01…WI-05).

## Model notes / limitations

- Free-field only: walls, floor and ceiling reflections are ignored, so real
  rooms will have somewhat higher SPL, especially near boundaries and at low
  frequencies.
- Directivity is approximated: the nominal pattern angles are the **-6 dB
  points** — attenuation reaches -6 dB at the pattern edge on each axis
  (~0 dB on-axis, quadratic inside the pattern, steeper beyond the edge),
  axes summed and floored at -30 dB. A 360° pattern = omnidirectional.
- Broadband SPL only (no frequency-dependent behavior).
- `avg_db` is the **energetic average** 10·log10(mean(10^(L/10))); the
  arithmetic mean of dB values is kept as `mean_of_db` in summary.csv for
  reference only.
- Presets carry datasheet sensitivity/power plus **continuous and peak max
  SPL**. Note: RCF's quoted "max SPL" (e.g. 133 dB for the C5215-W MKIII) is
  the **peak** figure (at 2000 W peak); continuous max is 127 dB (500 W AES).
  Headroom is calculated against continuous. JBL quotes continuous/peak
  explicitly. See the comments in `SPEAKER_PRESETS` for per-model sources and
  unverified entries (C3115, VEXO115, COMPACT C 45).
- In single-band mode (`--frequency-hz`), per-speaker headroom is reported as
  `n/a` because per-band max SPL is not modeled yet (WI-11 in WORK_ITEMS.md).
- Input is validated (WI-13): speakers must be inside the room including the
  ceiling (`room.height` is now used), listener height within the room,
  `grid_step` > 0, auto-aim pitch range within 0–90°.
- A warning is printed when grid points come within 1 m of a speaker — the
  inverse-square model is invalid in the near field.
- `max_spl_at_farthest_point_db` is directivity-aware (map value at the
  farthest point plus headroom), not the old distance-only formula.
- Optional `air_absorption_db_per_m` adds air absorption (default 0 = off).
- Summation (WI-11): coherent complex pressure sum with propagation phase in
  band mode below 250 Hz by default (comb filtering appears naturally);
  incoherent power sum otherwise, including broadband. Override with
  `"summation"`. Calibration remains exact in both modes.
- LF rolloff (WI-11): 4th-order high-pass anchored at each preset's published
  −10 dB point (`lf_f10_hz`, from datasheets; VEXO 115 and C3115 flagged as
  uncertain in the preset comments).
- Band-mode headroom uses optional per-preset `band_max_spl_db`
  (`{freq_hz: unweighted dB SPL}`, fill from measurements); without data it
  stays `n/a`. LF band runs (< 200 Hz) print caveats: room modes and boundary
  reinforcement (+3–6 dB near walls/floor) are not modeled.
