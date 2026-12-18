# 04 — Research: free-field line-array modeling approaches

Type: research
Status: resolved

## Question

How can line arrays be modeled in a free-field SPL coverage simulator? Survey the approaches: discrete per-element summation with complex pressure/phase vs continuous line-source models; near-field vs far-field behavior and where the transition matters for typical venue distances; what input data each approach needs (per-element sensitivity and dimensions, splay angles between elements, array curvature). Also note how the existing coherent-summation LF mode in `coverage_sim.py` relates. Surface facts and pointers only — the modeling decision itself is ticket 05.

## Answer

Full findings with sources: [research/line-array-modeling.md](../research/line-array-modeling.md)

Gist:
- Two model families: (1) **discrete per-element complex-pressure summation** (what d&b ArrayCalc and EASE Focus 3 do, using measured GLL balloon data with magnitude+phase per cabinet) — captures grating lobes/comb filtering when element spacing approaches λ (λ/2 at ~490 Hz for a 0.35 m cabinet pitch); (2) **continuous line-source models** (integral along a straight/curved line with amplitude/phase shading; sinc far-field directivity, nulls at sinθ = mλ/L; Gölles & Zotter 2023 derive curve/delay progressions from audience geometry) — smooth, valid only when spacing ≪ λ (LF). Real tools are hybrid: discrete summation + measured per-element directivity.
- Near vs far field: near field = cylindrical spreading (−3 dB/dd), far field = inverse square (−6 dB/dd); transition distance scales as L²·f/c (criteria differ by 2–4×: L²/λ, f·L²/2c ≈ 1.5·f_kHz·L², 2L²/λ). Worked examples: for L = 3–5 m arrays, transition is ~1–9 m at 100–250 Hz (whole venue in far field) but ~13–364 m at 1–10 kHz (most venue distances in near field) — this frequency-dependent near-field behavior is why line arrays "throw" HF; the "3 dB/dd everywhere" claim is a myth.
- Input data: discrete needs per-element sensitivity/power, 3D positions+orientations derived from **splay angles + array curvature**, per-element frequency-dependent directivity (ideally with phase), cabinet pitch, optional delay/gain shading; continuous needs line length/curve geometry, line strength per unit length, shading functions. Real arrays extend line-source behavior at HF via waveguides (L-Acoustics WST/DOSC, splay ≤ 10° on K2), which is why measured per-element data (GLL — overlaps WI-12) matters at HF.
- Relation to `coverage_sim.py`: the existing WI-11 coherent mode (`speaker_pressure_map` + `combine_coherent`, complex sum with propagation phase −2πfr/c, auto below 250 Hz in band mode) **is** the discrete per-element summation machinery — a line array as N point-source elements could reuse it directly. Gaps: inverse-square decay everywhere (no near-field cylindrical spreading), magnitude-only directivity (no phase), no splay/curvature array geometry, coherent auto-threshold at 250 Hz is policy not physics (arrays need coherent summation at all frequencies).
- Decision (discrete vs continuous vs hybrid, and per-array user inputs) is deliberately left to ticket 05.
