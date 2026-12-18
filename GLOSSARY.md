# Coverage — domain glossary

Vocabulary for the generalized coverage app (see `.scratch/generalized-coverage/map.md`). Free-field SPL coverage simulation for venues: what is simulated, where, and with what.

## Language

**Project**:
The top-level unit of work: one **Venue** plus its **Variants** and shared settings. Everything for one design effort lives in one **Project**.
_Avoid_: Session, workspace

**Variant**:
A named alternative design within a **Project** — same **Venue**, **Audience** and **Receivers**; may differ in **Sources** and simulation settings (target SPL, weighting, grid step, auto-aim). **Variants** are what gets compared.
_Avoid_: Alternative, scenario, layout (as a standalone concept)

**Venue**:
The physical space: a polygon floor plan (plan view) plus one listener ear height — a single value per **Venue**. An outdoor **Venue** has no polygon — an unbounded ground plane.
_Avoid_: Room (implies walls and a rectangle)

**Audience**:
The single plan-view polygon where coverage metrics apply, at the **Venue**'s ear height. Project-level: shared by all **Variants** of the **Project**. Array-Calc's side-view "listening area" (distance range at ear height) is not a separate concept: it is derived from the **Audience** when a splay calculation needs near/far extents.
_Avoid_: Listening area, audience_area, listening range (as standalone concepts); multiple regions per venue

**Receiver**:
A named discrete point where SPL is evaluated — noise emission at a neighbour's window, SPL limit checks. First-class alongside the **Audience**, which is area-sampled.
_Avoid_: Measurement point, probe

**Model**:
A datasheet preset for a loudspeaker: sensitivity, power ratings, directivity (today's `SPEAKER_PRESETS` entry).
_Avoid_: Preset, speaker type, "model" meaning a placed box

**Source**:
A placed loudspeaker instance referencing a **Model**, with position, aim and drive power.
_Avoid_: Speaker (ambiguous between preset and instance), "name" (today's config term for the instance)

**Line Array**:
A **Source** type: a vertical hang of identical **Elements** with adjustable **Splay** angles between adjacent **Elements**, configured and aimed as one unit.
_Avoid_: Array (unqualified), hang (as the concept name — it is the physical rigging)

**Element**:
One simulatable loudspeaker box within a **Line Array**, sharing the array's **Model**.
_Avoid_: Box, cabinet, speaker

**Splay**:
The angle between two adjacent **Elements** of a **Line Array**.
_Avoid_: Hinge angle

**Aim**:
The direction a **Source** or **Element** faces: yaw in plan plus downward tilt (pitch).
_Avoid_: Angle (unqualified)

**Run**:
One evaluation of a **Variant**, producing a **Result**.
_Avoid_: Simulation (as a noun for the event), job

**Result**:
The output of a **Run**: coverage maps and **Metric** values. A Result is either *ephemeral* (in-memory, produced by an automatic re-simulation during editing) or *persisted* (a run record in `results/`, written only on explicit user action — wayfinder ticket 12).
_Avoid_: Output, answer

**Metric**:
A named computation over the **Audience** or **Receivers** producing values — e.g. worst-seat SPL, uniformity, emission at a **Receiver**. Which metrics exist is a separate decision (wayfinder ticket 08).
_Avoid_: Measure, KPI, statistic

<!-- Settled 2026-12-18, wayfinder ticket 01 rounds 1-3; line-array architecture settled same day in ticket 05 (discrete per-element complex summation, Array-Calc engine absorbed as auto-splay front-end — see the ticket for the physics decisions; the glossary deliberately stays implementation-free). Scope narrowed 2026-12-18: distributed systems and sub arrays deferred out of scope. Open elsewhere on the map: Model/preset storage, results persistence, migration tooling, run execution from the GUI (ticket 12). -->
