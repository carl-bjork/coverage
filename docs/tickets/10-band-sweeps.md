# 10: Band sweeps

**What to build:** Band-mode Runs (wayfinder tickets "Catalog the free-field decision metrics" and "Decide the line-array source model"): octave-band sweeps producing per-band Results with per-band metric reporting (headroom n/a per band — per-band max SPL is not modeled). Per-band Receiver SPL with limit checks. Summation policy for point sources: auto = coherent below 250 Hz in band mode, incoherent otherwise; explicit coherent mode requires a frequency band. **Scope note (2026-12-21, point-source-first):** the Line Array summation policy (always coherent at all frequencies) is deferred to the line-array effort (pinned 07/08).

Decision source: wayfinder tickets ["Catalog the free-field decision metrics"](../spec/issues/08-metrics-catalog.md) and ["Decide the line-array source model"](../spec/issues/05-decide-line-array-model.md).

**Blocked by:** 05 (Metrics + Receivers)

**Status:** done — implemented on master, code-reviewed (Standards + Spec), review feedback resolved.

- [x] Band sweep produces per-band heatmaps/metrics, selectable in the UI
- [x] Per-band metrics reported; headroom shown as n/a
- [x] Summation policy follows source type and frequency (point sources now; Line Arrays deferred to the pinned line-array effort)
- [x] Per-band Receiver SPL with limit checks

---

**Notes from ticket 05 (parent-recorded):** weighting (A/C/none) is a physical no-op in broadband mode (`engine.weighting_db()` returns 0 dB without a band) — ticket 05 verified pass-through only. This ticket is where weighting starts affecting values: add value-difference tests asserting A/C/none produce different per-band SPL/metrics, completing the "metrics follow weighting" criterion from ticket 05. **Done here:** pinned at 63 Hz (A=−26.22, C=−0.82, none=0 dB), pairwise differences exactly `weighting_db`, plus UI test; broadband no-op re-pinned.

**Delivery notes (from implementation + code review):**

- `run.py`: the Run body extracted into `_run_at_frequency()` — one per-frequency composition shared by broadband `run_variant` and new `run_variant_bands()`; per-band `Result` objects in a `BandSweepResult` container (`Result.freq_hz`, None = broadband). **Split entry point accepted by both reviewers** (flagged judgment call): `run_variant` keeps its broadband `-> Result` contract and refuses band Variants with a pointer; the UI dispatches via `run.is_band_variant()` (centralized from 4 sites).
- Parity: metric-for-metric (15 keys, None-aware), per-Source stats, drive power, resolved summation, and full coverage maps match `engine.run_bands()` exactly on 4 config variants; `engine.run_bands` never called from the app path (monkeypatch test).
- UI: band selector dropdown above the heatmap (display-only switch, no re-Run); selection kept **by frequency** (review fix — index-keeping could silently change the displayed band when the band list is edited; fallback = nearest frequency, ties toward lower).
- Records: Simulate on a band Variant writes **one record per band** (dir name carries `-<freq>hz`, `inputs.json` run.freq_hz, index optional freq_hz backward-compatible) — **user-confirmed amendment to ticket 06** (recorded in that ticket's notes). Band-set cleanup on mid-loop failure (review fix — extends ticket 06's partial-cleanup invariant to the set).
- Review fixes applied: previous per-band Results kept + stale-marked on failed band→broadband switch (spec-12 item 8, regression-tested); band-set record cleanup on failure; selection by frequency; `is_band_variant()` dispatch centralization; `format_band_label()` single-sourced across 5 display sites.
- **GLOSSARY.md:** Band entry added + Run entry amended for the per-Band plural (user-approved wording, 2026-12-21).
- Accepted judgment calls: split entry point; nearest-frequency fallback (ties toward lower); auto-aim still refuses band Variants; state triple `_band_results`/`_band_freq_hz`/`_result` (deferred clump).
- 443 tests passing; gate green; smoke check OK.
