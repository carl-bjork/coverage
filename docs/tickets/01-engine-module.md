# 01: Engine module + test port

**What to build:** The simulation engine refactored into an importable Python module so the app can call it in-process, with the existing 82-test pytest suite ported alongside and green. The current CLI keeps working unchanged during the transition (its retirement is ticket 13). This ticket also sets up the development toolchain agreed in `AGENTS.md`: `pyproject.toml` (metadata, `requires-python = ">=3.13,<3.14"`, dependencies, ruff + mypy + pytest config), `.pre-commit-config.yaml` (ruff check --fix, ruff format, mypy, pytest hooks), and a committed `uv.lock`. Decision source: wayfinder map `docs/spec/` — tickets "Choose the web framework and launch story" and "Fate of the CLI, tests, and existing configs".

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [ ] Engine importable from app code: no side effects on import, no `sys.exit` in library code (errors raise exceptions)
- [ ] All 82 existing tests pass against the refactored module
- [ ] Existing CLI behavior unchanged (same outputs on the example configs)
- [ ] Verified physics preserved and pinned by tests (IEC weightings, inverse-square, WI-11 coherent summation, calibration, P0 fixes)
- [ ] `pyproject.toml` created: metadata, `requires-python = ">=3.13,<3.14"`, dependencies, ruff (line-length 100, rules defaults + I/UP/B), mypy (`ignore_missing_imports`), pytest config
- [ ] `.pre-commit-config.yaml` created with ruff check --fix, ruff format, mypy, pytest hooks; `pre-commit install` documented in README
- [ ] `uv.lock` generated and committed
- [ ] Existing code clean under the new ruff config (mechanical reformat allowed in this ticket)
