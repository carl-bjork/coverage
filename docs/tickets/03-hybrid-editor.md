# 03: Hybrid floor-plan editor

**What to build:** The validated hybrid editor (wayfinder ticket "Prototype the floor-plan editor", variant D) for geometric editing of a Variant — no simulation yet. SVG canvas via `ui.interactive_image`: draw the Venue polygon by clicking vertices + Close polygon button; outdoor-mode checkbox; draw the Audience polygon; place point Sources, drag to move, drag aim tips to rotate. Numeric rows below the canvas (x/y at 0.01 m steps, yaw at 1° steps, delete per row) in two-way live sync with the canvas; selection synced canvas↔rows; toolbar with Select/Draw/Add modes. All edits persist to the Project file. A throwaway prototype of this design exists at `.scratch/generalized-coverage/prototype/prototype_floorplan_editor.py` (variant D) — rewrite properly, do not promote the prototype code.

**Blocked by:** 02 (App skeleton + Project file format)

**Status:** ready-for-agent

- [ ] Venue polygon drawn by clicking vertices; outdoor checkbox switches mode
- [ ] Audience polygon editable, stored Project-level (shared by all Variants)
- [ ] Point Source placed, dragged, and aimed on the canvas; numbers update live during drag
- [ ] Typing in numeric rows moves the marker (0.01 m / 1° steps)
- [ ] Selection synced between canvas markers and row names
- [ ] All edits saved into the Project file and survive reopen
