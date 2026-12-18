# 05 — Decide the line-array source model

Type: grilling
Status: resolved
Blocked by: 04

## Question

Which line-array model does the app adopt, based on ticket 04's findings — discrete element summation, a continuous line-source model, or a hybrid? And what does the user configure per array (elements, splay angles, aim, power)?

## Context surfaced after charting

Ticket 01 (domain model) settled the surrounding vocabulary — **Line Array** as a Source type, with **Elements**, **Splay** and **Aim** (see `GLOSSARY.md`) — and explicitly deferred the internal simulation architecture to this ticket.

## Answer

Resolved 2026-12-18 in three grilling rounds with the user; confirmed as shared understanding. Facts basis: [research/line-array-modeling.md](../research/line-array-modeling.md) (ticket 04) and the Array-Calc engine (`/home/carl/Projekt/Array-Calc/web/array_calc.js`).

- **Model family: discrete per-element complex summation at all frequencies.** Each Element is a point source; the array is the phase-aware complex sum of its Elements, reusing the existing WI-11 machinery (`speaker_pressure_map` + `combine_coherent`). Array-level near-field "throw" (cylindrical spreading) emerges from the sum — per-element inverse-square is valid because each cabinet is small. This is what d&b ArrayCalc and EASE Focus do. Continuous line-source models rejected (valid only when spacing ≪ λ; smooths over the lobing/comb effects worth seeing). GLL measured data remains WI-12, a separate effort.
- **HF honesty:** simulate at all frequencies but warn prominently in the grating-lobe regime (element spacing > λ/2, ~490 Hz at 0.35 m pitch): above that, naive per-cabinet summation shows lobing that real waveguided arrays (WST/DOSC) suppress — HF results are indicative, not predictive, without measured data.
- **Array-Calc: engine absorbed** into the app as the Line Array configuration front-end (auto-splay from the Audience via equal log-distance zones, partition exponent, safety margin, hardware snap steps). The standalone Array-Calc repo stays as-is.
- **Summation policy: per-type.** Line Arrays always sum coherently at all frequencies; loose point sources keep today's policy (auto = coherent below 250 Hz in band mode, incoherent otherwise).
- **Per-array configuration:** Model (preset), Element count, rig point + yaw; auto-splay (Array-Calc engine) or manual splay angles — both modes available.
- **2D→3D port:** the array hangs in the vertical plane defined by rig point + yaw; splay solved in that plane; near/far distances derived automatically from the Audience polygon projected along the aim direction, with manual override.
- **Auto-aim:** array-level only (overall aim/trim); never per Element (would destroy splay geometry).
- **Element directivity:** each Element uses its Model's existing constant-directivity pattern as point sources do today (including LF widening), with the conflation caveat documented.
- **Delay/gain shading (beam steering):** future extension, noted in the spec; not part of this decision round.

The user's sibling project `/home/carl/Projekt/Array-Calc/` (`web/array_calc.js`) is a working, verified line-array *geometry* engine: given audience distance range, ear height, rig height, box count and box coverage, it computes per-box aim angles and inter-box splay angles (equal log-distance zone partition, with a `partitionExponent` shaping control), clamps/snaps to hardware splay steps, and — in its per-box model — solves actual chained box positions in the hang (rear-pivot rigging, fixed-point iteration). This fills exactly the gap ticket 04 identified in `coverage_sim.py` ("no splay/curvature array geometry"): its output (per-box positions + aim angles) is precisely the input the discrete per-element summation needs, each box becoming a point source with position + pitch. Open sub-questions for this ticket: (a) does Array-Calc's geometry engine get absorbed into the generalized app as the line-array configuration front-end, integrated as a separate tool, or left alone? (b) Array-Calc is 2D side-view (distance range + one ear height) while `coverage_sim.py` is 3D (yaw + pitch, plan-view audience areas) — how does the geometry port to 3D? (c) Array-Calc deliberately models no inter-box interference; ticket 04 found arrays need coherent summation at all frequencies, not just <250 Hz.
