# 02: App skeleton + Project file format

**What to build:** A launchable NiceGUI app (browser tab via one command) with Project file I/O: create/open/save Project JSON files through server-side dialogs. Schema per wayfinder ticket "Redesign the project file format": `format_version: 1`, fully self-describing — Venue (polygon + one ear height + outdoor flag), Audience polygon (Project-level), Receivers (named points with optional limits), Variants (each with Sources and all simulation settings: target SPL, weighting, grid step, summation policy, frequency bands, color range, air absorption). Preset library loaded from `presets/*.json`, referenced by name. Decision source: wayfinder tickets "Redesign the project file format" and "Choose the web framework and launch story".

**Blocked by:** 01 (Engine module + test port)

**Status:** ready-for-agent

- [ ] One command launches the app in a browser tab
- [ ] Create a Project, fill in venue/audience/receivers/variant settings, save to disk, reopen — exact round-trip
- [ ] Project file validated on load (`format_version` checked, clear error on unknown version)
- [ ] Presets load from the `presets/` directory; a Source can reference a Model by name
- [ ] No hidden code defaults: every Run input lives in the Project file + preset library
