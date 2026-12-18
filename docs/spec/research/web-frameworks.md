# Research: Local web frameworks for an interactive acoustic coverage tool

Ticket: [02-research-web-frameworks](../issues/02-research-web-frameworks.md)
Date: 2026-12-18
Status: facts only — the framework choice itself is ticket 03.

## Context from the repo

- Engine: `coverage_sim.py` (free-field SPL: inverse-square decay + constant-directivity horn attenuation, coherent summation below 250 Hz in band mode, LF rolloff per preset). Outputs terminal summary, ASCII heatmap, PNG map (matplotlib), per-point CSV.
- Comparison workflow: `compare_speakers.py` (matplotlib `Agg` backend, one compiled PNG per model×layout, calibrated to avg 85 dB).
- Config: JSON (`config_example.json`), hardcoded `SPEAKER_PRESETS` dict in `coverage_sim.py`.
- Target app (from `map.md`): local web app, polygon/outdoor venues, point sources + line arrays + distributed systems + sub arrays, free-field metrics; sole user is carl; the web app is the product, CLI becomes secondary.

## Judging criteria (from the ticket)

1. **Interactive floor-plan editing** — draw a venue polygon, place and drag sources.
2. **Live-updating heatmap plots** — SPL maps that refresh as parameters change.
3. **Form-heavy parameter editing** — speaker positions, angles, powers, etc.
4. **Easy local launch** — single user, single command, minimal setup.

---

## 1. Streamlit

**Maturity / version:** 1.68.0 (released 2026-12-01); very large community, long track record since 2019.
Sources: https://pypi.org/project/streamlit/ , https://docs.streamlit.io/develop/quick-reference/release-notes/2026

**Interactivity model:** Script-centric. The entire Python script reruns top-to-bottom on every widget interaction. `@st.fragment` allows partial reruns of a section (and fragments can auto-rerun on a timer for live data). Session state via `st.session_state`.
Sources: https://docs.streamlit.io/develop/concepts/architecture/controlling-reruns , https://docs.streamlit.io/develop/concepts/architecture/fragments , https://docs.streamlit.io/develop/api-reference/execution-flow/st.fragment

**Plotting integration:** First-class support for matplotlib (`st.pyplot`, rendered as a static image), Plotly (`st.plotly_chart`, fully interactive incl. zoom/pan/selection events), Altair, Bokeh, and others. Plotly is the natural fit for an interactive heatmap with hover/click.
Sources: https://docs.streamlit.io/develop/api-reference/charts/st.plotly_chart , https://docs.streamlit.io/develop/api-reference/charts

**Floor-plan editing:** No built-in drawing canvas. The ecosystem answer is third-party custom components: `streamlit-drawable-canvas` (Fabric.js-based; polygon/rect/circle/freedraw modes, returns geometry as JSON) and the newer `streamlit-drawable-konva` (Konva.js/React, Components v2). Dragging individual placed sources is possible via Plotly drag modes or a custom component, but requires component-level work.
Sources: https://github.com/andfanilo/streamlit-drawable-canvas , https://pypi.org/project/streamlit-drawable-canvas/ , https://github.com/gsiogkas/streamlit-drawable-konva

**Form-heavy editing:** Excellent — largest widget catalog of the Python-first frameworks (sliders, number inputs, selectboxes, data editors `st.data_editor` for tabular speaker lists, forms with batch submit).

**Local launch:** `streamlit run app.py` — one command, opens browser tab at localhost. Pure pip install; no Node.js required.

---

## 2. Gradio

**Maturity / version:** 6.x line current (6.26.0, 2026-08-24); 6.0 introduced breaking changes vs 5.x (migration guide exists). Originally ML-demo-focused, now general-purpose.
Sources: https://gradio.app/changelog , https://gradio.app/main/guides/gradio-6-migration-guide , https://pypi.org/project/gradio/

