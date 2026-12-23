# 13: Migration + retirements

**What to build:** Final integration for the point-source ship (wayfinder ticket "Fate of the CLI, tests, and existing configs"): a one-time migration script converting the old `config_example*.json` files to the new Project format — run it on the examples, keep the migrated files as new-format examples, no permanent compatibility layer. Retire the CLI entry point entirely (the app is the only frontend, no terminal entry point). Retire `compare_speakers.py` now that the Compare tab (ticket 12) lands, and delete the gitignored `compare/` outputs. Update the README with a pointer to the wayfinder map/spec; keep README/WORK_ITEMS/REVIEW as historical record otherwise. **Scope decision (2026-12-21, user-confirmed):** the CLI is retired at point-source ship, before Line Arrays land in the app — line-array work pauses until the pinned tickets 07/08 are unpinned and done (engine machinery intact; the CLI remains recoverable from git history). The app-workflow criterion below is scoped to point sources accordingly.

Decision source: wayfinder ticket ["Fate of the CLI, tests, and existing configs"](../spec/issues/11-cli-tests-migration.md).

**Blocked by:** 09 (Auto-aim), 10 (Band sweeps), 12 (Compare tab)

**Status:** done — implemented on master, code-reviewed (Standards + Spec), review feedback resolved. **Point-source ship complete.**

- [ ] Migration script converts both example configs; migrated files load in the app
- [ ] No terminal entry point remains; the app is the only frontend
- [ ] `compare_speakers.py` removed; `compare/` outputs deleted
- [ ] The app workflow covers everything the CLI did for point sources (runs, metrics, bands, auto-aim, compare); line-array capability is deferred to the pinned 07/08 effort
- [ ] README points to the wayfinder map/spec

- [x] Migration script converts both example configs; migrated files load in the app
- [x] No terminal entry point remains; the app is the only frontend
- [x] `compare_speakers.py` removed; `compare/` outputs deleted
- [x] The app workflow covers everything the CLI did for point sources (runs, metrics, bands, auto-aim, compare); line-array capability is deferred to the pinned 07/08 effort
- [x] README points to the wayfinder map/spec

---

**Delivery notes (from implementation + code review):**

- `scripts/migrate_config.py` (one-time, committed): maps room→Venue rectangle polygon + `height_m` + outdoor:false, `listener_height`→`ear_height_m`, `audience_area`→Audience rectangle (absent → whole venue; list-of-rectangles form → MigrationError), `title`→Project.name, one old config → one Variant "Variant A", `speakers[]`→Sources (position/aim/type point), **`amp_power_w`→per-Variant `settings.power_w`** (1:1 since one config = one Variant; calibration override semantics preserved), settings keys mapped with **old engine defaults written explicitly** when absent (new schema forbids silent defaults). Output validated through `project_from_dict`/`save_project` incl. Model resolution before writing. Unmapped keys reported and dropped; `auto_aim.enabled` dropped with rationale (auto-aim is an explicit action now, spec 12) — sweep range preserved; receivers → [].
- Migrated examples live in `examples/project_example.json` / `examples/project_example_single.json`, proven in-app by an integration-marked test (load_project → run_variant with the real presets/ library → calibrated avg ≈ 85 dB). Re-running the script reproduces them byte-identically.
- **Retired (user-authorized):** `coverage_sim.py` (full delete — nothing imported it; recoverable from git history), `compare_speakers.py` + `tests/test_compare_speakers.py`, gitignored `compare/` outputs + `.gitignore` entry, old root `config_example*.json` (**user ruling during review: they stay deleted** — no permanent compatibility layer; old configs embedded inline in the migration tests and recoverable from git history). Only `__main__` blocks remaining: `app.py` and the sanctioned migration script.
- Reference updates: engine.py docstrings (docstring-only, accepted), `coverage_app/__init__.py`, AGENTS.md (legacy exception + logging bullet), `docs/working-a-ticket.md`, README.md (wayfinder pointer to docs/spec/map.md, app launch, examples/, retirement notes; rewrite sanctioned by spec 11). REVIEW.md/WORK_ITEMS.md/docs/spec/docs/tickets untouched. `config_example_left.json` (user artifact) and `.scratch/` untouched.
- Review fixes applied: `@pytest.mark.integration` on the end-to-end migration test; glossary-clean identifiers in the migration script (`_migrate_venue_section`/`OLD_VENUE_KEYS`, `_migrate_source_entries`/`OLD_SOURCE_KEYS` — data keys "room"/"speakers" stay verbatim as retired-schema keys, documenting comment added); absent `amp_power_w` in a **single-Model** config now writes that Model's continuous rating explicitly (mirroring the old engine; multi-Model keeps MigrationError — matches engine.py behavior); auto-aim behavioral-change note now fires whenever old runs would have auto-aimed (including absent `auto_aim`, skipped only for explicit `enabled: false`) — migrated Projects reproduce old **inputs**, not old CLI output maps; duplicated old-config test dicts share a base.
- Accepted judgment calls: amp_power_w 1:1 mapping; coverage_sim.py full-delete; examples/ location + Project-vocabulary filenames; old configs embedded inline in tests; `print()` in the script's `main()` (one-time script console report — AGENTS.md logging clarification pending user decision); engine.py docstring edits; README rewrite (spec-11-sanctioned); (old, source, notes) parameter triad (deferred).
- 487 tests passing; gate green; smoke check OK. **The point-source app is shippable: editor, Runs (broadband + bands), metrics + Receivers + cap, run records, auto-aim, preset library editing, Compare tab, migrated examples, no CLI.**
