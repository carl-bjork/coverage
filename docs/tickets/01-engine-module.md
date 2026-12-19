# 01: Engine module + test port

**What to build:** The simulation engine refactored into an importable Python module so the app can call it in-process, with the existing 82-test pytest suite ported alongside and green. The current CLI keeps working unchanged during the transition (its retirement is ticket 13). The development toolchain (pyproject.toml, ruff/mypy/pre-commit gate, uv.lock) is already bootstrapped — this ticket brings the legacy files clean under it. Decision source: wayfinder tickets ["Choose the web framework and launch story"](../spec/issues/03-choose-web-framework.md) and ["Fate of the CLI, tests, and existing configs"](../spec/issues/11-cli-tests-migration.md).

**Blocked by:** None (can start immediately)

**Status:** done — implemented on branch `ticket-01-engine-module`, code-reviewed (Standards + Spec), review feedback resolved, merged to master.

- [x] Engine importable from app code: no side effects on import, no `sys.exit` in library code (errors raise exceptions)
- [x] All 82 existing tests pass against the refactored module
- [x] Existing CLI behavior unchanged (same outputs on the example configs)
- [x] Verified physics preserved and pinned by tests (IEC weightings, inverse-square, WI-11 coherent summation, calibration, P0 fixes)
- [x] Legacy files (engine, compare script, tests/) brought clean under the ruff config, and the temporary exclusions removed from `.pre-commit-config.yaml` and `pyproject.toml` `[tool.mypy]` (mechanical reformat allowed in this ticket)

---

**Delivery notes (from implementation + code review):**

- Engine lives in `engine.py`; `coverage_sim.py` is now a thin CLI wrapper; tests ported to `tests/test_engine.py` + `tests/test_compare_speakers.py`. 82/82 passing, CLI output byte-identical on the example configs.
- `sys.exit` became `engine.ConfigError(ValueError)` in library code; the CLI wrapper restores the exact old error behavior (message + exit 1).
- App code calls `run()`/`run_bands()` with `quiet=True` (no terminal output in-process).
- Reconciliation: spec ticket "Fate of the CLI, tests, and existing configs" decided the CLI ultimately retires with no terminal entry point; that decision is executed by ticket 13. Until then the CLI keeps working unchanged, per this ticket.
- Review deferrals (user-decided, documented in AGENTS.md): engine console output stays behind quiet flags during the CLI transition; legacy files keep pre-GLOSSARY identifier names until ticket 13 — all new code from ticket 02 onward uses GLOSSARY.md vocabulary.
