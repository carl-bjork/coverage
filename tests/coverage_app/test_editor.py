"""UI smoke tests for the hybrid floor-plan editor (ticket 03) via nicegui.testing.User.

Drives the real page (coverage_app.main.ProjectPage) in NiceGUI's user
simulation: canvas interactions go through the same 'mouse' events the browser
sends to ui.interactive_image (mouse_event_type + image_x/image_y in canvas
pixels), numeric rows through 'update:<value-prop>' events. World->pixel
coordinates are computed with the editor's own public transform
(page.floorplan.transform), so the tests do not hardcode margins or zoom.
"""

from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any

import pytest
from nicegui.testing.user import User
from nicegui.testing.user_interaction import UserInteraction
from nicegui.testing.user_simulation import user_simulation

from coverage_app.editor import Mode
from coverage_app.floorplan import COLOR_SOURCE_SELECTED, COLOR_VENUE, compute_transform
from coverage_app.main import ProjectPage
from coverage_app.models import Model, save_model
from coverage_app.project import DEFAULT_SOURCE_Z_M, load_project


def _write_seed_model(directory: Path, name: str = "TestBox") -> None:
    save_model(
        Model(
            name=name,
            sensitivity_db=98.0,
            power_w=300.0,
            peak_power_w=1200.0,
            max_spl_continuous_db=122.0,
            max_spl_peak_db=128.0,
            datasheet_max_spl_db=128.0,
            pattern_h_deg=90.0,
            pattern_v_deg=50.0,
            lf_f10_hz=55.0,
            pattern_full_hz=1000.0,
            pattern_omni_hz=125.0,
            band_max_spl_db=None,
        ),
        directory / f"{name}.json",
    )


def find_one(user: User, marker: str) -> Any:
    """The single element carrying the marker (asserts uniqueness)."""
    elements = list(user.find(marker=marker).elements)
    assert len(elements) == 1, (
        f"expected exactly one element marked {marker!r}, got {len(elements)}"
    )
    return elements[0]


def set_value(interaction: UserInteraction, value: Any) -> None:
    """Set a value element's value through its browser event (exactly one element expected)."""
    elements = list(interaction.elements)
    assert len(elements) == 1, f"expected exactly one element, got {len(elements)}"
    element = elements[0]
    interaction.trigger(f"update:{element.VALUE_PROP}", value)


def canvas_mouse(user: User, event_type: str, px: float, py: float, buttons: int = 0) -> None:
    """Send a mouse event to the canvas, like the browser would (image pixels)."""
    user.find(marker="fp-canvas").trigger(
        "mouse",
        {
            "mouse_event_type": event_type,
            "image_x": px,
            "image_y": py,
            "button": 0,
            "buttons": buttons,
        },
    )


def canvas_click_world(user: User, page: ProjectPage, x: float, y: float) -> None:
    """Click the canvas at a world position (meters), using the current transform."""
    transform = page.floorplan.transform
    assert transform is not None
    px, py = transform.to_px(x, y)
    canvas_mouse(user, "click", px, py)


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
async def page(tmp_path: Path) -> AsyncGenerator[tuple[ProjectPage, User]]:
    presets = tmp_path / "presets"
    presets.mkdir()
    _write_seed_model(presets)
    project_page = ProjectPage(presets)
    async with user_simulation(root=project_page.build) as user:
        yield project_page, user


async def open_new_project(user: User) -> None:
    await user.open("/")
    user.find("New Project").click()
    await user.should_see("Floor-plan editor")


# ---------------------------------------------------------------------------
# rendering
# ---------------------------------------------------------------------------


def test_mode_enum_carries_label_hint_and_draw_membership() -> None:
    """One enum replaces the former parallel label/hint maps (review fix)."""
    assert Mode.SELECT.label == "Select"
    assert Mode.DRAW_VENUE.label == "Draw Venue"
    assert Mode.DRAW_AUDIENCE.label == "Draw Audience"
    assert Mode.ADD.label == "Place Source"
    assert Mode.DRAW_VENUE.is_draw and Mode.DRAW_AUDIENCE.is_draw
    assert not Mode.SELECT.is_draw and not Mode.ADD.is_draw
    assert all(mode.hint for mode in Mode)
    assert len({mode.key for mode in Mode}) == len(list(Mode))  # unique stable keys


