# Work items — prioritized fix plan

Breakdown of the findings in `REVIEW.md` into actionable work items.

**Priority meanings:**
- **P0 — Correctness:** current numbers are wrong or misleading; fix before trusting any output.
- **P1 — Decision value:** makes the tool actually useful for engineering decisions.
- **P2 — Fidelity / cleanup:** model realism and polish; can wait until P0/P1 are done.

**Complexity** is relative (S/M/L), not a time estimate.

| ID | Work item | Pri | Cx | Depends on | Finding ref | Status |
|----|-----------|-----|----|------------|-------------|--------|
| WI-01 | Add regression test suite pinning currently-correct behavior | P0 | S | — | — | **Done** (44 tests) |
| WI-02 | Fix directivity: −6 dB at the nominal pattern edge | P0 | M | WI-01 | Bug #1, FA #2 | **Done** |
| WI-03 | Split max SPL into continuous/peak per datasheet; headroom uses continuous | P0 | M | WI-01 | Bug #2 | **Done** |
| WI-04 | Make `per_speaker_stats` frequency/weighting-aware (or suppress in band mode) | P0 | S | WI-03 | Bug #3 | **Done** |
| WI-05 | Energetic average (10·log10 of mean power) in `metrics` and `calibrate` | P0 | S | WI-01 | Metric semantics | **Done** |
| WI-06 | Fix `run_bands` shallow-copy config mutation (deep copy) | P1 | S | — | Bug #5 | **Done** |
| WI-07 | `compare_speakers.py` uses same auto-aim methodology as main tool | P1 | S | WI-02 | Bug #6 | **Done** |
| WI-08 | Audience-area definition in config; all metrics computed over audience only | P1 | M | WI-01 | Metric semantics | **Done** |
| WI-09 | Decision metrics: worst-seat power, max coverage at rated power, headroom at target, std-dev / ±X dB uniformity | P1 | M | WI-05, WI-08 | Metric semantics | **Done** |
| WI-10 | Regenerate all `compare/` outputs after P0 fixes (they become stale) | P1 | S | WI-02…WI-05 | — | **Done** (regenerated) |
| WI-11 | LF model rework: coherent-sum option, vented-box rolloff, per-band max SPL | P2 | L | WI-02, needs measured data | FA #1, #3, #6 | **Done** (decisions: coherent default-on <250 Hz, 4th-order HP at published f10, band-max plumbing + caveats) |
| WI-12 | Directivity from measured polar data (CLF/GLL) instead of synthetic widening | P2 | L | WI-02 | FA #3, #4, #5 | Open |
| WI-13 | Cleanup bundle: fix/remove `max_spl_at_farthest_point_db`, use or remove `room.height`, "märkeffekt" label, input validation, air absorption, elevation map | P2 | S–M | — | Bug #4, #7, #8 | **Done** (elevation map deferred) |

## Progress log

**P0 + P1 complete (WI-01…WI-10).** 57 tests passing
(`.venv/bin/python -m pytest tests/`). All workflows verified end-to-end:
broadband run, single-band run, octave-band sweep, `compare_speakers.py`;
`compare/` regenerated with all fixes.

**P0 (WI-01…WI-05).**

Notes from implementation:
- **WI-03 datasheet verification** changed preset data: C3110 `power_w`
  corrected 250 → 300 W (datasheet: 300 W RMS / 1200 W peak). C3115, VEXO115
  and COMPACT C 45 could not be fully verified (COMPACT C 45's quoted 138 dB
  is +5.5 dB above its implied peak — possibly a half-space figure); these are
  flagged in comments in `SPEAKER_PRESETS`. JBL PRX415 quotes 122 dB
  continuous / 128 dB peak explicitly; RCF quoted max SPL figures equal
  sensitivity + 10·log10(peak power).
