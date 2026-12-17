# Code review — coverage_sim.py / compare_speakers.py

Review of the free-field SPL coverage simulator from the perspective of a senior
audio/acoustics engineer. All findings were verified by running the code and
checking formulas against IEC 61672 and manufacturer datasheets.

## Bottom line

The plumbing is solid and the arithmetic is mostly correct **as implemented**,
but the acoustic model contains one systematically optimistic directivity
assumption, one datasheet misreading that overstates headroom by ~6 dB, and
several outputs that are misleading or meaningless in band mode. The broadband
maps are usable as a *first-pass layout sketch*; the 63 Hz / band-sweep results
should **not** be used for decisions in their current form.

## What holds up (verified)

- **A/C weighting** (`weighting_db`, coverage_sim.py:96): formulas match
  IEC 61672 — checked 63 Hz → −26.22 dB(A), 1 kHz → 0.00, 8 kHz → −1.15. Correct.
- **Inverse-square + power summation** (`combine`, :220): math is right for what
  it claims to be.
- **Calibration solve** is exact given the model (SPL scales as 10·log10(P),
  solved analytically).
- Code is clean, vectorized, runs end-to-end; CSV outputs are complete and
  well-formed.

## Plain wrong things (bugs)

| # | Issue | Location | Evidence |
|---|-------|----------|----------|
| 1 | **Directivity is 0 dB *inside* the pattern and only attenuates *beyond* the edge.** A horn's nominal coverage angle (90°×40°) is defined by its **−6 dB points** — at 45° off-axis a real CD horn is already −6 dB. The code gives 0 dB there. Coverage near pattern edges is systematically overestimated by up to 6 dB. | `directivity_attenuation`, coverage_sim.py:180-186 | Verified: `att(45°, 0, 90, 40) = 0 dB` |
| 2 | **`max_spl_db: 133` is the *peak* figure, treated as continuous.** RCF datasheet: 500 W RMS / 2000 W peak; 100 + 10·log10(2000) = 133.0 exactly. Continuous max is 127 dB. All "headroom" numbers are overstated by ~6 dB (COMPACT C 45: quoted 138 vs 126.5 implied continuous — 11.5 dB gap). | `SPEAKER_PRESETS`, `per_speaker_stats` :244 | Datasheet + arithmetic |
| 3 | **`per_speaker_stats` ignores frequency and weighting.** In a 63 Hz dB(A) run it still reports "driven 120 dB @1 m vs max 133 dB" using the broadband sensitivity, while the model's own 63 Hz dB(A) sensitivity is 65.8 dB. The headroom printout in band mode is nonsense. | coverage_sim.py:238-253 | Verified by running |
| 4 | **`max_spl_at_farthest_point_db` ignores directivity** — computes max-SPL-at-1m minus distance loss only, but the farthest point is typically far off-axis where the achievable level is much lower. Misleading number. | coverage_sim.py:253 | Code inspection |
| 5 | **`run_bands` shallow-copies the config** (`cfg = dict(config)`, :483) — the `speakers` list is shared, and auto-aim writes `sp["pitch_deg"]` into it (:392), mutating the user's config across band runs. Latent bug. | coverage_sim.py:483, 392 | Code inspection |
| 6 | **`compare_speakers.py` silently disables auto-aim** (`cfg.pop("auto_aim")`, :39) and uses the config's fixed 25° pitch, while `coverage_sim.py` auto-aims to 38–39° on the same config. The comparison table and the single-run outputs are produced with **different methodologies**. | compare_speakers.py:38-39 | Verified: auto-aim picks 38–39° |
| 7 | **`room.height` is never used** in the simulation — only printed. A config field that does nothing. | coverage_sim.py:434 | Code inspection |
| 8 | Minor: `r` clamped at 0.1 m (:208) yields fantasy +20 dB near-field values if a speaker sits at ear height; `amp_power_w` defaults to the C5215's 500 W regardless of chosen models (:354); "märkström" (rated *current*) should be "märkeffekt" (rated *power*) in the Swedish labels. | various | Code inspection |

## False assumptions in the physics

1. **Incoherent (power) summation for a PA playing the same program.** All boxes
   reproduce the same signal, so summation is *coherent* where path-length
   differences are small compared to the wavelength. At 63 Hz (λ ≈ 5.4 m) with
   ~7.5 m speaker spacing, summation is partially coherent: real LF buildup is
   up to +6 dB per doubling of sources, not +3 dB, plus comb filtering across
   the room. The model underestimates LF levels and shows none of the
   interference structure an engineer actually wrestles with at LF. It is
   documented, but documented ≠ appropriate here.
2. **The directivity rolloff shape.** Beyond the edge, attenuation is −6 dB per
   *half-angle-width* of excess, floored at −30 dB. Real horns fall much faster
   past the −6 dB edge. Combined with bug #1, off-axis energy is overestimated
   everywhere → coverage % is optimistic and uniformity looks better than reality.
