"""UI tests for the explicit auto-aim action (ticket 09).

Drives the real page (coverage_app.main.ProjectPage) in NiceGUI's user
simulation: the per-Source Auto-aim button in the floor-plan editor rows, the
solved Aim showing up in the editor rows + form + fresh Run, persistence
across save/reopen, and the invariant that manual aim edits afterwards are
never overwritten by re-simulations (Runs never re-solve, spec ticket 12).

End-to-end workflow tests are marked @pytest.mark.integration per AGENTS.md.
"""

from collections.abc import AsyncGenerator
from pathlib import Path

import pytest
from helpers import (  # noqa: F401  (anyio_backend is a pytest fixture)
    anyio_backend,
    find_one,
    open_new_project_with_source,
    set_value,
    wait_until,
    write_seed_model,
)
from nicegui.testing.user import User
from nicegui.testing.user_simulation import user_simulation

import coverage_app.main as main_module
import engine
from coverage_app.main import ProjectPage
from coverage_app.project import load_project


@pytest.fixture
async def page(tmp_path: Path) -> AsyncGenerator[tuple[ProjectPage, User]]:
    presets = tmp_path / "presets"
    presets.mkdir()
    write_seed_model(presets)
    project_page = ProjectPage(presets)
    async with user_simulation(root=project_page.build) as user:
        yield project_page, user


def _first_source(project_page: ProjectPage):  # type: ignore[no-untyped-def]
    project = project_page.project
    assert project is not None
    return project.variants[0].sources[0]


async def _aim_at_audience_centre(user: User, project_page: ProjectPage) -> None:
    """Set the first Source's yaw toward the Audience centre (36.87 deg from
    the default corner position) and wait for the re-Run to settle."""
    result_before = project_page.result
    set_value(user.find(marker="fp-yaw-0"), 36.87)
    await wait_until(
        lambda: project_page.result is not None and project_page.result is not result_before
    )


@pytest.mark.anyio
@pytest.mark.integration
async def test_auto_aim_button_solves_and_updates_editor_form_and_run(
    page: tuple[ProjectPage, User],
) -> None:
    project_page, user = page
    await open_new_project_with_source(user, project_page)
    source = _first_source(project_page)
    assert source.aim.pitch_deg == pytest.approx(0.0)
    await _aim_at_audience_centre(user, project_page)
    result_before = project_page.result
    assert result_before is not None
    min_db_before = result_before.metrics["min_db"]

    user.find(marker="fp-auto-aim-0").click()

    # the explicit action solves the pitch and writes it into the Source
    await wait_until(lambda: source.aim.pitch_deg != 0.0)
    solved = source.aim.pitch_deg
    assert solved > 0.0
    assert source.aim.yaw_deg == pytest.approx(36.87)  # the sweep solves pitch only
    assert any("Auto-aim solved" in m for m in user.notify.messages)

    # the commit triggers a fresh Run that reflects the solved Aim
    await wait_until(
        lambda: project_page.result is not None and project_page.result is not result_before
    )
    result = project_page.result
    assert result is not None
    assert result.source_stats[0]["pitch_deg"] == pytest.approx(solved)
    assert result.metrics["min_db"] > min_db_before  # the solve improved the objective

    # the editor row and the form show the solved pitch
    assert find_one(user, "fp-pitch-0").value == pytest.approx(solved)
    assert find_one(user, "form-source-pitch-0").value == pytest.approx(solved)


@pytest.mark.anyio
@pytest.mark.integration
async def test_editor_pitch_row_edit_commits_and_resimulates(
    page: tuple[ProjectPage, User],
) -> None:
    """The new pitch row input writes into the Source and re-runs (rows -> model)."""
    project_page, user = page
    await open_new_project_with_source(user, project_page)
    source = _first_source(project_page)
    result_before = project_page.result

    set_value(user.find(marker="fp-pitch-0"), 12.0)

    await wait_until(
        lambda: project_page.result is not None and project_page.result is not result_before
    )
    assert source.aim.pitch_deg == pytest.approx(12.0)
    assert project_page.result is not None
    assert project_page.result.source_stats[0]["pitch_deg"] == pytest.approx(12.0)
    # the form follows the editor commit
    assert find_one(user, "form-source-pitch-0").value == pytest.approx(12.0)


@pytest.mark.anyio
@pytest.mark.integration
async def test_solved_aim_persists_across_save_and_reopen(
    page: tuple[ProjectPage, User], tmp_path: Path
) -> None:
    project_page, user = page
    await open_new_project_with_source(user, project_page)
    source = _first_source(project_page)
    await _aim_at_audience_centre(user, project_page)

    user.find(marker="fp-auto-aim-0").click()
    await wait_until(lambda: source.aim.pitch_deg != 0.0)
    solved = source.aim.pitch_deg

    # Save (no path yet) -> Save As dialog -> tmp_path/hall.json
    user.find(marker="toolbar-save").click()
    await user.should_see("Save Project As")
    set_value(user.find(marker="file-dialog-path"), str(tmp_path))
    user.find(marker="file-dialog-go").click()
    set_value(user.find(marker="file-dialog-name"), "hall.json")
    user.find(marker="file-dialog-confirm").click()
    path = tmp_path / "hall.json"
    assert path.exists(), "project file was not written"

    # the solved Aim is in the Project file
    saved = load_project(path)
    assert saved.variants[0].sources[0].aim.pitch_deg == pytest.approx(solved)

    # Reopen through the Open dialog: the solved Aim is on the Source again
    user.find("New Project").click()
    user.find("Open Project…").click()
    await user.should_see("Open Project")
    set_value(user.find(marker="file-dialog-path"), str(tmp_path))
    user.find(marker="file-dialog-go").click()
    user.find(marker="file-dialog-entry", content="hall.json").click()
    await wait_until(
        lambda: (
            project_page.project is not None and len(project_page.project.variants[0].sources) == 1
        )
    )
    reopened = _first_source(project_page)
    assert reopened.aim.pitch_deg == pytest.approx(solved)
    assert reopened.aim.yaw_deg == pytest.approx(36.87)
    assert find_one(user, "fp-pitch-0").value == pytest.approx(solved)
    assert find_one(user, "form-source-pitch-0").value == pytest.approx(solved)


