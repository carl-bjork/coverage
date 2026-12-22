"""UI tests for run records (ticket 06) via nicegui.testing.User.

Drives the real page (coverage_app.main.ProjectPage) in NiceGUI's user
simulation: the Simulate button writes a run record to results/ next to the
saved Project file and the Run card lists it with its full Metric catalog;
automatic re-simulations after an edit write nothing new; an unsaved Project
runs ephemerally, notifies, and writes nothing; the Project-scoped record
list stays visible when no Variant is selected (review fix).

End-to-end workflow tests are marked @pytest.mark.integration per AGENTS.md.
All disk assertions use tmp_path. Shared user-simulation drives live in
helpers.py.
"""

from collections.abc import AsyncGenerator
from pathlib import Path

import pytest
from helpers import (  # noqa: F401  (anyio_backend is a pytest fixture)
    anyio_backend,
    find_one,
    open_new_project_with_source,
    set_value,
    snapshot_tree,
    wait_until,
    write_seed_model,
)
from nicegui.testing.user import User
from nicegui.testing.user_simulation import user_simulation

from coverage_app.main import ProjectPage
from coverage_app.records import CATALOG_METRIC_KEYS, list_run_records, results_dir


@pytest.fixture
async def page(tmp_path: Path) -> AsyncGenerator[tuple[ProjectPage, User]]:
    presets = tmp_path / "presets"
    presets.mkdir()
    write_seed_model(presets)
    project_page = ProjectPage(presets)
    async with user_simulation(root=project_page.build) as user:
        yield project_page, user


async def save_project_as(user: User, directory: Path, name: str = "hall.json") -> Path:
    """Save through the Save As dialog, like test_main.py's round-trip test."""
    user.find(marker="toolbar-save").click()
    await user.should_see("Save Project As")
    set_value(user.find(marker="file-dialog-path"), str(directory))
    user.find(marker="file-dialog-go").click()
    set_value(user.find(marker="file-dialog-name"), name)
    user.find(marker="file-dialog-confirm").click()
    path = directory / name
    assert path.exists(), "project file was not written"
    return path


def test_index_metric_keys_match_the_ui_metric_catalog() -> None:
    """records.CATALOG_METRIC_KEYS (index.json storage contract) and
    ProjectPage.AUDIENCE_METRICS (presentation) must not drift apart."""
    assert list(CATALOG_METRIC_KEYS) == [key for _, key, _ in ProjectPage.AUDIENCE_METRICS]


# ---------------------------------------------------------------------------
# Workflows (integration)
# ---------------------------------------------------------------------------


@pytest.mark.anyio
@pytest.mark.integration
async def test_simulate_on_saved_project_writes_record_and_lists_it(
    page: tuple[ProjectPage, User], tmp_path: Path
) -> None:
    project_page, user = page
    await open_new_project_with_source(user, project_page)
    path = await save_project_as(user, tmp_path)

    # after saving, the Run card's record list is live but still empty
    await user.should_see(marker="run-records-empty")

    user.find(marker="run-simulate").click()
    await wait_until(lambda: any("Run record saved" in m for m in user.notify.messages))

    # the run record exists on disk next to the Project file, with all artifacts
    out_root = results_dir(path)
    assert out_root == tmp_path / "results" / "hall"
    run_dirs = [p for p in out_root.iterdir() if p.is_dir()]
    assert len(run_dirs) == 1
    for name in ("inputs.json", "metrics.json", "metrics.csv", "coverage.csv", "coverage.png"):
        assert (run_dirs[0] / name).is_file(), f"missing artifact {name}"

    # the UI lists the record with its full Metric catalog (review fix: all 8
    # Audience metrics of spec ticket 08, not a headline subset)
    await user.should_see(marker="run-record-0")
    assert find_one(user, "run-record-variant-0").text == "Variant A"
    result = project_page.result
    assert result is not None
    for label, key, fmt in ProjectPage.AUDIENCE_METRICS:
        value = result.metrics[key]
        expected = "n/a" if value is None else fmt.format(value)
        assert find_one(user, f"run-record-metric-{key}-0").text == f"{label}: {expected}"

    # the index agrees with what the UI shows
    records = list_run_records(path)
    assert len(records) == 1
    assert records[0].dir_name == run_dirs[0].name
    assert records[0].variant_name == "Variant A"
    assert set(records[0].metrics) == set(CATALOG_METRIC_KEYS)
    assert records[0].metrics["avg_db"] == pytest.approx(result.metrics["avg_db"])


@pytest.mark.anyio
@pytest.mark.integration
async def test_auto_resim_after_edit_writes_nothing_new(
    page: tuple[ProjectPage, User], tmp_path: Path
) -> None:
    project_page, user = page
    await open_new_project_with_source(user, project_page)
    path = await save_project_as(user, tmp_path)
    user.find(marker="run-simulate").click()
    await wait_until(lambda: any("Run record saved" in m for m in user.notify.messages))
    assert len(list_run_records(path)) == 1

    tree_before = snapshot_tree(tmp_path)
    result_before = project_page.result
    assert result_before is not None

    # an automatic re-simulation (form edit) produces a fresh ephemeral Result
    set_value(user.find("Drive power"), 250.0)
    await wait_until(
        lambda: (
            project_page.result is not None
            and project_page.result is not result_before
            and project_page.result.drive_power_w == 250.0
        )
    )

    # zero disk writes: the tree is unchanged and the list still shows one record
    assert snapshot_tree(tmp_path) == tree_before
    assert len(list_run_records(path)) == 1
    await user.should_see(marker="run-record-0")
    await user.should_not_see(marker="run-record-1")


@pytest.mark.anyio
@pytest.mark.integration
async def test_simulate_on_unsaved_project_notifies_and_writes_nothing(
    page: tuple[ProjectPage, User], tmp_path: Path
) -> None:
    project_page, user = page
    await open_new_project_with_source(user, project_page)
    await user.should_see(marker="run-records-hint")

    tree_before = snapshot_tree(tmp_path)
    result_before = project_page.result
    assert result_before is not None

    user.find(marker="run-simulate").click()
    await wait_until(lambda: any("unsaved" in m for m in user.notify.messages))

    # the fresh Run still executes and displays as an ephemeral Result ...
    await wait_until(
        lambda: project_page.result is not None and project_page.result is not result_before
    )
    # ... but no run record is written anywhere
    assert snapshot_tree(tmp_path) == tree_before
    assert not (tmp_path / "results").exists()
    await user.should_see(marker="run-records-hint")


@pytest.mark.anyio
@pytest.mark.integration
async def test_run_record_list_stays_visible_when_no_variant_is_selected(
    page: tuple[ProjectPage, User], tmp_path: Path
) -> None:
    """Regression (review fix): the run-record list is Project-scoped — it must
    render even when no Variant is selected. _render_run used to early-return
    at the Variant check before rendering the list.

    The no-Variant state is defensive (the Project schema always has at least
    one Variant, so normal edits cannot reach it), so the test sets it
    directly and re-renders the Run card.
    """
    project_page, user = page
    await open_new_project_with_source(user, project_page)
    path = await save_project_as(user, tmp_path)
    user.find(marker="run-simulate").click()
    await wait_until(lambda: any("Run record saved" in m for m in user.notify.messages))
    await user.should_see(marker="run-record-0")

    project_page._canvas_variant = None  # pylint: disable=protected-access
    project_page._render_run()  # pylint: disable=protected-access

    await user.should_see("No Variant selected.")
    await user.should_see(marker="run-record-0")
    assert find_one(user, "run-record-variant-0").text == "Variant A"
    assert len(list_run_records(path)) == 1