3. **LF behavior is invented, not measured.** −12 dB/oct below a 100 Hz corner:
   a vented 15" tuned near 50–60 Hz is only a few dB down at 63 Hz (not the
   modeled 8 dB), and rolls off 24 dB/oct *below* tuning. The pattern widening
   (omni at 125 Hz, linear-in-log to full pattern at 1 kHz) is likewise a guess —
   at 250–500 Hz the model gives **0 dB attenuation at 90° off-axis**, where a
   real box is well down.
4. **Consequence, verified: at 63 Hz all directivity differences vanish.**
   Because every preset goes omnidirectional below 125 Hz, C5215-W MKIII and
   VEXO115 produce **byte-identical 63 Hz maps** (min 47.02 / max 52.60 dB(A)
   @ 1 W), and uniformity is 5.58 dB for *all six* models in the comparison
   table. The per-model 63 Hz panels differ only by a constant sensitivity
   offset — they carry zero product-specific directivity information, yet are
   presented as a key decision input.
5. **Flat sensitivity above 100 Hz.** The same 100 dB is used at 8 kHz as at
   1 kHz. The `bands_summary` "power needed per band" chart therefore mostly
   reflects the invented rolloff/pattern curves, not real products. It looks
   precise; it isn't grounded.
6. **"63 Hz at rated power" is not physically meaningful.** Driving 500 W (a
   *broadband AES program* rating) into a single 63 Hz band ignores excursion
   limits and power compression — there is no max-SPL-vs-frequency data anywhere
   in the model, so LF headroom is simply unknown, yet the comparison table
   presents 63 Hz dB(A) numbers at "rated power" next to the 133 dB broadband
   claim without reconciling them (A-weighting alone is −26 dB at 63 Hz).
7. **Free field at 63 Hz in a closed 30×15×10 m room is qualitatively wrong,
   not just "somewhat higher."** Below the Schroeder frequency (~40–60 Hz here)
   room modes dominate; boundary reinforcement near walls/floor adds +3–6 dB at
   LF. Fine as a first pass, but the 63 Hz maps shouldn't drive decisions.

## Do the outputs support engineering decisions? Mostly no — metric semantics

- **"Average SPL" is the arithmetic mean of dB values, not the energetic
  average** (10·log10 of mean power). Verified on the example config: calibrated
  "avg 85.0" is really 85.3 dB energetic. The gap grows with non-uniformity, so
  the cross-model "W per box at 85 dB" comparison in `compare_speakers.py` is
  biased by each model's uniformity.
- **The grid is the entire floor rectangle** — including behind and directly
  under the speakers. There is no audience-area definition, no stage exclusion.
  `coverage_pct`, `min`, `max`, `uniformity` all include non-audience points.
- **`uniformity = max − min` over the whole grid** is outlier-sensitive and not
  a standard figure. Engineers use std dev or "% of audience within ±X dB".
- **Coverage ≥ target when avg is calibrated to target is ~50% by construction**
  (46–57% in practice). It measures uniformity, not adequacy — it cannot tell
  you whether the system *can* hit the target.
- **The decision-relevant metrics are missing.** Example from the example
  config: power for *average* = 85 dB is 1.98 W/box, but power for the *worst
  seat* ≥ 85 dB is 6.5 W/box — a 3× difference the tool never reports. Also
  missing: max achievable coverage at rated power, and headroom at target.
- **Mixed weightings in one table/PNG**: broadband unweighted 85 dB next to
  63 Hz dB(A), with the same color scale on maps that have different drive
  *and* different weighting. An engineer will misread this.

## Missing / unneeded data

**Missing (would materially improve decision value):**
- Audience area polygon (exclude stage/behind-speaker zones) + per-area metrics
- Power for worst-seat ≥ target, max coverage at rated power, headroom at target
- Energetic average and std-dev / ±X dB uniformity stats
- A vertical (elevation) coverage map — important for boxes flown at 7 m
- Coherent-summation option (or at least an LF comb-filtering warning)
- Per-band max SPL / power compression, so LF headroom is real
- Air absorption at HF (matters at 8 kHz over 30 m), boundary-reinforcement note
- Input validation (speaker inside room, z vs. listener height)
- Ideally: real polar/CLF data instead of the synthetic directivity

**Unneeded or low-value as produced:**
- The per-model 63 Hz panels in `compare_speakers.py` — near-duplicates differing
  by a constant offset (see false assumption #4)
- `max_spl_at_farthest_point_db` — misleading, should be fixed or removed
- `room.height` in config — currently decorative
- The headroom printout in band mode — wrong, should be suppressed until fixed

## Recommended priority

1. Fix directivity so the pattern edge is −6 dB (bug #1) — changes every
   coverage number.
2. Split `max_spl_db` into continuous/peak per the datasheet (bug #2).
3. Make `per_speaker_stats` frequency/weighting-aware, or hide it in band mode
   (bug #3).
4. Replace mean-of-dB with energetic average in `metrics` and `calibrate`.
5. Add audience-area definition + worst-seat power metric.
6. Rework or clearly caveat the LF model (coherent summation, real rolloff,
   per-band max SPL) before using 63 Hz results for decisions; make
   `compare_speakers.py` use the same auto-aim as the main tool.

See `WORK_ITEMS.md` for the breakdown into prioritized, actionable work items.
