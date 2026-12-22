# 08: Auto-splay (Array-Calc engine absorbed)

**What to build:** The Array-Calc geometry engine absorbed as the Line Array auto-splay front-end (wayfinder ticket "Decide the line-array source model"; source: the sibling project's verified `web/array_calc.js`). Given Audience-derived near/far distances, ear height, rig height, Element count and box coverage: compute per-Element aim and inter-Element Splay via equal log-distance zone partition (with a partition-exponent shaping control), clamp/snap to hardware splay steps, and solve chained Element positions (rear-pivot rigging, fixed-point iteration). Manual splay remains available alongside auto-splay.

Decision source: wayfinder ticket ["Decide the line-array source model"](../spec/issues/05-decide-line-array-model.md).

**Blocked by:** 07 (Line Arrays)

**Status:** pinned — deferred with ticket 07 (point-source-first scope, 2026-12-21). Array-only feature; unpin together with 07.

- [ ] Auto-splay computes splay angles from the Audience polygon
- [ ] Hardware splay-step snapping applied
- [ ] Partition-exponent shaping control available
- [ ] Resulting Element positions/aims feed the coherent summation of ticket 07
- [ ] Manual splay mode still works