@pytest.mark.anyio
async def test_editor_renders_for_new_project(page: tuple[ProjectPage, User]) -> None:
    project_page, user = page
    await open_new_project(user)
    await user.should_see("Floor-plan editor")
    await user.should_see("Select")
    await user.should_see("Draw Venue")
    await user.should_see("Draw Audience")
    await user.should_see("Place Source")
    await user.should_see("Close polygon")
    await user.should_see("No Sources yet")
    find_one(user, "fp-canvas")  # the SVG canvas exists
    find_one(user, "page-variant")  # the page's single Variant selector
    assert project_page.floorplan.mode is Mode.SELECT
    assert project_page.floorplan.transform is not None


@pytest.mark.anyio
async def test_editor_canvas_matches_pure_transform(page: tuple[ProjectPage, User]) -> None:
    """The editor's canvas window is exactly what floorplan.compute_transform predicts."""
    project_page, user = page
    await open_new_project(user)
    project = project_page.project
    assert project is not None
    expected = compute_transform(project.venue, project.audience, project.variants[0].sources)
    assert project_page.floorplan.transform == expected


# ---------------------------------------------------------------------------
# drawing polygons
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_draw_venue_polygon_by_clicking_vertices(page: tuple[ProjectPage, User]) -> None:
    project_page, user = page
    await open_new_project(user)
    project = project_page.project
    assert project is not None

    user.find(marker="fp-mode-draw-venue").click()
    assert project_page.floorplan.mode is Mode.DRAW_VENUE
    # entering draw mode widens the window (drawing margin)
    transform = project_page.floorplan.transform
    assert transform == compute_transform(project.venue, project.audience, [], drawing=True)

    vertices = [(1.0, 1.0), (19.0, 1.0), (19.0, 14.0), (1.0, 14.0)]
    for x, y in vertices:
        canvas_click_world(user, project_page, x, y)
    # the transform is frozen while drawing and the in-progress polygon is shown
    assert project_page.floorplan.transform is transform
    assert "<polyline" in find_one(user, "fp-canvas").content

    user.find(marker="fp-close-polygon").click()
    assert project_page.floorplan.mode is Mode.SELECT
    assert [(p.x, p.y) for p in project.venue.polygon] == vertices


@pytest.mark.anyio
async def test_close_polygon_requires_three_points(page: tuple[ProjectPage, User]) -> None:
    project_page, user = page
    await open_new_project(user)
    project = project_page.project
    assert project is not None
    original = list(project.venue.polygon)

    user.find(marker="fp-mode-draw-venue").click()
    canvas_click_world(user, project_page, 1.0, 1.0)
    canvas_click_world(user, project_page, 2.0, 1.0)
    user.find(marker="fp-close-polygon").click()

    assert any("at least 3 points" in message for message in user.notify.messages)
    assert project.venue.polygon == original  # unchanged
    assert project_page.floorplan.mode is Mode.DRAW_VENUE  # still drawing


@pytest.mark.anyio
async def test_draw_audience_polygon_is_project_level(page: tuple[ProjectPage, User]) -> None:
    project_page, user = page
    await open_new_project(user)
    project = project_page.project
    assert project is not None

    user.find(marker="fp-mode-draw-audience").click()
    vertices = [(3.0, 3.0), (17.0, 3.0), (17.0, 12.0)]
    for x, y in vertices:
        canvas_click_world(user, project_page, x, y)
    user.find(marker="fp-close-polygon").click()

    assert [(p.x, p.y) for p in project.audience.polygon] == vertices
    assert project_page.floorplan.mode is Mode.SELECT


# ---------------------------------------------------------------------------
# placing, dragging, aiming Sources
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_place_source_by_clicking_canvas(page: tuple[ProjectPage, User]) -> None:
    project_page, user = page
    await open_new_project(user)
    project = project_page.project
    assert project is not None

    user.find(marker="fp-mode-add").click()
    canvas_click_world(user, project_page, 5.0, 5.0)

    sources = project.variants[0].sources
    assert len(sources) == 1
    source = sources[0]
    assert source.name == "Source 1"
    assert source.model == "TestBox"  # first preset library Model
    assert source.position.x == pytest.approx(5.0, abs=0.01)
    assert source.position.y == pytest.approx(5.0, abs=0.01)
    assert source.position.z == DEFAULT_SOURCE_Z_M  # single-sourced with the form (project.py)
    assert source.aim.yaw_deg == 0.0 and source.aim.pitch_deg == 0.0
    # the numeric row appeared and shows the placed position
    assert find_one(user, "fp-x-0").value == pytest.approx(5.0, abs=0.01)
    assert find_one(user, "fp-y-0").value == pytest.approx(5.0, abs=0.01)
    assert project_page.floorplan.selected_source is source


