# 12: Compare tab

**What to build:** The Variant comparison view (wayfinder ticket "Design the Variant comparison view"): a "Compare" tab on the Project page next to the "Editor" tab, working on the same Project Variants. Small-multiple heatmaps per selected Variant on a SHARED color scale; variant checkboxes; one Compare button that runs all selected Variants sequentially (synchronous runs with the "Simulating…" flash, per ticket 04's execution model). Comparison table below: exactly the 8 Audience metrics as rows, Variants as columns, best value per row highlighted. Plus a difference map: pair selector + A−B dB heatmap on a diverging scale centered at 0. Receiver limit checks are NOT rows in this table (they stay in the editor view). A throwaway prototype exists at `.scratch/generalized-coverage/prototype/prototype_comparison_view.py` (variant A + B) — rewrite properly, do not promote the prototype code.

Decision source: wayfinder ticket ["Design the Variant comparison view"](../spec/issues/13-comparison-views.md).

**Blocked by:** 05 (Metrics + Receivers)

**Status:** done — implemented on master, code-reviewed (Standards + Spec), review feedback resolved.

- [x] Compare tab shows selected Variants' heatmaps side by side on a shared color scale
- [x] Compare button runs all selected Variants sequentially as one action
- [x] Table shows the 8 Audience metrics with best value per row highlighted
- [x] Difference map for a selected pair (A−B, diverging scale, 0-centered)
- [x] Works with point Sources

**Deferred to the line-array effort (pinned 07/08):**
- [ ] Works with Line Arrays

---

**Delivery notes (from implementation + code review):**

- `coverage_app/compare.py` (new): pure logic (shared color scale, best-value directions, A−B difference math, diverging scale, band fallback, figure builders) + `CompareTab` class. `main.py` gained Editor/Compare tabs via `ui.tabs` (panels hide client-side; both trees stay alive server-side — all pre-existing tests pass unchanged). `band_index_for_frequency` moved to run.py so editor and compare share one band-selection semantic (review fix: single owner `band_index_for_freqs`, exact match / nearest with ties toward lower / None → first).
- Compare = one explicit async action: status label `Simulating… <Variant> (i/N)`, one `asyncio.sleep(0)` yield, synchronous compute **per Variant** (review fix — spec 13's "each with its flash"), dispatching via `is_band_variant` to `run_variant`/`run_variant_bands`.
- **User rulings (review, recorded as operative definitions):** shared color scale = **union of displayed Variants' configured color ranges** (stable across re-Runs); best-value directions = worst-seat power LOW, coverage at rated power HIGH, min SPL at rated power HIGH, headroom HIGH, std dev LOW, within ±3/±6 dB HIGH, average SPL **closest to the Variant's own target**, ties → first Variant in Project order; **Compare Runs are EPHEMERAL** (no run records — persistence stays Simulate-only per ticket 06; disk-assertion tested).
- Band presentation (spec-silent, accepted): one shared band selector across small multiples, nearest-band fallback; rated-power metrics n/a and excluded from best-value.
- Review fixes applied: per-Run flash; cross-frequency difference-map guard (broadband-vs-band and band-vs-band refused with caption, mirroring the grid guard); mixed-frequency table shows values but **no best-value highlight** + caption (design choice: spec 13 pins one best per row); duplicated nearest-band fallback removed; `_displayed`/`_displayed_result` renamed (`_shown_pairs`/`_result_at_selected_band`); comment vocabulary fix.
- Other accepted behavior: failed Variant keeps previous compare Results stale-marked while others update; difference map refuses mismatched grids; any Project edit marks compare Results stale until re-Compare; diverging half-width = whole-dB ceiling of max|A−B| with 1 dB floor, zmid exactly 0; Variant identity by object identity; small multiples heatmap-only (matches the validated prototype); unsaved Projects compare fine.
- 474 tests passing; gate green; smoke check OK.
