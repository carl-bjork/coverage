# 05: Metrics + Receivers

**What to build:** The decision-metric catalog (wayfinder ticket "Catalog the free-field decision metrics"): the 8 Audience metrics — worst-seat power, coverage at rated power, min SPL at rated power, headroom at worst seat, std dev, within ±3 dB, within ±6 dB, energetic average SPL — computed over the Audience polygon. Receiver points each reporting SPL with an optional limit → pass/fail + margin in dB. An Audience-level max-SPL cap check (pass/fail + margin). Metrics follow the Run's weighting setting (A/C/none), no per-metric override.

Decision source: wayfinder ticket ["Catalog the free-field decision metrics"](../spec/issues/08-metrics-catalog.md).

**Blocked by:** 04 (First Run — heatmap end-to-end)

**Status:** done — implemented on master, code-reviewed (Standards + Spec), review feedback resolved.

- [x] All 8 Audience metrics displayed for the current Result
- [x] Receiver SPL with limit check: pass/fail + margin in dB
- [x] Audience-level max-SPL cap check: pass/fail + margin
- [x] Metrics recompute on every re-simulation and follow weighting changes

---

**Delivery notes (from implementation + code review):**

- The adapter (`coverage_app/run.py`) mirrors `engine.run()`'s metric composition key-for-key: `engine.metrics()` + the worst-seat power solve (`drive_power_w * 10^((target − min_db)/10)`) + three `rated_power_metrics()` figures + `per_speaker_stats()` (stored as `Result.source_stats`, named per GLOSSARY; displayed per-Element in ticket 07). Parity-tested metric-for-metric against `engine.run()` on equivalent rectangular configs (1e-9).
- Receivers are evaluated as 1×1 grids through the same engine map functions — physics identical to the grid by construction; equality with grid values proven to 1e-9 plus an analytic on-axis pin. Limit convention (both Receiver limits and the cap): **margin = limit − value; pass when value ≤ limit** (exactly at the limit passes with margin 0).
- `max_spl_cap_db` lives on the Audience dataclass (Project-level, required-key-may-be-null). **User decision (review): stays required under `format_version` 1** — consistent with the ticket-02 `height_m` precedent; no saved Project files exist in the wild; v1 remains pre-release/fluid and the first deliberate version bump happens when files exist outside tests.
- Review fixes applied: `speaker_stats` → `source_stats` (GLOSSARY hard violation; comment documents the engine mirror); Receiver name edits no longer re-simulate (names are not Run inputs, ticket-04 precedent) but the table label follows the rename immediately; Receiver form bind blocks collapsed into one loop; weighting test strengthened.
- **Weighting interpretation (physics conflict surfaced by the implementer, ruled by parent):** in broadband mode weighting is a physical no-op — `engine.weighting_db()` returns 0 dB without a band, verified empirically against `engine.run()` (none/A/C yield bit-identical metrics). The criterion "follow weighting changes" is therefore satisfied as *pass-through* now (unit test spies `engine.weighting_db`, the single funnel, asserting the Variant's weighting reaches every engine call unchanged; UI test cycles none→A→C→none asserting fresh Runs and re-rendered metrics). **Value-difference assertions land with ticket 10 (band sweeps)** — see that ticket's notes.
- Accepted judgment calls (review-noted): metric composition mirrors `engine.run()` (drift risk guarded by parity tests; engine is read-only); `source_stats` stored but not yet displayed (ticket 07); Receiver x/y/limit edits are Run inputs and re-simulate.
- 321 tests passing; gate green; smoke check OK.