@pytest.mark.anyio
async def test_drag_source_updates_numbers_live(page: tuple[ProjectPage, User]) -> None:
    project_page, user = page
    await open_new_project(user)
    project = project_page.project
    assert project is not None
    user.find(marker="fp-mode-add").click()
    canvas_click_world(user, project_page, 5.0, 5.0)
    user.find(marker="fp-mode-select").click()

    transform = project_page.floorplan.transform
    assert transform is not None
    source = project.variants[0].sources[0]
    start_px = transform.to_px(source.position.x, source.position.y)
    target_px = transform.to_px(8.0, 6.0)

    canvas_mouse(user, "mousedown", *start_px)
    canvas_mouse(user, "mousemove", *target_px, buttons=1)
    # numbers follow the drag LIVE, before the mouse is released
    assert find_one(user, "fp-x-0").value == pytest.approx(8.0, abs=0.01)
    assert find_one(user, "fp-y-0").value == pytest.approx(6.0, abs=0.01)
    assert source.position.x == pytest.approx(8.0, abs=0.01)
    canvas_mouse(user, "mouseup", *target_px)
    assert source.position.x == pytest.approx(8.0, abs=0.01)
    assert source.position.y == pytest.approx(6.0, abs=0.01)


@pytest.mark.anyio
async def test_drag_preserves_grab_offset(page: tuple[ProjectPage, User]) -> None:
    """Grabbing off-center must not snap the marker center to the cursor."""
    project_page, user = page
    await open_new_project(user)
    project = project_page.project
    assert project is not None
    user.find(marker="fp-mode-add").click()
    canvas_click_world(user, project_page, 5.0, 5.0)
    user.find(marker="fp-mode-select").click()

    transform = project_page.floorplan.transform
    assert transform is not None
    source = project.variants[0].sources[0]
    cx, cy = transform.to_px(source.position.x, source.position.y)
    # grab 9 px right of the marker center (inside the 15 px grab tolerance)
    grab_px = (cx + 9.0, cy)
    offset_m = 9.0 / transform.px_per_m
    target_px = transform.to_px(8.0, 6.0)

    canvas_mouse(user, "mousedown", *grab_px)
    canvas_mouse(user, "mousemove", *target_px, buttons=1)
    canvas_mouse(user, "mouseup", *target_px)

    # the marker kept its relative grab position: center stays offset_m LEFT of
    # the cursor (old behavior snapped the center onto the cursor at 8.0)
    assert source.position.x == pytest.approx(8.0 - offset_m, abs=0.01)
    assert source.position.y == pytest.approx(6.0, abs=0.01)


@pytest.mark.anyio
async def test_drag_aim_tip_rotates_source(page: tuple[ProjectPage, User]) -> None:
    project_page, user = page
    await open_new_project(user)
    project = project_page.project
    assert project is not None
    user.find(marker="fp-mode-add").click()
    canvas_click_world(user, project_page, 8.0, 6.0)
    user.find(marker="fp-mode-select").click()

    transform = project_page.floorplan.transform
    assert transform is not None
    source = project.variants[0].sources[0]
    tip_px = transform.aim_tip_px(source)
    # grab the aim tip (not the body) and drag it to world (8, 11) -> yaw 90 degrees
    canvas_mouse(user, "mousedown", *tip_px)
    assert project_page.floorplan.selected_source is source
    target_px = transform.to_px(8.0, 11.0)
    canvas_mouse(user, "mousemove", *target_px, buttons=1)
    assert find_one(user, "fp-yaw-0").value == pytest.approx(90.0, abs=0.1)
    canvas_mouse(user, "mouseup", *target_px)
    assert source.aim.yaw_deg == pytest.approx(90.0, abs=0.1)
    # position untouched by an aim drag
    assert source.position.x == pytest.approx(8.0, abs=0.01)
    assert source.position.y == pytest.approx(6.0, abs=0.01)


