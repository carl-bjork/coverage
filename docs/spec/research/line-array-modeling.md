# Research findings — Line-array modeling in a free-field SPL coverage simulator

- Ticket: [04 — Research: free-field line-array modeling approaches](../issues/04-research-line-array-modeling.md)
- Date: 2026-12-18
- Scope: facts and pointers only. The modeling decision (discrete vs continuous vs hybrid, and what the user configures per array) is ticket [05](../issues/05-decide-line-array-model.md) — deliberately not made here.
- Repo context: engine `coverage_sim.py` (free-field point sources, inverse-square decay, constant-directivity horn attenuation, coherent complex-pressure summation below 250 Hz in band mode — WI-11), presets in `SPEAKER_PRESETS`, comparison via `compare_speakers.py`.

---

## 1. The two model families

### 1.1 Discrete per-element summation (complex pressure / phase)

Each cabinet (or each driver/waveguide section) is treated as an individual source at a known 3D position and orientation; the total field at a receiver is the **complex sum of per-element pressures**, including propagation phase (−2πfr/c) and any per-element delay/gain shading:

- p_total(r) = Σᵢ aᵢ(r) · exp(j·φᵢ(r)), with φᵢ including path-length phase and optional electronic delay.
- This is exactly how commercial prediction tools work: **d&b ArrayCalc** and **AFMG EASE Focus 3** both perform complex (vector) summation of per-element contributions in 3D; EASE Focus 3 exposes a "Complex Sum" setting with a user-defined cut-off frequency. They consume per-cabinet measured balloon data (GLL: magnitude **and phase** vs frequency and angle). Sources: [d&b ArrayCalc quick guide](https://www.dbaudio.com/assets/products/downloads/software/arraycalc/dbaudio-quick-guide-arraycalc-software-and-licenses-1.4-en.pdf), [d&b TI 385 ArrayCalc V8.x](https://device.report/m/5a2d9db099ca51d5d6295771bc9a4609141c095179b0f441371c371ae38b3a1f.pdf), [AFMG EASE Focus](https://www.afmg.eu/en/ease-focus).
- **What it captures that continuous models don't:** spatial aliasing / grating lobes and comb filtering when element spacing approaches or exceeds the wavelength. Grating lobes appear when spacing > λ/2 (spatial aliasing); Ureda's line-source criterion is spacing < λ with all elements in phase and uniform amplitude. For a typical 0.35 m cabinet pitch, λ/2 is reached at ~490 Hz and λ at ~980 Hz (c = 343 m/s) — i.e. a naive point-source-per-cabinet discrete model is only line-source-like below ~0.5–1 kHz; above that, real arrays rely on waveguides (see §3) and measured per-element directivity. Sources: [Wikipedia: Grating lobes](https://en.wikipedia.org/wiki/Grating_lobes), [Ureda, "Analysis of Loudspeaker Line Arrays", JBL/AES 2001](https://adn.harmanpro.com/site_elements/resources/18762_1570123504/AES_Ureda_Analysis_of_Line_Arrays_original.pdf) (mirror: [Purdue course copy](https://engineering.purdue.edu/ece40020/Homework/SomeRefs/Line_Array_Theory.pdf)).
- Ureda's conditions for an array to behave as a (continuous) line source: elements spaced less than one wavelength apart, driven with the same signal in phase, uniform amplitude along the line (A(l)=A, φ(l)=0); directivity narrows as L/λ grows, with nulls at sinθ = mλ/L. Source: [Ureda 2001](https://engineering.purdue.edu/ece40020/Homework/SomeRefs/Line_Array_Theory.pdf); follow-up [Ureda, "Pressure Response of Line Arrays", AES Spring 2002](https://adn.harmanpro.com/site_elements/resources/18764_1570125300/AES_Spring_2002_Mar_20_original.pdf).

### 1.2 Continuous line-source models

The array is treated as a continuous distribution of infinitesimal sources along a line (straight or curved), possibly with amplitude shading A(l) and phase/delay progression φ(l) along the line; the field is an **integral** along the line rather than a sum.

- Classic results (Beranek, *Acoustics*; also derived in Ureda 2001): a uniform straight line source of length L has far-field directivity D(θ) = |sin(πL·sinθ/λ) / (πL·sinθ/λ)| (sinc), with nulls at sinθ = mλ/L; in the near field the wavefront is cylindrical (level ∝ 1/√r, −3 dB per doubling of distance), in the far field spherical (1/r, −6 dB/dd). Sources: [Ureda 2001](https://engineering.purdue.edu/ece40020/Homework/SomeRefs/Line_Array_Theory.pdf), [arXiv:1701.04878 (radiation from line sources)](https://arxiv.org/pdf/1701.04878).
- Modern design theory for **curved and phased** line sources: Gölles & Zotter, "Theory of continuously curved and phased line sources for sound reinforcement", *Acta Acustica* 2023 — uses the stationary-phase approximation to derive curve/delay progressions that produce a target level roll-off (−6β dB per distance doubling) across the audience; validated by simulation and measurement on a miniature array. This is the theoretical basis for "array morphing"/J-curvature design. Sources: [Acta Acustica 2023 (full text)](https://acta-acustica.edpsciences.org/articles/aacus/full_html/2023/01/aacus230050/aacus230050.html), [PDF mirror](https://files.sciengine.com/pdfs/2681-4617/6CDFE2CCC60946FAA8962A39ADAD8763.pdf), [L-Acoustics "Array Morphing" white paper](http://www.soundengineering.ch/wp-base/wp-content/uploads/2016/02/ARRAY-MORPHING_WP_EN_2.1.pdf).
- **What it smooths over:** discrete spacing artifacts (grating lobes, per-element comb filtering) — it assumes continuum radiation, which is only a good approximation when spacing ≪ λ (i.e. at LF for real cabinets).

### 1.3 Hybrid (what real tools do)

Practice is hybrid: discrete per-element complex summation with **measured per-element directivity** (balloon/GLL data incl. phase) at all frequencies, which reduces to continuous-line behavior at LF where spacing ≪ λ, and captures lobing at HF. Continuous models are used for design theory and LF approximation. Sources: [EASE Focus](https://www.afmg.eu/en/ease-focus), [d&b ArrayCalc](https://www.dbaudio.com/global/en/products/software/arraycalc/), [Gölles & Zotter 2023](https://acta-acustica.edpsciences.org/articles/aacus/full_html/2023/01/aacus230050/aacus230050.html).

---

## 2. Near field vs far field — and where the transition matters at venue distances

### 2.1 The two regimes

| Region | Wavefront | Level vs distance | Directivity |
|---|---|---|---|
| Near field (Fresnel) | cylindrical | −3 dB per doubling of distance (1/√r) | distance-dependent, no stable polar pattern |
| Far field (Fraunhofer) | spherical | −6 dB per doubling of distance (1/r, inverse square) | stable sinc-like pattern, nulls at sinθ = mλ/L |

Sources: [Ureda 2001](https://engineering.purdue.edu/ece40020/Homework/SomeRefs/Line_Array_Theory.pdf), [Griffin, Near Field Line Array White Paper (2003)](https://audioroundtable.com/misc/nflawp.pdf), [Merlijn van Veen, "Cylindrical Waves: Hyped or Not?"](https://www.merlijnvanveen.nl/en/study-hall/193-cylindrical-waves-hyped-or-not), [Meyer Sound, "Can Line Arrays Form Cylindrical Waves?"](https://web.archive.org/web/20080925234554/http:/www.meyersound.com/support/papers/line_array_theory.htm).

### 2.2 Transition-distance criteria (all scale as L²·f/c; constants differ by convention)

| Criterion | Formula | Source |
|---|---|---|
| Rule of thumb | d ≈ L²/λ | [diyAudio thread summarizing common practice](https://www.diyaudio.com/community/threads/line-array-size-vs-near-field-far-field-transition-distance.321245/), [ProSoundTraining](https://www.prosoundtraining.com/2010/03/17/line-array-limitations/) |
| Fresnel analysis | d ≈ f·L²/(2c) ≈ 1.5·f_kHz·L² (L in m) | [van Veen](https://www.merlijnvanveen.nl/en/study-hall/193-cylindrical-waves-hyped-or-not); same form as [Griffin NFLAWP Table II](https://audioroundtable.com/misc/nflawp.pdf): d = 1.5·f(kHz)·h² |
| Stricter far-field bound | d ≥ 2L²/λ | [Beranek-style criterion via Ureda/line-source refs](https://engineering.purdue.edu/ece40020/Homework/SomeRefs/Line_Array_Theory.pdf) |

### 2.3 Worked examples (c = 343 m/s; L = 3 m ≈ 8–9 cabinets, L = 5 m ≈ 14 cabinets at 0.35 m pitch)

Using d ≈ f·L²/(2c) (van Veen/Griffin); the L²/λ rule of thumb gives 2× these values:

| f | L = 3 m | L = 5 m |
|---|---|---|
| 100 Hz | ~1.3 m | ~3.6 m |
| 250 Hz | ~3.3 m | ~9.1 m |
| 1 kHz | ~13 m | ~36 m |
| 4 kHz | ~52 m | ~146 m |
| 10 kHz | ~131 m | ~364 m |

**Where this matters at typical venue distances** (front rows ~5–10 m, arena backs ~60–100 m):

- **LF (≤ ~250 Hz):** transition distance is a few meters — essentially the whole audience is in the **far field**; the array behaves like a point source with inverse-square decay. (This is exactly the regime where `coverage_sim.py` already sums coherently, see §4.)
- **Mid/HF (1–10 kHz):** transition distance is tens to hundreds of meters — much of a typical venue sits in the **near field or transition zone**, where decay is closer to 3 dB/dd and the vertical beam narrows with distance. This frequency-dependent near-field behavior is the physical reason line arrays "throw" HF further than point sources; the often-quoted "3 dB per doubling everywhere" is a marketing myth — far field always reverts to 6 dB/dd. Sources: [ProSoundWeb, "Tech Topic: A Deep Dive Into The Behavior Of Line Arrays"](https://www.prosoundweb.com/tech-topic-hyped-or-not/), [van Veen](https://www.merlijnvanveen.nl/en/study-hall/193-cylindrical-waves-hyped-or-not), [ProSoundTraining, "Line Array Realities"](https://www.prosoundtraining.com/2023/08/04/line-array-realities/).
- **Consequence for a simulator:** a pure inverse-square point-source model (as in `coverage_sim.py` today) is only valid per element in the far field; at HF and typical venue distances the per-element contributions and their phases must be summed at the actual receiver distance (discrete summation handles this naturally), or a near-field-aware line model is needed. Vertical directivity specs are only meaningful in the far field.

---

## 3. Input data each approach needs

| Input | Discrete per-element summation | Continuous line-source model |
|---|---|---|
| Per-element sensitivity (dB @ 1 W/1 m) + power handling | required, per element (or per driver section) | required as line strength per unit length (derived from element data ÷ pitch) |
| Element 3D positions & orientations | required — derived from **splay angles** between cabinets + **array curvature** (straight/J/arc) + rigging heights + overall aim (yaw/pitch) | required as a **curve geometry** (line length L, curvature function) + aim |
| Per-element directivity | required, ideally frequency-dependent magnitude **and phase** (balloon/GLL); horizontal waveguide pattern + per-element vertical pattern | not per element — replaced by the line integral; element pattern only enters via shading assumptions |
| Splay angles between elements | required (they set element positions/orientations and thus inter-element path differences) | implicit in the curvature function |
| Array curvature | required (J-array/arc shape) | required (the curve itself is the model input) |
| Per-element delay / gain shading | optional (beam steering, amplitude shading) | optional (phase progression φ(l), amplitude shading A(l) along the line) |
| Cabinet dimensions (height/pitch) | required — to check spacing vs λ (grating-lobe onset ~490 Hz at 0.35 m pitch) and to place acoustic centers | required — to define L and validate the continuum assumption (spacing ≪ λ) |
| Frequency-dependent data | per-octave/band sensitivity, LF rolloff, pattern vs frequency | same, plus validity range of the continuum assumption |

Notes and sources:

- **Splay angles & curvature as user inputs:** L-Acoustics K2 allows inter-element splay angles up to 10° with variable curvature; vertical coverage "depends on the number of elements and the array curvature" (K2/KARA II datasheets). Sources: [K2 system spec (WST)](https://www.promusic.cz/sites/default/files/product/field_files/k2_sp_en_2.0.pdf), [K2 user manual](https://lineaestrategica1.wordpress.com/wp-content/uploads/2015/07/k2_um_en_2-0.pdf), [L-Acoustics K2 product page](https://www.l-acoustics.com/products/k2/).
- **Waveguides / WST at HF:** real line arrays use waveguide devices (L-Acoustics DOSC/WST, "Wavefront Sculpture Technology") so adjacent HF sections couple into a coherent, continuous wavefront despite discrete cabinets — this is what extends line-source behavior above the naive spacing-vs-λ limit, and it is why per-element *measured* directivity (not point sources) is needed at HF. Sources: [L-Acoustics WST engineering report (JAES)](https://www.l-acoustics.com/wp-content/uploads/2026/04/Wavefront_Sculpture_Technology_jaes.pdf), [L-Acoustics AES 2001 WST preprint](https://www.soundlightup.com/wp-content/uploads/2018/04/L-ACOUSTICS_-_AES_Preprint_2001_Wavefront_Sculpture-Technology.pdf), [L-Acoustics scientific publications index](https://www.l-acoustics.com/education/scientific-resources/scientific-publications/).
- **Measured data formats:** GLL (Generic Loudspeaker Library, AFMG) carries magnitude+phase balloon data per cabinet and is what ArrayCalc/EASE Focus consume; CLF is the older format. This is adjacent to repo work item **WI-12** (measured polar data import, currently Open in `WORK_ITEMS.md`) — a separate effort per the map, but the data requirements overlap. Sources: [AFMG EASE Focus](https://www.afmg.eu/en/ease-focus), [d&b ArrayCalc quick guide](https://www.dbaudio.com/assets/products/downloads/software/arraycalc/dbaudio-quick-guide-arraycalc-software-and-licenses-1.4-en.pdf).
- **Design-theory inputs for continuous models:** curve/delay progressions derived from audience geometry via stationary-phase approximation (Gölles & Zotter 2023) — i.e. the continuous model needs the *target coverage shape*, not per-cabinet data. Source: [Acta Acustica 2023](https://acta-acustica.edpsciences.org/articles/aacus/full_html/2023/01/aacus230050/aacus230050.html).

---

## 4. Relation to `coverage_sim.py`'s existing coherent-summation LF mode (WI-11)

What exists today (verified in `coverage_sim.py`):

- `speaker_pressure_map()` (≈ line 364) builds a **complex pressure map per speaker**: amplitude from the normal SPL map, phase = −2π·f·r/c with `SPEED_OF_SOUND = 343.0`. `combine_coherent()` (≈ line 381) sums the complex maps and converts back to dB.
- `resolve_summation()` (≈ line 348): config `"summation": auto|incoherent|coherent`; **auto = coherent below `COHERENT_LF_HZ = 250.0` in band mode**, incoherent otherwise (broadband has no well-defined phase). Comb filtering appears naturally at LF (WORK_ITEMS.md progress log: 63 Hz uniformity ~42 dB coherent vs ~7 dB incoherent).
- Documented approximations in this mode: **directivity is magnitude-only (no phase)**; decay is always **inverse-square −20·log10(r)** (point-source far-field assumption); r is clamped at 0.1 m and `NEAR_FIELD_WARN_M = 1.0` warns near boxes.

How it relates to line-array modeling:

- **The machinery already matches discrete per-element summation.** A line array modeled as N point-source elements (one per cabinet, positions/orientations derived from splay angles + curvature) could reuse `speaker_pressure_map()` + `combine_coherent()` verbatim — the complex-sum-with-propagation-phase path *is* the discrete per-element model. The current 250 Hz auto-threshold is a policy choice for multi-box LF summation, not a physics limit; line arrays need coherent summation at **all** frequencies (that is where inter-element lobing/comb filtering lives).
- **Gaps vs. what a line array needs:** (a) no near-field/cylindrical spreading — decay is inverse-square everywhere, valid only in the far field (see §2.3: at HF most venue distances are near field); (b) magnitude-only directivity — no per-element phase, so HF waveguide coupling (WST/DOSC) and measured balloon phase (GLL, WI-12) are not representable; (c) no array geometry — speakers are independent `position`/`yaw_deg`/`pitch_deg` entries, no splay angles, curvature, or element pitch; (d) `pattern_at()` widens patterns to omni at LF, which for array elements conflates element-level pattern loss with array-level vertical control.
- **Pointer for ticket 05:** the decision is which of these gaps to close and how (discrete elements reusing the coherent path, a continuous/near-field-aware line model, or a hybrid) — facts above are the input; the choice itself is intentionally not made here.

---

## 5. Source list

Primary / high-trust:

1. M. S. Ureda (JBL), *Analysis of Loudspeaker Line Arrays*, AES 2001 — [Harman PDF](https://adn.harmanpro.com/site_elements/resources/18762_1570123504/AES_Ureda_Analysis_of_Line_Arrays_original.pdf), [Purdue mirror](https://engineering.purdue.edu/ece40020/Homework/SomeRefs/Line_Array_Theory.pdf)
2. M. S. Ureda (JBL), *Pressure Response of Line Arrays*, AES Spring 2002 — [Harman PDF](https://adn.harmanpro.com/site_elements/resources/18764_1570125300/AES_Spring_2002_Mar_20_original.pdf)
3. L. Gölles & F. Zotter, *Theory of continuously curved and phased line sources for sound reinforcement*, Acta Acustica 2023 — [full text](https://acta-acustica.edpsciences.org/articles/aacus/full_html/2023/01/aacus230050/aacus230050.html)
4. J. R. Griffin, *Near Field Line Array White Paper*, 2003 — [PDF](https://audioroundtable.com/misc/nflawp.pdf)
5. L-Acoustics, *Wavefront Sculpture Technology* engineering report (JAES) — [PDF](https://www.l-acoustics.com/wp-content/uploads/2026/04/Wavefront_Sculpture_Technology_jaes.pdf); AES 2001 WST preprint — [PDF](https://www.soundlightup.com/wp-content/uploads/2018/04/L-ACOUSTICS_-_AES_Preprint_2001_Wavefront_Sculpture-Technology.pdf); *Array Morphing* white paper — [PDF](http://www.soundengineering.ch/wp-base/wp-content/uploads/2016/02/ARRAY-MORPHING_WP_EN_2.1.pdf)
6. d&b audiotechnik ArrayCalc docs — [quick guide](https://www.dbaudio.com/assets/products/downloads/software/arraycalc/dbaudio-quick-guide-arraycalc-software-and-licenses-1.4-en.pdf), [TI 385](https://device.report/m/5a2d9db099ca51d5d6295771bc9a4609141c095179b0f441371c371ae38b3a1f.pdf), [product page](https://www.dbaudio.com/global/en/products/software/arraycalc/)
7. AFMG EASE Focus (GLL-based line-array prediction) — [afmg.eu](https://www.afmg.eu/en/ease-focus)
8. L-Acoustics K2 docs (splay angles ≤ 10°, variable curvature, coverage depends on element count + curvature) — [K2 spec](https://www.promusic.cz/sites/default/files/product/field_files/k2_sp_en_2.0.pdf), [K2 user manual](https://lineaestrategica1.wordpress.com/wp-content/uploads/2015/07/k2_um_en_2-0.pdf)
9. Meyer Sound, *Can Line Arrays Form Cylindrical Waves? A Line Array Theory Q&A* — [archived PDF](https://web.archive.org/web/20080925234554/http:/www.meyersound.com/support/papers/line_array_theory.htm)
10. Martin Audio, *Advances in Line Array Technology for Live Sound* (Webb & Baird) — [PDF](https://static.martin-audio.com/downloads/ease/AdvancesinLineArray.pdf)

Secondary / practitioner explanations (useful for venue-distance intuition, not primary physics):

- Merlijn van Veen, *Cylindrical Waves: Hyped or Not?* — https://www.merlijnvanveen.nl/en/study-hall/193-cylindrical-waves-hyped-or-not
- ProSoundWeb, *Tech Topic: A Deep Dive Into The Behavior Of Line Arrays* — https://www.prosoundweb.com/tech-topic-hyped-or-not/
- ProSoundTraining, *Line Array Limitations* (2010) — https://www.prosoundtraining.com/2010/03/17/line-array-limitations/ and *Line Array Realities* (2023) — https://www.prosoundtraining.com/2023/08/04/line-array-realities/
- Wikipedia, *Grating lobes* — https://en.wikipedia.org/wiki/Grating_lobes
- Beranek & Mellow, *Acoustics* (textbook; continuous line-source theory — cited via Ureda 2001 and https://arxiv.org/pdf/1701.04878)

Repo-internal references: `coverage_sim.py` (docstring lines 1–25; `COHERENT_LF_HZ`/`SPEED_OF_SOUND` ≈ line 222–224; `speaker_pressure_map` ≈ 364; `combine_coherent` ≈ 381; `resolve_summation` ≈ 348), `WORK_ITEMS.md` WI-11 (Done) / WI-12 (Open), tickets [04](../issues/04-research-line-array-modeling.md) and [05](../issues/05-decide-line-array-model.md).
