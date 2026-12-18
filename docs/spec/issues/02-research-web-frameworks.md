# 02 — Research: local web frameworks for an interactive coverage tool

Type: research
Status: resolved

## Question

Which local web app frameworks are viable for this tool? Survey at least: Streamlit, Gradio, NiceGUI, Panel, Reflex, and FastAPI + a JS frontend. Judge each against the needs of this app: interactive floor-plan editing (draw a venue polygon, place and drag sources), live-updating heatmap plots, form-heavy parameter editing (speaker positions, angles, powers), and easy local launch for a single user. Surface facts only — maturity, plotting integration, interactivity model, packaging/launch story. The choice itself is decided in ticket 03.

## Answer

All six surveyed frameworks are viable; full facts with sources in [research/web-frameworks.md](../research/web-frameworks.md). Key facts (as of 2026-12-18):

- **Streamlit 1.68.0** — script-rerun model (mitigated by `@st.fragment` partial reruns); best widget catalog for form-heavy editing; interactive heatmaps via Plotly; floor-plan drawing only via third-party canvas components (`streamlit-drawable-canvas`/Konva); launch `streamlit run app.py`, no Node.js.
- **Gradio 6.26.0** — event-driven `gr.Blocks` model; `gr.Plot` renders Plotly interactively (click/select events enable click-to-place) and matplotlib statically; freehand polygon drawing needs custom components; launch `demo.launch()`, no Node.js.
- **NiceGUI 3.12.1** — FastAPI+Vue/Quasar, WebSocket live updates; strongest native floor-plan story (`ui.interactive_image` SVG + mouse events, `ui.scene` draggable objects); excellent Quasar form widgets; launch `ui.run()` — uniquely offers a native pywebview desktop window mode; no Node.js.
- **Panel 1.11.2** — reactive Param model on Bokeh server; broadest plotting integration (Bokeh/HoloViews/Datashader/Plotly/matplotlib); polygon drawing via Bokeh draw tools (plot-centric, steeper learning curve); launch `panel serve app.py`, no Node.js.
- **Reflex 0.9.9 (pre-1.0)** — compiles Python to a React SPA; highest UI ceiling (wrap any JS canvas lib) and `rx.plotly` for heatmaps; but `reflex run` requires Node.js ≥ 20.19 + npm and a frontend build step — weakest local-launch story.
- **FastAPI + JS frontend** — most mature backend; best raw capability for drag-polygon editing and in-browser heatmaps (Konva/Fabric/Plotly.js), but all interactivity is hand-written JS; launch `uvicorn` once the frontend exists (SPA build step if a JS toolchain is used).

The differentiating requirement is draw-polygon + drag-sources: NiceGUI has native primitives, Streamlit/Gradio rely on components or Plotly events, Panel exposes Bokeh draw tools, Reflex/FastAPI+JS need custom JS. Choice itself is ticket 03.
