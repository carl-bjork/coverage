# 03 — Choose the web framework and launch story

Type: grilling
Status: resolved
Blocked by: 02

## Question

Which framework does the app use, based on the findings of ticket 02? And how is it launched day-to-day (single command, script, desktop entry)? This decision gates the GUI prototype (ticket 10).

## Context surfaced after charting

The user's sibling project `/home/carl/Projekt/Array-Calc/` is a proven zero-dependency browser tool: vanilla JS + canvas, opens `index.html` directly, no server, no build step, verified with a 69-test math suite and canvas call-stream assertions. This is evidence that hand-written JS interactivity is acceptable to the user, which re-weights ticket 02's findings: "FastAPI + JS frontend" (best raw capability, all interactivity hand-written JS) and possibly a Pyodide option (Python/numpy engine running in the browser, keeping the Array-Calc no-server pattern) deserve explicit consideration alongside the Python-web frameworks.

## Answer

Resolved 2026-12-18 in two grilling rounds with the user; confirmed as shared understanding. Facts basis: [research/web-frameworks.md](../research/web-frameworks.md) (ticket 02).

- **Framework: NiceGUI.** Python-only UI (FastAPI/WebSocket backend, Vue 3 + Quasar frontend). Chosen for its native floor-plan editing primitives (`ui.interactive_image` SVG + mouse events, `ui.scene` draggables), excellent Quasar form widgets, and in-process engine integration. The Array-Calc evidence (hand-written JS is acceptable) was weighed; the FastAPI+JS and Pyodide options were considered and not chosen — NiceGUI gives native editing without maintaining a JS frontend or validating a WASM engine.
- **Live updates:** heatmap re-simulates on drag release / parameter change (debounced), plus an explicit Simulate button. Not continuously during drags.
- **Heatmap rendering:** in-browser interactive (Plotly) — zoom, pan, hover; matplotlib kept server-side for PNG export only.
- **Launch:** browser tab via `ui.run()` — one command, devtools available. Native pywebview window (`ui.run(native=True)`) remains a one-flag alternative, not the default.
- **Project files:** real files on disk, opened/saved through server-side dialogs (localhost single-user tool, no browser sandbox constraints). The file format itself is ticket 09's question.
- **Engine integration:** `coverage_sim.py` is refactored into an importable module called in-process by the app; the CLI becomes a thin wrapper over the same module — its exact fate (keep/wrap/port/retire, plus compare_speakers.py, tests, old configs) is ticket 11.

> **Superseded 2026-12-18 by ticket 11:** the CLI's fate was decided there as **retire** (app-only, no terminal entry point). The engine-integration decision (importable module, in-process) stands; only the CLI-wrapper expectation is superseded.

Follow-ups wired on resolution: run-execution fog graduated to ticket 12 (blocked by the GUI prototype, ticket 10); tickets 10 and 11 carry context cross-references.
