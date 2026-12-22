# 12: Compare tab

**What to build:** The Variant comparison view (wayfinder ticket "Design the Variant comparison view"): a "Compare" tab on the Project page next to the "Editor" tab, working on the same Project Variants. Small-multiple heatmaps per selected Variant on a SHARED color scale; variant checkboxes; one Compare button that runs all selected Variants sequentially (synchronous runs with the "Simulating…" flash, per ticket 04's execution model). Comparison table below: exactly the 8 Audience metrics as rows, Variants as columns, best value per row highlighted. Plus a difference map: pair selector + A−B dB heatmap on a diverging scale centered at 0. Receiver limit checks are NOT rows in this table (they stay in the editor view). A throwaway prototype exists at `.scratch/generalized-coverage/prototype/prototype_comparison_view.py` (variant A + B) — rewrite properly, do not promote the prototype code.

Decision source: wayfinder ticket ["Design the Variant comparison view"](../spec/issues/13-comparison-views.md).

**Blocked by:** 05 (Metrics + Receivers)

**Status:** ready-for-agent

- [ ] Compare tab shows selected Variants' heatmaps side by side on a shared color scale
- [ ] Compare button runs all selected Variants sequentially as one action
- [ ] Table shows the 8 Audience metrics with best value per row highlighted
- [ ] Difference map for a selected pair (A−B, diverging scale, 0-centered)
- [ ] Works with point Sources

**Deferred to the line-array effort (pinned 07/08):**
- [ ] Works with Line Arrays
