# 11: Preset library editing

**What to build:** App-editable preset library (wayfinder ticket "Redesign the project file format"): Models as JSON files in `presets/` with `format_version`, editable in the app — create/duplicate/edit/delete (sensitivity, power ratings, directivity pattern, LF rolloff). Sources reference Models by name; edits propagate to all Projects and Runs referencing the Model. The existing built-in speaker presets migrate into `presets/` files.

Decision source: wayfinder ticket ["Redesign the project file format"](../spec/issues/09-project-format.md).

**Blocked by:** 02 (App skeleton + Project file format)

**Status:** done — implemented on master, code-reviewed (Standards + Spec), review feedback resolved.

- [x] Model list shown in the app; create/edit/delete works
- [x] Preset files carry `format_version`
- [x] Sources reference Models by name; edits propagate to Runs
- [x] Existing built-in presets migrated into `presets/` files

---

**Delivery notes (from implementation + code review):**

- Preset library card on the main page (above the editor, rendered even with no Project open — the library is app-level state): Model list with Edit / Duplicate / Delete per row + New Model; create/edit dialog over the full 13-field Model set (`band_max_spl_db` edited as `freq:dB` text pairs via parse/format helpers in main.py).
- File operations in `models.py` (`create_model`/`update_model`/`duplicate_model`/`delete_model`/`unique_model_name`): re-scan the directory on every call, find files by Model name, validate before writing, enforce unique names, refuse path-unsafe names; files named `<Model name>.json`.
- Propagation: every library change reloads from disk, pushes to the editor, re-renders Source Model selects, and re-runs the selected Variant; Runs resolve Models exclusively via `library.require` (no engine fallback — spec 09 "no hidden code defaults" holds). Proven at Run and UI level (+6 dB sensitivity edit shifts metrics exactly +6 dB).
- Migration: all 10 `engine.SPEAKER_PRESETS` entries now live as `presets/*.json` (direct file writes following the ticket-02 seeds precedent), pinned by two-way parity tests (name sets both directions + field-by-field values).
- **Delete/rename reference-safety policy (user-confirmed during review):** hard-blocked while the open Project references the Model (message names the referencing Variant/Sources; rename-on-edit blocked by the same policy); Projects on disk can't be checked — deletion allowed with a confirm dialog that discloses the dangling refs, protected later by ticket 02's schema (warn on open, refuse on save).
- Accepted scope creep (review-noted, implementer-disclosed): rename-on-edit; New-Model draft defaults (98 dB / 100 W / 90°×60°, arbitrary but visible/editable/persisted); `band_max_spl_db` text editing beyond the ticket's named fields.
- Review fixes applied: single `models.default_model(name)` factory serving the UI draft and all test construction sites (four sites folded into one); shared `_reference_conflict` guard and `_model_file_path` error construction; `referencing_sources` moved to project.py beside `unresolved_model_names`. Deferred: splitting the library UI out of main.py (divergent change), the dialog number_fields clump.
- 379 tests passing; gate green; smoke check OK.