@pytest.mark.anyio
@pytest.mark.integration
async def test_manual_aim_edit_after_auto_aim_is_never_overwritten(
    page: tuple[ProjectPage, User], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Runs never re-solve: after the explicit solve, manual aim edits survive
    every automatic re-simulation (spec ticket 12 invariant)."""
    project_page, user = page
    await open_new_project_with_source(user, project_page)
    source = _first_source(project_page)
    await _aim_at_audience_centre(user, project_page)

    user.find(marker="fp-auto-aim-0").click()
    await wait_until(lambda: source.aim.pitch_deg != 0.0)

    # from here on, any sweep call would be a Run re-solving auto-aim
    def fail_sweep(*args: object, **kwargs: object) -> None:
        raise AssertionError("a Run re-solved auto-aim")

    monkeypatch.setattr(engine, "auto_aim_sweep", fail_sweep)

    # manual pitch edit in the form -> the re-Run keeps the manual Aim
    result_before = project_page.result
    set_value(user.find(marker="form-source-pitch-0"), 5.0)
    await wait_until(
        lambda: project_page.result is not None and project_page.result is not result_before
    )
    assert source.aim.pitch_deg == pytest.approx(5.0)
    assert project_page.result is not None
    assert project_page.result.source_stats[0]["pitch_deg"] == pytest.approx(5.0)

    # another automatic re-simulation (drive power edit) still keeps it
    result_before = project_page.result
    set_value(user.find("Drive power"), 250.0)
    await wait_until(
        lambda: (
            project_page.result is not None
            and project_page.result is not result_before
            and project_page.result.drive_power_w == 250.0
        )
    )
    assert source.aim.pitch_deg == pytest.approx(5.0)
    assert project_page.result is not None
    assert project_page.result.source_stats[0]["pitch_deg"] == pytest.approx(5.0)


@pytest.mark.anyio
@pytest.mark.integration
async def test_auto_aim_failure_notifies_and_keeps_aim(
    page: tuple[ProjectPage, User], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A refused solve notifies and leaves everything untouched (review fix,
    spec ticket 12 item 8): no editor commit, no automatic re-Run of
    unchanged inputs, previous Result kept (identity unchanged)."""
    project_page, user = page
    await open_new_project_with_source(user, project_page)
    source = _first_source(project_page)
    pitch_before = source.aim.pitch_deg

    # put the Variant into band mode (ticket 10: band Runs are supported
    # now; auto-aim still refuses band Variants — the refusal under test)
    set_value(user.find("Frequency bands"), "63, 125")
    await wait_until(
        lambda: project_page.result is not None and project_page.result.freq_hz is not None
    )
    result_before = project_page.result
    assert result_before is not None

    # count Run executions from here on: a failed auto-aim must not re-run
    # (band mode re-runs through run_variant_bands, so count both entry points)
    runs = 0
    real_run_variant = main_module.run_variant
    real_run_variant_bands = main_module.run_variant_bands

    def counting_run_variant(*args, **kwargs):  # type: ignore[no-untyped-def]
        nonlocal runs
        runs += 1
        return real_run_variant(*args, **kwargs)

    def counting_run_variant_bands(*args, **kwargs):  # type: ignore[no-untyped-def]
        nonlocal runs
        runs += 1
        return real_run_variant_bands(*args, **kwargs)

    monkeypatch.setattr(main_module, "run_variant", counting_run_variant)
    monkeypatch.setattr(main_module, "run_variant_bands", counting_run_variant_bands)

    user.find(marker="fp-auto-aim-0").click()

    await wait_until(lambda: any("Auto-aim failed" in m for m in user.notify.messages))
    assert any("band sweeps" in m for m in user.notify.messages)
    assert source.aim.pitch_deg == pytest.approx(pitch_before)
    # no commit, no re-Run of unchanged inputs: the previous Result is kept
    assert runs == 0
    assert project_page.result is result_before


@pytest.mark.anyio
@pytest.mark.integration
async def test_auto_aim_flashes_status_before_the_solve(
    page: tuple[ProjectPage, User], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Spec ticket 12 item 6: the status label reads "Auto-aiming…" (and has
    yielded once so it renders) before the blocking solve starts — the same
    flash mechanism as a Run."""
    project_page, user = page
    await open_new_project_with_source(user, project_page)
    source = _first_source(project_page)
    await _aim_at_audience_centre(user, project_page)

    seen: dict[str, str] = {}
    real_auto_aim_source = main_module.auto_aim_source

    def spy(project, variant, library, src):  # type: ignore[no-untyped-def]
        # the status label must already read "Auto-aiming…" when the solve starts
        seen["status"] = project_page._run_status.text  # pylint: disable=protected-access
        return real_auto_aim_source(project, variant, library, src)

    monkeypatch.setattr(main_module, "auto_aim_source", spy)
    user.find(marker="fp-auto-aim-0").click()

    await wait_until(lambda: "status" in seen)
    assert seen["status"] == "Auto-aiming…"
    await wait_until(lambda: source.aim.pitch_deg != 0.0)