@pytest.mark.anyio
async def test_click_empty_canvas_deselects(page: tuple[ProjectPage, User]) -> None:
    project_page, user = page
    await open_new_project(user)
    project = project_page.project
    assert project is not None
    user.find(marker="fp-mode-add").click()
    canvas_click_world(user, project_page, 5.0, 5.0)
    user.find(marker="fp-mode-select").click()
    assert project_page.floorplan.selected_source is not None

    transform = project_page.floorplan.transform
    assert transform is not None
    empty_px = transform.to_px(19.0, 14.0)  # inside the canvas, far from the source
    canvas_mouse(user, "mousedown", *empty_px)
    canvas_mouse(user, "mouseup", *empty_px)
    assert project_page.floorplan.selected_source is None


# ---------------------------------------------------------------------------
# numeric rows <-> canvas sync and selection
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_typing_in_row_moves_marker(page: tuple[ProjectPage, User]) -> None:
    project_page, user = page
    await open_new_project(user)
    project = project_page.project
    assert project is not None
    user.find(marker="fp-mode-add").click()
    canvas_click_world(user, project_page, 5.0, 5.0)

    set_value(user.find(marker="fp-x-0"), 12.5)
    set_value(user.find(marker="fp-y-0"), 7.25)
    set_value(user.find(marker="fp-yaw-0"), 45.0)

    source = project.variants[0].sources[0]
    assert source.position.x == 12.5
    assert source.position.y == 7.25
    assert source.aim.yaw_deg == 45.0
    assert project_page.floorplan.selected_source is source
    # the canvas overlay moved the marker to the typed position
    transform = project_page.floorplan.transform
    assert transform is not None
    px, _ = transform.to_px(12.5, 7.25)
    assert f"{px:.1f}" in find_one(user, "fp-canvas").content


@pytest.mark.anyio
async def test_selection_synced_between_canvas_and_rows(page: tuple[ProjectPage, User]) -> None:
    project_page, user = page
    await open_new_project(user)
    project = project_page.project
    assert project is not None
    user.find(marker="fp-mode-add").click()
    canvas_click_world(user, project_page, 5.0, 5.0)
    canvas_click_world(user, project_page, 10.0, 10.0)
    user.find(marker="fp-mode-select").click()
    first, second = project.variants[0].sources

    transform = project_page.floorplan.transform
    assert transform is not None
    # canvas -> rows: mousedown on the second marker selects it and highlights its row
    second_px = transform.to_px(second.position.x, second.position.y)
    canvas_mouse(user, "mousedown", *second_px)
    canvas_mouse(user, "mouseup", *second_px)
    assert project_page.floorplan.selected_source is second
    assert find_one(user, "fp-name-1").style["color"] == COLOR_SOURCE_SELECTED

    # rows -> canvas: clicking the first row's name selects it and re-renders the overlay
    user.find(marker="fp-name-0").click()
    assert project_page.floorplan.selected_source is first
    assert find_one(user, "fp-name-0").style["color"] == COLOR_SOURCE_SELECTED
    assert COLOR_SOURCE_SELECTED in find_one(user, "fp-canvas").content


@pytest.mark.anyio
async def test_delete_source_per_row(page: tuple[ProjectPage, User]) -> None:
    project_page, user = page
    await open_new_project(user)
    project = project_page.project
    assert project is not None
    user.find(marker="fp-mode-add").click()
    canvas_click_world(user, project_page, 5.0, 5.0)
    canvas_click_world(user, project_page, 10.0, 10.0)
    assert len(project.variants[0].sources) == 2

    user.find(marker="fp-delete-0").click()
    remaining = project.variants[0].sources
    assert [s.name for s in remaining] == ["Source 2"]
    await user.should_not_see(marker="fp-x-1")  # only one row left
    assert find_one(user, "fp-x-0").value == pytest.approx(10.0, abs=0.01)


# ---------------------------------------------------------------------------
# zero-Variant regression (review finding: build() crashed on variants[0])
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_form_refuses_removing_the_last_variant(page: tuple[ProjectPage, User]) -> None:
    """The zero-Variant state must not arise through the UI (schema needs min 1)."""
    project_page, user = page
    await open_new_project(user)
    project = project_page.project
    assert project is not None
    assert len(project.variants) == 1

    user.find("Remove Variant").click()
    assert any("at least one Variant" in message for message in user.notify.messages)
    assert len(project.variants) == 1
    await user.should_see("Floor-plan editor")  # page and editor still render

    # with two Variants, removal works down to one
    user.find("Add Variant").click()
    await user.should_see("Variant 2")
    user.find("Remove Variant").click()
    assert len(project.variants) == 1
    await user.should_see("Floor-plan editor")


