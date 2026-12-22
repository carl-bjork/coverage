"""Hybrid floor-plan editor (ticket 03; validated design: spec ticket 10, variant D).

Geometric editing of a Variant on an SVG canvas (ui.interactive_image) with
numeric rows below it, in two-way live sync: direct manipulation for rough
planning (drag Sources to move, drag aim tips to rotate, click vertices to
draw polygons), numeric rows for precision (x/y at 0.01 m steps, yaw and
pitch at 1° steps). No simulation yet (ticket 04).

The editor writes directly into the Project dataclasses, so the form-based
editing on the same page and the Project file I/O keep working unchanged.
After every discrete edit it invokes on_commit so the page can rebuild its
form widgets; the page calls refresh_from_project() when form widgets edit
geometry, keeping both editing surfaces consistent. on_commit may return an
awaitable, which the editor propagates unchanged to the framework-dispatched
event handler (mouse/click/change) — NiceGUI's event dispatch runs returned
awaitables exactly like any async handler, so the page re-simulates in the
same event handler without scheduling tasks itself (spec ticket 12). All pure
geometry and SVG building lives in floorplan.py.

The page owns the single Variant selection (one selector above this card);
the editor follows it via build()/set_variant() and keeps no Variant
selection state or dropdown of its own.

Interaction model (validated in the throwaway prototype, rewritten here
against the real Project schema):
- Toolbar modes: Select / Draw Venue / Draw Audience / Place Source.
- Select mode: mousedown on a marker selects and starts a drag; dragging the
  body moves the Source, dragging the aim tip rotates its Aim (yaw); numbers
  in the rows follow live during the drag; mouseup commits the edit.
- Auto-aim (ticket 09): each Source row carries an Auto-aim button — an
  explicit, user-invoked action delegated to the page's on_auto_aim handler,
  which solves the Source's Aim pitch through the Run adapter (with the
  spec-12 status flash) and writes it into the Source. Only on success does
  the page commit this editor (commit()) and re-run; on failure it notifies
  and leaves the previous Result untouched. Runs never re-solve; the solve
  happens only on this button.
- Draw modes: each canvas click appends a vertex; Close polygon (>= 3 points)
  replaces the Venue respectively Audience polygon. The canvas transform is
  frozen while drawing so the ground plane does not shift under the cursor.
- Place Source mode: a canvas click appends a point Source to the current
  Variant (position/aim defaults from project.py, shared with the form).
- The outdoor checkbox mirrors the ticket-02 non-destructive semantics: it
  never clears the polygon/height; saving outdoors with preserved indoor
  geometry is refused by the Project validation until the user clears it
  explicitly in the Venue form.

Vocabulary per GLOSSARY.md: Project, Variant, Venue, Audience, Source, Model,
Aim.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from typing import Any, Literal

from nicegui import ui
from nicegui.events import MouseEventArguments

from .floorplan import (
    COLOR_SOURCE,
    COLOR_SOURCE_SELECTED,
    CanvasTransform,
    background_data_uri,
    build_overlay_svg,
    compute_transform,
    hit_aim_tip,
    nearest_source,
    yaw_toward,
)
from .models import PresetLibrary
from .project import (
    Point,
    Project,
    Source,
    Variant,
    default_source_aim,
    default_source_position,
)


class Mode(Enum):
    """Toolbar mode of the hybrid editor (validated design: spec ticket 10, variant D).

    One enum carries key, label, hint and draw-mode membership, replacing
    parallel label/hint maps and string comparisons; ``key`` is the stable
    string identifier used for widget markers.
    """

    SELECT = (
        "select",
        "Select",
        "Select mode: drag a Source to move it, drag its aim tip to rotate. "
        "Click empty canvas to deselect.",
    )
    DRAW_VENUE = (
        "draw_venue",
        "Draw Venue",
        "Draw Venue mode: click to add polygon vertices, then Close polygon "
        "(at least 3). Leaving the mode discards unfinished points.",
    )
    DRAW_AUDIENCE = (
        "draw_audience",
        "Draw Audience",
        "Draw Audience mode: click to add polygon vertices, then Close polygon "
        "(at least 3). The Audience is Project-level, shared by all Variants.",
    )
    ADD = (
        "add",
        "Place Source",
        "Place Source mode: click the canvas to place a Source of the current Variant.",
    )

    def __init__(self, key: str, label: str, hint: str) -> None:
        self.key = key
        self.label = label
        self.hint = hint

    @property
    def is_draw(self) -> bool:
        """Whether the mode draws a polygon (Venue or Audience) by clicking vertices."""
        return self in (Mode.DRAW_VENUE, Mode.DRAW_AUDIENCE)


OUTDOOR_HINT = (
    "Outdoor mode: no Venue polygon. The indoor design stays in memory across "
    "toggles; clear it explicitly in the Venue form below to save outdoors."
)


@dataclass
class _SourceRow:
    """The widgets of one numeric row below the canvas."""

    source: Source
    name_button: ui.button
    x_input: ui.number
    y_input: ui.number
    yaw_input: ui.number
    pitch_input: ui.number


@dataclass
class _Drag:
    """An active canvas drag: what is dragged, plus the grab offset (move only).

    grab_dx/grab_dy are the meters between the Source center and the cursor at
    drag start (center minus cursor), added back during the drag so the marker
    keeps its relative grab position instead of snapping to the cursor.
    """

    kind: Literal["move", "aim"]
    source: Source
    grab_dx: float = 0.0
    grab_dy: float = 0.0


class FloorPlanEditor:
    """The hybrid canvas + numeric-rows editor for one Project."""

    def __init__(
        self,
        library: PresetLibrary,
        on_commit: Callable[[], Any],
        on_auto_aim: Callable[[Source], Any],
    ) -> None:
        self._library = library
        self._on_commit = on_commit
        self._on_auto_aim = on_auto_aim
        self._project: Project | None = None
        self._variant: Variant | None = None
        self._mode: Mode = Mode.SELECT
        self._draw_points: list[Point] = []
        self._selected: Source | None = None
        self._drag: _Drag | None = None
        self._drag_moved = False
        self._updating = False  # guard against widget-update loops
        self._transform: CanvasTransform | None = None
        self._root: ui.card | None = None
        self._canvas_box: ui.column | None = None
        self._canvas: ui.interactive_image | None = None
        self._rows_box: ui.column | None = None
        self._rows: list[_SourceRow] = []
        self._mode_buttons: dict[Mode, ui.button] = {}
        self._close_button: ui.button | None = None
        self._hint: ui.label | None = None

    # -- public read-only state (used by tests and later tickets) --------------

    @property
    def transform(self) -> CanvasTransform | None:
        """The current world<->pixel mapping of the canvas (None before first build)."""
        return self._transform

    @property
    def mode(self) -> Mode:
        return self._mode

    @property
    def selected_source(self) -> Source | None:
        return self._selected

    # -- building ---------------------------------------------------------------

    def build(self, project: Project, variant: Variant | None) -> None:
        """Build the editor card; variant is the page's single Variant selection.

        The page owns the one Variant selector (rendered above this card) and
        passes the selected Variant here; the editor keeps no selection state
        or dropdown of its own and follows via build()/set_variant().
        """
        if project is not self._project:
            # a different Project was opened: drop transient editing state
            self._mode = Mode.SELECT
            self._draw_points = []
            self._selected = None
            self._drag = None
        self._project = project
        self._variant = variant
        if project.venue.outdoor and self._mode is Mode.DRAW_VENUE:
            self._mode = Mode.SELECT
            self._draw_points = []
        self._drag = None
        self._reset_widgets()
        self._root = ui.card().classes("w-full")
        with self._root:
            if variant is None:
                # No Variant selected (zero-Variant Project): the form refuses
                # to create this state (min 1 Variant), but a hand-edited file
                # or direct mutation can reach it. Render a clear empty state
                # instead of crashing — NiceGUI would swallow the error and the
                # editor card would silently disappear.
                self._selected = None
                self._build_empty_state()
                return
            if self._selected is not None and not any(s is self._selected for s in variant.sources):
                self._selected = None
            self._build_content()

    def set_library(self, library: PresetLibrary) -> None:
        """Follow a reloaded preset library (ticket 11: preset edits reload from disk).

        The editor only reads the library for the default Model of newly placed
        Sources, so no re-render is needed — the next placement uses the new
        library's first Model.
        """
        self._library = library

    def set_variant(self, variant: Variant | None) -> None:
        """Follow the page's Variant selection (the page owns the one selector)."""
        if variant is self._variant:
            return
        self._variant = variant
        self._selected = None
        self._drag = None
        if self._root is None or self._project is None:
            return
        if variant is None:
            self._reset_widgets()
            self._root.clear()
            with self._root:
                self._build_empty_state()
            return
        self._build_rows()
        self._refresh_canvas(recompute=True)

    def _reset_widgets(self) -> None:
        """Drop references to widgets of a previous build (deleted with the old root)."""
        self._canvas = None
        self._canvas_box = None
        self._rows_box = None
        self._rows = []
        self._mode_buttons = {}
        self._close_button = None
        self._hint = None

    def _build_empty_state(self) -> None:
        """Empty state for a Project without Variants (nothing to edit on the canvas)."""
        ui.label("Floor-plan editor").classes("text-h6")
        ui.label(
            "No Variant to edit — this Project has no Variants. Add one in the form "
            "below; the canvas edits the Sources of the selected Variant."
        ).classes("text-caption")

    def _build_content(self) -> None:
        project = self._project
        variant = self._variant
        assert project is not None and variant is not None
        ui.label("Floor-plan editor").classes("text-h6")
        ui.label(
            "Hybrid editor: drag on the canvas for rough placement, dial in exact "
            "x/y/yaw in the rows below. Canvas and rows stay in sync; all edits go "
            "into the Project and are written with Save."
        ).classes("text-caption")
        with ui.row().style("gap:14px;align-items:flex-start"):
            with ui.column().style("width:180px;gap:6px"):
                self._mode_buttons = {}
                for mode in Mode:
                    self._mode_buttons[mode] = (
                        ui.button(
                            mode.label,
                            on_click=lambda _, m=mode: self._set_mode(m),
                        )
                        .props("dense")
                        .mark(f"fp-mode-{mode.key.replace('_', '-')}")
                    )
                self._close_button = (
                    ui.button("Close polygon", on_click=lambda _: self._close_polygon())
                    .props("dense")
                    .mark("fp-close-polygon")
                )
                ui.checkbox(
                    "Outdoor mode (no Venue polygon)",
                    value=project.venue.outdoor,
                    on_change=lambda e: self._toggle_outdoor(bool(e.value)),
                ).props("dense").mark("fp-outdoor")
                self._hint = ui.label("").classes("text-caption").style("max-width:170px")
            self._canvas_box = ui.column()
        self._rows_box = ui.column().classes("w-full").style("gap:4px")
        self._build_rows()
        self._refresh_mode_buttons()
        self._update_hint()
        self._refresh_canvas(recompute=True)

    def _build_rows(self) -> None:
        """Rebuild the numeric rows below the canvas from the current Variant's Sources."""
        variant = self._variant
        assert self._rows_box is not None and variant is not None
        self._rows.clear()
        self._rows_box.clear()
        with self._rows_box:
            ui.label(
                "Sources of this Variant — click a name to select; edit numbers to dial in"
            ).classes("text-subtitle2")
            if not variant.sources:
                ui.label(
                    "No Sources yet — switch to Place Source mode and click the canvas."
                ).classes("text-caption")
            for index, source in enumerate(variant.sources):
                with ui.row().style("gap:6px;align-items:center"):
                    name_button = (
                        ui.button(source.name, on_click=lambda _, s=source: self._select(s))
                        .props("dense flat")
                        .mark(f"fp-name-{index}")
                    )
                    x_input = (
                        ui.number(
                            "x",
                            value=source.position.x,
                            step=0.01,
                            on_change=lambda e, s=source: self._on_row_change(s, "x", e.value),
                        )
                        .props("dense")
                        .style("width:90px")
                        .mark(f"fp-x-{index}")
                    )
                    y_input = (
                        ui.number(
                            "y",
                            value=source.position.y,
                            step=0.01,
                            on_change=lambda e, s=source: self._on_row_change(s, "y", e.value),
                        )
                        .props("dense")
                        .style("width:90px")
                        .mark(f"fp-y-{index}")
                    )
                    yaw_input = (
                        ui.number(
                            "yaw°",
                            value=source.aim.yaw_deg,
                            step=1.0,
                            on_change=lambda e, s=source: self._on_row_change(s, "yaw", e.value),
                        )
                        .props("dense")
                        .style("width:90px")
                        .mark(f"fp-yaw-{index}")
                    )
                    pitch_input = (
                        ui.number(
                            "pitch°",
                            value=source.aim.pitch_deg,
                            step=1.0,
                            on_change=lambda e, s=source: self._on_row_change(s, "pitch", e.value),
                        )
                        .props("dense")
                        .style("width:90px")
                        .mark(f"fp-pitch-{index}")
                    )
                    ui.button("Auto-aim", on_click=lambda _, s=source: self._auto_aim(s)).props(
                        "dense"
                    ).mark(f"fp-auto-aim-{index}")
                    ui.button("✕", on_click=lambda _, s=source: self._delete_source(s)).props(
                        "dense flat round color=negative"
                    ).mark(f"fp-delete-{index}")
                    self._rows.append(
                        _SourceRow(source, name_button, x_input, y_input, yaw_input, pitch_input)
                    )
        self._sync_row_styles()

    # -- canvas ------------------------------------------------------------------

    def _overlay_svg(self) -> str:
        project = self._project
        variant = self._variant
        assert project is not None and variant is not None and self._transform is not None
        return build_overlay_svg(
            self._transform,
            venue=project.venue,
            audience=project.audience,
            sources=variant.sources,
            selected=self._selected,
            draw_points=self._draw_points,
        )

    def _refresh_canvas(self, *, recompute: bool) -> None:
        """Update the canvas; recompute the world window on discrete commits only.

        The transform is deliberately frozen during draw clicks and drag moves
        so the ground plane never shifts under the cursor mid-gesture.
        """
        project = self._project
        variant = self._variant
        if self._canvas_box is None or project is None or variant is None:
            return
        changed = False
        if recompute:
            transform = compute_transform(
                project.venue,
                project.audience,
                variant.sources,
                self._draw_points,
                drawing=self._mode.is_draw,
            )
            changed = transform != self._transform
            self._transform = transform
        if self._canvas is None or changed:
            self._rebuild_canvas()
        else:
            self._update_overlay()

    def _rebuild_canvas(self) -> None:
        assert self._canvas_box is not None and self._transform is not None
        transform = self._transform
        self._canvas_box.clear()
        with self._canvas_box:
            self._canvas = (
                ui.interactive_image(
                    background_data_uri(transform),
                    content=self._overlay_svg(),
                    on_mouse=self._on_mouse,
                    events=("mousedown", "mousemove", "mouseup", "click"),
                    sanitize=False,
                )
                .style(f"width:{transform.width_px}px;height:{transform.height_px}px")
                .mark("fp-canvas")
            )

    def _update_overlay(self) -> None:
        if self._canvas is not None:
            self._canvas.content = self._overlay_svg()

    # -- mouse interaction ---------------------------------------------------------

    @staticmethod
    def _hit_test(
        sources: list[Source], transform: CanvasTransform, px: float, py: float
    ) -> tuple[Source | None, Literal["move", "aim"]]:
        """Grab test on mousedown: aim tips take precedence over marker bodies.

        The tip sits AIM_TIP_PX away from the body, outside the body's select
        tolerance, so it must be tested first — otherwise the tip could never
        be grabbed.
        """
        for source in sources:
            if hit_aim_tip(source, transform, px, py):
                return source, "aim"
        return nearest_source(sources, transform, px, py), "move"

    def _on_mouse(self, e: MouseEventArguments) -> Any:
        project = self._project
        variant = self._variant
        transform = self._transform
        if project is None or variant is None or transform is None:
            return
        world_x, world_y = transform.to_world(e.image_x, e.image_y)
        event_type = e.type

        if event_type == "click" and self._mode.is_draw:
            self._draw_points.append(Point(round(world_x, 2), round(world_y, 2)))
            self._refresh_canvas(recompute=False)  # transform frozen while drawing
            self._update_hint()
            return
        if event_type == "click" and self._mode is Mode.ADD:
            return self._add_source_at(world_x, world_y)
        if self._mode is not Mode.SELECT:
            return

        if event_type == "mousedown":
            source, kind = self._hit_test(variant.sources, transform, e.image_x, e.image_y)
            self._select(source)
            if source is not None:
                if kind == "move":
                    # preserve the grab offset so the marker does not jump to
                    # the cursor on grab (review fix)
                    self._drag = _Drag(
                        kind, source, source.position.x - world_x, source.position.y - world_y
                    )
                else:
                    self._drag = _Drag(kind, source)
                self._drag_moved = False
        elif event_type == "mousemove" and self._drag is not None:
            if e.buttons == 0:
                # button was released outside the canvas: end the drag here
                return self._end_drag()
            drag = self._drag
            if drag.kind == "move":
                drag.source.position.x = round(world_x + drag.grab_dx, 2)
                drag.source.position.y = round(world_y + drag.grab_dy, 2)
            else:
                drag.source.aim.yaw_deg = round(
                    yaw_toward(drag.source.position.x, drag.source.position.y, world_x, world_y), 1
                )
            self._drag_moved = True
            self._update_overlay()
            self._sync_row_values()  # numbers follow the drag live
        elif event_type == "mouseup" and self._drag is not None:
            return self._end_drag()
        # plain clicks need no handling in Select mode: mousedown already selects

    def _end_drag(self) -> Any:
        moved = self._drag_moved
        self._drag = None
        self._drag_moved = False
        if moved:
            # discrete commit: window may need to grow, forms refresh
            return self._commit()
        self._update_overlay()
        return None

    # -- editor actions ---------------------------------------------------------------

    def _set_mode(self, mode: Mode) -> None:
        project = self._project
        if project is None:
            return
        if mode is Mode.DRAW_VENUE and project.venue.outdoor:
            ui.notify(
                "An outdoor Venue has no polygon — switch off Outdoor mode first", type="warning"
            )
            return
        if mode is not self._mode:
            self._draw_points = []  # unfinished points belong to the previous mode
        self._mode = mode
        self._drag = None
        self._refresh_mode_buttons()
        self._update_hint()
        self._refresh_canvas(recompute=True)  # drawing margin changes the window

    def _close_polygon(self) -> Any:
        project = self._project
        if project is None:
            return
        if self._mode is Mode.DRAW_VENUE:
            target = "Venue"
        elif self._mode is Mode.DRAW_AUDIENCE:
            target = "Audience"
        else:
            ui.notify("Switch to Draw Venue or Draw Audience mode first", type="warning")
            return
        if len(self._draw_points) < 3:
            ui.notify(f"A {target} polygon needs at least 3 points", type="warning")
            return
        new_points = [Point(p.x, p.y) for p in self._draw_points]
        if self._mode is Mode.DRAW_VENUE:
            project.venue.polygon = new_points
        else:
            project.audience.polygon = new_points
        self._draw_points = []
        self._mode = Mode.SELECT
        self._refresh_mode_buttons()
        self._update_hint()
        return self._commit()

    def _toggle_outdoor(self, value: bool) -> Any:
        project = self._project
        if project is None:
            return
        # Non-destructive per ticket 02: the indoor polygon/height stay in memory;
        # Project validation refuses to save outdoors until they are cleared
        # explicitly in the Venue form.
        project.venue.outdoor = value
        if value and self._mode is Mode.DRAW_VENUE:
            self._mode = Mode.SELECT
            self._draw_points = []
        self._drag = None
        self._refresh_mode_buttons()
        self._update_hint()
        return self._commit()

    def _select(self, source: Source | None) -> None:
        self._selected = source
        self._update_overlay()
        self._sync_row_styles()

    def _add_source_at(self, world_x: float, world_y: float) -> Any:
        variant = self._variant
        if variant is None:
            return
        source = Source(
            name=self._next_source_name(variant),
            model=self._library.names[0] if self._library.names else "",
            position=default_source_position(round(world_x, 2), round(world_y, 2)),
            aim=default_source_aim(),
        )
        variant.sources.append(source)
        self._selected = source
        self._build_rows()
        return self._commit()

    def _delete_source(self, source: Source) -> Any:
        variant = self._variant
        if variant is None:
            return
        for index, candidate in enumerate(variant.sources):
            if candidate is source:
                del variant.sources[index]
                break
        if self._selected is source:
            self._selected = None
        self._build_rows()
        return self._commit()

    def _on_row_change(self, source: Source, field: str, value: float | None) -> Any:
        """Typing in a numeric row moves the marker (rows -> canvas direction)."""
        if self._updating or value is None:
            return None
        if field == "x":
            source.position.x = float(value)
        elif field == "y":
            source.position.y = float(value)
        elif field == "yaw":
            source.aim.yaw_deg = float(value)
        elif field == "pitch":
            source.aim.pitch_deg = float(value)
        else:
            # fail fast on internal misuse (judgment call, flagged in review):
            # an unrecognized field must never silently write some Aim component
            raise ValueError(f"unknown Source row field {field!r}")
        self._selected = source
        return self._commit()

    def _auto_aim(self, source: Source) -> Any:
        """Auto-aim button (ticket 09): delegate to the page's on_auto_aim
        handler and propagate its awaitable to the event dispatch.

        The page solves the Aim pitch through the Run adapter (with the
        spec-12 status flash) and — ONLY on success — commits this editor
        (canvas/rows refresh via commit()) and re-runs through on_commit.
        On failure it notifies and leaves the previous Result untouched:
        no commit, no re-Run of unchanged inputs (spec ticket 12 item 8).
        Runs never re-solve; this explicit action is the only solve trigger.
        """
        return self._on_auto_aim(source)

    @staticmethod
    def _next_source_name(variant: Variant) -> str:
        names = {s.name for s in variant.sources}
        number = 1
        while f"Source {number}" in names:
            number += 1
        return f"Source {number}"

    # -- sync helpers ------------------------------------------------------------------

    def _commit(self) -> Any:
        """After a discrete edit: refresh canvas + rows, then invoke on_commit.

        Returns on_commit's result unchanged so it propagates to the
        framework-dispatched event handler (see module docstring) — the page
        returns its re-Run coroutine from on_commit, and NiceGUI's event
        dispatch runs it like any async handler.
        """
        self._refresh_canvas(recompute=True)
        self._sync_row_values()
        self._sync_row_styles()
        return self._on_commit()

    def commit(self) -> Any:
        """Public discrete commit, used by the page after a successful auto-aim
        solve (ticket 09): refresh canvas + rows, then invoke on_commit (the
        page refreshes its forms and re-runs). Returns on_commit's result
        unchanged — an awaitable the caller may await, exactly like the
        internal edit paths (see _commit)."""
        return self._commit()

    def _sync_row_values(self) -> None:
        """Push model values into the row widgets (canvas -> rows direction)."""
        self._updating = True
        try:
            for row in self._rows:
                row.x_input.value = row.source.position.x
                row.y_input.value = row.source.position.y
                row.yaw_input.value = row.source.aim.yaw_deg
                row.pitch_input.value = row.source.aim.pitch_deg
        finally:
            self._updating = False

    def _sync_row_styles(self) -> None:
        for row in self._rows:
            color = COLOR_SOURCE_SELECTED if row.source is self._selected else COLOR_SOURCE
            row.name_button.style(f"color:{color}")

    def _refresh_mode_buttons(self) -> None:
        project = self._project
        for mode, button in self._mode_buttons.items():
            button.props(f"color={'primary' if mode is self._mode else 'grey'}")
        if project is not None and self._mode_buttons:
            # an outdoor Venue has no polygon to draw
            self._mode_buttons[Mode.DRAW_VENUE].set_enabled(not project.venue.outdoor)

    def _update_hint(self) -> None:
        if self._hint is None or self._project is None:
            return
        hint = self._mode.hint
        if self._mode.is_draw and self._draw_points:
            hint += f" ({len(self._draw_points)} points so far)"
        if self._project.venue.outdoor:
            hint += " " + OUTDOOR_HINT
        self._hint.text = hint

    # -- page-driven refresh ------------------------------------------------------------

    def refresh_from_project(self) -> None:
        """Light refresh after form-based edits (the page calls this on form changes)."""
        if (
            self._root is None
            or self._project is None
            or self._variant is None
            or self._drag is not None
        ):
            return  # never rebuild mid-drag; the drag's own commit refreshes
        self._build_rows()
        self._refresh_canvas(recompute=True)
