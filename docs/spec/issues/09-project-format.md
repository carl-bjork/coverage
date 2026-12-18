# 09 — Redesign the project file format

Type: grilling
Status: resolved
Blocked by: 01

## Question

What is the project/config format after the redesign (redesign was explicitly allowed at charting)? One file per project — JSON, YAML, or something else? What persists in it: venue polygon, sources, receivers, simulation settings, results? How do speaker presets live (see the map's fog: preset storage)?

## Answer

Resolved 2026-12-18 in two grilling rounds with the user; confirmed as shared understanding.

- **Format: JSON.** Python stdlib, diff-friendly. Chosen together with app-only editing (below), so it rests on stdlib/diff merits rather than hand-editability.
- **Structure: Project file + shared preset library.** Models live as JSON files in a `presets/` directory, editable in the app, referenced by name from Project files. Presets are defined once and reused across Projects; Project files stay small. (Graduates the map's preset-storage fog.)
- **Results: separate `results/` directory.** The Project file stores inputs only (Venue, Audience, Receivers, Variants with Sources/Line Arrays, all settings). Each Run writes its Result next to the project file — maps as CSV/PNG, metrics as JSON/CSV — with a run record in the Project file noting what was run. (Decides the persistence half of the results fog; comparison views remain GUI-side fog.)
- **Editing: app-only.** The Project file is not hand-edited; the app is the editor.
- **Versioning:** a `format_version` field (starting at 1) in every Project and preset file, so future format changes migrate deliberately.
- **Determinism: fully self-describing.** Project file + preset library together contain everything needed to reproduce any Run exactly — all per-Variant settings (target SPL, weighting, grid step, auto-aim, summation policy, frequency bands, color range, air absorption, calibration), all Sources and Line Arrays with geometry, Audience, Receivers. No hidden code defaults.

Fog wiring on resolution: preset storage cleared (decided here); results-persistence fog re-worded to comparison views only (hangs on ticket 10); migration tooling for old `config_example*.json` confirmed as ticket 11's scope and cleared from fog. Ticket 11 (blocked by this ticket) advances to the frontier.
