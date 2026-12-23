"""Compare tab (ticket 12): the Variant comparison view of spec ticket 13.

A "Compare" tab on the Project page next to the "Editor" tab, working on the
same Project Variants (spec 13 item 5):

- Small multiples: one coverage heatmap per selected Variant side by side on a
  SHARED color scale, with Variant checkboxes choosing which Variants compare.
- One Compare button that runs all selected Variants SEQUENTIALLY as one
  action — synchronous Runs in the event handler, EACH with its own
  "Simulating…" flash (spec 13: "N sequential synchronous runs, each with its
  flash"): per iteration the status label names the Variant being run, one
  asyncio.sleep(0) yield lets it render, then that Variant computes; no
  background tasks, one explicit action. Band Variants dispatch through
  run_variant_bands() (one Result per Band), broadband Variants through
  run_variant(), both via is_band_variant() — the single dispatch predicate.
- Comparison table below the maps: exactly the 8 Audience Metrics of spec
  ticket 08 as rows, Variants as columns, best value per row highlighted.
  Receiver limit checks are NOT rows here (they stay in the editor view,
  spec 13 item 4).
- Difference map: a pair selector (Variant A vs Variant B) with an A−B dB
  heatmap on a diverging scale centered at 0.

Scope: point Sources only — Line Array comparison is deferred to the
line-array effort (pinned 07/08); the Project schema cannot hold Line Array
Sources yet, so there is nothing to refuse at Run time.

Judgment calls (flagged for review; spec 13 does not pin these). User rulings
from the ticket-12 code review are marked (accepted):

- Shared color scale (decision left open by spec 13; USER RULING, accepted):
  the UNION of the displayed Variants' configured color ranges (min of the
  minima, max of the maxima). Color range is per-Variant in the Project
  schema, so no single Project-wide range exists; the union keeps every
  Variant's configured window visible on one shared scale and stays stable
  across re-Runs (a data-driven min/max would jump with the data).
- Band presentation (accepted as spec-silent design, subject to the
  cross-frequency guards below): ONE band selector shared across the small
  multiples. Its options are the sorted union of the selected band Variants'
  Bands; each band Variant displays its Band nearest to the selected
  frequency. The selection semantic (exact match, nearest fallback with ties
  toward the lower frequency, no selection -> first Band) is owned by
  run.band_index_for_freqs() — the same function the editor's band selector
  uses via band_index_for_frequency() (review fix: the duplicate fallback in
  this module was deleted). Broadband Variants are unaffected by the
  selector. The table and the difference map use the displayed per-band
  Results; rated-power Metrics are None in band mode and display as n/a,
  excluded from the best-value computation.
- Best-value direction per Metric (spec 13 pins the 8 rows, not the
  directions; USER RULING, accepted): worst-seat power LOW, coverage at rated
  power HIGH, min SPL at rated power HIGH, headroom at worst seat HIGH, std
  dev LOW, within ±3 dB HIGH, within ±6 dB HIGH, average SPL closest to the
  Variant's own target SPL (the validated prototype's 'target' direction).
  Ties go to the first Variant in Project order; with a single displayed
  Variant nothing is highlighted (a one-Variant "best" is meaningless).
- Cross-frequency guards (review fixes, ticket 12 follow-up): comparing
  values across frequencies is meaningless, so (1) the difference map
  REFUSES pairs at different frequencies — broadband vs per-band, or two
  different Bands — with a caption, mirroring the existing grid-mismatch
  guard (difference_map raises ValueError on freq_hz mismatch as well as
  grid mismatch); (2) the table's best-value highlighting is computed only
  when ALL shown Variants share one frequency — with mixed frequencies no
  cell is highlighted and a caption explains why (design choice, flagged:
  per-frequency-group highlighting was rejected because spec 13 pins ONE
  best value per row; the values still display).
- Empty states: no Project open → hint caption, no controls; no Variant
  selected → hint caption + warning notification on Compare; selected but not
  yet run → "press Compare" hint. An unsaved Project compares fine — Runs are
  in-memory and Compare writes nothing either way.
- Compare Runs are EPHEMERAL: no run records are written (USER RULING,
  accepted: persistence remains Simulate-only per spec ticket 12 item 5).
- Failure handling: a Variant whose Run fails keeps its previous compare
  Results marked stale (spec ticket 12 item 8 pattern) while the other
  selected Variants still update; the failure is notified per Variant.
- Difference map requires both Results at the same frequency on the same Run
  grid (grid step is per-Variant): a mismatch shows a caption instead of the
  map (see the cross-frequency guards above).
- Staleness: any Project edit marks the compare Results stale (badge + dimmed
  maps) until Compare is pressed again; opening or creating a Project resets
  the tab. Variant identity is tracked by object identity (the page's
  _canvas_variant pattern), so renames cannot orphan Results.
- Diverging scale half-width: whole-dB ceiling of max |A−B| with a 1 dB floor
  (the validated prototype's choice), zmid exactly 0.

Vocabulary per GLOSSARY.md: Project, Variant, Audience, Source, Band, Run,
Result, Metric.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import Any, Literal

import numpy as np
from nicegui import ui

from .models import PresetLibrary
from .project import Project, Variant, VariantSettings
from .run import (
    Result,
    RunError,
    band_index_for_freqs,
    band_index_for_frequency,
    format_band_label,
    is_band_variant,
    run_variant,
    run_variant_bands,
)

Direction = Literal["low", "high", "target"]
"""Best-value direction of a comparison-table Metric (judgment call, flagged)."""


@dataclass(frozen=True)
class CompareMetric:
    """One row of the comparison table: an Audience Metric plus presentation.

    Labels, keys and formats mirror ProjectPage.AUDIENCE_METRICS (the editor
    Run card's catalog) — a drift guard in tests/coverage_app/test_compare.py
    pins the key sets together.
    """

    label: str
    key: str  # Result.metrics key
    fmt: str  # str.format pattern for the value
    direction: Direction


# The 8 Audience Metrics of spec ticket 08, in catalog order, with the
# best-value directions (judgment call, flagged in the module docstring).
COMPARE_METRICS: tuple[CompareMetric, ...] = (
    CompareMetric(
        "Worst-seat power (W per Source)", "power_for_worst_seat_target_w", "{:.1f}", "low"
    ),
    CompareMetric("Coverage at rated power (%)", "coverage_at_rated_power_pct", "{:.1f}", "high"),
    CompareMetric("Min SPL at rated power (dB)", "min_db_at_rated_power", "{:.1f}", "high"),
    CompareMetric("Headroom at worst seat (dB)", "headroom_at_worst_seat_db", "{:.1f}", "high"),
    CompareMetric("Std dev over Audience (dB)", "std_db", "{:.2f}", "low"),
    CompareMetric("Within ±3 dB of target (%)", "within_pm3db_pct", "{:.1f}", "high"),
    CompareMetric("Within ±6 dB of target (%)", "within_pm6db_pct", "{:.1f}", "high"),
    CompareMetric("Average SPL, energetic (dB)", "avg_db", "{:.1f}", "target"),
)


def shared_color_range(settings: Iterable[VariantSettings]) -> tuple[float, float]:
    """The shared color scale of the small multiples (judgment call, flagged):
    the union of the displayed Variants' configured color ranges.

    Color range is per-Variant in the Project schema, so the shared scale is
    derived as min of the minima / max of the maxima — every Variant's
    configured window stays visible and the scale is stable across re-Runs.
    Raises ValueError when no Variant is displayed.
    """
    ranges = list(settings)
    if not ranges:
        raise ValueError("no Variants to derive a shared color scale from")
    return (
        min(s.color_range_min_db for s in ranges),
        max(s.color_range_max_db for s in ranges),
    )


def best_value_index(
    values: Sequence[float | None],
    direction: Direction,
    targets: Sequence[float] | None = None,
) -> int | None:
    """The index of the best value among the compared Variants; None if none compare.

    ``direction``: 'low' picks the minimum, 'high' the maximum, 'target' the
    value closest to its Variant's own target SPL (``targets``, parallel to
    ``values`` — the validated prototype's direction for average SPL). None
    values (band-mode rated-power Metrics) are excluded; ties go to the first
    Variant in Project order (strict improvement only).
    """
    best_index: int | None = None
    best_key: float | None = None
    for i, value in enumerate(values):
        if value is None:
            continue
        if direction == "low":
            key = value
        elif direction == "high":
            key = -value
        else:  # 'target'
            assert targets is not None  # callers pass per-Variant targets
            key = abs(value - targets[i])
        if best_key is None or key < best_key:
            best_key = key
            best_index = i
    return best_index


def difference_map(result_a: Result, result_b: Result) -> np.ndarray:
    """The A−B dB map of two Results at the SAME frequency on the same Run grid.

    ValueError when the frequencies differ — a broadband map minus a per-band
    map, or two different Bands, would be a meaningless A−B (review fix) — or
    when the grids differ (grid step is per-Variant, so two Variants can
    produce different grids; subtracting those would compare different sample
    points). The UI shows a caption instead of the map in both cases.
    """
    if result_a.freq_hz != result_b.freq_hz:
        raise ValueError("the two Results are at different frequencies")
    if (
        result_a.xs.shape != result_b.xs.shape
        or result_a.ys.shape != result_b.ys.shape
        or not np.array_equal(result_a.xs, result_b.xs)
        or not np.array_equal(result_a.ys, result_b.ys)
    ):
        raise ValueError("the two Results are not on the same Run grid")
    return result_a.spl_db - result_b.spl_db


def diverging_half_range(diff: np.ndarray) -> float:
    """Half-width of the 0-centered diverging scale for a difference map.

    Judgment call (flagged): whole-dB ceiling of max |A−B| with a 1 dB floor —
    the validated prototype's choice — so tiny differences still render on a
    visible scale and 0 stays exactly centered (zmin = -half, zmax = +half,
    zmid = 0).
    """
    peak = float(np.abs(diff).max()) if diff.size else 0.0
    return max(1.0, float(np.ceil(peak)))


def active_band_freq(freqs: list[float], selected: float | None) -> float | None:
    """The shared Band to display for the band selector: the selected frequency
    if available, else the nearest available one; None when no band Variant is
    selected. ``freqs`` must be sorted ascending. The selection semantic
    (exact match, nearest fallback with ties toward the lower frequency, no
    selection -> first Band) is owned by run.band_index_for_freqs() — this
    wrapper only adapts it to the selector's value (a frequency, not an index)
    and to the no-band-Variant case (None instead of ValueError).
    """
    if not freqs:
        return None
    return freqs[band_index_for_freqs(freqs, selected)]


def _heatmap_layout(title: str) -> dict[str, Any]:
    """The shared Plotly layout of the compare heatmaps (dark, like the Run card)."""
    return {
        "title": {"text": title},
        "xaxis": {"title": {"text": "x (m)"}},
        "yaxis": {"title": {"text": "y (m)"}, "scaleanchor": "x", "scaleratio": 1},
        "margin": {"l": 60, "r": 30, "t": 60, "b": 50},
        "plot_bgcolor": "#1e1e1e",
        "paper_bgcolor": "#1e1e1e",
        "font": {"color": "#dddddd"},
    }


def small_multiple_figure(result: Result, *, vmin: float, vmax: float) -> dict[str, Any]:
    """Plotly figure for one small multiple: the Result's coverage heatmap on the
    shared color scale [vmin, vmax] (Inferno, like the Run card heatmap and the
    engine's PNG export). The title names the Variant, its Band and two headline
    Metrics (coverage at drive power, average SPL).
    """
    band_text = format_band_label(result.freq_hz, template=", band {band}")
    metrics = result.metrics
    title = (
        f"{result.variant_name}{band_text}"
        f"<br><span style='font-size:11px'>coverage {metrics['coverage_pct']:.1f}%"
        f" · avg {metrics['avg_db']:.1f} dB</span>"
    )
    return {
        "data": [
            {
                "type": "heatmap",
                "x": result.xs.tolist(),
                "y": result.ys.tolist(),
                "z": result.spl_db.tolist(),
                "zmin": vmin,
                "zmax": vmax,
                "colorscale": "Inferno",
                "colorbar": {"title": {"text": "dB SPL"}},
                "hovertemplate": "x %{x:.2f} m<br>y %{y:.2f} m<br>%{z:.1f} dB<extra></extra>",
            }
        ],
        "layout": _heatmap_layout(title),
        "config": {"scrollZoom": True, "displaylogo": False},
    }


def difference_figure(
    result_a: Result, result_b: Result, diff: np.ndarray, *, half: float
) -> dict[str, Any]:
    """Plotly figure for the A−B difference map: a diverging RdBu scale centered
    at exactly 0 (zmid 0, zmin −half, zmax +half).
    """
    title = f"{result_a.variant_name} − {result_b.variant_name} (A − B, dB)"
    return {
        "data": [
            {
                "type": "heatmap",
                "x": result_a.xs.tolist(),
                "y": result_a.ys.tolist(),
                "z": diff.tolist(),
                "zmin": -half,
                "zmax": half,
                "zmid": 0.0,
                "colorscale": "RdBu",
                "colorbar": {"title": {"text": "Δ dB"}},
                "hovertemplate": "x %{x:.2f} m<br>y %{y:.2f} m<br>%{z:+.1f} dB<extra></extra>",
            }
        ],
        "layout": _heatmap_layout(title),
        "config": {"scrollZoom": True, "displaylogo": False},
    }


class CompareTab:
    """The Compare tab's state and rendering (ticket 12, spec 13).

    The page owns the Project and the Model library; this class gets them
    through getters so it never imports main.py (no circular import). Variant
    identity is tracked by OBJECT identity (the page's _canvas_variant
    pattern), so renames cannot orphan Results and removed Variants are
    pruned on render. All state re-renders through render() — the app's
    clear-and-rebuild pattern.
    """

    def __init__(
        self,
        get_project: Callable[[], Project | None],
        get_library: Callable[[], PresetLibrary],
    ) -> None:
        self._get_project = get_project
        self._get_library = get_library
        self._container: ui.column | None = None
        self._project_ref: Project | None = None
        self._deselected: list[Variant] = []  # unchecked Variants (identity-based)
        self._results: list[tuple[Variant, list[Result]]] = []  # identity-based entries
        self._band_freq_hz: float | None = None  # shared Band selection, by frequency
        self._pair_a: Variant | None = None  # difference-map pair (identity-based)
        self._pair_b: Variant | None = None
        self._stale = False
        self._status = ""

    # -- page wiring ---------------------------------------------------------

    def build(self, container: ui.column) -> None:
        """Attach the tab's container and render the initial state."""
        self._container = container
        self.render()

    def sync_project(self) -> None:
        """Project structure changed (open/new/structural edit, via the page's
        _render_editor): a REPLACED Project resets the tab; an edited one marks
        existing compare Results stale.
        """
        project = self._get_project()
        if project is not self._project_ref:
            self._project_ref = project
            self._deselected = []
            self._results = []
            self._band_freq_hz = None
            self._pair_a = None
            self._pair_b = None
            self._stale = False
            self._status = ""
        elif self._results:
            self._stale = True
        self.render()

    def mark_results_stale(self) -> None:
        """A Run-input edit happened (via the page's _auto_resim): existing compare
        Results no longer reflect the Project — mark them stale until Compare
        re-runs. Re-renders only on the transition (editing while already stale
        changes nothing visible).
        """
        if self._results and not self._stale:
            self._stale = True
            self.render()

    # -- Compare action --------------------------------------------------------

    async def _run_compare(self) -> None:
        """Compare button: run all selected Variants SEQUENTIALLY as one action.

        Spec ticket 12's execution model, per spec 13 ("N sequential
        synchronous runs, EACH with its flash"): inside the loop, set the
        status label naming the Variant being run, yield to the event loop
        once (asyncio.sleep(0)) so the label renders, then compute THAT
        Variant synchronously — no background tasks, and the whole Compare
        stays one explicit action (one button press). Each Variant dispatches
        through is_band_variant() to run_variant_bands() (one Result per Band)
        or run_variant(). A failing Variant keeps its previous Results marked
        stale (spec 12 item 8 pattern) while the others still update. Compare
        Runs are ephemeral — no run records are written (user ruling:
        persistence remains Simulate-only).
        """
        project = self._get_project()
        if project is None:
            ui.notify("Open a Project first — there are no Variants to compare", type="warning")
            return
        selected = [v for v in project.variants if not self._is_deselected(v)]
        if not selected:
            ui.notify("Select at least one Variant to compare", type="warning")
            return
        library = self._get_library()
        self._stale = False
        total = len(selected)
        compared = 0
        for i, variant in enumerate(selected, start=1):
            # the per-Run flash (spec 13): label naming the Variant, one yield
            # so it renders, then this Variant's blocking compute
            self._status = f"Simulating… {variant.name} ({i}/{total})"
            self.render()
            await asyncio.sleep(0)
            try:
                if is_band_variant(variant):
                    results = run_variant_bands(project, variant, library).bands
                else:
                    results = [run_variant(project, variant, library)]
            except RunError as e:
                for result in self._find_entry(variant) or []:
                    result.stale = True
                ui.notify(f"Compare failed for {variant.name!r}: {e}", type="negative")
                continue
            self._set_entry(variant, results)
            compared += 1
        if compared == total:
            noun = "Variant" if compared == 1 else "Variants"
            self._status = f"Compared {compared} {noun} sequentially"
        else:
            self._status = f"Compared {compared} of {total} selected Variants sequentially"
        self.render()

    # -- small event handlers --------------------------------------------------

    def _on_variant_toggled(self, variant: Variant, checked: bool) -> None:
        if checked:
            self._deselected = [v for v in self._deselected if v is not variant]
        elif not self._is_deselected(variant):
            self._deselected.append(variant)
        self.render()

    def _on_band_change(self, freq_hz: float) -> None:
        self._band_freq_hz = freq_hz
        self.render()

    def _on_pair_change(self, which: str, name: str) -> None:
        project = self._get_project()
        if project is None:
            return
        variant = next((v for v in project.variants if v.name == name), None)
        if variant is None:
            return
        if which == "a":
            self._pair_a = variant
        else:
            self._pair_b = variant
        self.render()

    # -- state helpers (identity-based) ----------------------------------------

    def _is_deselected(self, variant: Variant) -> bool:
        return any(v is variant for v in self._deselected)

    def _find_entry(self, variant: Variant) -> list[Result] | None:
        for v, results in self._results:
            if v is variant:
                return results
        return None

    def _set_entry(self, variant: Variant, results: list[Result]) -> None:
        for i, (v, _) in enumerate(self._results):
            if v is variant:
                self._results[i] = (variant, results)
                return
        self._results.append((variant, results))

    def _sanitize(self, project: Project | None) -> None:
        """Drop state that references Variants no longer in the Project."""
        variants = project.variants if project is not None else []
        self._deselected = [v for v in self._deselected if any(v is x for x in variants)]
        self._results = [(v, r) for v, r in self._results if any(v is x for x in variants)]
        if not any(v is self._pair_a for v in variants):
            self._pair_a = None
        if not any(v is self._pair_b for v in variants):
            self._pair_b = None

    def _result_at_selected_band(self, results: list[Result]) -> Result:
        """One Result out of a Variant's compare entry: the broadband Result,
        or the per-band Result at the shared Band selection (nearest Band
        fallback via band_index_for_frequency).
        """
        if results[0].freq_hz is None:
            return results[0]
        return results[band_index_for_frequency(results, self._band_freq_hz)]

    # -- rendering ---------------------------------------------------------------

    def render(self) -> None:
        """Rebuild the whole tab from current state (clear-and-rebuild pattern)."""
        if self._container is None:
            return
        project = self._get_project()
        self._sanitize(project)
        self._container.clear()
        with self._container:
            with ui.card().classes("w-full"):
                ui.label("Compare Variants").classes("text-h6")
                ui.label(
                    "Small multiples on a shared color scale, the 8 Audience Metrics with "
                    "the best value per row highlighted, and an A−B difference map. Point "
                    "Sources only — Line Array comparison is deferred to the line-array "
                    "effort (tickets 07/08)."
                ).classes("text-caption")
                if project is None:
                    ui.label(
                        "No Project open — create or open a Project to compare its Variants."
                    ).mark("compare-empty")
                    return
                self._render_selection(project)
                selected = [v for v in project.variants if not self._is_deselected(v)]
                shown = self._shown_pairs(selected)
                self._render_band_selector(selected)
                self._render_small_multiples(selected, shown)
                self._render_table(shown)
                self._render_difference_map(shown)

    def _shown_pairs(self, selected: list[Variant]) -> list[tuple[Variant, Result]]:
        """The (Variant, Result) pairs the compare view currently shows: selected
        Variants that have compare Results, each represented by one Result (the
        broadband Result, or the per-band Result at the shared Band selection
        via _result_at_selected_band).
        """
        shown = []
        for variant in selected:
            results = self._find_entry(variant)
            if results:
                shown.append((variant, self._result_at_selected_band(results)))
        return shown

    def _render_selection(self, project: Project) -> None:
        with ui.row().classes("items-center gap-4 wrap"):
            for i, variant in enumerate(project.variants):
                ui.checkbox(
                    variant.name,
                    value=not self._is_deselected(variant),
                    on_change=lambda e, v=variant: self._on_variant_toggled(v, bool(e.value)),
                ).mark(f"compare-variant-{i}")
            ui.button("Compare", icon="play_arrow", on_click=self._run_compare).mark("compare-run")
            ui.label(self._status).mark("compare-status")
            if self._stale and self._results:
                ui.badge("stale", color="warning").mark("compare-stale")

    def _render_band_selector(self, selected: list[Variant]) -> None:
        """One band selector shared across the small multiples (judgment call,
        flagged in the module docstring): options are the sorted union of the
        selected band Variants' Bands; each band Variant shows its nearest Band.
        """
        freqs = sorted(
            {
                f
                for v in selected
                if is_band_variant(v)
                for f in (v.settings.frequency_bands_hz or [])
            }
        )
        if not freqs:
            return
        options = {f: format_band_label(f) for f in freqs}
        ui.select(
            options,
            label="Band (shared across Variants)",
            value=active_band_freq(freqs, self._band_freq_hz),
            on_change=lambda e: self._on_band_change(float(e.value)),
        ).props("dense").mark("compare-band-select")
        ui.label(
            "one shared Band selection — each band Variant displays its nearest Band; "
            "broadband Variants are unaffected"
        ).classes("text-caption")

    def _render_small_multiples(
        self, selected: list[Variant], shown: list[tuple[Variant, Result]]
    ) -> None:
        ui.label("Coverage maps (shared color scale)").classes("text-subtitle1")
        if not selected:
            ui.label("Select at least one Variant to compare.").mark("compare-no-selection")
            return
        if not shown:
            ui.label("Press Compare to run the selected Variants.").mark("compare-hint")
            return
        not_run = [v.name for v in selected if all(v is not d for d, _ in shown)]
        if not_run:
            ui.label(f"Not run yet (press Compare): {', '.join(not_run)}").classes("text-caption")
        vmin, vmax = shared_color_range(v.settings for v, _ in shown)
        with ui.row().classes("gap-4 wrap"):
            for j, (_, result) in enumerate(shown):
                plot = ui.plotly(small_multiple_figure(result, vmin=vmin, vmax=vmax)).mark(
                    f"compare-map-{j}"
                )
                if self._stale or result.stale:
                    plot.classes("opacity-40")

    def _render_table(self, shown: list[tuple[Variant, Result]]) -> None:
        """The comparison table: the 8 Audience Metrics as rows, Variants as
        columns, best value per row highlighted (directions per COMPARE_METRICS;
        None values — band-mode rated-power Metrics — show n/a and are excluded
        from the best-value computation). Receiver limit checks are NOT rows
        here (spec 13 item 4). With a single shown Variant nothing is
        highlighted.

        Review fix (ticket 12 follow-up): best-value highlighting requires all
        shown Variants at the SAME frequency — comparing a broadband Metric
        value against a per-band value (or two different Bands) would be
        meaningless. When the shown frequencies are mixed, no cell is
        highlighted (design choice, flagged: per-frequency-group highlighting
        was rejected because spec 13 pins ONE best value per row, and two
        competing green cells per row would misrepresent that); the values
        still display, with a caption explaining why highlighting is off.
        """
        if not shown:
            return
        frequencies = {result.freq_hz for _, result in shown}
        uniform_frequency = len(frequencies) <= 1
        ui.label("Audience metrics (best value per row highlighted)").classes("text-subtitle1")
        if not uniform_frequency:
            ui.label(
                "best-value highlighting is off: the shown Variants are at mixed "
                "frequencies (broadband and/or different Bands), which cannot be "
                "compared — the values still display"
            ).classes("text-caption").mark("compare-table-mixed-freq")
        with ui.column().classes("w-full").mark("compare-table"):
            with ui.row().classes("items-center gap-4 wrap"):
                ui.label("Metric").classes("text-caption font-bold")
                for j, (variant, _) in enumerate(shown):
                    ui.label(variant.name).classes("text-caption font-bold").mark(
                        f"compare-col-{j}"
                    )
            for metric in COMPARE_METRICS:
                with ui.row().classes("items-center gap-4 wrap").mark(f"compare-row-{metric.key}"):
                    ui.label(metric.label).classes("text-caption")
                    values = [result.metrics.get(metric.key) for _, result in shown]
                    targets = [result.target_spl_db for _, result in shown]
                    best = (
                        best_value_index(values, metric.direction, targets)
                        if uniform_frequency
                        else None
                    )
                    for j, value in enumerate(values):
                        text = "n/a" if value is None else metric.fmt.format(value)
                        cell = ui.label(text).mark(f"compare-cell-{metric.key}-{j}")
                        if best is not None and j == best and len(shown) > 1:
                            cell.mark(f"compare-cell-{metric.key}-{j} compare-best-{metric.key}")
                            cell.classes("text-positive text-bold")

    def _render_difference_map(self, shown: list[tuple[Variant, Result]]) -> None:
        """The A−B difference map with its pair selector (spec 13 item 2).

        Review fix (ticket 12 follow-up): the pair must be at the SAME
        frequency on the same Run grid — difference_map() refuses mixed
        frequencies (broadband vs per-band, or two different Bands) and
        mismatched grids; the UI shows a caption instead of the map.
        """
        ui.label("Difference map (A − B)").classes("text-subtitle1")
        if len(shown) < 2:
            ui.label("Run at least two Variants to compare a pair.").classes("text-caption").mark(
                "compare-diff-hint"
            )
            return
        variants = [v for v, _ in shown]
        a = self._pair_a if any(v is self._pair_a for v in variants) else variants[0]
        b = self._pair_b if any(v is self._pair_b for v in variants) else variants[1]
        assert a is not None and b is not None  # variants[0]/[1] exist (len >= 2 above)
        options = {v.name: v.name for v in variants}
        with ui.row().classes("items-center gap-4 wrap"):
            ui.select(
                options,
                label="Variant A",
                value=a.name,
                on_change=lambda e: self._on_pair_change("a", str(e.value)),
            ).props("dense").mark("compare-pair-a")
            ui.select(
                options,
                label="Variant B",
                value=b.name,
                on_change=lambda e: self._on_pair_change("b", str(e.value)),
            ).props("dense").mark("compare-pair-b")
        if a is b:
            ui.label("Pick two different Variants.").classes("text-caption").mark(
                "compare-diff-hint"
            )
            return
        result_a = next(r for v, r in shown if v is a)
        result_b = next(r for v, r in shown if v is b)
        try:
            diff = difference_map(result_a, result_b)
        except ValueError:
            if result_a.freq_hz != result_b.freq_hz:
                caption = (
                    "Difference map needs both Variants at the same frequency — a "
                    "broadband map and a per-band map (or two different Bands) cannot "
                    "be subtracted."
                )
            else:
                caption = (
                    "Difference map needs both Variants on the same Run grid — their "
                    "grid steps differ."
                )
            ui.label(caption).classes("text-caption").mark("compare-diff-hint")
            return
        half = diverging_half_range(diff)
        plot = ui.plotly(difference_figure(result_a, result_b, diff, half=half)).mark(
            "compare-diff-map"
        )
        if self._stale or result_a.stale or result_b.stale:
            plot.classes("opacity-40")
