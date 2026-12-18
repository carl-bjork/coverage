# 10 — Prototype the floor-plan editor

Type: prototype
Status: resolved
Blocked by: 03

## Question

How should the graphical floor-plan editor look and behave? Prototype it in the framework chosen in ticket 03: drawing the venue polygon (or choosing outdoor mode), placing and dragging sources, aiming them, and seeing the coverage heatmap update. The prototype is linked here as an asset; the answer records the interaction decisions it validated.

## Context from ticket 03 (framework chosen)

Build the prototype in **NiceGUI**: `ui.interactive_image` SVG + mouse events for polygon drawing and source dragging, `ui.plotly` for the in-browser interactive heatmap, update-on-release plus an explicit Simulate button (per ticket 03's decisions). Launch is a browser tab via `ui.run()`. Ticket 12 (run execution from the GUI) is blocked by this ticket so it can be decided against the concrete prototype.

## Comments

- 2026-12-18 (user, HITL round 1): prototypes A (Canvas), B (Plotly), C (Form) built and handed over at http://127.0.0.1:8765. User feedback: likes A's interactivity for rough planning, but C is better for dialing in precise placement/aiming — wants a mix of both. Variant D (Hybrid: A's canvas + C's numeric rows, always in sync) built in response; awaiting user validation.
- 2026-12-18 (user, HITL round 2): variant D validated — "I like that!".

## Answer

Resolved 2026-12-18 through two HITL rounds with the user. Validated design: **Hybrid (variant D)** — direct manipulation for rough planning plus numeric precision, always in sync.

**Asset (prototype, throwaway):** [`prototype/prototype_floorplan_editor.py`](../../../.scratch/generalized-coverage/prototype/prototype_floorplan_editor.py) — four variants (A Canvas, B Plotly, C Form, D Hybrid) on one NiceGUI route, switchable via `?variant=` and a floating bottom bar. Run: `.venv/bin/python .scratch/generalized-coverage/prototype/prototype_floorplan_editor.py` → http://127.0.0.1:8765. Simulation inside is a stub; the prototype answers look & feel only.

**Validated interaction decisions:**
1. **Direct manipulation on an SVG overlay canvas** (`ui.interactive_image`) for rough planning: drag sources to move, drag aim tips to rotate; toolbar modes Select/Draw/Add.
2. **Numeric rows for every source** for precision: x/y inputs at 0.01 m steps, yaw at 1° steps, delete per row; click a row name to select.
3. **Two-way live sync** between canvas and rows: dragging updates the numbers live (no re-sim until release); typing a number moves the marker and re-simulates immediately.
4. **Heatmap re-simulates on drag release and on every numeric edit**, plus an explicit Simulate button (ticket 03's update-on-release decision confirmed in practice).
5. **Venue polygon drawn by clicking vertices** + Close polygon button; **outdoor mode as a checkbox**.
6. **Selection synced** between canvas markers and row names; layout = toolbar left, canvas center, numeric rows below the canvas.

**Deprioritized after user testing:** B (Plotly-centric click + sliders — user preferred A's direct manipulation) and C alone (form-only — too slow for rough planning; its numeric rows live on in D).
