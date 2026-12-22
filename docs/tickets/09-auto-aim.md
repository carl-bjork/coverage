# 09: Auto-aim

**What to build:** Explicit auto-aim (wayfinder tickets "Run execution from the GUI" and "Decide the line-array source model"): a user-invoked action that solves Aim and writes it into the Source — Runs NEVER re-solve it, so manual aim edits are never overwritten. Point Sources: greedy per-Source pitch sweep maximizing Audience coverage at/above target (existing engine behavior). Solved aim persists in the Project file. **Scope note (2026-12-21, point-source-first):** Line Array auto-aim (array-level overall aim/trim only, never per-Element) is deferred to the line-array effort (tickets 07/08, pinned) — see the deferred criterion below.

Decision source: wayfinder tickets ["Run execution from the GUI"](../spec/issues/12-run-execution.md) and ["Decide the line-array source model"](../spec/issues/05-decide-line-array-model.md).

**Blocked by:** 04 (First Run — heatmap end-to-end)

**Status:** done — implemented on master, code-reviewed (Standards + Spec), review feedback resolved.

- [x] Auto-aim action per point Source solves pitch and stores it on the Source
- [x] Runs never re-solve auto-aim; manual aim edits are never overwritten
- [x] Solved aim persists in the Project file

**Deferred to the line-array effort (pinned 07/08):**
- [ ] Line Array auto-aim adjusts array-level aim only

---

**Delivery notes (from implementation + code review):**

- `run.py`: new `auto_aim_source(project, variant, library, source)` composes `engine.auto_aim_sweep` from a shared `EngineInputs`/`_build_engine_inputs()` helper (also used by `run_variant` — Source→engine dict mapping, Run window/grid, indoor window check, resolved summation, Audience mask). The engine sweep solves **pitch only** (yaw untouched); the solved pitch is written into `source.aim.pitch_deg`. Sweep range comes from the Variant's stored `auto_aim` settings (pitch_min/max/step — wired up for the first time; tested with degenerate/quantized ranges). Sweep runs at the Variant's `power_w`; calibration stays separate.
- UI: per-Source **Auto-aim button** in the editor rows + a new **pitch numeric input** per row (accepted scope addition — pitch is a Run input; the canvas is plan-view so pitch shows in rows/form/heatmap). The page orchestrates: the button delegates to the page handler, which flashes "Auto-aiming…" (label + one `asyncio.sleep(0)` yield, spec-12 item 6), solves synchronously, and commits + re-runs **only on success**; on failure it notifies and leaves the previous Result untouched (spec-12 item 8; tested both paths — failure asserts zero `run_variant` calls and unchanged Result identity).
- Runs-never-re-solve invariant proven by monkeypatch tests (manual pitch survives Runs and re-sims). Refusals (band Variants, non-member Sources, line-array type, unknown Models) raise `RunError` with Aim unchanged.
- Review fixes applied: all `speakers` identifiers in app code renamed to `source_dicts` with the documenting comment (GLOSSARY hard violation, incl. the pre-existing ticket-04 local per parent ruling); shared `EngineInputs` builder removes ~30 duplicated lines; `_on_row_change` unknown fields now raise `ValueError` (fail fast, tested); "Auto-aiming…" flash added; failed auto-aim no longer commits.
- Accepted judgment calls: target-first sweep ordering (others swept on copies, solved pitches discarded — manual Aim of other Sources never touched), sweep at `power_w`, stored range wiring, pitch row input.
- 399 tests passing; gate green; smoke check OK.
