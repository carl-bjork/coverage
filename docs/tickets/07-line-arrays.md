# 07: Line Arrays

**What to build:** The Line Array Source type (wayfinder ticket "Decide the line-array source model"): Model preset, Element count, rig point + yaw, manual Splay angles between adjacent Elements. Simulation by discrete per-Element complex (coherent) summation at ALL frequencies, reusing the WI-11 coherent machinery — array near-field emerges from the sum. Prominent HF warning in the grating-lobe regime (element spacing > λ/2): HF results indicative, not predictive. The array hangs in the vertical plane defined by rig point + yaw; near/far distances derived from the Audience polygon projected along the aim direction, with manual override. Power metrics report per-Element + array total. Auto-aim is array-level only (ticket 09); auto-splay is ticket 08.

Decision source: wayfinder ticket ["Decide the line-array source model"](../spec/issues/05-decide-line-array-model.md).

**Blocked by:** 05 (Metrics + Receivers)

**Status:** pinned — deferred by user decision (point-source-first scope, 2026-12-21). Not on the frontier; unpin to work it. The point-source ship (tickets 06, 09, 10, 11, 12, 13) proceeds without it; the CLI is retired at that ship per user decision, so line-array work pauses until this lands in the app (engine machinery intact; CLI recoverable from git history).

- [ ] Line Array placed and configured (Model, Element count, rig point, yaw, manual splay) in the editor
- [ ] Coverage map sums Elements coherently at all frequencies
- [ ] HF grating-lobe warning shown when spacing > λ/2 at the simulated frequency
- [ ] Near/far derived from the Audience polygon; manual override available
- [ ] Power metrics show per-Element and array total
