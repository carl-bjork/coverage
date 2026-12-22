# 09: Auto-aim

**What to build:** Explicit auto-aim (wayfinder tickets "Run execution from the GUI" and "Decide the line-array source model"): a user-invoked action that solves Aim and writes it into the Source — Runs NEVER re-solve it, so manual aim edits are never overwritten. Point Sources: greedy per-Source pitch sweep maximizing Audience coverage at/above target (existing engine behavior). Solved aim persists in the Project file. **Scope note (2026-12-21, point-source-first):** Line Array auto-aim (array-level overall aim/trim only, never per-Element) is deferred to the line-array effort (tickets 07/08, pinned) — see the deferred criterion below.

Decision source: wayfinder tickets ["Run execution from the GUI"](../spec/issues/12-run-execution.md) and ["Decide the line-array source model"](../spec/issues/05-decide-line-array-model.md).

**Blocked by:** 04 (First Run — heatmap end-to-end)

**Status:** ready-for-agent

- [ ] Auto-aim action per point Source solves pitch and stores it on the Source
- [ ] Runs never re-solve auto-aim; manual aim edits are never overwritten
- [ ] Solved aim persists in the Project file

**Deferred to the line-array effort (pinned 07/08):**
- [ ] Line Array auto-aim adjusts array-level aim only
