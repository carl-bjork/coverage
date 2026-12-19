# 03: Hybrid floor-plan editor

**What to build:** The validated hybrid editor (wayfinder ticket "Prototype the floor-plan editor", variant D) for geometric editing of a Variant — no simulation yet. SVG canvas via `ui.interactive_image`: draw the Venue polygon by clicking vertices + Close polygon button; outdoor-mode checkbox; draw the Audience polygon; place point Sources, drag to move, drag aim tips to rotate. Numeric rows below the canvas (x/y at 0.01 m steps, yaw at 1° steps, delete per row) in two-way live sync with the canvas; selection synced canvas↔rows; toolbar with Select/Draw/Add modes. All edits persist to the Project file. A throwaway prototype of this design exists at `.scratch/generalized-coverage/prototype/prototype_floorplan_editor.py` (variant D) — rewrite properly, do not promote the prototype code.

Decision source: wayfinder ticket ["Prototype the floor-plan editor"](../spec/issues/10-gui-prototype.md).

**Blocked by:** 02 (App skeleton + Project file format)

**Status:** done — implemented on master, code-reviewed (Standards + Spec), review feedback resolved.

- [x] Venue polygon drawn by clicking vertices; outdoor checkbox switches mode
- [x] Audience polygon editable, stored Project-level (shared by all Variants)
- [x] Point Source placed, dragged, and aimed on the canvas; numbers update live during drag
- [x] Typing in numeric rows moves the marker (0.01 m / 1° steps)
- [x] Selection synced between canvas markers and row names
- [x] All edits saved into the Project file and survive reopen

---

**Delivery notes (from implementation + code review):**

- New modules: `coverage_app/floorplan.py` (pure geometry/SVG: `CanvasTransform`, `compute_transform`, `build_overlay_svg`, `yaw_toward`, hit-testing) and `coverage_app/editor.py` (`FloorPlanEditor`); `main.py` extended with the editor card above the existing forms — both surfaces edit the same dataclasses with two-way sync.
- The editor canvas transform is frozen during draw clicks and drags so the ground plane never shifts mid-gesture; aim tips are hit-tested before marker bodies (the tip sits outside the body grab radius); move drags preserve the cursor-to-center grab offset.
- Variant selection is a single page-owned state: one selector above the editor card ("Variant (edited on the canvas)"); the form renders all Variants stacked.
- Review fixes applied: zero-Variant crash guarded (empty state in the editor + form refuses to remove the last Variant, regression-tested both ways); `Mode` enum replaces the Literal + parallel label/hint maps; new-Source defaults single-sourced in `project.py` (`DEFAULT_SOURCE_Z_M`, `default_source_position()`, `default_source_aim()`); outdoor toggle stays non-destructive per ticket 02 (save refused while points preserved).
- Accepted behavior (review-noted): typing in a numeric row also selects that row's Source; the read-only `ProjectPage.project` / `FloorPlanEditor.transform` API exists for tests and ticket 04's heatmap overlay.
- Deferred (out of scope): polygon vertex dragging on canvas, Receivers drawn on canvas, z/pitch editing on canvas (form only), simulation (ticket 04).
- 263 tests passing; gate green; verified with a real headless-Chromium pass (page render, mode switch, canvas click placing a Source with live form↔editor sync) plus parent HTTP 200 smoke check.
