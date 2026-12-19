# 06: Run records

**What to build:** Result persistence (wayfinder tickets "Redesign the project file format" and "Run execution from the GUI"): the Simulate button executes a fresh Run and writes a run record to a `results/` directory next to the Project file — maps as CSV/PNG (matplotlib server-side for PNG export only), metrics as JSON, plus a record of what was run. Automatic re-simulations remain ephemeral (in-memory only). The UI lists the Project's saved run records.

Decision source: wayfinder tickets ["Redesign the project file format"](../spec/issues/09-project-format.md) and ["Run execution from the GUI"](../spec/issues/12-run-execution.md).

**Blocked by:** 05 (Metrics + Receivers)

**Status:** ready-for-agent

- [ ] Simulate writes a run record (inputs snapshot + maps + metrics) to `results/`
- [ ] Auto re-simulations write nothing to disk
- [ ] Saved run records listed in the UI with their metrics
- [ ] PNG export rendered server-side via matplotlib
