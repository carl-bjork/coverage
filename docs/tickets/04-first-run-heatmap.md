# 04: First Run — heatmap end-to-end

**What to build:** The first end-to-end Run (wayfinder ticket "Run execution from the GUI"): engine called in-process, synchronously in the UI event handler (measured runs are 2–150 ms typical, worst ~0.8 s — no background tasks). Simulate button plus automatic re-simulation on drag release and every numeric edit; auto re-simulations produce ephemeral in-memory Results only. In-browser Plotly heatmap (zoom/pan/hover) using the Project's color range. "Simulating…" flash before long computes (set label, yield to the event loop once, then compute). On failure: error notification, previous Result kept but marked stale. Broadband mode first (band sweeps are ticket 10).

Decision source: wayfinder ticket ["Run execution from the GUI"](../spec/issues/12-run-execution.md).

**Blocked by:** 03 (Hybrid floor-plan editor)

**Status:** ready-for-agent

- [ ] Pressing Simulate shows a real coverage heatmap computed by the engine
- [ ] Drag release / numeric edit re-simulates automatically
- [ ] "Simulating…" label visible before long computes
- [ ] Heatmap interactive in the browser (zoom/pan/hover)
- [ ] A failing Run notifies and keeps the previous Result marked stale
- [ ] Auto re-simulations write nothing to disk
