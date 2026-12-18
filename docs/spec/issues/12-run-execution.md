# 12 — Run execution from the GUI

Type: grilling
Status: resolved
Blocked by: 10

## Question

How do simulation runs execute from the GUI, now that ticket 03 has chosen the framework (NiceGUI, engine called in-process, heatmap updates on release plus an explicit Simulate button)? Concretely: do runs execute synchronously in the UI event handler, or as NiceGUI background tasks with progress indication and cancellation? What does the user see during a long run (fine grid, octave-band sweep)? Graduated from the map's fog on 2026-12-18; blocked by ticket 10 so the decision can be made against a concrete prototype.

## Context from ticket 10 (editor design validated)

The floor-plan editor design is validated (Hybrid variant D): canvas drag with update-on-release plus numeric rows that re-simulate on every edit. The concrete prototype to decide against: `.scratch/generalized-coverage/prototype/prototype_floorplan_editor.py` (run it, open http://127.0.0.1:8765/?variant=D). Note the prototype's stub simulation is instant — long-run behavior (fine grids, band sweeps) is exactly what this ticket must define.

## Answer

Resolved 2026-12-18 by grilling (two rounds, all recommendations accepted). Grounded in measured engine timings on this machine (example venue 30×15 m, current `coverage_sim.py`): broadband 0.5 m grid / 4 point sources = **2 ms**; 0.1 m grid (45,451 points) = 42 ms; 8-band sweep at 0.1 m = 192 ms; auto-aim solve (4 sources × 46 pitches) ≈ 146 ms; worst measured — coherent 16-element line array, 8-band sweep, 0.1 m grid = **773 ms**. The engine is fully numpy-vectorized; even the heaviest plausible interactive run is under a second, and NiceGUI's `run.cpu_bound` (spawn process pool) would add per-call pickling overhead exceeding a typical 2 ms run.

1. **Execution model: synchronous** in the UI event handler. No background tasks, no process pool, no result routing. Runs cannot overlap (single user, blocked handler) — concurrency is a non-issue by construction.
2. **Re-simulation triggers: keep as settled** (tickets 03/10) — update-on-release + re-simulate on every numeric edit + explicit Simulate button. Confirmed against real timings (the original decision was made against the prototype's instant stub).
3. **Auto-aim is an explicit action**, not part of the Run pipeline: a button/action on a Source or Variant solves and writes the pitch into the Source; Runs use whatever Aim is stored. Manual aim and auto-aim coexist without fighting (re-solving on every Run would overwrite manual aim on every edit).
4. **Result persistence: explicit save only.** Auto re-simulations produce ephemeral in-memory Results; a run record is written to `results/` only on explicit user action.
5. **The Simulate button executes a fresh Run and saves its record** ("run and record"), even when the heatmap is already current — simple mental model, duplicate compute is milliseconds.
6. **Long-run feedback: "Simulating…" flash** — set the status label, yield to the event loop once (`await asyncio.sleep(0)`) so it renders, then compute synchronously; the label stays visible during the brief freeze.
7. **No cancellation mechanism.** Runs are too fast to need it; revisit only if a real run ever exceeds a few seconds.
8. **Run failure: error notification + previous Result kept but marked stale** (visually dimmed/badge); the user fixes the input and re-runs.

Glossary sharpened: a **Result** is distinguished as ephemeral (in-memory, from an automatic re-simulation) vs persisted (a run record in `results/`).
