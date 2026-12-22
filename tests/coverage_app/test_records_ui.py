"""UI tests for run records (ticket 06) via nicegui.testing.User.

Drives the real page (coverage_app.main.ProjectPage) in NiceGUI's user
simulation: the Simulate button writes a run record to results/ next to the
saved Project file and the Run card lists it with its Metrics; automatic
re-simulations after an edit write nothing new; an unsaved Project runs
ephemerally, notifies, and writes nothing.

End-to-end workflow tests are marked @pytest.mark.integration per AGENTS.md.
All disk assertions use tmp_path.
"""

import asyncio
from collections.abc import AsyncGenerator, Callable
from pathlib import Path
from typing import Any

import pytest
from nicegui.testing.user import User
from nicegui.testing.user_interaction import UserInteraction
from nicegui.testing.user_simulation import user_simulation

from coverage_app.main import ProjectPage
from coverage_app.models import Model, save_model
from coverage_app.records import list_run_records, results_dir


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


async def wait_until(predicate: Callable[[], bool], timeout: float = 5.0) -> None:
    """Poll until the predicate holds (lets scheduled re-Run tasks execute)."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while not predicate():
        if loop.time() > deadline:
            raise AssertionError("condition not met within timeout")
        await asyncio.sleep(0.02)


def _snapshot_tree(root: Path) -> list[str]:
    return sorted(str(p.relative_to(root)) for p in root.rglob("*"))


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


async def open_new_project_with_source(user: User, page: ProjectPage) -> None:
    """New Project + one Source (default position inside the Venue) + first auto re-Run."""
    await user.open("/")
    user.find("New Project").click()
    await user.should_see("Floor-plan editor")
    user.find("Add Source").click()
    await wait_until(lambda: page.result is not None)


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
    for name in ("inputs.json", "metrics.json", "coverage.csv", "coverage.png"):
        assert (run_dirs[0] / name).is_file(), f"missing artifact {name}"

    # the UI lists the record with its Metrics
    await user.should_see(marker="run-record-0")
    assert find_one(user, "run-record-variant-0").text == "Variant A"
    metrics_text = find_one(user, "run-record-metrics-0").text
    result = project_page.result
    assert result is not None
    assert f"min {result.metrics['min_db']:.1f}" in metrics_text
    assert f"avg {result.metrics['avg_db']:.1f}" in metrics_text
    assert f"max {result.metrics['max_db']:.1f}" in metrics_text
    assert f"coverage {result.metrics['coverage_pct']:.1f}%" in metrics_text

    # the index agrees with what the UI shows
    records = list_run_records(path)
    assert len(records) == 1
    assert records[0].dir_name == run_dirs[0].name
    assert records[0].variant_name == "Variant A"
    assert records[0].metrics["min_db"] == pytest.approx(result.metrics["min_db"])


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

    tree_before = _snapshot_tree(tmp_path)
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
    assert _snapshot_tree(tmp_path) == tree_before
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

    tree_before = _snapshot_tree(tmp_path)
    result_before = project_page.result
    assert result_before is not None

    user.find(marker="run-simulate").click()
    await wait_until(lambda: any("unsaved" in m for m in user.notify.messages))

    # the fresh Run still executes and displays as an ephemeral Result ...
    await wait_until(
        lambda: project_page.result is not None and project_page.result is not result_before
    )
    # ... but no run record is written anywhere
    assert _snapshot_tree(tmp_path) == tree_before
    assert not (tmp_path / "results").exists()
    await user.should_see(marker="run-records-hint")
