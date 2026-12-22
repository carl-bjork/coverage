"""UI tests for the first Run — heatmap end-to-end (ticket 04).

Drives the real page (coverage_app.main.ProjectPage) in NiceGUI's user
simulation: the Simulate button, automatic re-simulation on drag release and
numeric edits, the Plotly heatmap, the "Simulating…" flash, and the failure
path (notify + previous Result kept marked stale). Canvas interactions go
through the same 'mouse' events the browser sends to ui.interactive_image;
value edits through 'update:<value-prop>' events.

End-to-end workflow tests are marked @pytest.mark.integration per AGENTS.md.
"""

import asyncio
from collections.abc import AsyncGenerator
from pathlib import Path

import plotly.graph_objects as go
import pytest
from helpers import (  # noqa: F401  (anyio_backend is a pytest fixture)
    anyio_backend,
    canvas_mouse,
    find_one,
    open_new_project_with_source,
    select_option,
    set_value,
    snapshot_tree,
    wait_until,
    write_seed_model,
)
from nicegui.testing.user import User
from nicegui.testing.user_simulation import user_simulation

import coverage_app.main as main_module
from coverage_app.main import ProjectPage


@pytest.fixture
async def page(tmp_path: Path) -> AsyncGenerator[tuple[ProjectPage, User]]:
    presets = tmp_path / "presets"
    presets.mkdir()
    write_seed_model(presets)
    project_page = ProjectPage(presets)
    async with user_simulation(root=project_page.build) as user:
        yield project_page, user


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_run_card_present_without_project(page: tuple[ProjectPage, User]) -> None:
    _, user = page
    await user.open("/")
    await user.should_see("Run")
    await user.should_see("Simulate")
    await user.should_see("No Project open")
    find_one(user, "run-simulate")
    find_one(user, "run-status")


# ---------------------------------------------------------------------------
# Workflows (integration)
# ---------------------------------------------------------------------------


@pytest.mark.anyio
@pytest.mark.integration
async def test_simulate_button_runs_and_shows_heatmap(page: tuple[ProjectPage, User]) -> None:
    project_page, user = page
    await user.open("/")
    user.find("New Project").click()
    await user.should_see("Floor-plan editor")

    # no Sources yet: the manual Run fails and notifies (button handler works)
    user.find(marker="run-simulate").click()
    await wait_until(lambda: any("Run failed" in m for m in user.notify.messages))
    assert any("no Sources" in m for m in user.notify.messages)
    assert project_page.result is None

    # add a Source: the automatic re-Run produces the first ephemeral Result
    user.find("Add Source").click()
    await wait_until(lambda: project_page.result is not None)
    await user.should_see(marker="run-heatmap")
    await user.should_see(marker="run-metrics")

    # the heatmap is a valid Plotly figure using the Project's color range
    result = project_page.result
    assert result is not None
    figure = find_one(user, "run-heatmap").figure
    go.Figure(figure)  # raises if the figure dict is invalid for plotly
    heatmap = figure["data"][0]
    assert heatmap["type"] == "heatmap"
    assert heatmap["zmin"] == 65.0  # Variant default color range
    assert heatmap["zmax"] == 100.0
    assert len(heatmap["z"]) == len(result.ys)
    assert len(heatmap["z"][0]) == len(result.xs)
    metrics_text = find_one(user, "run-metrics").text
    assert "Audience (" in metrics_text

    # the Simulate button executes a fresh Run (manual success path)
    previous = project_page.result
    user.find(marker="run-simulate").click()
    await wait_until(
        lambda: project_page.result is not None and project_page.result is not previous
    )
    await user.should_see("Up to date")


@pytest.mark.anyio
@pytest.mark.integration
async def test_drag_release_resimulates_but_mid_drag_does_not(
    page: tuple[ProjectPage, User], tmp_path: Path
) -> None:
    project_page, user = page
    await open_new_project_with_source(user, project_page)
    result_before = project_page.result
    assert result_before is not None
    tree_before = snapshot_tree(tmp_path)

    transform = project_page.floorplan.transform
    assert transform is not None
    source = project_page.project.variants[0].sources[0]  # type: ignore[union-attr]
    start_px = transform.to_px(source.position.x, source.position.y)
    target_px = transform.to_px(10.0, 7.5)

    canvas_mouse(user, "mousedown", *start_px)
    canvas_mouse(user, "mousemove", *target_px, buttons=1)
    # let the binding refresh loop (0.1 s interval) propagate the mid-drag model
    # change into the form widgets: that must NOT trigger a re-Run
    # (re-simulation is update-on-release)
    await asyncio.sleep(0.25)
    assert project_page.result is result_before

    canvas_mouse(user, "mouseup", *target_px)
    await wait_until(
        lambda: project_page.result is not None and project_page.result is not result_before
    )
    new_result = project_page.result
    assert new_result is not None
    assert source.position.x == pytest.approx(10.0, abs=0.01)
    assert source.position.y == pytest.approx(7.5, abs=0.01)
    assert new_result.metrics["min_db"] != result_before.metrics["min_db"]
    # automatic re-simulations write nothing to disk
    assert snapshot_tree(tmp_path) == tree_before


