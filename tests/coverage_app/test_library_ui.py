"""UI tests for the Preset library card (ticket 11) via nicegui.testing.User.

Drives the real page (coverage_app.main.ProjectPage) in NiceGUI's user
simulation: the Model list, the create/edit/duplicate/delete flows through
the Model dialog, delete/rename safety against the open Project, and edit
propagation to a Run. Value edits go through the same 'update:<value-prop>'
events the browser sends.

End-to-end workflow tests are marked @pytest.mark.integration per AGENTS.md.
"""

import json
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

from coverage_app.main import ProjectPage
from coverage_app.models import load_model


@pytest.fixture
async def page(tmp_path: Path) -> AsyncGenerator[tuple[ProjectPage, User, Path]]:
    presets = tmp_path / "presets"
    presets.mkdir()
    write_seed_model(presets)
    project_page = ProjectPage(presets)
    async with user_simulation(root=project_page.build) as user:
        yield project_page, user, presets


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_library_card_lists_models(page: tuple[ProjectPage, User, Path]) -> None:
    _, user, _ = page
    await user.open("/")
    await user.should_see("Preset library")
    await user.should_see("TestBox")
    find_one(user, "library-model-0")
    find_one(user, "library-model-name-0")
    find_one(user, "library-edit-0")
    find_one(user, "library-duplicate-0")
    find_one(user, "library-delete-0")
    find_one(user, "library-new")


# ---------------------------------------------------------------------------
# Create
# ---------------------------------------------------------------------------


@pytest.mark.anyio
@pytest.mark.integration
async def test_create_model_through_the_ui(page: tuple[ProjectPage, User, Path]) -> None:
    _, user, presets = page
    await user.open("/")
    user.find(marker="library-new").click()
    assert find_one(user, "model-dialog-title").text == "New Model"
    set_value(user.find(marker="model-dialog-name"), "NewBox")
    set_value(user.find(marker="model-dialog-sensitivity_db"), 101.0)
    user.find(marker="model-dialog-save").click()

    path = presets / "NewBox.json"
    assert path.exists(), "Model file was not written"
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["format_version"] == 1  # new files carry format_version
    assert data["name"] == "NewBox"
    assert data["sensitivity_db"] == 101.0
    await user.should_see("NewBox")  # the list follows the new Model
    assert any("Created Model 'NewBox'" in m for m in user.notify.messages)


@pytest.mark.anyio
@pytest.mark.integration
async def test_create_with_duplicate_name_is_refused(
    page: tuple[ProjectPage, User, Path],
) -> None:
    """Unique-name enforcement through the UI: the dialog stays open on failure."""
    _, user, presets = page
    await user.open("/")
    user.find(marker="library-new").click()
    assert find_one(user, "model-dialog-title").text == "New Model"
    set_value(user.find(marker="model-dialog-name"), "TestBox")
    user.find(marker="model-dialog-save").click()

    assert any("already exists" in m for m in user.notify.messages)
    assert sorted(p.name for p in presets.glob("*.json")) == ["TestBox.json"]
    # the dialog is still open so the name can be fixed
    assert find_one(user, "model-dialog-title").text == "New Model"
    user.find(marker="model-dialog-cancel").click()


@pytest.mark.anyio
@pytest.mark.integration
async def test_create_with_invalid_value_shows_error_and_writes_nothing(
    page: tuple[ProjectPage, User, Path],
) -> None:
    _, user, presets = page
    await user.open("/")
    user.find(marker="library-new").click()
    set_value(user.find(marker="model-dialog-name"), "BadBox")
    set_value(user.find(marker="model-dialog-power_w"), 0.0)  # schema: power_w > 0
    user.find(marker="model-dialog-save").click()

    assert any("power_w" in m for m in user.notify.messages)
    assert not (presets / "BadBox.json").exists()
    user.find(marker="model-dialog-cancel").click()


# ---------------------------------------------------------------------------
# Edit
# ---------------------------------------------------------------------------


@pytest.mark.anyio
@pytest.mark.integration
async def test_edit_model_through_the_ui(page: tuple[ProjectPage, User, Path]) -> None:
    _, user, presets = page
    await user.open("/")
    user.find(marker="library-edit-0").click()
    assert find_one(user, "model-dialog-title").text == "Edit Model 'TestBox'"
    set_value(user.find(marker="model-dialog-sensitivity_db"), 104.0)
    set_value(user.find(marker="model-dialog-band_max_spl_db"), "63:120, 125:125")
    user.find(marker="model-dialog-save").click()

    model = load_model(presets / "TestBox.json")
    assert model.sensitivity_db == 104.0
    assert model.band_max_spl_db == {"63": 120.0, "125": 125.0}
    assert any("Saved Model 'TestBox'" in m for m in user.notify.messages)