@pytest.mark.anyio
async def test_editor_renders_empty_state_for_project_without_variants(
    page: tuple[ProjectPage, User],
) -> None:
    """build() must not crash on project.variants[0] (IndexError, swallowed by NiceGUI).

    The form now refuses to create this state, but a hand-edited file or direct
    mutation can still reach it; the editor must degrade to a clear empty state
    and recover when a Variant is added again.
    """
    project_page, user = page
    await open_new_project(user)
    project = project_page.project
    assert project is not None
    client = user.client
    assert client is not None
    with client:  # event-handler context, like a UI action would run in
        project.variants.clear()
        project_page._render_editor()  # no UI path reaches this state anymore
    await user.should_see("No Variant to edit")
    await user.should_see("Floor-plan editor")

    # recovery: adding a Variant through the form brings the editor back
    user.find("Add Variant").click()
    await user.should_see("Variant 1")
    find_one(user, "fp-canvas")


# ---------------------------------------------------------------------------
# outdoor mode (non-destructive per ticket 02)
# ---------------------------------------------------------------------------


@pytest.mark.anyio
@pytest.mark.integration
async def test_editor_outdoor_toggle_preserves_geometry_and_save_is_refused(
    page: tuple[ProjectPage, User], tmp_path: Path
) -> None:
    project_page, user = page
    await open_new_project(user)
    project = project_page.project
    assert project is not None

    user.find(marker="fp-outdoor").click()
    assert project.venue.outdoor is True
    assert len(project.venue.polygon) == 4  # indoor design preserved in memory
    assert project.venue.height_m == 6.0
    assert not find_one(user, "fp-mode-draw-venue").enabled  # nothing to draw outdoors
    assert COLOR_VENUE not in find_one(user, "fp-canvas").content  # polygon hidden on canvas

    # saving outdoors with the preserved indoor design is refused, nothing written
    user.find(marker="toolbar-save").click()
    await user.should_see("Save Project As")
    set_value(user.find(marker="file-dialog-path"), str(tmp_path))
    user.find(marker="file-dialog-go").click()
    set_value(user.find(marker="file-dialog-name"), "outdoor.json")
    user.find(marker="file-dialog-confirm").click()
    assert any("outdoor Venue" in message for message in user.notify.messages)
    assert not (tmp_path / "outdoor.json").exists()

    # back indoors: the preserved polygon saves fine
    user.find(marker="fp-outdoor").click()
    assert project.venue.outdoor is False
    user.find(marker="toolbar-save").click()
    await user.should_see("Save Project As")
    set_value(user.find(marker="file-dialog-path"), str(tmp_path))
    user.find(marker="file-dialog-go").click()
    set_value(user.find(marker="file-dialog-name"), "indoor.json")
    user.find(marker="file-dialog-confirm").click()
    saved = load_project(tmp_path / "indoor.json")
    assert saved.venue.outdoor is False
    assert len(saved.venue.polygon) == 4
    assert saved.venue.height_m == 6.0


# ---------------------------------------------------------------------------
# coexistence with the form-based editing
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_form_add_source_appears_in_editor(page: tuple[ProjectPage, User]) -> None:
    project_page, user = page
    await open_new_project(user)
    user.find("Add Source").click()  # the form's button, not the editor's Place Source mode
    await user.should_see("Source 1")
    find_one(user, "fp-name-0")  # editor row appeared
    assert len(project_page.project.variants[0].sources) == 1  # type: ignore[union-attr]
    assert "Source 1" in find_one(user, "fp-canvas").content  # marker drawn on canvas


@pytest.mark.anyio
async def test_form_outdoor_checkbox_updates_editor_canvas(page: tuple[ProjectPage, User]) -> None:
    project_page, user = page
    await open_new_project(user)
    assert COLOR_VENUE in find_one(user, "fp-canvas").content
    user.find("Outdoor venue").click()  # the form's checkbox
    await user.should_see("Clear polygon and height")  # form shows the ticket-02 hint
    assert COLOR_VENUE not in find_one(user, "fp-canvas").content  # editor followed
    assert project_page.project.venue.outdoor is True  # type: ignore[union-attr]