**Interactivity model:** Event-driven via `gr.Blocks`: components + explicit event listeners (`.click()`, `.change()`, `.select()`, `.input()`) wired to Python functions. No full-script rerun; only the triggered event's function runs. Server runs at `http://127.0.0.1:7860` by default.
Sources: https://gradio.app/docs/gradio/blocks , https://gradio.app/guides/sharing-your-app

**Plotting integration:** `gr.Plot` accepts matplotlib figures (static), Plotly, Altair, and Bokeh models. With Plotly, `.select()` delivers `gr.PlotlySelectData` (clicked points, selected x/y ranges) enabling click-to-place interactions on a heatmap.
Sources: https://gradio.app/docs/gradio/plot

**Floor-plan editing:** No built-in drawing canvas. Click-to-place via Plotly selection events is feasible; freehand polygon drawing and drag-and-drop of placed sources would need custom JS/HTML components (`gr.HTML` / custom components), i.e. more manual work than frameworks with native canvas primitives.

**Form-heavy editing:** Good — full widget set (sliders, dropdowns, number inputs, JSON component, dataframes). Layout is row/column based; dense parameter panels are straightforward.

**Local launch:** `demo.launch()` from a plain Python script — one command, no Node.js. `share=True` optionally creates a temporary public tunnel (not needed for local single-user use).

---

## 3. NiceGUI

**Maturity / version:** 3.12.1 (2026-05-21); active development, Python 3.10+.
Sources: https://nicegui.io/documentation , https://pypi.org/project/nicegui/

**Architecture:** Python backend on FastAPI/Starlette, frontend Vue 3 + Quasar (Material Design components), real-time updates over WebSocket. Can be mounted into an existing FastAPI app via `ui.run_with(app)`.
Sources: https://nicegui.io/documentation/section_foundations

**Interactivity model:** Backend-first, event/callback driven per element (like a GUI toolkit, not a rerun model). UI elements are Python objects whose properties update live in the browser; no script rerun concept.

**Plotting integration:** Matplotlib/Plotly via `ui matplotlib` / `ui.plotly` elements (Plotly figures are interactive in-browser). Also `ui.scene` (Three.js) and `ui.interactive_image` with SVG content + mouse events for 2D graphics.
Sources: https://nicegui.io/documentation/scene

**Floor-plan editing:** Strongest native story of the Python-first frameworks: `ui.interactive_image` exposes mouse events with image coordinates (mousedown/mousemove/mouseup) so SVG polygons and draggable source markers can be implemented directly in Python; `ui.scene` supports draggable objects with drag constraints; custom Vue components can be embedded via `ui.html` for full control.
Sources: https://nicegui.io/documentation/scene , https://github.com/zauberzeug/nicegui/discussions/1339 , https://nicegui.io/documentation

**Form-heavy editing:** Excellent — large Quasar-based widget catalog (inputs, sliders, selects, tables, expansion panels, dialogs), plus `ui.number`, `ui.knob` etc. Well suited to dense parameter sidebars.

**Local launch:** `ui.run()` — one command, browser tab on 127.0.0.1 with auto-discovered port. Unique among these options: `ui.run(native=True)` opens the app in a **native desktop window** via pywebview (frameless/fullscreen options), bound to localhost — a genuine single-user desktop-app feel with zero browser involvement.
Sources: https://nicegui.io/documentation/run , https://nicegui.io/documentation/section_configuration_deployment

---

## 4. Panel (HoloViz)

**Maturity / version:** 1.11.x (1.11.0 released 2026-11-25); part of the long-established HoloViz ecosystem (with HoloViews, Bokeh, Param, Datashader).
Sources: https://github.com/holoviz/panel/releases , https://pypi.org/project/panel/

**Interactivity model:** Reactive/declarative. Built on Param: widgets bound to parameters, reactive expressions (`param.rx`) track dependencies and update only affected outputs. Server pushes updates over Bokeh's WebSocket. Also runs inside Jupyter/VS Code/marimo notebooks.
Sources: https://param.holoviz.org/en/docs/latest/user_guide/Reactive_Expressions.html , https://panel.holoviz.org/

