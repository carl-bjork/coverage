# 09: Auto-aim

**What to build:** Explicit auto-aim (wayfinder tickets "Run execution from the GUI" and "Decide the line-array source model"): a user-invoked action that solves Aim and writes it into the Source — Runs NEVER re-solve it, so manual aim edits are never overwritten. Point Sources: greedy per-Source pitch sweep maximizing Audience coverage at/above target (existing engine behavior). Line Arrays: array-level overall aim/trim only, never per-Element (would destroy splay geometry). Solved aim persists in the Project file.

Decision source: wayfinder tickets ["Run execution from the GUI"](../spec/issues/12-run-execution.md) and ["Decide the line-array source model"](../spec/issues/05-decide-line-array-model.md).

**Blocked by:** 04 (First Run — heatmap end-to-end), 07 (Line Arrays)

**Status:** ready-for-agent

- [ ] Auto-aim action per point Source solves pitch and stores it on the Source
- [ ] Line Array auto-aim adjusts array-level aim only
- [ ] Runs never re-solve auto-aim; manual aim edits are never overwritten
- [ ] Solved aim persists in the Project file
