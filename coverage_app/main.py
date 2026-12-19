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
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path

from nicegui import ui
from nicegui.elements.mixins.value_element import ValueElement
from nicegui.events import ValueChangeEventArguments

from .editor import FloorPlanEditor
from .file_dialog import FileBrowserDialog
from .jsonval import FormatError
from .models import PresetLibrary, load_preset_library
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
    save_project,
    unresolved_model_names,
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
        try:
            self._library = load_preset_library(presets_dir)
        except FormatError as e:
            log.warning("Preset library failed to load: %s", e)
            self._library = PresetLibrary({})
            self._preset_error = str(e)
        self.floorplan = FloorPlanEditor(self._library, on_commit=self._refresh_forms)

    @property
    def project(self) -> Project | None:
        """The currently open Project (None before New/Open)."""
        return self._project

    # -- page structure ------------------------------------------------------

    def build(self) -> None:
        ui.label("Coverage").classes("text-h4")
        if self._preset_error is not None:
            ui.label(f"Preset library error: {self._preset_error}").classes("text-negative")
        else:
            names = ", ".join(self._library.names) or "(none)"
            ui.label(f"Model library ({self._presets_dir}): {names}").classes("text-caption")
        with ui.row():
            ui.button("New Project", on_click=self._new_project)
            ui.button("Open Project…", on_click=self._open_project)
            ui.button("Save", on_click=self._save).mark("toolbar-save")
            ui.button("Save As…", on_click=self._save_as)
        self._path_label = ui.label("").classes("text-caption")
        self._floorplan_container = ui.column().classes("w-full")
        self._form_container = ui.column().classes("w-full")
        self._update_path_label()
        self._render_editor()

    def _update_path_label(self) -> None:
        self._path_label.text = f"File: {self._path}" if self._path else "File: (unsaved)"

    def _render_editor(self) -> None:
        """Full re-render: form widgets and the floor-plan editor (open/new/structural edits)."""
        self._render_forms()
        self._render_floorplan()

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
        """The page's single Variant selector changed: the editor follows."""
        project = self._project
        if project is None:
            return
        variant = next((v for v in project.variants if v.name == name), None)
        if variant is None:
            return
        self._canvas_variant = variant
        self.floorplan.set_variant(variant)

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

    def _bind_synced(self, element: ValueElement, target: object, prop: str) -> None:
        """Bind a geometric form widget to the Project and refresh the editor on change."""
        element.bind_value(target, prop).on_value_change(self._sync_floorplan)

    def _render_venue(self, venue: Venue) -> None:
        with ui.card():
            ui.label("Venue").classes("text-h6")
            ui.checkbox(
                "Outdoor venue (no polygon — unbounded ground plane)", value=venue.outdoor
            ).bind_value(venue, "outdoor").on_value_change(lambda _: self._render_editor())
            ui.number("Ear height (m)", value=venue.ear_height_m, min=0.0, step=0.1).bind_value(
                venue, "ear_height_m"
            )
            ui.number("Height (m, indoor)", value=venue.height_m, min=0.0, step=0.5).props(
                "clearable"
            ).bind_value(venue, "height_m")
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

    def _clear_outdoor_venue_data(self, venue: Venue) -> None:
        """Explicit user action: drop polygon points and height (required to save outdoors)."""
        venue.polygon.clear()
        venue.height_m = None
        self._render_editor()

    def _render_audience(self, audience: Audience) -> None:
        with ui.card():
            ui.label("Audience").classes("text-h6")
            ui.label(
                "Project-level polygon where coverage metrics apply (shared by all Variants)."
            ).classes("text-caption")
            self._render_polygon(audience.polygon, "Audience polygon (plan view, m)")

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

    def _add_point(self, points: list[Point]) -> None:
        points.append(Point(0.0, 0.0))
        self._render_editor()

    def _remove_point(self, points: list[Point], index: int) -> None:
        del points[index]
        self._render_editor()

    # -- Receivers -------------------------------------------------------------

    def _render_receivers(self, project: Project) -> None:
        with ui.card():
            ui.label("Receivers").classes("text-h6")
            for i, receiver in enumerate(project.receivers):
                with ui.row():
                    ui.input("Name", value=receiver.name).bind_value(receiver, "name")
                    ui.number("x (m)", value=receiver.x, step=0.1).bind_value(receiver, "x")
                    ui.number("y (m)", value=receiver.y, step=0.1).bind_value(receiver, "y")
                    ui.number("Limit (dB, empty = none)", value=receiver.limit_db, step=1.0).props(
                        "clearable"
                    ).bind_value(receiver, "limit_db")
                    ui.button("Remove", on_click=lambda _, i=i: self._remove_receiver(i))
            ui.button("Add Receiver", on_click=self._add_receiver)

    def _add_receiver(self) -> None:
        assert self._project is not None
        n = len(self._project.receivers) + 1
        self._project.receivers.append(Receiver(name=f"Receiver {n}", x=0.0, y=0.0))
        self._render_editor()

    def _remove_receiver(self, index: int) -> None:
        assert self._project is not None
        del self._project.receivers[index]
        self._render_editor()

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
            self._bind_synced(ui.input("Name", value=source.name), source, "name")
            options = {name: name for name in self._library.names}
            if source.model and source.model not in options:
                options[source.model] = f"{source.model} (missing from library!)"
            ui.select(options, label="Model", value=source.model).bind_value(source, "model")
            self._bind_synced(
                ui.number("x (m)", value=source.position.x, step=0.1), source.position, "x"
            )
            self._bind_synced(
                ui.number("y (m)", value=source.position.y, step=0.1), source.position, "y"
            )
            ui.number("z (m)", value=source.position.z, step=0.1).bind_value(source.position, "z")
            self._bind_synced(
                ui.number("Yaw (deg)", value=source.aim.yaw_deg, step=1.0), source.aim, "yaw_deg"
            )
            ui.number("Pitch (deg)", value=source.aim.pitch_deg, step=1.0).bind_value(
                source.aim, "pitch_deg"
            )
            ui.button("Remove", on_click=lambda _, v=variant, i=index: self._remove_source(v, i))

    def _add_source(self, variant: Variant) -> None:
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

    def _remove_source(self, variant: Variant, index: int) -> None:
        del variant.sources[index]
        self._render_editor()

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
            ui.number("Target SPL (dB)", value=settings.target_spl_db, step=1.0).bind_value(
                settings, "target_spl_db"
            )
            ui.number(
                "Drive power per Source (W)", value=settings.power_w, min=0.0, step=10.0
            ).bind_value(settings, "power_w")
            ui.select(WEIGHTING_OPTIONS, label="Weighting", value=settings.weighting).bind_value(
                settings, "weighting"
            )
            ui.number("Grid step (m)", value=settings.grid_step_m, min=0.01, step=0.1).bind_value(
                settings, "grid_step_m"
            )
            ui.select(SUMMATION_OPTIONS, label="Summation", value=settings.summation).bind_value(
                settings, "summation"
            )
            ui.number("Color min (dB)", value=settings.color_range_min_db, step=1.0).bind_value(
                settings, "color_range_min_db"
            )
            ui.number("Color max (dB)", value=settings.color_range_max_db, step=1.0).bind_value(
                settings, "color_range_max_db"
            )
            ui.number(
                "Air absorption (dB/m)", value=settings.air_absorption_db_per_m, min=0.0, step=0.001
            ).bind_value(settings, "air_absorption_db_per_m")
            ui.number(
                "Calibrate avg (dB, empty = off)", value=settings.calibrate_avg_db, step=1.0
            ).props("clearable").bind_value(settings, "calibrate_avg_db")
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

    def _on_bands_change(self, settings: VariantSettings, e: ValueChangeEventArguments) -> None:
        try:
            settings.frequency_bands_hz = parse_frequency_bands(str(e.value or ""))
        except FormatError as ex:
            ui.notify(str(ex), type="negative")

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
        ui.notify(f"Saved {path.name}", type="positive")