**Plotting integration:** Best-in-class breadth: Bokeh, HoloViews, Plotly, matplotlib, Altair, Datashader (the last one relevant for large heatmap grids). Linked/streaming plots via HoloViews `LinkedStreams`.
Sources: https://holoviews.org/user_guide/Linking_Plots.html , https://panel.holoviz.org/

**Floor-plan editing:** Bokeh/HoloViews provide tap/box-select/lasso tools and `CustomJS` callbacks; polygon draw tools exist in Bokeh (`PolyDrawTool`, `BoxEditTool`) and are exposable through Panel — a credible path for draw-a-polygon + drag-sources, though the tooling is plot-centric rather than canvas-centric and has a steeper learning curve.

**Form-heavy editing:** Good — solid widget set (`panel.widgets`), plus `Param`-based forms generated from class definitions; tabular editing via Tabulator.

**Local launch:** `panel serve app.py` — one command, Tornado/Bokeh server on port 5006. Pure pip install, no Node.js. Heaviest dependency tree of the Python-first options (Bokeh + Param + HoloViews ecosystem).
Sources: https://panel.holoviz.org/en/docs/latest/how_to/server/commandline.html

---

## 5. Reflex

**Maturity / version:** 0.9.9 (2026-08-28); formerly Pynecone. Pre-1.0 but actively developed; supports Python 3.10–3.15.
Sources: https://reflex.dev/docs/ , https://pypi.org/project/reflex/

**Architecture:** Full-stack Python framework: compiles Python UI code to a React (Next.js) frontend and runs a Starlette ASGI backend; state and event handlers stay in Python. Result is a real SPA.
Sources: https://reflex.dev/docs/advanced-onboarding/how-reflex-works/

**Interactivity model:** State-driven SPA: Python state vars + event handlers; frontend recompiles/renders on state change. Most "web-native" feel of the Python-only options (routing, dynamic pages, real component model).

**Plotting integration:** Built-in Recharts wrappers (declarative charts), `rx.plotly` for any Plotly figure (interactive heatmaps incl.), `rx.pyplot` for static matplotlib figures. Reflex also open-sourced "XY", a Rust-backed charting library claiming 100M-point interactivity (Aug 2026).
Sources: https://reflex.dev/docs/library/graphing/charts/ , https://reflex.dev/docs/library/graphing/other-charts/plotly/ , https://reflex.dev/docs/library/graphing/other-charts/pyplot/ , https://reflex.dev/docs/xy/

**Floor-plan editing:** Full access to the React ecosystem: custom components can wrap any JS canvas/SVG library (Konva, Fabric, d3, react-flow). Most flexible ceiling, but drag-polygon editing means writing/wrapping JS components — the interactivity is not Python-native.

**Form-heavy editing:** Good — full component library (forms, inputs, selects, tables, drag-and-drop via wrapped React libs).

**Local launch:** Weakest of the six for "easy local launch": `reflex run` requires **Node.js ≥ 20.19.0 and npm** on PATH for the frontend build, plus a project init/compile step; first run downloads and builds the frontend toolchain.
Sources: https://deepwiki.com/reflex-dev/reflex/1.1-installation-and-project-setup

---

## 6. FastAPI + a JS frontend (hand-rolled)

**Maturity / version:** FastAPI is the most mature web backend in this list (industry standard, huge ecosystem). The "framework" here is whatever JS stack you choose: plain JS + a canvas/SVG library (Konva/Fabric/d3), htmx, or a full SPA (React/Vue/Svelte).

**Architecture:** Python ASGI app (FastAPI + uvicorn) serving a REST/WebSocket API and static frontend files; SPA fallback via catch-all route or `StaticFiles(html=True)`. The repo's engine (`coverage_sim.py`) would sit behind a small API layer.

**Interactivity model:** Entirely yours to design — client-side JS holds UI state, calls the Python API for simulation runs; live updates via WebSocket/SSE or polling. Maximum control, maximum responsibility.

