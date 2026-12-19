# 05: Metrics + Receivers

**What to build:** The decision-metric catalog (wayfinder ticket "Catalog the free-field decision metrics"): the 8 Audience metrics — worst-seat power, coverage at rated power, min SPL at rated power, headroom at worst seat, std dev, within ±3 dB, within ±6 dB, energetic average SPL — computed over the Audience polygon. Receiver points each reporting SPL with an optional limit → pass/fail + margin in dB. An Audience-level max-SPL cap check (pass/fail + margin). Metrics follow the Run's weighting setting (A/C/none), no per-metric override.

Decision source: wayfinder ticket ["Catalog the free-field decision metrics"](../spec/issues/08-metrics-catalog.md).

**Blocked by:** 04 (First Run — heatmap end-to-end)

**Status:** ready-for-agent

- [ ] All 8 Audience metrics displayed for the current Result
- [ ] Receiver SPL with limit check: pass/fail + margin in dB
- [ ] Audience-level max-SPL cap check: pass/fail + margin
- [ ] Metrics recompute on every re-simulation and follow weighting changes
