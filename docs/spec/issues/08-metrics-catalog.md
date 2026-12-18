# 08 — Catalog the free-field decision metrics

Type: grilling
Status: resolved
Blocked by: 01

## Question

Which free-field decision metrics does the app report? Sharpen the charting-round intent into a concrete catalog: noise emission at discrete receiver points outside the venue, SPL limit checks, coverage and uniformity targets — and how these relate to the existing WI-09 metrics (worst-seat power, coverage at rated power, headroom, std dev, ±3/±6 dB). What is computed over the audience area vs at receiver points?

## Answer

Resolved 2026-12-18 in three grilling rounds with the user; confirmed as shared understanding.

**Audience metrics** (area-sampled over the Audience polygon) — all eight kept, nothing pruned (a 'prune' answer in round 1 was retracted in round 3):
1. Worst-seat power — amp power so the quietest Audience point reaches target SPL
2. Coverage at rated power (% of Audience at/above target at rated power)
3. Min dB at rated power (lowest SPL in the Audience)
4. Headroom at worst seat (vs continuous rating)
5. Std dev of SPL over the Audience
6. Within ±3 dB (% of Audience)
7. Within ±6 dB (% of Audience)
8. Average SPL — energetic average over the Audience (today's `avg_db`)

**Receiver metrics** (discrete points): SPL per Receiver, broadband and per-band, with an optional limit value per Receiver reporting pass/fail + margin in dB.

**Limit checks — both kinds:** an Audience-level max-SPL cap (e.g. event noise norm) and per-Receiver emission limits, each reporting pass/fail + margin in dB.

**Cross-cutting decisions:**
- Metrics follow the run's weighting setting (A/C/none), like today's `target_spl_db`; no per-metric override.
- Clean split per the glossary: Audience metrics are area-sampled; Receiver metrics are discrete points.
- Line Arrays: power metrics (worst-seat power, headroom) report both per-Element and array total.
- Band sweeps keep today's behavior: metrics reported per band; headroom stays n/a per band (per-band max SPL not modeled, WI-11 caveat).
