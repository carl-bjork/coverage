# 13: Migration + retirements

**What to build:** Final integration (wayfinder ticket "Fate of the CLI, tests, and existing configs"): a one-time migration script converting the old `config_example*.json` files to the new Project format — run it on the examples, keep the migrated files as new-format examples, no permanent compatibility layer. Retire the CLI entry point entirely (the app is the only frontend, no terminal entry point). Retire `compare_speakers.py` now that the Compare tab (ticket 12) lands, and delete the gitignored `compare/` outputs. Update the README with a pointer to the wayfinder map/spec; keep README/WORK_ITEMS/REVIEW as historical record otherwise.

Decision source: wayfinder ticket ["Fate of the CLI, tests, and existing configs"](../spec/issues/11-cli-tests-migration.md).

**Blocked by:** 09 (Auto-aim), 10 (Band sweeps), 12 (Compare tab)

**Status:** ready-for-agent

- [ ] Migration script converts both example configs; migrated files load in the app
- [ ] No terminal entry point remains; the app is the only frontend
- [ ] `compare_speakers.py` removed; `compare/` outputs deleted
- [ ] The app workflow covers everything the CLI did (runs, metrics, bands, auto-aim, compare)
- [ ] README points to the wayfinder map/spec
