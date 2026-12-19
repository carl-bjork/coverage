# 02: App skeleton + Project file format

**What to build:** A launchable NiceGUI app (browser tab via one command) with Project file I/O: create/open/save Project JSON files through server-side dialogs. Schema per wayfinder ticket "Redesign the project file format": `format_version: 1`, fully self-describing — Venue (polygon + one ear height + outdoor flag), Audience polygon (Project-level), Receivers (named points with optional limits), Variants (each with Sources and all simulation settings: target SPL, weighting, grid step, summation policy, frequency bands, color range, air absorption). Preset library loaded from `presets/*.json`, referenced by name. Decision source: wayfinder tickets ["Redesign the project file format"](../spec/issues/09-project-format.md) and ["Choose the web framework and launch story"](../spec/issues/03-choose-web-framework.md).

**Blocked by:** 01 (Engine module + test port)

**Status:** done — implemented on master, code-reviewed (Standards + Spec), review feedback resolved.

- [x] One command launches the app in a browser tab
- [x] Create a Project, fill in venue/audience/receivers/variant settings, save to disk, reopen — exact round-trip
- [x] Project file validated on load (`format_version` checked, clear error on unknown version)
- [x] Presets load from the `presets/` directory; a Source can reference a Model by name
- [x] No hidden code defaults: every Run input lives in the Project file + preset library

---

**Delivery notes (from implementation + code review):**

- Launch: `python app.py` (or `uv run python app.py`) → browser tab on port 8080 (`COVERAGE_PORT` / `COVERAGE_PRESETS_DIR` env overrides). App code in `coverage_app/` (project.py, models.py, jsonval.py, main.py, file_dialog.py); tests in `tests/coverage_app/`.
- Server-side file dialogs are hand-built (`FileBrowserDialog` — NiceGUI 4.2 has no native server-side dialog; `ui.upload` is browser-side).
- Schema decisions from review (user-confirmed): Venue carries `height_m` (required indoor, null outdoor) so the engine's ceiling validation keeps its input at Run time; drive power is one value per Variant (matching the engine's global `amp_power_w` + calibration semantics), not per-Source; `format_version` stays 1 (no Project files exist outside tests yet).
- Run-validity rules enforced on load AND save: `summation: "coherent"` requires frequency bands; save refuses dangling Model references (open still warns); outdoor toggle is non-destructive — save is refused while polygon/height points are preserved in memory, clearing only via an explicit button.
- GLOSSARY.md amended: "preset library"/`presets/` is the accepted storage term (Model stays the domain concept); Venue entry documents indoor height; drive power moved to the Variant entry.
- 219 tests passing (82 engine + 137 app), incl. 9 `@pytest.mark.integration` end-to-end workflow tests via `nicegui.testing.User`. Gate green; launch smoke-verified (HTTP 200). The live Socket.IO browser-protocol drive from the first implementation round was not re-run after review fixes (approval-blocked); the integration tests exercise the same server-side handlers.
