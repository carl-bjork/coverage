# 11 — Fate of the CLI, tests, and existing configs

Type: grilling
Status: resolved
Blocked by: 09

## Question

The web app is the product and the CLI becomes secondary — what does that mean concretely for `coverage_sim.py`'s CLI, `compare_speakers.py`, the existing pytest suite (82 tests pinning verified behavior), and the old `config_example*.json` files? Keep, wrap, port, or retire each — and what happens to the `compare/` workflow?

## Context from ticket 03 (engine integration decided)

Ticket 03 decided the engine is refactored into an importable module called in-process by the NiceGUI app, with the CLI expected to become a thin wrapper over the same module. This ticket decides how far that goes for each existing artifact.

## Answer

Resolved 2026-12-18 in two grilling rounds with the user; confirmed as shared understanding.

- **`coverage_sim.py` CLI: RETIRE.** The NiceGUI app is the only frontend. The engine is refactored into an importable module called in-process; **no terminal entry point at all** (a minimal run-script option was considered and declined). This supersedes ticket 03's thin-wrapper expectation, which that ticket explicitly deferred here.
- **pytest suite (82 tests): PORT alongside the engine refactor.** The tests pin verified physics (IEC weightings, inverse-square, coherent summation, calibration, P0 fixes) and are the safety net that makes the refactor trustworthy — they move with the module, not after it.
- **`compare_speakers.py` + `compare/` workflow: keep working until ticket 13's GUI comparison view lands, then retire.** Don't maintain two comparison paths long-term; its models×layouts matrix informs ticket 13's design. The gitignored `compare/` outputs are deleted (they regenerate).
- **`config_example*.json`: one-time migration script** (old JSON → new project format per ticket 09), run on the examples; migrated files kept as new-format examples. No permanent compatibility layer.
- **Docs: keep README.md / WORK_ITEMS.md / REVIEW.md as historical record** (they document why the physics decisions were made), with a pointer to this map; the README rewrite happens during implementation, not in this planning effort.
