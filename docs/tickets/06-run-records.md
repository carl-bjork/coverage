# 06: Run records

**What to build:** Result persistence (wayfinder tickets "Redesign the project file format" and "Run execution from the GUI"): the Simulate button executes a fresh Run and writes a run record to a `results/` directory next to the Project file — maps as CSV/PNG (matplotlib server-side for PNG export only), metrics as JSON, plus a record of what was run. Automatic re-simulations remain ephemeral (in-memory only). The UI lists the Project's saved run records.

Decision source: wayfinder tickets ["Redesign the project file format"](../spec/issues/09-project-format.md) and ["Run execution from the GUI"](../spec/issues/12-run-execution.md).

**Blocked by:** 05 (Metrics + Receivers)

**Status:** done — implemented on master, code-reviewed (Standards + Spec), review feedback resolved.

- [x] Simulate writes a run record (inputs snapshot + maps + metrics) to `results/`
- [x] Auto re-simulations write nothing to disk
- [x] Saved run records listed in the UI with their metrics
- [x] PNG export rendered server-side via matplotlib

---

**Delivery notes (from implementation + code review):**

- `coverage_app/records.py`: run records live in `results/<project-file-stem>/<UTC-timestamp>-<variant-slug>/` (collision suffixes `-2`, `-3`…) containing `inputs.json` (full Project document + resolved Run parameters + embedded Models — the record alone reproduces the Run exactly, surviving preset-library edits), `metrics.json`, **`metrics.csv`**, `coverage.csv`, `coverage.png` (engine `write_png` reused read-only, matplotlib Agg server-side; note: engine-hardcoded Swedish legend labels). The run-record list is `results/<project-file-stem>/index.json`, written after artifacts so failed writes leave no dangling entry.
- **Spec-09 amendments (user-ruled during review, recorded here as the operative decisions):** (1) the run-record list lives in `results/.../index.json`, NOT in the Project file — spec 09 was internally contradictory ("Project file stores inputs only" vs "run record in the Project file"); the inputs-only reading wins, per user ruling; (2) metrics are persisted as **both JSON and CSV** — user ruled to add metrics.csv beyond ticket 06's JSON-only wording, honoring spec 09's "JSON/CSV"; (3) maps persist as the **total map only** (CSV+PNG) — per-Source maps deferred (ephemeral Result doesn't retain them; can be added later if a real need shows).
- **Ticket-10 amendment (user-confirmed 2026-12-21):** a band-Variant Simulate writes **one run record per band** (each band Result complete and self-describing; dir name carries `-<freq>hz`; index.json gained an optional `freq_hz`, backward-compatible) — amends this ticket's singular "a run record" wording; recorded here per the metrics.csv precedent.
- Unsaved Project: Simulate still runs ephemerally and shows the Result, writes no record, and notifies a warning ("Save the Project first…") — accepted judgment call.
- Review fixes applied: records list renders regardless of Variant selection (Project-scoped; regression-tested); failed artifact writes clean up the partial run directory (tested); UI list rows show all 8 catalog metrics (storage/presentation sync-pinned by test); local `speakers` → `source_dicts` (GLOSSARY); shared test helpers extracted to `tests/coverage_app/helpers.py` (all duplicating test files updated, cross-file imports removed); `_parse_record` collapsed to a field-spec loop.
- Accepted judgment calls: per-Project `results/<stem>/` subdirectory; inputs.json embedding Models (strengthens spec-09 determinism); "re-simulations" noun in docstrings (ticket wording).
- 342 tests passing; gate green; smoke check OK.