**Plotting integration:** Any JS plotting library (Plotly.js, ECharts, d3, OpenLayers for geo) renders heatmaps natively in the browser — the most natural fit for a live, interactive heatmap with drag overlays, since plot and editing canvas can be the same JS surface. matplotlib stays server-side for PNG export.

**Floor-plan editing:** Best raw capability: a JS canvas library (Konva/Fabric) gives polygon drawing, vertex editing, and drag-and-drop sources directly, with the heatmap as a layer underneath. This is how real CAD-like web tools are built — but all of it is hand-written JS.

**Form-heavy editing:** Depends fully on the chosen frontend stack; no Python-side widget catalog. More code to write and maintain than any Python-first option.

**Local launch:** `uvicorn app.main:app` — one command, but only after the frontend exists; a build step (npm) is needed if the SPA uses a toolchain. No-framework variants (htmx + server-rendered fragments) avoid the build step entirely.
Sources: https://fastapi.tiangolo.com/tutorial/frontend/ , https://stackoverflow.com/questions/73790552/how-can-i-load-an-index-html-file-using-fastapi-on-the-localhost

---

## Side-by-side summary (facts only)

| Framework | Version (2026-12) | Floor-plan editing | Live heatmap | Form editing | Local launch | Node.js needed |
|---|---|---|---|---|---|---|
| Streamlit | 1.68.0 | Via 3rd-party canvas components or Plotly drag | Plotly interactive; fragments for partial reruns | Excellent (largest widget catalog) | `streamlit run app.py` | No |
| Gradio | 6.26.0 | Click-to-place via Plotly select events; freehand draw needs custom components | `gr.Plot` (Plotly/Altair/Bokeh interactive, matplotlib static) | Good | `demo.launch()` | No |
| NiceGUI | 3.12.1 | Native: `ui.interactive_image` SVG + mouse events, `ui.scene` draggable | `ui.plotly` interactive; WebSocket live updates | Excellent (Quasar widgets) | `ui.run()`; **native window mode** via pywebview | No |
| Panel | 1.11.2 | Bokeh draw/edit tools (`PolyDrawTool`) exposable; plot-centric | Best plotting breadth (Bokeh/HoloViews/Datashader/Plotly/matplotlib) | Good (Param-driven forms, Tabulator) | `panel serve app.py` | No |
| Reflex | 0.9.9 (pre-1.0) | Via wrapped React canvas libs (highest ceiling, JS required) | `rx.plotly` interactive; Recharts; XY lib | Good (full React component model) | `reflex run` — **requires Node.js ≥ 20.19 + npm**, frontend build step | **Yes** |
| FastAPI + JS | n/a (FastAPI mature) | Best raw capability, all hand-written JS (Konva/Fabric/d3) | Best raw capability (Plotly.js/ECharts/d3 in-browser) | Stack-dependent, most code to write | `uvicorn` one command once frontend exists; SPA build step if toolchain used | Only if SPA toolchain |

## Observations relevant to the later choice (ticket 03)

- The repo's current output path is matplotlib PNG; every Python-first framework can embed matplotlib figures, but only Plotly/Bokeh-based rendering gives in-browser zoom/pan/hover on the heatmap.
- "Draw a polygon + drag sources" is the differentiating requirement: NiceGUI has native mouse-event/SVG primitives; Streamlit/Gradio rely on third-party components or Plotly event data; Panel exposes Bokeh's draw tools; Reflex and FastAPI+JS require writing/wrapping JS canvas code.
- Launch story: all Python-first options are one command with no Node.js; Reflex is the exception (Node ≥ 20.19 + npm + frontend build). NiceGUI additionally offers a native pywebview window mode.
- Streamlit's full-rerun model vs. the event-driven models (Gradio/NiceGUI/Panel/Reflex) matters for "live-updating" feel during drags; Streamlit mitigates with `@st.fragment`.