@pytest.mark.anyio
@pytest.mark.integration
async def test_numeric_edits_resimulate(page: tuple[ProjectPage, User]) -> None:
    project_page, user = page
    await open_new_project_with_source(user, project_page)

    # form settings edit (drive power) -> fresh Result with the new power
    result_before = project_page.result
    set_value(user.find("Drive power"), 250.0)
    await wait_until(
        lambda: (
            project_page.result is not None
            and project_page.result is not result_before
            and project_page.result.drive_power_w == 250.0
        )
    )

    # editor numeric row edit (source x) -> fresh Result at the new position
    result_before = project_page.result
    set_value(user.find(marker="fp-x-0"), 5.0)
    await wait_until(
        lambda: project_page.result is not None and project_page.result is not result_before
    )
    source = project_page.project.variants[0].sources[0]  # type: ignore[union-attr]
    assert source.position.x == pytest.approx(5.0)

    # color range edit re-renders the scale WITHOUT re-running
    result_before = project_page.result
    set_value(user.find("Color min"), 70.0)
    await asyncio.sleep(0.05)
    assert project_page.result is result_before  # no re-Run
    figure = find_one(user, "run-heatmap").figure
    assert figure["data"][0]["zmin"] == 70.0


@pytest.mark.anyio
@pytest.mark.integration
async def test_failing_run_notifies_and_keeps_previous_result_stale(
    page: tuple[ProjectPage, User],
) -> None:
    project_page, user = page
    await open_new_project_with_source(user, project_page)
    result_before = project_page.result
    assert result_before is not None

    # break a Run input: grid step 0 is invalid
    set_value(user.find("Grid step"), 0.0)
    await wait_until(lambda: project_page.result is not None and project_page.result.stale)

    # previous Result kept (same object), marked stale, failure notified + shown
    assert project_page.result is result_before
    assert any("Run failed" in m and "grid step" in m for m in user.notify.messages)
    await user.should_see(marker="run-stale")
    await user.should_see("Run failed")

    # fix the input: the automatic re-Run succeeds and clears the stale state
    set_value(user.find("Grid step"), 0.5)
    await wait_until(
        lambda: (
            project_page.result is not None
            and project_page.result is not result_before
            and not project_page.result.stale
        )
    )
    await user.should_not_see(marker="run-stale")


@pytest.mark.anyio
@pytest.mark.integration
async def test_variant_switch_clears_mismatched_result(page: tuple[ProjectPage, User]) -> None:
    """Switching the page's Variant selector must not leave the old Variant's
    Result displaying as up to date (review fix: re-render the Run card)."""
    project_page, user = page
    await open_new_project_with_source(user, project_page)  # Variant A: Source + Result
    assert project_page.result is not None
    await user.should_see(marker="run-heatmap")
    await user.should_see("Up to date")

    user.find("Add Variant").click()
    await wait_until(lambda: len(find_one(user, "page-variant").options) == 2)
    select_option(user, "page-variant", "Variant 2")

    # the old Variant's Result is invalidated and the Run card re-rendered at once
    assert project_page.result is None
    await user.should_not_see(marker="run-heatmap")
    await user.should_not_see("Up to date")
    await user.should_see("No Result yet")


@pytest.mark.anyio
@pytest.mark.integration
async def test_source_name_edit_syncs_editor_without_resimulating(
    page: tuple[ProjectPage, User],
) -> None:
    """A Source name is not a Run input: the edit syncs the editor but must not
    trigger a re-simulation (review fix)."""
    project_page, user = page
    await open_new_project_with_source(user, project_page)
    result_before = project_page.result
    assert result_before is not None

    set_value(user.find(marker="form-source-name-0"), "Main PA")

    # let any (wrongly) scheduled re-Run execute, then compare
    await asyncio.sleep(0.25)
    assert project_page.result is result_before  # no re-simulation
    source = project_page.project.variants[0].sources[0]  # type: ignore[union-attr]
    assert source.name == "Main PA"
    # the form↔editor sync still works: the canvas label follows the rename
    assert "Main PA" in find_one(user, "fp-canvas").content


@pytest.mark.anyio
@pytest.mark.integration
async def test_simulating_label_is_set_before_the_compute(
    page: tuple[ProjectPage, User], monkeypatch: pytest.MonkeyPatch
) -> None:
    project_page, user = page
    await open_new_project_with_source(user, project_page)

    seen: dict[str, str] = {}
    real_run_variant = main_module.run_variant

    def spy(project, variant, library):  # type: ignore[no-untyped-def]
        # the status label must already read "Simulating…" when the compute starts
        seen["status"] = project_page._run_status.text  # pylint: disable=protected-access
        return real_run_variant(project, variant, library)

    monkeypatch.setattr(main_module, "run_variant", spy)
    user.find(marker="run-simulate").click()
    await wait_until(lambda: "status" in seen)
    assert seen["status"] == "Simulating…"
    await wait_until(lambda: project_page.result is not None)