- **New bug found during WI-01** (added to WI-13 scope): `off_axis_angles`
  produces NaN when a grid point coincides exactly with a speaker position
  (zero-length direction vector → division by zero). Does not trigger with the
  example configs (speakers at z=7 m, listener at 1.5 m) but poisons metrics
  if it does. Fix: guard zero-norm directions.
- Effect of the P0 fixes on the example config: calibrated drive 1.7 → 4.1 W/
  box, uniformity 7.7 → 15.9 dB, auto-aim pitches 38–39° → 27–35°, headroom
  30.7 → 20.8 dB (now vs 127 dB continuous). The old numbers were optimistic,
  as predicted in REVIEW.md.

**P1 (WI-06…WI-10).**
- WI-06: `run()` deep-copies the config at entry; `run_bands()` deep-copies per
  band. Neither mutates the caller's config anymore (test-pinned).
- WI-07: auto-aim and power solve factored into `auto_aim_sweep()` /
  `solve_power_for_avg_db()`; `compare_speakers.simulate()` now runs the same
  greedy pitch sweep (it previously silently used the config's fixed pitches).
- WI-08: `audience_area` config key (rectangle or list of rectangles). Metrics,
  auto-aim and calibration all apply to the audience area only; PNGs shade the
  non-audience region white with a dashed boundary. The example configs define
  x ∈ [2, 28] m — adjust to your actual audience/stage layout.
- WI-09: decision metrics added to summary.csv, terminal output and the
  comparison table: `power_for_worst_seat_target_w`, `coverage_at_rated_power_pct`,
  `min_db_at_rated_power`, `headroom_at_worst_seat_db`, `std_db`,
  `within_pm3db_pct`, `within_pm6db_pct`. Example config now shows worst-seat
  power 29.1 W vs 3.7 W for the average — an 8× difference previously invisible.
- Bug found during verification and fixed test-first: calibration initially
  solved over the whole grid while metrics reported the audience average
  (85.0 vs 85.6 dB); `solve_power_for_avg_db()` now takes the audience mask.
- WI-10: `compare/` regenerated with all fixes (PNGs + comparison_table.csv/.md).

**P2 cleanup (WI-13).** 69 tests passing. All cleanup sub-items done except the
elevation map (deferred — needs a design decision). `compare/` regenerated again
after the label fix. Existing configs produce identical numbers (air absorption
defaults to 0).

**P2 LF model (WI-11).** 82 tests passing. Implemented per the user's decisions
(see WI-11 section): coherent summation default-on < 250 Hz in band mode, 4th-order
HP rolloff anchored at published f10 per preset, band-max-SPL plumbing + LF
caveats. Broadband results unchanged; 63 Hz now shows comb filtering (uniformity
~42 dB vs ~7 dB with the old incoherent model). `compare/` regenerated.

## Details and acceptance criteria

### WI-01 — Regression test suite (P0, S)
No tests exist today; every physics fix below changes numbers, so we need a
safety net first. Pin the behavior that is already verified correct:
- A/C weighting at 63/125/250/500/1k/2k/4k/8k Hz against IEC 61672 tabulated values
- Inverse-square law and incoherent power summation on simple geometries
- `aim_vector` / `off_axis_angles` on known directions
- Calibration solve: output avg equals requested target (under current definition)

**Done when:** `pytest` suite exists and passes; runs in CI or via a make target.

### WI-02 — Directivity edge fix (P0, M)
A horn's nominal coverage angle is defined by its −6 dB points. Today
`directivity_attenuation` returns 0 dB at the edge (45° for a 90° pattern) and
only attenuates beyond it, overestimating coverage near edges by up to 6 dB.
Proposal: attenuation reaches −6 dB *at* the edge angle and falls faster beyond
(e.g. smooth polar approximation), keeping the −30 dB floor. Also reconsider the
"−6 dB per half-angle-width" normalization.

**Done when:** `att(45°, 0, 90, 40) ≈ −6 dB`; attenuation is monotonic in
off-axis angle; README model notes updated; all coverage numbers regenerate.

### WI-03 — Continuous vs peak max SPL (P0, M)
`max_spl_db: 133` for the C5215-W is the *peak* figure (100 dB + 10·log10(2000 W
peak) = 133.0); continuous is 127 dB (500 W RMS). Headroom is currently
overstated by ~6 dB. Verify every preset against its datasheet (COMPACT C 45
shows an 11.5 dB gap — likely also peak) and store `max_spl_continuous_db` and
`max_spl_peak_db` separately. Headroom metrics use continuous.

**Done when:** presets carry both figures with datasheet source noted; headroom
output uses continuous; comparison table regenerated.

### WI-04 — Band-aware per-speaker stats (P0, S)
`per_speaker_stats` uses broadband `sensitivity_db` and `max_spl_db` regardless
of `freq_hz`/`weighting`, so band-mode headroom printouts are nonsense (reports
"driven 120 dB @1 m" when the model's own 63 Hz dB(A) sensitivity is 65.8 dB).
Pass freq/weighting through, use `sensitivity_at()` + `weighting_db()`, and
either compute band-appropriate max SPL or suppress the headroom lines in band
mode with a clear note.

**Done when:** a 63 Hz dB(A) run no longer prints broadband headroom numbers.

### WI-05 — Energetic average (P0, S)
`metrics.avg_db` and `calibrate()` use the arithmetic mean of dB values. Replace
with the energetic average 10·log10(mean(10^(L/10))) (verified: example config
"85.0" is really 85.3 dB energetic; gap grows with non-uniformity and biases
cross-model power comparison). Optionally keep mean-of-dB as a separately named
field.

**Done when:** calibrated runs report energetic avg == target; comparison table
regenerated; README updated.

### WI-06 — Deep-copy config in `run_bands` (P1, S)
`cfg = dict(config)` shares the `speakers` list; auto-aim mutates
`sp["pitch_deg"]` in the caller's config across band runs. Use a deep copy.

**Done when:** running `--bands` leaves the input config file's in-memory object
unmodified (test: pitches identical before/after).

### WI-07 — Consistent auto-aim in `compare_speakers.py` (P1, S)
The comparison script silently disables auto-aim and uses fixed config pitches
(25°), while the main tool auto-aims (38–39° on the same config) — different
methodologies, incomparable results. Either run the same auto-aim sweep per
model/layout, or make the fixed-aim choice explicit and documented in the output.

**Done when:** comparison and single-run use identical aim methodology, stated
in the PNG/table.

### WI-08 — Audience area (P1, M)
Add an optional `audience_area` to the config (rectangle(s) or polygon, e.g.
excluding a stage strip and the zone behind/under the speakers). Compute
`coverage_pct`, min/max/avg, uniformity over audience points only; keep
whole-room map for visualization but mark non-audience region.

**Done when:** config example defines an audience area; summary metrics reflect
it; PNG shades or outlines the audience region.

### WI-09 — Decision metrics (P1, M)
Add the metrics an engineer actually decides on:
- **Power for worst seat ≥ target** (analytic: P·10^((target−min)/10)) — example
  config: 6.5 W vs 1.98 W for average, a 3× difference currently invisible
- **Max achievable coverage at rated (continuous) power**
- **Headroom at target** (continuous max SPL − required level at worst seat)
- Uniformity as **std dev** and **% of audience within ±X dB** of target
  (keep max−min as a secondary field)

**Done when:** summary.csv / comparison table include these; terminal summary
prints them.

### WI-10 — Regenerate outputs (P1, S)
All existing `compare/*.png` and CSVs are produced with the buggy directivity,
peak-as-continuous max SPL, and mean-of-dB calibration. Regenerate after WI-02…WI-05
and note in the README that pre-fix outputs are invalid.

**Done when:** `compare/` contents regenerated with fixed code; stale outputs removed.

### WI-11 — LF model rework (P2, L) — **Done**
User decisions (recorded in session): coherent summation **default-on below
250 Hz** in band mode (config `"summation": auto|incoherent|coherent` override;
explicit coherent requires a band); LF rolloff = **4th-order high-pass anchored
at each preset's published −10 dB point** (`lf_f10_hz`); per-band max SPL =
**plumbing + caveats only** (no invented curves).
- [x] `resolve_summation()`, `speaker_pressure_map()` (propagation phase
      −2πf·r/c, c=343 m/s), `combine_coherent()`; threaded through run(),
      calibration, auto-aim, rated-power metrics and compare_speakers.
      Calibration stays exact in coherent mode (common scale factor).
- [x] `sensitivity_at()` rewritten: 4th-order HP, corner = f10 · 9^(1/8) so the
      model hits exactly −10 dB at the datasheet point. Presets carry published
      f10 (C5215-W/L 48, C5212-W 54, C 45 48, A 15 50, PRX415 55, C3110 67 Hz;
      VEXO 115 50 Hz flagged ±3 dB convention, C3115 75 Hz flagged unverified).
      Effect: C5215-W is ~3 dB down at 63 Hz instead of 8 dB (old model).
- [x] `band_max_spl_db` per-preset table (measured, unweighted) enables
      band-mode headroom in `per_speaker_stats`; without data it stays n/a.
- [x] LF caveats printed in band runs < 200 Hz (room modes, boundary
      reinforcement +3–6 dB not modeled; summation mode stated).
- Verified: broadband results unchanged (auto → incoherent); 63 Hz now shows
  comb filtering (uniformity 42 dB vs ~7 dB before); 250 Hz boundary correct;
  different models no longer produce byte-identical 63 Hz maps (FA #4 resolved:
  per-preset f10 + coherent phase make maps model-specific).

### WI-12 — Measured directivity data (P2, L) — Open
Replace the synthetic pattern-widening (omni at 125 Hz → full at 1 kHz, linear in
log f) with measured polar data per preset (CLF/GLL import or tabulated polar
points per octave band). This is what makes cross-model comparison meaningful at
all frequencies.

**Done when:** at least one preset uses measured polar data; synthetic fallback
clearly flagged.

### WI-13 — Cleanup bundle (P2, S–M) — **Done** (except elevation map, deferred)
- [x] `max_spl_at_farthest_point_db` made directivity-aware (map value at the
  farthest point + headroom) instead of the misleading distance-only formula
- [x] `room.height` now used: `validate_config()` checks speaker z against the
  ceiling, listener height, room dims, grid_step, auto-aim pitch range
- [x] "märkström" → "märkeffekt" in Swedish labels
- [x] Near-field warning when grid points come within 1 m of a speaker
- [x] Zero-norm guard in `off_axis_angles` (no more NaN on coincident points)
- [x] Optional `air_absorption_db_per_m` config (default 0 = off), threaded
  through all map computations
- [x] Default `amp_power_w` = the actual model's continuous rating; mixing
  models without an explicit `amp_power_w` is now an error
- [ ] **Deferred:** elevation (side-view) coverage map — needs a design
  decision (which y-plane, standing vs seated listener); propose as its own
  work item when wanted

## Suggested execution order

```
WI-01 (tests)
 ├─ WI-02 (directivity edge) ─┬─ WI-07 (compare auto-aim)
 ├─ WI-03 (cont/peak SPL) ─── WI-04 (band-aware stats)
 ├─ WI-05 (energetic avg) ─── WI-09 (decision metrics) ─┐
 ├─ WI-06 (deep copy)         WI-08 (audience area) ────┤
 └────────────────────────── WI-10 (regenerate outputs) ┘
WI-11, WI-12, WI-13 (P2, after P0/P1 are stable)
```

All P0 items change published numbers — treat any output produced before them
as invalid.
