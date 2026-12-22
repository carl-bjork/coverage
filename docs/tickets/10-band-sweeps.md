# 10: Band sweeps

**What to build:** Band-mode Runs (wayfinder tickets "Catalog the free-field decision metrics" and "Decide the line-array source model"): octave-band sweeps producing per-band Results with per-band metric reporting (headroom n/a per band — per-band max SPL is not modeled). Per-band Receiver SPL with limit checks. Summation policy per source type: Line Arrays always coherent at all frequencies; point sources auto = coherent below 250 Hz in band mode, incoherent otherwise; explicit coherent mode requires a frequency band.

Decision source: wayfinder tickets ["Catalog the free-field decision metrics"](../spec/issues/08-metrics-catalog.md) and ["Decide the line-array source model"](../spec/issues/05-decide-line-array-model.md).

**Blocked by:** 05 (Metrics + Receivers)

**Status:** ready-for-agent

- [ ] Band sweep produces per-band heatmaps/metrics, selectable in the UI
- [ ] Per-band metrics reported; headroom shown as n/a
- [ ] Summation policy follows source type and frequency
- [ ] Per-band Receiver SPL with limit checks

---

**Notes from ticket 05 (parent-recorded):** weighting (A/C/none) is a physical no-op in broadband mode (`engine.weighting_db()` returns 0 dB without a band) — ticket 05 verified pass-through only. This ticket is where weighting starts affecting values: add value-difference tests asserting A/C/none produce different per-band SPL/metrics, completing the "metrics follow weighting" criterion from ticket 05.
