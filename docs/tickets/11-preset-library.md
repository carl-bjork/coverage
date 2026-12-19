# 11: Preset library editing

**What to build:** App-editable preset library (wayfinder ticket "Redesign the project file format"): Models as JSON files in `presets/` with `format_version`, editable in the app — create/duplicate/edit/delete (sensitivity, power ratings, directivity pattern, LF rolloff). Sources reference Models by name; edits propagate to all Projects and Runs referencing the Model. The existing built-in speaker presets migrate into `presets/` files.

Decision source: wayfinder ticket ["Redesign the project file format"](../spec/issues/09-project-format.md).

**Blocked by:** 02 (App skeleton + Project file format)

**Status:** ready-for-agent

- [ ] Model list shown in the app; create/edit/delete works
- [ ] Preset files carry `format_version`
- [ ] Sources reference Models by name; edits propagate to Runs
- [ ] Existing built-in presets migrated into `presets/` files
