# 10: Band sweeps

**What to build:** Band-mode Runs (wayfinder tickets "Catalog the free-field decision metrics" and "Decide the line-array source model"): octave-band sweeps producing per-band Results with per-band metric reporting (headroom n/a per band — per-band max SPL is not modeled). Per-band Receiver SPL with limit checks. Summation policy per source type: Line Arrays always coherent at all frequencies; point sources auto = coherent below 250 Hz in band mode, incoherent otherwise; explicit coherent mode requires a frequency band.

Decision source: wayfinder tickets ["Catalog the free-field decision metrics"](../spec/issues/08-metrics-catalog.md) and ["Decide the line-array source model"](../spec/issues/05-decide-line-array-model.md).

**Blocked by:** 05 (Metrics + Receivers)

**Status:** ready-for-agent

- [ ] Band sweep produces per-band heatmaps/metrics, selectable in the UI
- [ ] Per-band metrics reported; headroom shown as n/a
- [ ] Summation policy follows source type and frequency
- [ ] Per-band Receiver SPL with limit checks
