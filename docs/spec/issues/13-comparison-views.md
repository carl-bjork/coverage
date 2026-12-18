# 13 — Design the Variant comparison view

Type: prototype
Status: resolved

## Question

How should the GUI present side-by-side comparison of a Project's Variants — the spiritual successor to `compare_speakers.py`? Concretely: overlay vs side-by-side heatmaps, which of the ticket-08 metrics appear in the comparison table, and how does the comparison view build on the validated hybrid editor (ticket 10)? Graduated from the map's fog on 2026-12-18 now that the editor design is validated; prototype it in NiceGUI against the hybrid design.

## Context from ticket 11

`compare_speakers.py` keeps working until this ticket's comparison view lands, then retires (ticket 11 decision) — its models×layouts matrix and comparison_table.csv/.md output are the reference for what the GUI comparison must replace.

## Context from ticket 12 (run execution settled)

Runs execute **synchronously** in the UI event handler (measured worst case ~0.8 s, typical 2–150 ms), with a "Simulating…" flash before long computes and no cancellation. Comparing N Variants therefore means N sequential synchronous runs, each with its flash — the comparison view should make that sequence feel like one action (e.g. one "Compare" button that runs all selected Variants in turn). Auto re-simulations are ephemeral; only explicit actions persist run records.

## Answer

Resolved 2026-12-18 via UI prototype (three variants, real engine runs on a stub Project) and user feedback; confirmed as shared understanding. Asset: [prototype/prototype_comparison_view.py](../../../.scratch/generalized-coverage/prototype/prototype_comparison_view.py) (run: `.venv/bin/python .scratch/generalized-coverage/prototype/prototype_comparison_view.py` → http://127.0.0.1:8766/?variant=A|B|C).

1. **Layout: "Small multiples" (prototype variant A won).** One heatmap per selected Variant side by side on a **shared color scale**; variant checkboxes to choose which Variants to include; one **Compare** button that runs all selected Variants sequentially (synchronous runs per ticket 12, felt as one action); metrics comparison table below the maps.
2. **Difference map included** (from prototype variant B): a pair selector (Variant A vs Variant B) with an **A − B dB heatmap** on a diverging scale centered at 0, below the small multiples — answers "where did my change help/hurt?" alongside "which variant wins?".
3. **Comparison table rows: exactly the 8 ticket-08 Audience metrics** — worst-seat power, coverage at rated power, min SPL at rated power, headroom at worst seat, std dev, within ±3 dB, within ±6 dB, average SPL. Metrics as rows, Variants as columns, **best value per row highlighted green**. The prototyped extra row "Coverage at drive power" was dropped (already visible in map titles).
4. **Receiver limit checks are NOT rows in the comparison table** (user's explicit selection); they remain reported in the single-Variant editor view per ticket 08.
5. **Place in the app: a "Compare" tab on the Project page**, next to the "Editor" tab (the validated hybrid editor, ticket 10). Both tabs work on the same Project Variants; the Compare tab has its own variant checkboxes and Compare button.
6. `compare_speakers.py` retires when this view lands (ticket 11, cross-reference already wired).
