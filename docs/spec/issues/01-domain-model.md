# 01 — Domain model and core vocabulary

Type: grilling
Status: resolved

## Question

What are the core concepts of the generalized app and their relationships? Candidate vocabulary to sharpen, merge, or reject: Project, Venue (polygon floor plan vs outdoor mode), Source (point source / line array / distributed system / sub array), Receiver (audience area vs discrete receiver points), Metric, Simulation run. The answer becomes the shared vocabulary (GLOSSARY.md) that the spec and the redesigned code will use, and it gates the source-representation, metrics, and project-format tickets.

## Context surfaced after charting

The sibling project `/home/carl/Projekt/Array-Calc/` brings its own domain vocabulary to reconcile: rig, hang, box, splay, aim angle, listening area, zone (per-box audience share), acoustic center, rear-pivot rigging, hardware splay steps. Note a terminology tension to sharpen: Array-Calc's "listening area" is a distance range at a single ear height (2D side view), while `coverage_sim.py`'s "audience_area" is plan-view rectangles at `listener_height` — same intent, different dimensionality.

## Answer

Resolved 2026-12-18 in three grilling rounds with the user; confirmed as shared understanding. Full vocabulary lives in [`GLOSSARY.md`](../../../GLOSSARY.md) (repo root) — the canonical artifact of this ticket.

Settled concepts and relationships:
- **Project** = one **Venue** + its **Variants**; **Variant** = named alternative design, same Venue/Audience/Receivers, may differ in Sources + simulation settings; Variants are what gets compared.
- **Venue** = polygon floor plan + one ear height per Venue; outdoor = no polygon (unbounded ground plane).
- **Audience** = the single plan-view polygon where coverage metrics apply; Project-level, shared by Variants. Array-Calc's side-view "listening area" is *derived* from the Audience, not a separate concept (terminology tension resolved).
- **Receiver** = named discrete point for SPL evaluation (noise emission, limit checks), first-class alongside Audience.
- **Model** = datasheet preset; **Source** = placed instance referencing a Model (position, aim, power). Fixes today's confusing config 'model'/'name' pair.
- **Line Array** = Source type: vertical hang of identical **Elements** with adjustable **Splay**, aimed as one unit; **Aim** = yaw + downward tilt.
- **Run** evaluates one Variant → **Result** (coverage maps + **Metric** values); **Metric** = named computation over Audience/Receivers (catalog deferred to ticket 08).

Deliberate deferral: the Line Array's internal simulation architecture (composite of point-source Elements vs continuous line-source physics) is parked on ticket 05, which now carries a cross-reference.

Scope change surfaced during this ticket: distributed systems and sub arrays deferred out of scope at the user's request — tickets 06 and 07 closed, map destination and Out of scope updated.
