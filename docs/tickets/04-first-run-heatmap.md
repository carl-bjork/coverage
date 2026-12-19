# 04: First Run — heatmap end-to-end

**What to build:** The first end-to-end Run (wayfinder ticket "Run execution from the GUI"): engine called in-process, synchronously in the UI event handler (measured runs are 2–150 ms typical, worst ~0.8 s — no background tasks). Simulate button plus automatic re-simulation on drag release and every numeric edit; auto re-simulations produce ephemeral in-memory Results only. In-browser Plotly heatmap (zoom/pan/hover) using the Project's color range. "Simulating…" flash before long computes (set label, yield to the event loop once, then compute). On failure: error notification, previous Result kept but marked stale. Broadband mode first (band sweeps are ticket 10).

Decision source: wayfinder ticket ["Run execution from the GUI"](../spec/issues/12-run-execution.md).

**Blocked by:** 03 (Hybrid floor-plan editor)

**Status:** done — implemented on master, code-reviewed (Standards + Spec), review feedback resolved.

- [x] Pressing Simulate shows a real coverage heatmap computed by the engine
- [x] Drag release / numeric edit re-simulates automatically
- [x] "Simulating…" label visible before long computes
- [x] Heatmap interactive in the browser (zoom/pan/hover)
- [x] A failing Run notifies and keeps the previous Result marked stale
- [x] Auto re-simulations write nothing to disk

---

**Delivery notes (from implementation + code review):**

- `coverage_app/run.py` is the engine adapter: `run_variant(project, variant, library) -> Result` composes only the engine's lower-level functions (`build_grid`, `resolve_summation`, `speaker_maps`, `combine_maps`, `metrics`, `solve_power_for_avg_db`) — never `run()`/`run_bands()`, zero disk I/O, `engine.py` untouched. Verified metric-for-metric identical to `engine.run()` on equivalent rectangular configs. `Result` dataclass: variant name, grid, dB map, metrics, summation, drive power, target, stale flag.
- Execution model per spec 12: all Runs (manual Simulate AND auto re-sims) execute synchronously in the UI event handler — status label, one `await asyncio.sleep(0)`, compute. **No background tasks** (review caught an initial `background_tasks.create` violation; fixed in `747ffe1` — trigger points return the re-Run coroutine to NiceGUI's event dispatch, editor `on_commit` propagates return values through every commit path).
- Review fixes applied: variant/project switch immediately re-renders the Run card (identity invariant clears mismatched Results — regression-tested); Source name edits don't re-simulate (`run_input=False` binding flag — names are not Run inputs); shared `_on_client_edit` helper owns the raw `update:<value-prop>` client-event construction (update-on-release semantics: binding-refresh pushes must not trigger Runs).
- Accepted judgment calls (review-noted): outdoor Venue Run window = bbox(Audience ∪ Sources) + 5 m pad, no ceiling check (indoor = Venue bbox with engine-style world-coordinate validation); adapter computes arbitrary-polygon Audience masks (engine's is rectangles-only; proven identical on rectangles); auto-failure notifications dedupe identical consecutive errors; color-range edits re-render zmin/zmax without re-running ("every numeric edit" = every Run-input edit); Model→engine-preset is a field-by-field copy tested equal to `SPEAKER_PRESETS`; single calibration solve at the stored Aim; heatmap overlays are plotly traces in world coordinates (the editor's `CanvasTransform` was not needed).
- Deferred per scope: run records/persistence (ticket 06), Receivers (05), auto-aim UI (09), band sweeps (10 — bands currently raise `RunError`).
- 300 tests passing (29 adapter unit + 8 UI incl. 5-6 `@pytest.mark.integration`); gate green; launch check HTTP 200 on an ephemeral port with server stopped. A mid-session approval incident (parent wrongly instructed retrying blocked writes) was disclosed by the implementer; the extra-scrutiny review found no hidden behavior in the affected hunks — the one real issue they contained (the background-task violation) was a design error, now fixed.
