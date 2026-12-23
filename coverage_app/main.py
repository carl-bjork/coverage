"""Coverage app main page — ticket 02: app skeleton + Project file I/O.

Launch story (spec ticket 03): one command (`python app.py`) opens a browser
tab via ui.run(); Project files are real files on disk, opened/saved through
the server-side file browser dialog in file_dialog.py.

The page edits every part of the Project (Venue, Audience, Receivers,
Variants with Sources and all simulation settings) through plain form widgets
bound to the Project dataclasses; geometric editing happens in the hybrid
floor-plan editor (editor.py, ticket 03), whose card sits above the forms.
Both surfaces write into the same Project dataclasses: the editor invokes
on_commit so the page rebuilds the form widgets after discrete canvas/row
edits, and form value edits call floorplan.refresh_from_project(). Structural
changes (add/remove rows, open/new) re-render both; saving validates the
whole Project before writing.

Preset library (ticket 11): the Model list with create/duplicate/edit/delete
lives in the Preset library card above the floor-plan editor — app-level
state, rendered even with no Project open. Every preset edit reloads the
library from disk and re-runs the selected Variant, so Runs referencing an
edited Model reflect the new values.

Band sweeps (ticket 10): a Variant with Frequency bands set runs in band
mode — one Result per band via run_variant_bands(); the Run card shows a
band selector above the heatmap (display-only switch between the per-band
Results), per-band metrics with headroom n/a, and per-band Receiver checks.
Simulate writes one run record per band. Broadband Variants are unchanged.

Compare tab (ticket 12): the Project page has two tabs — "Editor" (everything
above: preset library, hybrid editor, Run card, forms) and "Compare" (the
Variant comparison view of spec ticket 13, implemented in compare.py). Both
work on the same Project Variants. The page funnels Project changes into the
Compare tab: structural edits/open/new via _render_editor -> sync_project(),
Run-input edits via _auto_resim -> mark_results_stale(), color-range edits via
_refresh_heatmap_colors -> render() (the shared color scale follows).
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Coroutine
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import Any

from nicegui import ui
from nicegui.elements.mixins.value_element import ValueElement
from nicegui.events import ValueChangeEventArguments

from .compare import CompareTab
from .editor import FloorPlanEditor
from .file_dialog import FileBrowserDialog
from .jsonval import FormatError
from .models import (
    Model,
    PresetLibrary,
    create_model,
    default_model,
    delete_model,
    duplicate_model,
    load_preset_library,
    unique_model_name,
    update_model,
)
from .project import (
    SUMMATIONS,
    WEIGHTINGS,
    Audience,
    Point,
    Project,
    Receiver,
    Source,
    Variant,
    VariantSettings,
    Venue,
    default_source_aim,
    default_source_position,
    default_variant_settings,
    load_project,
    new_project,
    referencing_sources,
    save_project,
    unresolved_model_names,
)
from .records import RunRecord, list_run_records, write_run_records
from .run import (
    Result,
    RunError,
    auto_aim_source,
    band_index_for_frequency,
    format_band_label,
    is_band_variant,
    run_variant,
    run_variant_bands,
)

log = logging.getLogger(__name__)

DEFAULT_PRESETS_DIR = Path(__file__).resolve().parent.parent / "presets"

# Allowed values come from project.py (single source); labels are presentation.
WEIGHTING_LABELS = {"none": "none (unweighted)", "A": "A-weighted", "C": "C-weighted"}
SUMMATION_LABELS = {
    "auto": "auto (coherent < 250 Hz in band mode)",
    "incoherent": "incoherent (power sum)",
    "coherent": "coherent (complex sum)",
}
WEIGHTING_OPTIONS = {value: WEIGHTING_LABELS[value] for value in WEIGHTINGS}
SUMMATION_OPTIONS = {value: SUMMATION_LABELS[value] for value in SUMMATIONS}


def parse_frequency_bands(text: str) -> list[float] | None:
    """Parse a comma/space separated frequency list; empty text = broadband (None).

    UI-form helper for the settings text input (lives here, not in project.py,
    which changes only for file-format reasons).
    """
    stripped = text.strip()
    if not stripped:
        return None
    parts = stripped.replace(",", " ").split()
    try:
        bands = [float(part) for part in parts]
    except ValueError:
        raise FormatError(
            f'invalid frequency bands {text!r}: expected numbers like "63, 125, 250"'
        ) from None
    if any(band <= 0 for band in bands):
        raise FormatError(f"invalid frequency bands {text!r}: frequencies must be > 0")
    return bands


def format_frequency_bands(bands: list[float] | None) -> str:
    """Inverse of parse_frequency_bands for display in the settings form."""
    return "" if bands is None else ", ".join(f"{band:g}" for band in bands)


def parse_band_max_spl(text: str) -> dict[str, float] | None:
    """Parse a 'freq:dB' pair list ("63:120, 125:125") into a band_max_spl_db dict.

    UI-form helper for the Model dialog (lives here, not in models.py, which
    changes only for file-format reasons — same precedent as
    parse_frequency_bands). Empty text = None (no per-band data). Keys mirror
    the file schema (any non-empty string); values must be numbers.
    """
    stripped = text.strip()
    if not stripped:
        return None
    result: dict[str, float] = {}
    for part in stripped.replace(",", " ").split():
        freq, separator, db = part.partition(":")
        if not separator or not freq:
            raise FormatError(
                f"invalid per-band max SPL {text!r}: "
                "expected 'freq:dB' pairs like \"63:120 125:125\""
            )
        try:
            result[freq] = float(db)
        except ValueError:
            raise FormatError(
                f"invalid per-band max SPL {text!r}: {db!r} is not a number"
            ) from None
    return result


def format_band_max_spl(bands: dict[str, float] | None) -> str:
    """Inverse of parse_band_max_spl for display in the Model dialog."""
    return "" if bands is None else ", ".join(f"{freq}:{db:g}" for freq, db in bands.items())


def create_main(presets_dir: Path = DEFAULT_PRESETS_DIR) -> Callable[[], None]:
    """Return the root page function, using the Model library in presets_dir."""

    def main() -> None:
        ProjectPage(presets_dir).build()

    return main


class ProjectPage:
    """The single-page app: Project file I/O plus form editing of all Project data."""

    def __init__(self, presets_dir: Path) -> None:
        self._presets_dir = presets_dir
        self._project: Project | None = None
        self._path: Path | None = None
        self._canvas_variant: Variant | None = None  # the page's single Variant selection
        self._preset_error: str | None = None
        # Run state (ticket 04): one ephemeral in-memory Result for the selected
        # Variant; persisted run records (ticket 06) live in results/ next to
        # the Project file and are listed in the Run card. Band-mode Runs
        # (ticket 10) hold all per-band Results in _band_results; _result is
        # always the currently DISPLAYED Result (the selected band's Result
        # in band mode), so every consumer of _result works unchanged.
        self._result: Result | None = None
        self._result_variant: Variant | None = None
        self._band_results: list[Result] | None = None  # per-band Results, None = broadband
        self._band_freq_hz: float | None = None  # displayed Band's frequency; the selection
        # is kept by frequency, not list position (review fix 3)
        self._run_error: str | None = None  # last Run failure message (shown in the status)
        self._last_auto_error: str | None = None  # dedupe identical auto re-sim failures
        self._run_container: ui.column | None = None
        self._run_status: ui.label | None = None
        self._heatmap: ui.plotly | None = None
        try:
            self._library = load_preset_library(presets_dir)
        except FormatError as e:
            log.warning("Preset library failed to load: %s", e)
            self._library = PresetLibrary({})
            self._preset_error = str(e)
        self.floorplan = FloorPlanEditor(
            self._library,
            on_commit=self._on_editor_commit,
            on_auto_aim=self._on_editor_auto_aim,
        )
        # Run-card Receiver table name labels by Receiver index, so a rename
        # (not a Run input) can follow into the table without a re-simulation
        self._receiver_name_labels: dict[int, ui.label] = {}
        # The Compare tab (ticket 12, spec 13): own state, same Project
        # Variants; the page funnels Project changes into it (see module
        # docstring). Created here (no UI yet), attached to its container in
        # build().
        self._compare = CompareTab(
            get_project=lambda: self._project,
            get_library=lambda: self._library,
        )

    @property
    def project(self) -> Project | None:
        """The currently open Project (None before New/Open)."""
        return self._project

    @property
    def result(self) -> Result | None:
        """The page's current ephemeral Result (None before the first successful Run)."""
        return self._result

    # -- page structure ------------------------------------------------------

    def build(self) -> None:
        ui.label("Coverage").classes("text-h4")
        with ui.row():
            ui.button("New Project", on_click=self._new_project)
            ui.button("Open Project…", on_click=self._open_project)
            ui.button("Save", on_click=self._save).mark("toolbar-save")
            ui.button("Save As…", on_click=self._save_as)
        self._path_label = ui.label("").classes("text-caption")
        # Project page tabs (ticket 12): the Editor tab (preset library, hybrid
        # editor, Run card, forms) and the Compare tab (spec 13) work on the
        # same Project Variants. Tab panels hide client-side only (Quasar),
        # so both element trees stay alive server-side and re-render
        # independently.
        with ui.tabs(on_change=self._on_tab_change).classes("w-full").mark("page-tabs") as tabs:
            editor_tab = ui.tab("editor", label="Editor").mark("page-tab-editor")
            compare_tab = ui.tab("compare", label="Compare").mark("page-tab-compare")
        with ui.tab_panels(tabs, value=editor_tab).classes("w-full"):
            with ui.tab_panel(editor_tab):
                self._library_container = ui.column().classes("w-full")
                self._floorplan_container = ui.column().classes("w-full")
                self._run_container = ui.column().classes("w-full")
                self._form_container = ui.column().classes("w-full")
            with ui.tab_panel(compare_tab):
                self._compare_container = ui.column().classes("w-full")
        # Dialogs are parented here, not in the card that opened them: the
        # library card is cleared on every re-render, which would delete a
        # dialog parented inside it (double-delete on close).
        self._dialog_layer = ui.column()
        self._update_path_label()
        self._compare.build(self._compare_container)
        self._render_library()
        self._render_editor()

    def _on_tab_change(self, e: ValueChangeEventArguments) -> None:
        """Tab switch: re-render the Compare tab from current Project state (its
        content is kept alive server-side while the Editor tab is active, so
        labels like Variant names could otherwise lag behind form edits)."""
        if e.value == "compare":
            self._compare.render()

    def _update_path_label(self) -> None:
        self._path_label.text = f"File: {self._path}" if self._path else "File: (unsaved)"

    def _render_editor(self) -> None:
        """Full re-render: forms, floor-plan editor and Run card (open/new/structural edits)."""
        self._render_forms()
        self._render_floorplan()
        self._render_run()
        self._compare.sync_project()

    def _refresh_forms(self) -> None:
        """Rebuild only the form widgets (called by the editor after discrete commits)."""
        self._render_forms()

    def _render_floorplan(self) -> None:
        self._floorplan_container.clear()
        project = self._project
        if project is None:
            self._canvas_variant = None
            return
        # One Variant selection state on the page: the form manages the
        # Variants themselves, this single selector (placed once, above the
        # editor card) chooses whose Sources the canvas edits.
        if not any(v is self._canvas_variant for v in project.variants):
            self._canvas_variant = project.variants[0] if project.variants else None
        with self._floorplan_container:
            variant = self._canvas_variant
            if variant is not None:
                ui.select(
                    {v.name: v.name for v in project.variants},
                    label="Variant (edited on the canvas)",
                    value=variant.name,
                    on_change=lambda e: self._select_canvas_variant(str(e.value)),
                ).props("dense").mark("page-variant")
            self.floorplan.build(project, variant)

    def _select_canvas_variant(self, name: str) -> None:
        """The page's single Variant selector changed: the editor follows.

        Re-renders the Run card immediately: the displayed Result belongs to the
        previously selected Variant, and _render_run's identity invariant clears
        it — a mismatched heatmap can never keep showing as up to date.
        """
        project = self._project
        if project is None:
            return
        variant = next((v for v in project.variants if v.name == name), None)
        if variant is None:
            return
        self._canvas_variant = variant
        self.floorplan.set_variant(variant)
        self._render_run()

    def _render_forms(self) -> None:
        self._form_container.clear()
        with self._form_container:
            if self._project is None:
                ui.label("No Project open — create a new Project or open one from disk.")
                return
            project = self._project
            ui.input("Project name", value=project.name).bind_value(project, "name")
            self._render_venue(project.venue)
            self._render_audience(project.audience)
            self._render_receivers(project)
            self._render_variants(project)

    # -- Venue / Audience ------------------------------------------------------

    def _sync_floorplan(self, _: ValueChangeEventArguments) -> None:
        """Form value edit on geometric fields: refresh the floor-plan editor."""
        self.floorplan.refresh_from_project()

    def _on_client_edit(self, element: ValueElement, handler: Callable[[], Any]) -> None:
        """Run ``handler`` on a genuine browser edit of ``element``.

        Hooked on the raw 'update:<value-prop>' client event rather than
        on_value_change: the latter also fires when the binding refresh loop
        pushes model values into the widget (e.g. while the canvas drag is
        still in progress), which must not trigger the handler — re-simulation
        is update-on-release (spec ticket 12). The handler's return value is
        propagated to NiceGUI's event dispatch, which runs returned awaitables
        exactly like any async event handler.
        """
        element.on(f"update:{element.VALUE_PROP}", lambda _: handler())

    def _on_user_edit(self, element: ValueElement) -> None:
        """Re-simulate on a genuine browser edit of a Run-input widget."""
        self._on_client_edit(element, self._auto_resim)

    def _bind_synced(
        self, element: ValueElement, target: object, prop: str, *, run_input: bool = True
    ) -> None:
        """Bind a geometric form widget: refresh the editor on change; re-simulate
        on user edits when the field is a Run input (False for e.g. Source names,
        which the Run does not read but the canvas draws)."""
        element.bind_value(target, prop).on_value_change(self._sync_floorplan)
        if run_input:
            self._on_user_edit(element)

    def _bind_run(self, element: ValueElement, target: object, prop: str) -> None:
        """Bind a Run-input form widget and re-simulate on every user edit."""
        element.bind_value(target, prop)
        self._on_user_edit(element)

    def _bind_color(self, element: ValueElement, target: object, prop: str) -> None:
        """Bind a color-range widget: re-render the heatmap scale, no re-Run needed."""
        element.bind_value(target, prop)
        self._on_client_edit(element, self._refresh_heatmap_colors)

    def _render_venue(self, venue: Venue) -> None:
        with ui.card():
            ui.label("Venue").classes("text-h6")
            outdoor = ui.checkbox(
                "Outdoor venue (no polygon — unbounded ground plane)", value=venue.outdoor
            ).bind_value(venue, "outdoor")
            outdoor.on_value_change(lambda _: self._render_editor())
            self._on_user_edit(outdoor)
            self._bind_run(
                ui.number("Ear height (m)", value=venue.ear_height_m, min=0.0, step=0.1),
                venue,
                "ear_height_m",
            )
            self._bind_run(
                ui.number("Height (m, indoor)", value=venue.height_m, min=0.0, step=0.5).props(
                    "clearable"
                ),
                venue,
                "height_m",
            )
            self._render_polygon(venue.polygon, "Venue polygon (plan view, m)")
            if venue.outdoor:
                if venue.polygon or venue.height_m is not None:
                    # Toggling outdoor is non-destructive: the indoor design stays in
                    # memory, but an outdoor Project file must have an empty polygon
                    # and null height — saving is refused until the user clears them
                    # explicitly (or switches back to indoor).
                    ui.label(
                        "Outdoor Venue files must have an empty polygon and null height. "
                        "The indoor design is preserved in memory across toggles but not saved."
                    ).classes("text-caption")
                    ui.button(
                        "Clear polygon and height",
                        on_click=lambda _: self._clear_outdoor_venue_data(venue),
                    ).mark("venue-clear-outdoor")
                else:
                    ui.label("Outdoor venue: no polygon, no height.").classes("text-caption")

    def _clear_outdoor_venue_data(self, venue: Venue) -> Coroutine[Any, Any, None] | None:
        """Explicit user action: drop polygon points and height (required to save outdoors)."""
        venue.polygon.clear()
        venue.height_m = None
        self._render_editor()
        return self._auto_resim()

    def _render_audience(self, audience: Audience) -> None:
        with ui.card():
            ui.label("Audience").classes("text-h6")
            ui.label(
                "Project-level polygon where coverage metrics apply (shared by all Variants)."
            ).classes("text-caption")
            self._render_polygon(audience.polygon, "Audience polygon (plan view, m)")
            # Audience-level max-SPL cap (spec ticket 08): a Run input — the
            # cap check is part of the Result, so edits re-simulate
            self._bind_run(
                ui.number("Max SPL cap (dB, empty = none)", value=audience.max_spl_cap_db, step=1.0)
                .props("clearable")
                .mark("form-audience-cap"),
                audience,
                "max_spl_cap_db",
            )

    def _render_polygon(self, points: list[Point], label: str) -> None:
        ui.label(label).classes("text-subtitle2")
        for i, point in enumerate(points):
            with ui.row():
                self._bind_synced(ui.number("x (m)", value=point.x, step=0.1), point, "x")
                self._bind_synced(ui.number("y (m)", value=point.y, step=0.1), point, "y")
                ui.button(
                    "Remove point",
                    on_click=lambda _, pts=points, i=i: self._remove_point(pts, i),
                )
        ui.button("Add point", on_click=lambda _, pts=points: self._add_point(pts))

    def _add_point(self, points: list[Point]) -> Coroutine[Any, Any, None] | None:
        points.append(Point(0.0, 0.0))
        self._render_editor()
        return self._auto_resim()

    def _remove_point(self, points: list[Point], index: int) -> Coroutine[Any, Any, None] | None:
        del points[index]
        self._render_editor()
        return self._auto_resim()

    # -- Receivers -------------------------------------------------------------

    def _render_receivers(self, project: Project) -> None:
        with ui.card():
            ui.label("Receivers").classes("text-h6")
            for i, receiver in enumerate(project.receivers):
                with ui.row():
                    # x, y and limit_db are Run inputs (the Run evaluates each
                    # Receiver's SPL and limit check into the Result); the name
                    # is not — ticket 04 precedent, like Source names
                    fields: tuple[tuple[ValueElement, str, str], ...] = (
                        (
                            ui.input("Name", value=receiver.name),
                            "name",
                            f"form-receiver-name-{i}",
                        ),
                        (
                            ui.number("x (m)", value=receiver.x, step=0.1),
                            "x",
                            f"form-receiver-x-{i}",
                        ),
                        (
                            ui.number("y (m)", value=receiver.y, step=0.1),
                            "y",
                            f"form-receiver-y-{i}",
                        ),
                        (
                            ui.number(
                                "Limit (dB, empty = none)", value=receiver.limit_db, step=1.0
                            ).props("clearable"),
                            "limit_db",
                            f"form-receiver-limit-{i}",
                        ),
                    )
                    for widget, field, mark in fields:
                        widget.mark(mark)
                        if field == "name":
                            # no re-simulation on a rename; the Run card's
                            # Receiver table follows the new name immediately
                            widget.bind_value(receiver, field)
                            self._on_client_edit(widget, partial(self._follow_receiver_rename, i))
                        else:
                            self._bind_run(widget, receiver, field)
                    ui.button("Remove", on_click=lambda _, i=i: self._remove_receiver(i))
            ui.button("Add Receiver", on_click=self._add_receiver)

    def _follow_receiver_rename(self, index: int) -> None:
        """Receiver name edit: names are not Run inputs (ticket 04 precedent,
        like Source names) — no re-simulation. The Run card's Receiver table
        follows the rename immediately (the floor-plan canvas does not draw
        Receivers, so no canvas sync is needed)."""
        project = self._project
        if project is None or index >= len(project.receivers):
            return
        label = self._receiver_name_labels.get(index)
        if label is not None:
            label.text = project.receivers[index].name

    def _add_receiver(self) -> Coroutine[Any, Any, None] | None:
        assert self._project is not None
        n = len(self._project.receivers) + 1
        self._project.receivers.append(Receiver(name=f"Receiver {n}", x=0.0, y=0.0))
        self._render_editor()
        return self._auto_resim()

    def _remove_receiver(self, index: int) -> Coroutine[Any, Any, None] | None:
        assert self._project is not None
        del self._project.receivers[index]
        self._render_editor()
        return self._auto_resim()

    # -- Variants --------------------------------------------------------------

    def _render_variants(self, project: Project) -> None:
        with ui.card():
            ui.label("Variants").classes("text-h6")
            for i, variant in enumerate(project.variants):
                self._render_variant(variant, i)
            ui.button("Add Variant", on_click=self._add_variant)

    def _render_variant(self, variant: Variant, index: int) -> None:
        with ui.card().classes("w-full"):
            with ui.row():
                ui.input("Variant name", value=variant.name).bind_value(variant, "name")
                ui.button("Remove Variant", on_click=lambda _, i=index: self._remove_variant(i))
            ui.label("Sources").classes("text-subtitle1")
            for j, source in enumerate(variant.sources):
                self._render_source(variant, source, j)
            ui.button("Add Source", on_click=lambda _, v=variant: self._add_source(v))
            ui.label("Simulation settings").classes("text-subtitle1")
            self._render_settings(variant.settings)

    def _render_source(self, variant: Variant, source: Source, index: int) -> None:
        with ui.row():
            # the name is not a Run input: keep the form↔editor sync, no re-sim
            self._bind_synced(
                ui.input("Name", value=source.name).mark(f"form-source-name-{index}"),
                source,
                "name",
                run_input=False,
            )
            options = {name: name for name in self._library.names}
            if source.model and source.model not in options:
                options[source.model] = f"{source.model} (missing from library!)"
            self._bind_run(ui.select(options, label="Model", value=source.model), source, "model")
            self._bind_synced(
                ui.number("x (m)", value=source.position.x, step=0.1), source.position, "x"
            )
            self._bind_synced(
                ui.number("y (m)", value=source.position.y, step=0.1), source.position, "y"
            )
            self._bind_run(
                ui.number("z (m)", value=source.position.z, step=0.1), source.position, "z"
            )
            self._bind_synced(
                ui.number("Yaw (deg)", value=source.aim.yaw_deg, step=1.0), source.aim, "yaw_deg"
            )
            self._bind_run(
                ui.number("Pitch (deg)", value=source.aim.pitch_deg, step=1.0).mark(
                    f"form-source-pitch-{index}"
                ),
                source.aim,
                "pitch_deg",
            )
            ui.button("Remove", on_click=lambda _, v=variant, i=index: self._remove_source(v, i))

    def _add_source(self, variant: Variant) -> Coroutine[Any, Any, None] | None:
        model = self._library.names[0] if self._library.names else ""
        n = len(variant.sources) + 1
        variant.sources.append(
            Source(
                name=f"Source {n}",
                model=model,
                position=default_source_position(),
                aim=default_source_aim(),
            )
        )
        self._render_editor()
        return self._auto_resim()

    def _remove_source(self, variant: Variant, index: int) -> Coroutine[Any, Any, None] | None:
        del variant.sources[index]
        self._render_editor()
        return self._auto_resim()

    def _add_variant(self) -> None:
        assert self._project is not None
        n = len(self._project.variants) + 1
        self._project.variants.append(
            Variant(name=f"Variant {n}", sources=[], settings=default_variant_settings())
        )
        self._render_editor()

    def _remove_variant(self, index: int) -> None:
        assert self._project is not None
        if len(self._project.variants) <= 1:
            # the Project schema requires at least one Variant (project.py
            # validation on load and save), so the UI must not create the
            # zero-Variant state
            ui.notify("A Project needs at least one Variant", type="warning")
            return
        del self._project.variants[index]
        self._render_editor()

    # -- simulation settings ----------------------------------------------------

    def _render_settings(self, settings: VariantSettings) -> None:
        with ui.grid(columns=4).classes("w-full"):
            self._bind_run(
                ui.number("Target SPL (dB)", value=settings.target_spl_db, step=1.0),
                settings,
                "target_spl_db",
            )
            self._bind_run(
                ui.number("Drive power per Source (W)", value=settings.power_w, min=0.0, step=10.0),
                settings,
                "power_w",
            )
            self._bind_run(
                ui.select(WEIGHTING_OPTIONS, label="Weighting", value=settings.weighting).mark(
                    "settings-weighting"
                ),
                settings,
                "weighting",
            )
            self._bind_run(
                ui.number("Grid step (m)", value=settings.grid_step_m, min=0.01, step=0.1),
                settings,
                "grid_step_m",
            )
            self._bind_run(
                ui.select(SUMMATION_OPTIONS, label="Summation", value=settings.summation).mark(
                    "settings-summation"
                ),
                settings,
                "summation",
            )
            self._bind_color(
                ui.number("Color min (dB)", value=settings.color_range_min_db, step=1.0),
                settings,
                "color_range_min_db",
            )
            self._bind_color(
                ui.number("Color max (dB)", value=settings.color_range_max_db, step=1.0),
                settings,
                "color_range_max_db",
            )
            self._bind_run(
                ui.number(
                    "Air absorption (dB/m)",
                    value=settings.air_absorption_db_per_m,
                    min=0.0,
                    step=0.001,
                ),
                settings,
                "air_absorption_db_per_m",
            )
            self._bind_run(
                ui.number(
                    "Calibrate avg (dB, empty = off)", value=settings.calibrate_avg_db, step=1.0
                ).props("clearable"),
                settings,
                "calibrate_avg_db",
            )
        ui.input(
            "Frequency bands (Hz, empty = broadband)",
            value=format_frequency_bands(settings.frequency_bands_hz),
        ).on_value_change(lambda e, s=settings: self._on_bands_change(s, e))
        with ui.row().classes("items-center"):
            ui.label("Auto-aim pitch sweep (deg):").classes("text-caption")
            ui.number(
                "min", value=settings.auto_aim.pitch_min_deg, min=0.0, max=90.0, step=1.0
            ).bind_value(settings.auto_aim, "pitch_min_deg")
            ui.number(
                "max", value=settings.auto_aim.pitch_max_deg, min=0.0, max=90.0, step=1.0
            ).bind_value(settings.auto_aim, "pitch_max_deg")
            ui.number("step", value=settings.auto_aim.pitch_step_deg, min=0.1, step=0.5).bind_value(
                settings.auto_aim, "pitch_step_deg"
            )

    def _on_bands_change(
        self, settings: VariantSettings, e: ValueChangeEventArguments
    ) -> Coroutine[Any, Any, None] | None:
        try:
            settings.frequency_bands_hz = parse_frequency_bands(str(e.value or ""))
        except FormatError as ex:
            ui.notify(str(ex), type="negative")
            return None
        # setting the bands switches the Run between broadband and band mode
        # (ticket 10); the re-Run below picks the matching adapter entry point
        return self._auto_resim()

    # -- Run / Result (ticket 04) ------------------------------------------------

    def _on_editor_commit(self) -> Coroutine[Any, Any, None] | None:
        """Editor discrete commit (drag release, row edit, polygon close, add/delete):
        refresh the forms, then re-simulate in the same event handler. The editor
        propagates the returned coroutine to the framework-dispatched handler,
        which runs it exactly like the Simulate button's async handler."""
        self._refresh_forms()
        return self._auto_resim()

    async def _on_editor_auto_aim(self, source: Source) -> None:
        """Editor Auto-aim button (ticket 09): the explicit, user-invoked solve.

        Flashes the Run-card status label and yields to the event loop once
        so it renders, then solves synchronously through the Run adapter —
        the same execution model as a Run (spec ticket 12 items 1+6). On
        success: notify the solved pitch, then commit the editor (canvas/rows
        refresh) and re-run through on_commit, so the new Aim shows in the
        form/rows and the fresh Result reflects it. On failure: notify and
        re-render the Run card — the previous Result is left untouched (no
        commit, no re-Run of unchanged inputs; spec ticket 12 item 8). Runs
        never re-solve — this action is the only writer of solved Aim.
        """
        project = self._project
        variant = self._canvas_variant
        if project is None or variant is None:
            return
        self._set_run_status("Auto-aiming…")
        await asyncio.sleep(0)  # let the label render before the blocking compute
        try:
            auto_aim_source(project, variant, self._library, source)
        except RunError as e:
            ui.notify(f"Auto-aim failed: {e}", type="negative")
            self._render_run()  # restore the status label; the Result is untouched
            return
        ui.notify(
            f"Auto-aim solved {source.name!r}: pitch {source.aim.pitch_deg:g}° "
            f"(yaw {source.aim.yaw_deg:g}° unchanged)",
            type="positive",
        )
        commit = self.floorplan.commit()
        if commit is not None:
            await commit

    def _auto_resim(self) -> Coroutine[Any, Any, None] | None:
        """The automatic re-Run as a coroutine, returned to the event dispatch.

        Spec ticket 12: Runs execute synchronously in the UI event handler — no
        background tasks, no process pool, no result routing. Trigger points
        (editor on_commit, form client events, structural buttons) RETURN this
        coroutine instead of scheduling it; NiceGUI's event dispatch awaits
        handler coroutines itself, exactly like the Simulate button. The handler
        sets the "Simulating…" label, yields once (asyncio.sleep(0)) so it
        renders, then computes synchronously — the blocked event loop means Runs
        cannot overlap by construction. Returns None when there is nothing to run.
        """
        # a Run-input edit invalidates the Compare tab's Results too
        self._compare.mark_results_stale()
        if self._project is None or self._canvas_variant is None:
            return None
        return self._run_selected_variant()

    async def _simulate(self) -> None:
        """Simulate button: a fresh Run of the selected Variant (spec ticket 12).

        When the Project is saved, the Run's record is written to results/
        next to the Project file (ticket 06); automatic re-simulations stay
        ephemeral and never write.
        """
        await self._run_selected_variant(manual=True)

    async def _run_selected_variant(self, *, manual: bool = False) -> None:
        """Execute one Run synchronously in the handler (spec ticket 12).

        Sets the "Simulating…" status, yields to the event loop once so the
        label renders, then computes. On failure: error notification, previous
        Result kept but marked stale. The Run state (_band_results,
        _band_freq_hz, _result) is reassigned ONLY on success (review fix 1):
        a failed Run — including a failed band->broadband switch — keeps the
        previous Result(s), all marked stale (spec ticket 12 item 8).
        """
        project = self._project
        variant = self._canvas_variant
        if project is None or variant is None:
            if manual:
                ui.notify("Open a Project and select a Variant first", type="warning")
            return
        self._set_run_status("Simulating…")
        await asyncio.sleep(0)  # let the label render before the blocking compute
        new_band_results: list[Result] | None = None
        new_freq_hz: float | None = None
        new_result: Result | None = None
        try:
            if is_band_variant(variant):
                # band-mode Run (ticket 10): one Result per Band; the page
                # displays the Band selected by FREQUENCY (kept across
                # re-Runs; fallback when it disappeared, see
                # band_index_for_frequency)
                sweep = run_variant_bands(project, variant, self._library)
                new_band_results = sweep.bands
                new_result = new_band_results[
                    band_index_for_frequency(new_band_results, self._band_freq_hz)
                ]
                new_freq_hz = new_result.freq_hz
            else:
                new_result = run_variant(project, variant, self._library)
        except RunError as e:
            self._run_error = str(e)
            # the previous Result(s) are kept but marked stale — in band mode
            # ALL bands belong to the failed Run, not just the displayed one;
            # the state above was not reassigned, so a failed band->broadband
            # switch keeps the previous per-band Results too (review fix 1)
            stale_results = (
                self._band_results
                if self._band_results is not None
                else ([self._result] if self._result is not None else [])
            )
            for stale_result in stale_results:
                stale_result.stale = True
            # notify on every manual failure; auto re-sims dedupe identical
            # consecutive failures so typing an invalid value does not spam
            if manual or str(e) != self._last_auto_error:
                ui.notify(f"Run failed: {e}", type="negative")
            if not manual:
                self._last_auto_error = str(e)
            self._render_run()
            return
        # success: reassign the Run state only now
        assert new_result is not None
        self._band_results = new_band_results
        self._band_freq_hz = new_freq_hz
        self._result = new_result
        self._result_variant = variant
        self._run_error = None
        self._last_auto_error = None
        if manual:
            results = new_band_results if new_band_results is not None else [new_result]
            self._record_run(project, variant, results)
        self._render_run()

    def _record_run(self, project: Project, variant: Variant, results: list[Result]) -> None:
        """Simulate button (manual Run): persist the run record(s) (ticket 06).

        Automatic re-simulations never reach this — they stay ephemeral
        (spec ticket 12). Judgment call (flagged for review): an unsaved
        Project has no Project file for results/ to sit next to, so the fresh
        Run still executes and displays as an ephemeral Result, but no record
        is written and the user is told to save first. Band-mode Runs (ticket
        10) write ONE record per band (records.py judgment call): each band
        Result is a complete Result with its own artifacts. The set is written
        through records.write_run_records(), which removes the whole partial
        set again if any band's record fails (review fix 2).
        """
        if self._path is None:
            ui.notify(
                "Project is unsaved — no run record written. Save the Project first; "
                "run records are written to results/ next to the Project file.",
                type="warning",
            )
            return
        try:
            records = write_run_records(project, variant, results, self._path, self._library)
        except FormatError as e:
            ui.notify(f"Run record could not be written: {e}", type="negative")
            return
        dir_names = [record.dir_name for record in records]
        if len(dir_names) == 1:
            ui.notify(f"Run record saved: {dir_names[0]}", type="positive")
        else:
            ui.notify(
                f"Run records saved: {len(dir_names)} (one per frequency band)",
                type="positive",
            )

    def _set_run_status(self, text: str) -> None:
        if self._run_status is not None:
            self._run_status.text = text

    def _render_run(self) -> None:
        """Re-render the Run card: Simulate button, status, heatmap, metrics."""
        if self._run_container is None:
            return
        # invariant: the displayed Result belongs to the selected Variant
        # (opening another Project, switching Variants or removing the
        # Variant invalidates it)
        if self._result is not None and self._result_variant is not self._canvas_variant:
            self._result = None
            self._result_variant = None
            self._band_results = None
            self._band_freq_hz = None
            self._run_error = None
        self._run_container.clear()
        self._heatmap = None
        self._receiver_name_labels = {}
        with self._run_container:
            with ui.card().classes("w-full"):
                ui.label("Run").classes("text-h6")
                with ui.row().classes("items-center"):
                    ui.button("Simulate", on_click=self._simulate).mark("run-simulate")
                    self._run_status = ui.label("").mark("run-status")
                    if self._result is not None and self._result.stale:
                        ui.badge("stale", color="warning").mark("run-stale")
                project = self._project
                variant = self._canvas_variant
                if project is None:
                    self._run_status.text = "No Project open — create or open one to run."
                    return
                # The run-record list is Project-scoped, not Variant-scoped:
                # render it BEFORE the Variant check so it cannot disappear
                # when no Variant is selected (review fix).
                self._render_run_records()
                if variant is None:
                    self._run_status.text = "No Variant selected."
                    return
                if self._run_error is not None:
                    self._run_status.text = f"Run failed: {self._run_error}"
                    self._run_status.classes("text-negative")
                elif self._result is None:
                    self._run_status.text = "No Result yet — press Simulate or edit the design."
                else:
                    band_text = format_band_label(self._result.freq_hz, template=", band {band}")
                    self._run_status.text = (
                        f"Up to date — {self._result.variant_name} "
                        f"(ephemeral Result{band_text}, {self._result.summation} summation, "
                        f"{self._result.drive_power_w:.1f} W per Source)"
                    )
                if self._result is None:
                    return
                result = self._result
                if self._band_results is not None:
                    self._render_band_selector()
                self._heatmap = (
                    ui.plotly(self._build_figure(result))
                    .classes("w-full" + (" opacity-40" if result.stale else ""))
                    .mark("run-heatmap")
                )
                ui.label(self._format_metrics(result)).mark("run-metrics")
                self._render_audience_metrics(result)
                self._render_receiver_results(result)
                self._render_cap_check(result)

    def _render_band_selector(self) -> None:
        """The band selector of a band-mode Run (ticket 10): one option per band.

        Judgment call (flagged for review): a dense ui.select on the Run card,
        directly above the heatmap — consistent with the page's other
        selectors (the Variant selector uses the same widget/mark style).
        Switching bands is display-only: it re-renders the Run card from the
        already-computed per-band Results, no re-Run. Per-band headroom is
        n/a (rated_power_metrics returns None in band mode) — the caption
        says so instead of computing a broadband headroom for a band.
        """
        bands = self._band_results
        assert bands is not None
        # dict options map value -> label (NiceGUI convention, like
        # WEIGHTING_OPTIONS): the band index is the value, the frequency the
        # label; e.value on change is the index
        options = {i: format_band_label(band.freq_hz) for i, band in enumerate(bands)}
        ui.select(
            options,
            label="Frequency band",
            value=band_index_for_frequency(bands, self._band_freq_hz),
            on_change=lambda e: self._select_band(int(e.value)),
        ).props("dense").mark("run-band-select")
        ui.label(
            "per-band Results — headroom n/a in band mode (per-band max SPL not modeled)"
        ).classes("text-caption")

    def _select_band(self, index: int) -> None:
        """Band selector change: display another Band's Result (no re-Run).

        The selection is stored as the Band's frequency, not its list position
        (review fix 3), so editing the band list cannot silently switch the
        displayed band.
        """
        bands = self._band_results
        if bands is None or not 0 <= index < len(bands):
            return
        self._band_freq_hz = bands[index].freq_hz
        self._result = bands[index]
        self._render_run()

    # -- Run records (ticket 06) --------------------------------------------------

    def _render_run_records(self) -> None:
        """The Project's saved run records with their Metrics, newest first (ticket 06).

        Rendered on every Run-card render, so the list follows Simulate presses,
        Project open/save and structural edits without extra refresh wiring.
        """
        ui.label("Run records").classes("text-subtitle1")
        if self._path is None:
            ui.label(
                "No Project file yet — save the Project to enable run records "
                "(written to results/ next to the Project file)."
            ).classes("text-caption").mark("run-records-hint")
            return
        try:
            records = list_run_records(self._path)
        except FormatError as e:
            ui.label(f"Run records could not be read: {e}").classes("text-negative").mark(
                "run-records-error"
            )
            return
        if not records:
            ui.label("No saved run records yet — press Simulate to write one.").classes(
                "text-caption"
            ).mark("run-records-empty")
            return
        with ui.column().classes("w-full").mark("run-records"):
            for i, record in enumerate(reversed(records)):
                self._render_run_record_row(record, i)

    def _render_run_record_row(self, record: RunRecord, index: int) -> None:
        """One run record: timestamp + Variant header, then the full Metric catalog.

        Review fix: the list shows all 8 Audience Metrics of the spec-08
        catalog (not a headline subset) — presented as a 4-column grid of
        "label: value" captions, mirroring the Run card's Audience-metrics
        grid. Labels/formats come from AUDIENCE_METRICS; the stored values
        are the index entry's catalog Metrics (records.CATALOG_METRIC_KEYS).
        """
        with ui.column().classes("w-full").mark(f"run-record-{index}"):
            with ui.row().classes("items-center"):
                ui.label(f"{record.timestamp[:19].replace('T', ' ')} UTC").classes("text-caption")
                band_text = format_band_label(record.freq_hz, template=" · {band} band")
                ui.label(f"{record.variant_name}{band_text}").mark(f"run-record-variant-{index}")
            with ui.grid(columns=4).classes("w-full"):
                for label, key, fmt in self.AUDIENCE_METRICS:
                    value = record.metrics.get(key)
                    text = "n/a" if value is None else fmt.format(value)
                    ui.label(f"{label}: {text}").classes("text-caption").mark(
                        f"run-record-metric-{key}-{index}"
                    )

    # The 8 Audience metrics of spec ticket 08, in catalog order: (label, metrics key, format).
    # Values are None in band mode (ticket 10) and then display as "n/a".
    AUDIENCE_METRICS: list[tuple[str, str, str]] = [
        ("Worst-seat power (W per Source)", "power_for_worst_seat_target_w", "{:.1f}"),
        ("Coverage at rated power (%)", "coverage_at_rated_power_pct", "{:.1f}"),
        ("Min SPL at rated power (dB)", "min_db_at_rated_power", "{:.1f}"),
        ("Headroom at worst seat (dB)", "headroom_at_worst_seat_db", "{:.1f}"),
        ("Std dev over Audience (dB)", "std_db", "{:.2f}"),
        ("Within ±3 dB of target (%)", "within_pm3db_pct", "{:.1f}"),
        ("Within ±6 dB of target (%)", "within_pm6db_pct", "{:.1f}"),
        ("Average SPL, energetic (dB)", "avg_db", "{:.1f}"),
    ]

    def _render_audience_metrics(self, result: Result) -> None:
        """The 8 Audience metrics of the current Result (spec ticket 08)."""
        ui.label("Audience metrics").classes("text-subtitle1")
        with ui.grid(columns=2).classes("w-full"):
            for label, key, fmt in self.AUDIENCE_METRICS:
                ui.label(label).classes("text-caption")
                value = result.metrics.get(key)
                ui.label("n/a" if value is None else fmt.format(value)).mark(f"run-metric-{key}")

    def _render_receiver_results(self, result: Result) -> None:
        """Receiver table: name, position, SPL, limit, pass/fail + margin (spec ticket 08)."""
        if not result.receivers:
            return
        ui.label("Receivers").classes("text-subtitle1")
        with ui.row().classes("items-center"):
            for header in (
                "Name",
                "x (m)",
                "y (m)",
                "SPL (dB)",
                "Limit (dB)",
                "Margin (dB)",
                "Check",
            ):
                ui.label(header).classes("text-caption font-bold")
        for i, receiver in enumerate(result.receivers):
            with ui.row().classes("items-center").mark(f"run-receiver-{i}"):
                # tracked so a rename (not a Run input) can follow into the
                # table without a re-simulation — see _follow_receiver_rename
                self._receiver_name_labels[i] = ui.label(receiver.name).mark(
                    f"run-receiver-name-{i}"
                )
                ui.label(f"{receiver.x:g}")
                ui.label(f"{receiver.y:g}")
                ui.label(f"{receiver.spl_db:.1f}").mark(f"run-receiver-spl-{i}")
                if receiver.limit is None:
                    ui.label("—")
                    ui.label("—")
                    ui.label("no limit").classes("text-caption")
                else:
                    limit = receiver.limit
                    ui.label(f"{limit.limit_db:.1f}")
                    ui.label(f"{limit.margin_db:+.1f}").mark(f"run-receiver-margin-{i}")
                    ui.label("pass" if limit.passed else "FAIL").classes(
                        "text-positive" if limit.passed else "text-negative"
                    ).mark(f"run-receiver-status-{i}")

    def _render_cap_check(self, result: Result) -> None:
        """Audience-level max-SPL cap check row (spec ticket 08)."""
        cap = result.cap_check
        if cap is None:
            ui.label("Audience max-SPL cap: not set").classes("text-caption").mark("run-cap-check")
            return
        status = "pass" if cap.passed else "FAIL"
        ui.label(
            f"Audience max-SPL cap {cap.limit_db:.1f} dB: max {cap.value_db:.1f} dB over the "
            f"Audience — {status} (margin {cap.margin_db:+.1f} dB)"
        ).classes("text-positive" if cap.passed else "text-negative").mark("run-cap-check")

    @staticmethod
    def _format_metrics(result: Result) -> str:
        m = result.metrics
        return (
            f"Audience ({m['n_points']:.0f} of {m['grid_points']:.0f} grid points): "
            f"min {m['min_db']:.1f} / avg {m['avg_db']:.1f} / max {m['max_db']:.1f} dB · "
            f"uniformity {m['uniformity_db']:.1f} dB · "
            f"coverage >= {result.target_spl_db:.0f} dB: {m['coverage_pct']:.1f}% · "
            f"within +/-3 dB: {m['within_pm3db_pct']:.1f}%"
        )

    def _build_figure(self, result: Result) -> dict:
        """Plotly figure (declarative dict) for the Result's coverage heatmap.

        Zoom/pan/hover are native to plotly.js; the Variant's color range pins
        zmin/zmax. Overlays (Venue/Audience outlines, Source markers, the
        target-SPL contour) are drawn in world coordinates — the same meters
        the Run grid uses — so no canvas transform is needed here. uirevision
        keeps the user's zoom/pan across automatic re-renders.
        """
        project = self._project
        variant = self._canvas_variant
        assert project is not None and variant is not None
        settings = variant.settings
        traces: list[dict] = [
            {
                "type": "heatmap",
                "x": result.xs.tolist(),
                "y": result.ys.tolist(),
                "z": result.spl_db.tolist(),
                "zmin": settings.color_range_min_db,
                "zmax": settings.color_range_max_db,
                "colorscale": "Inferno",  # matches the engine's PNG export
                "colorbar": {"title": {"text": "dB SPL"}},
                "hovertemplate": "x %{x:.2f} m<br>y %{y:.2f} m<br>%{z:.1f} dB<extra></extra>",
            },
            {
                # target-SPL contour, like the engine's PNG export
                "type": "contour",
                "x": result.xs.tolist(),
                "y": result.ys.tolist(),
                "z": result.spl_db.tolist(),
                "contours": {
                    "start": result.target_spl_db,
                    "end": result.target_spl_db,
                    "size": 1,
                },
                "line": {"color": "cyan", "width": 2},
                "showscale": False,
                "hoverinfo": "skip",
            },
        ]
        if not project.venue.outdoor and project.venue.polygon:
            traces.append(self._polygon_trace(project.venue.polygon, "#4fc3f7", "Venue"))
        if project.audience.polygon:
            traces.append(self._polygon_trace(project.audience.polygon, "#aed581", "Audience"))
        for source in variant.sources:
            traces.append(
                {
                    "type": "scatter",
                    "mode": "markers+text",
                    "x": [source.position.x],
                    "y": [source.position.y],
                    "text": [source.name],
                    "textposition": "top center",
                    "marker": {"color": "#ffb74d", "size": 10, "symbol": "square"},
                    "name": source.name,
                    "hovertemplate": (
                        f"{source.name}<br>x %{{x:.2f}} m<br>y %{{y:.2f}} m<extra></extra>"
                    ),
                }
            )
        return {
            "data": traces,
            "layout": {
                "title": {
                    "text": (
                        f"{result.variant_name} — "
                        + (
                            format_band_label(
                                result.freq_hz, template="coverage in the {band} band"
                            )
                            or "broadband coverage"
                        )
                        + f" at {project.venue.ear_height_m:g} m ear height"
                    )
                },
                "xaxis": {"title": {"text": "x (m)"}},
                "yaxis": {"title": {"text": "y (m)"}, "scaleanchor": "x", "scaleratio": 1},
                "margin": {"l": 60, "r": 30, "t": 60, "b": 50},
                "showlegend": False,
                "uirevision": "coverage-run",
                "plot_bgcolor": "#1e1e1e",
                "paper_bgcolor": "#1e1e1e",
                "font": {"color": "#dddddd"},
            },
            "config": {"scrollZoom": True, "displaylogo": False},
        }

    @staticmethod
    def _polygon_trace(points: list[Point], color: str, name: str) -> dict:
        closed = points + [points[0]]
        return {
            "type": "scatter",
            "mode": "lines",
            "x": [p.x for p in closed],
            "y": [p.y for p in closed],
            "line": {"color": color, "width": 2},
            "name": name,
            "hoverinfo": "skip",
        }

    def _refresh_heatmap_colors(self) -> None:
        """Color-range edit: re-render the heatmap scale from the existing Result (no re-Run)."""
        if self._result is not None and self._heatmap is not None:
            self._heatmap.update_figure(self._build_figure(self._result))
        # the Compare tab's shared color scale follows the edited color range
        # (display-only: color range is not a Run input, nothing goes stale)
        self._compare.render()

    # -- Preset library (ticket 11) ---------------------------------------------

    def _render_library(self) -> None:
        """The Preset library card: every Model with edit/duplicate/delete, plus New Model.

        Judgment call (flagged for review): the editing UI lives here, as a
        card on the main page above the floor-plan editor — the library is
        app-level state (not Project-scoped), so the card renders even with no
        Project open, and it sits outside the Project form column.
        """
        self._library_container.clear()
        with self._library_container:
            with ui.card().classes("w-full"):
                ui.label("Preset library").classes("text-h6")
                ui.label(
                    f"Models as JSON files in {self._presets_dir}, referenced by name from "
                    "Sources — edits propagate to every Project and Run referencing them."
                ).classes("text-caption")
                if self._preset_error is not None:
                    ui.label(f"Preset library error: {self._preset_error}").classes("text-negative")
                for i, model in enumerate(self._library):
                    with ui.row().classes("items-center").mark(f"library-model-{i}"):
                        ui.label(model.name).mark(f"library-model-name-{i}")
                        ui.label(
                            f"{model.sensitivity_db:g} dB · {model.power_w:g} W · "
                            f"{model.pattern_h_deg:g}° x {model.pattern_v_deg:g}°"
                        ).classes("text-caption")
                        ui.button(
                            "Edit",
                            on_click=lambda _, m=model: self._open_model_dialog(m, m.name),
                        ).mark(f"library-edit-{i}")
                        ui.button(
                            "Duplicate",
                            on_click=lambda _, n=model.name: self._duplicate_model(n),
                        ).mark(f"library-duplicate-{i}")
                        ui.button(
                            "Delete",
                            on_click=lambda _, n=model.name: self._ask_delete_model(n),
                        ).mark(f"library-delete-{i}")
                ui.button("New Model", on_click=self._open_new_model_dialog).mark("library-new")

    def _reference_conflict(self, model_name: str, action: str) -> str | None:
        """The warning message when the open Project references the Model, else None.

        The shared delete/rename safety guard (review fix): both operations
        are blocked while the open Project references the Model, and the
        message names the referencing Sources. ``action`` is the refused
        operation, e.g. "delete Model 'X'" or "rename Model 'X' to 'Y'".
        Projects on disk are not loaded, so they stay protected by the schema
        (warn on open, refuse on save — ticket 02 behavior).
        """
        project = self._project
        refs = referencing_sources(project, model_name) if project is not None else []
        if not refs:
            return None
        return (
            f"Cannot {action}: referenced by Source(s) {', '.join(refs)} "
            "in the open Project. Reassign those Sources first."
        )

    def _after_library_change(self) -> Coroutine[Any, Any, None] | None:
        """Reload the library from disk after a preset edit and propagate it.

        Propagation mechanism (ticket 11): Runs resolve Models from the library
        at Run time (run_variant -> library.require), so reloading the library
        from disk after every save makes the new Model values visible to every
        subsequent Run of every Project. The open Project's Source Model selects
        and the floor-plan editor follow the reloaded library, and the selected
        Variant is re-run so the displayed Result reflects the edit.
        """
        try:
            self._library = load_preset_library(self._presets_dir)
        except FormatError as e:
            self._preset_error = str(e)
            ui.notify(f"Preset library could not be reloaded: {e}", type="negative")
            return None
        self._preset_error = None
        self.floorplan.set_library(self._library)
        self._render_library()
        self._render_forms()
        return self._auto_resim()

    def _dismissible_dialog(self) -> tuple[ui.dialog, Callable[[], None]]:
        """A dialog plus its close function; deletes itself when dismissed (ESC/backdrop).

        The dialog is parented in the page's dialog layer (never cleared by
        re-renders), so close() can delete it exactly once.
        """
        dialog = ui.dialog(value=True)
        finishing = False

        def close() -> None:
            nonlocal finishing
            if finishing:
                return
            finishing = True
            dialog.close()
            dialog.delete()

        def on_value_change(e: ValueChangeEventArguments) -> None:
            if not e.value and not finishing:
                dialog.delete()

        dialog.on_value_change(on_value_change)
        return dialog, close

    def _open_new_model_dialog(self) -> None:
        """New Model: a valid draft under a unique name, edited in the Model dialog."""
        draft = default_model(unique_model_name("New Model", self._library.names))
        self._open_model_dialog(draft, None)

    def _open_model_dialog(self, model: Model, original_name: str | None) -> None:
        """The Model create/edit dialog over the full Model field set.

        ``original_name`` is None for create, else the name the Model is
        currently stored under (a changed name in the dialog is a rename).
        Widgets bind to a draft copy, so cancelling changes nothing.
        """
        draft = replace(model)
        with self._dialog_layer:
            dialog, close = self._dismissible_dialog()
            with dialog, ui.card().classes("min-w-96"):
                title = "New Model" if original_name is None else f"Edit Model {original_name!r}"
                ui.label(title).classes("text-h6").mark("model-dialog-title")
                ui.input("Name", value=draft.name).bind_value(draft, "name").mark(
                    "model-dialog-name"
                )
                number_fields = [
                    ("Sensitivity (dB @ 1 W / 1 m)", "sensitivity_db", 0.1, False),
                    ("Continuous power (W)", "power_w", 10.0, False),
                    ("Peak power (W, empty = none)", "peak_power_w", 10.0, True),
                    ("Max SPL continuous (dB)", "max_spl_continuous_db", 0.1, False),
                    ("Max SPL peak (dB, empty = none)", "max_spl_peak_db", 0.1, True),
                    ("Datasheet max SPL (dB, empty = none)", "datasheet_max_spl_db", 0.1, True),
                    ("Horizontal pattern (deg)", "pattern_h_deg", 1.0, False),
                    ("Vertical pattern (deg)", "pattern_v_deg", 1.0, False),
                    ("LF -10 dB point (Hz, empty = none)", "lf_f10_hz", 1.0, True),
                    ("Pattern full above (Hz)", "pattern_full_hz", 100.0, False),
                    ("Pattern omni below (Hz)", "pattern_omni_hz", 10.0, False),
                ]
                with ui.grid(columns=2).classes("w-full"):
                    for label, prop, step, optional in number_fields:
                        widget = ui.number(label, value=getattr(draft, prop), step=step)
                        if optional:
                            widget.props("clearable")
                        widget.bind_value(draft, prop).mark(f"model-dialog-{prop}")
                band_input = ui.input(
                    "Per-band max SPL (Hz:dB pairs, empty = none)",
                    value=format_band_max_spl(draft.band_max_spl_db),
                ).mark("model-dialog-band_max_spl_db")
                with ui.row():
                    ui.button("Cancel", on_click=close).mark("model-dialog-cancel")
                    ui.button(
                        "Save",
                        on_click=lambda: self._save_model_dialog(
                            draft, original_name, band_input, close
                        ),
                    ).mark("model-dialog-save")

    def _save_model_dialog(
        self,
        draft: Model,
        original_name: str | None,
        band_input: ValueElement,
        close: Callable[[], None],
    ) -> Coroutine[Any, Any, None] | None:
        """Validate and persist the dialog's Model, then propagate the change.

        Runs while the dialog tree is still alive (ui.notify needs the event
        context — same precedent as FileBrowserDialog); the dialog is closed
        last. Returns the auto re-Run coroutine so the event dispatch awaits it.
        """
        try:
            draft.band_max_spl_db = parse_band_max_spl(str(band_input.value or ""))
        except FormatError as e:
            ui.notify(str(e), type="negative")
            return None
        if original_name is not None and draft.name != original_name:
            # rename safety: same policy as delete (judgment call, confirmed in
            # review) — blocked while the open Project references the old name
            conflict = self._reference_conflict(
                original_name, f"rename Model {original_name!r} to {draft.name!r}"
            )
            if conflict is not None:
                ui.notify(conflict, type="warning")
                return None
        try:
            if original_name is None:
                create_model(self._presets_dir, draft)
                ui.notify(f"Created Model {draft.name!r}", type="positive")
            else:
                update_model(self._presets_dir, draft, original_name=original_name)
                ui.notify(f"Saved Model {draft.name!r}", type="positive")
        except FormatError as e:
            ui.notify(str(e), type="negative")
            return None
        result = self._after_library_change()
        close()
        return result

    def _duplicate_model(self, name: str) -> Coroutine[Any, Any, None] | None:
        """Duplicate a Model under a unique name ('X copy', 'X copy 2', …)."""
        try:
            copy = duplicate_model(self._presets_dir, name)
        except FormatError as e:
            ui.notify(str(e), type="negative")
            return None
        ui.notify(f"Duplicated Model {name!r} as {copy.name!r}", type="positive")
        return self._after_library_change()

    def _ask_delete_model(self, name: str) -> None:
        """Delete safety (judgment call, flagged for review): deleting a Model the
        open Project references is BLOCKED (message names the referencing
        Sources); otherwise a confirm dialog. Projects on disk are not loaded,
        so they are protected by the schema instead — they warn on open and
        refuse to save while the reference dangles (ticket 02 behavior).
        """
        conflict = self._reference_conflict(name, f"delete Model {name!r}")
        if conflict is not None:
            ui.notify(conflict, type="warning")
            return
        with self._dialog_layer:
            dialog, close = self._dismissible_dialog()
            with dialog, ui.card():
                ui.label(f"Delete Model {name!r}?").classes("text-h6")
                ui.label(
                    "Projects on disk that reference this Model will warn on open and refuse "
                    "to save until the reference is fixed."
                ).classes("text-caption")
                with ui.row():
                    ui.button("Cancel", on_click=close).mark("library-delete-cancel")
                    ui.button("Delete", on_click=lambda: self._do_delete_model(name, close)).mark(
                        "library-delete-confirm"
                    )

    def _do_delete_model(
        self, name: str, close: Callable[[], None]
    ) -> Coroutine[Any, Any, None] | None:
        try:
            delete_model(self._presets_dir, name)
        except FormatError as e:
            ui.notify(str(e), type="negative")
            close()
            return None
        ui.notify(f"Deleted Model {name!r}", type="positive")
        result = self._after_library_change()
        close()
        return result

    # -- Project file I/O --------------------------------------------------------

    def _new_project(self) -> None:
        self._project = new_project()
        self._path = None
        self._update_path_label()
        self._render_editor()

    def _open_project(self) -> None:
        start = self._path.parent if self._path else Path.home()
        FileBrowserDialog(
            title="Open Project", mode="open", start_dir=start, on_select=self._do_open
        )

    def _do_open(self, path: Path) -> None:
        try:
            project = load_project(path)
        except FormatError as e:
            ui.notify(str(e), type="negative")
            return
        self._project = project
        self._path = path
        self._update_path_label()
        self._render_editor()
        missing = unresolved_model_names(project, self._library.names)
        if missing:
            ui.notify(
                f"Opened {path.name}, but Model reference(s) missing from the library: "
                f"{', '.join(missing)}",
                type="warning",
            )
        else:
            ui.notify(f"Opened {path.name}", type="positive")

    def _save(self) -> None:
        if self._project is None:
            ui.notify("No Project open", type="warning")
            return
        if self._path is None:
            self._save_as()
            return
        self._do_save(self._path)

    def _save_as(self) -> None:
        if self._project is None:
            ui.notify("No Project open", type="warning")
            return
        start = self._path.parent if self._path else Path.home()
        FileBrowserDialog(
            title="Save Project As", mode="save", start_dir=start, on_select=self._do_save
        )

    def _do_save(self, path: Path) -> None:
        assert self._project is not None
        try:
            save_project(self._project, path, model_names=self._library.names)
        except FormatError as e:
            ui.notify(str(e), type="negative")
            return
        self._path = path
        self._update_path_label()
        self._render_run()  # the run-records list follows the new Project path
        ui.notify(f"Saved {path.name}", type="positive")