@pytest.mark.anyio
@pytest.mark.integration
async def test_rename_unreferenced_model_moves_the_file(
    page: tuple[ProjectPage, User, Path],
) -> None:
    _, user, presets = page
    await user.open("/")
    user.find(marker="library-edit-0").click()
    assert find_one(user, "model-dialog-title").text == "Edit Model 'TestBox'"
    set_value(user.find(marker="model-dialog-name"), "TestBox II")
    user.find(marker="model-dialog-save").click()

    assert not (presets / "TestBox.json").exists()
    assert load_model(presets / "TestBox II.json").name == "TestBox II"
    await user.should_see("TestBox II")


@pytest.mark.anyio
@pytest.mark.integration
async def test_rename_referenced_model_is_blocked(
    page: tuple[ProjectPage, User, Path],
) -> None:
    """Rename safety mirrors delete safety: blocked while the open Project references it."""
    project_page, user, presets = page
    await open_new_project_with_source(user, project_page)
    user.find(marker="library-edit-0").click()
    assert find_one(user, "model-dialog-title").text == "Edit Model 'TestBox'"
    set_value(user.find(marker="model-dialog-name"), "Renamed")
    user.find(marker="model-dialog-save").click()

    assert any("Cannot rename Model 'TestBox'" in m for m in user.notify.messages)
    assert load_model(presets / "TestBox.json").name == "TestBox"  # file untouched
    user.find(marker="model-dialog-cancel").click()


# ---------------------------------------------------------------------------
# Duplicate
# ---------------------------------------------------------------------------


@pytest.mark.anyio
@pytest.mark.integration
async def test_duplicate_model_through_the_ui(page: tuple[ProjectPage, User, Path]) -> None:
    _, user, presets = page
    await user.open("/")
    user.find(marker="library-duplicate-0").click()
    assert any("Duplicated Model 'TestBox' as 'TestBox copy'" in m for m in user.notify.messages)
    assert (presets / "TestBox copy.json").exists()

    # row order follows the sorted file names: "TestBox copy.json" sorts
    # before "TestBox.json", so TestBox is row 1 now
    user.find(marker="library-duplicate-1").click()
    assert any("Duplicated Model 'TestBox' as 'TestBox copy 2'" in m for m in user.notify.messages)
    assert sorted(p.name for p in presets.glob("*.json")) == [
        "TestBox copy 2.json",
        "TestBox copy.json",
        "TestBox.json",
    ]


# ---------------------------------------------------------------------------
# Delete
# ---------------------------------------------------------------------------


@pytest.mark.anyio
@pytest.mark.integration
async def test_delete_unreferenced_model_through_the_ui(
    page: tuple[ProjectPage, User, Path],
) -> None:
    _, user, presets = page
    await user.open("/")

    # cancel leaves the file untouched
    user.find(marker="library-delete-0").click()
    await user.should_see("Delete Model 'TestBox'?")
    user.find(marker="library-delete-cancel").click()
    assert (presets / "TestBox.json").exists()

    user.find(marker="library-delete-0").click()
    await user.should_see("Delete Model 'TestBox'?")
    user.find(marker="library-delete-confirm").click()
    assert not (presets / "TestBox.json").exists()
    assert any("Deleted Model 'TestBox'" in m for m in user.notify.messages)
    # the list re-rendered empty (the notification still mentions the name)
    await user.should_not_see(marker="library-model-0")


@pytest.mark.anyio
@pytest.mark.integration
async def test_delete_referenced_model_is_blocked(
    page: tuple[ProjectPage, User, Path],
) -> None:
    """Delete safety: a Model the open Project references cannot be deleted."""
    project_page, user, presets = page
    await open_new_project_with_source(user, project_page)
    # the new Project's Source references TestBox (the first library Model)
    user.find(marker="library-delete-0").click()

    assert any("Cannot delete Model 'TestBox'" in m for m in user.notify.messages)
    assert (presets / "TestBox.json").exists()  # file untouched
    await user.should_not_see("Delete Model 'TestBox'?")  # no confirm dialog opened


# ---------------------------------------------------------------------------
# Edit propagation to a Run (ticket 11 acceptance criterion)
# ---------------------------------------------------------------------------


@pytest.mark.anyio
@pytest.mark.integration
async def test_model_edit_propagates_to_the_run(page: tuple[ProjectPage, User, Path]) -> None:
    """Edit a Model through the UI; the automatic re-Run reflects the new values.

    The save reloads the library from disk and re-runs the selected Variant,
    so the displayed Result shifts by exactly the sensitivity edit (+6 dB).
    """
    project_page, user, presets = page
    await open_new_project_with_source(user, project_page)
    before = project_page.result
    assert before is not None
    min_before = before.metrics["min_db"]

    user.find(marker="library-edit-0").click()
    assert find_one(user, "model-dialog-title").text == "Edit Model 'TestBox'"
    set_value(user.find(marker="model-dialog-sensitivity_db"), 104.0)  # +6 dB
    user.find(marker="model-dialog-save").click()

    await wait_until(
        lambda: (
            project_page.result is not None
            and abs(project_page.result.metrics["min_db"] - (min_before + 6.0)) < 1e-6
        )
    )
    assert load_model(presets / "TestBox.json").sensitivity_db == 104.0