@pytest.mark.anyio
async def test_editor_variant_switch_targets_other_variant(page: tuple[ProjectPage, User]) -> None:
    project_page, user = page
    await open_new_project(user)
    project = project_page.project
    assert project is not None
    await user.should_not_see(marker="fp-variant")  # no editor-owned dropdown anymore
    user.find("Add Variant").click()  # form button -> "Variant 2"
    await user.should_see("Variant 2")

    # NiceGUI's user simulation cannot replay a select's browser event (it maps
    # internal option indices), so set the value directly; this fires the same
    # server-side change handlers as a browser selection. The selector is the
    # page's single Variant selection (review fix: no editor-owned duplicate).
    find_one(user, "page-variant").value = "Variant 2"
    user.find(marker="fp-mode-add").click()
    canvas_click_world(user, project_page, 4.0, 4.0)

    assert len(project.variants[0].sources) == 0
    assert len(project.variants[1].sources) == 1
    assert project.variants[1].sources[0].position.x == pytest.approx(4.0, abs=0.01)


# ---------------------------------------------------------------------------
# persistence round trip (end-to-end workflow)
# ---------------------------------------------------------------------------


@pytest.mark.anyio
@pytest.mark.integration
async def test_edits_survive_save_and_reopen(
    page: tuple[ProjectPage, User], tmp_path: Path
) -> None:
    project_page, user = page
    await open_new_project(user)
    project = project_page.project
    assert project is not None

    # draw a Venue polygon
    user.find(marker="fp-mode-draw-venue").click()
    vertices = [(1.0, 1.0), (19.0, 1.0), (19.0, 14.0), (1.0, 14.0)]
    for x, y in vertices:
        canvas_click_world(user, project_page, x, y)
    user.find(marker="fp-close-polygon").click()

    # place a Source, drag it, aim it, then dial in the yaw numerically
    user.find(marker="fp-mode-add").click()
    canvas_click_world(user, project_page, 5.0, 5.0)
    user.find(marker="fp-mode-select").click()
    transform = project_page.floorplan.transform
    assert transform is not None
    source = project.variants[0].sources[0]
    start_px = transform.to_px(source.position.x, source.position.y)
    target_px = transform.to_px(8.0, 6.0)
    canvas_mouse(user, "mousedown", *start_px)
    canvas_mouse(user, "mousemove", *target_px, buttons=1)
    canvas_mouse(user, "mouseup", *target_px)
    set_value(user.find(marker="fp-yaw-0"), 45.0)

    # save
    user.find(marker="toolbar-save").click()
    await user.should_see("Save Project As")
    set_value(user.find(marker="file-dialog-path"), str(tmp_path))
    user.find(marker="file-dialog-go").click()
    set_value(user.find(marker="file-dialog-name"), "editor.json")
    user.find(marker="file-dialog-confirm").click()
    path = tmp_path / "editor.json"
    assert path.exists()

    saved = load_project(path)
    assert [(p.x, p.y) for p in saved.venue.polygon] == vertices
    saved_source = saved.variants[0].sources[0]
    assert saved_source.position.x == pytest.approx(8.0, abs=0.01)
    assert saved_source.position.y == pytest.approx(6.0, abs=0.01)
    assert saved_source.aim.yaw_deg == 45.0
    assert saved_source.model == "TestBox"

    # reopen through the Open dialog: everything is back, rows included
    user.find("New Project").click()
    user.find("Open Project…").click()
    await user.should_see("Open Project")
    set_value(user.find(marker="file-dialog-path"), str(tmp_path))
    user.find(marker="file-dialog-go").click()
    user.find(marker="file-dialog-entry", content="editor.json").click()
    await user.should_see("Floor-plan editor")

    reopened = project_page.project
    assert reopened is not None
    assert [(p.x, p.y) for p in reopened.venue.polygon] == vertices
    assert find_one(user, "fp-x-0").value == pytest.approx(8.0, abs=0.01)
    assert find_one(user, "fp-y-0").value == pytest.approx(6.0, abs=0.01)
    assert find_one(user, "fp-yaw-0").value == 45.0
