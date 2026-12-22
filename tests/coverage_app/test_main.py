"""UI smoke tests for the Coverage app (ticket 02) via nicegui.testing.User.

Runs the real page (coverage_app.main.create_main) in NiceGUI's user
simulation: no browser, no server socket, but the full server-side element
tree, event handlers, bindings and dialogs. Value edits go through the same
'update:<value-prop>' events the browser sends.
"""

import json
from collections.abc import AsyncGenerator
from pathlib import Path

import pytest
from helpers import (  # noqa: F401  (anyio_backend is a pytest fixture)
    anyio_backend,
    set_value,
    write_seed_model,
)
from nicegui.testing.user import User
from nicegui.testing.user_simulation import user_simulation

from coverage_app.jsonval import FormatError
from coverage_app.main import (
    create_main,
    format_band_max_spl,
    format_frequency_bands,
    parse_band_max_spl,
    parse_frequency_bands,
)
from coverage_app.project import load_project, new_project, project_to_dict

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
async def user(tmp_path: Path) -> AsyncGenerator[User]:
    presets = tmp_path / "presets"
    presets.mkdir()
    write_seed_model(presets)
    async with user_simulation(root=create_main(presets)) as simulation:
        yield simulation


@pytest.mark.anyio
async def test_page_loads_with_empty_state(user: User) -> None:
    await user.open("/")
    await user.should_see("No Project open")
    await user.should_see("New Project")
    await user.should_see("Open Project")
    await user.should_see("TestBox")  # Model library caption


@pytest.mark.anyio
@pytest.mark.integration
async def test_create_save_reopen_round_trip(user: User, tmp_path: Path) -> None:
    await user.open("/")
    user.find("New Project").click()
    await user.should_see("Venue")
    set_value(user.find("Project name"), "My Hall")
    set_value(user.find("Height (m"), 7.5)  # Venue height (indoor)
    set_value(user.find("Drive power"), 250.0)  # per-Variant drive power
    await user.should_see("My Hall")

    # Save (no path yet) -> Save As dialog -> choose tmp_path/hall.json
    user.find(marker="toolbar-save").click()
    await user.should_see("Save Project As")
    set_value(user.find(marker="file-dialog-path"), str(tmp_path))
    user.find(marker="file-dialog-go").click()
    set_value(user.find(marker="file-dialog-name"), "hall.json")
    user.find(marker="file-dialog-confirm").click()
    path = tmp_path / "hall.json"
    assert path.exists(), "project file was not written"

    # The saved file is a valid Project with the edited values
    saved = load_project(path)
    assert saved.name == "My Hall"
    assert saved.venue.height_m == 7.5
    assert saved.variants[0].settings.power_w == 250.0

    # Reopen through the Open dialog and check the name survived the round trip
    user.find("New Project").click()
    user.find("Open Project…").click()
    await user.should_see("Open Project")
    set_value(user.find(marker="file-dialog-path"), str(tmp_path))
    user.find(marker="file-dialog-go").click()
    user.find(marker="file-dialog-entry", content="hall.json").click()
    await user.should_see("My Hall")
    assert any("Opened hall.json" in message for message in user.notify.messages)

    # Saving again goes straight to the same file (no dialog)
    set_value(user.find("Project name"), "My Hall renamed")
    user.find(marker="toolbar-save").click()
    assert any("Saved hall.json" in message for message in user.notify.messages)
    assert load_project(path).name == "My Hall renamed"


@pytest.mark.anyio
@pytest.mark.integration
async def test_open_rejects_unknown_format_version(user: User, tmp_path: Path) -> None:
    data = project_to_dict(new_project())
    data["format_version"] = 99
    path = tmp_path / "future.json"
    path.write_text(json.dumps(data), encoding="utf-8")

    await user.open("/")
    user.find("Open Project…").click()
    await user.should_see("Open Project")
    set_value(user.find(marker="file-dialog-path"), str(tmp_path))
    user.find(marker="file-dialog-go").click()
    user.find(marker="file-dialog-entry", content="future.json").click()

    assert any("unknown format_version 99" in message for message in user.notify.messages)
    await user.should_see("No Project open")  # nothing was loaded


@pytest.mark.anyio
@pytest.mark.integration
async def test_open_warns_about_missing_model_reference(user: User, tmp_path: Path) -> None:
    data = project_to_dict(new_project())
    data["variants"][0]["sources"] = [
        {
            "name": "Main",
            "type": "point",
            "model": "GhostBox",
            "position": {"x": 0, "y": 0, "z": 6},
            "aim": {"yaw_deg": 0, "pitch_deg": 10},
        }
    ]
    path = tmp_path / "ghost.json"
    path.write_text(json.dumps(data), encoding="utf-8")

    await user.open("/")
    user.find("Open Project…").click()
    await user.should_see("Open Project")
    set_value(user.find(marker="file-dialog-path"), str(tmp_path))
    user.find(marker="file-dialog-go").click()
    user.find(marker="file-dialog-entry", content="ghost.json").click()

    # the Project opens, but the dangling Model reference is surfaced
    await user.should_see("Untitled Project")
    assert any("GhostBox" in message for message in user.notify.messages)


@pytest.mark.anyio
@pytest.mark.integration
async def test_save_refuses_dangling_model_reference(user: User, tmp_path: Path) -> None:
    """Open warns about a dangling Model reference; save refuses to write it."""
    data = project_to_dict(new_project())
    data["variants"][0]["sources"] = [
        {
            "name": "Main",
            "type": "point",
            "model": "GhostBox",
            "position": {"x": 0, "y": 0, "z": 6},
            "aim": {"yaw_deg": 0, "pitch_deg": 10},
        }
    ]
    path = tmp_path / "ghost.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    original = path.read_text(encoding="utf-8")

    await user.open("/")
    user.find("Open Project…").click()
    await user.should_see("Open Project")
    set_value(user.find(marker="file-dialog-path"), str(tmp_path))
    user.find(marker="file-dialog-go").click()
    user.find(marker="file-dialog-entry", content="ghost.json").click()
    await user.should_see("Untitled Project")
    assert any("GhostBox" in message for message in user.notify.messages)

    # Save goes straight to the opened file — and must refuse
    user.find(marker="toolbar-save").click()
    assert any("unknown Model" in message for message in user.notify.messages)
    assert path.read_text(encoding="utf-8") == original  # file untouched


@pytest.mark.anyio
@pytest.mark.integration
async def test_outdoor_toggle_preserves_polygon_and_height(user: User, tmp_path: Path) -> None:
    """Toggling outdoor is non-destructive: the indoor design survives round trips."""
    await user.open("/")
    user.find("New Project").click()
    await user.should_see("Venue polygon")
    user.find("Outdoor venue").click()
    # the polygon editor stays visible with the preserved points
    await user.should_see("Venue polygon")
    await user.should_see("Clear polygon and height")
    user.find("Outdoor venue").click()  # back to indoor
    await user.should_not_see("Clear polygon and height")

    # saving indoors proves the original polygon and height survived the toggles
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


@pytest.mark.anyio
@pytest.mark.integration
async def test_outdoor_save_requires_explicit_clearing(user: User, tmp_path: Path) -> None:
    """Outdoor + preserved indoor design in memory: save refuses until cleared explicitly."""
    await user.open("/")
    user.find("New Project").click()
    user.find("Outdoor venue").click()
    await user.should_see("Clear polygon and height")

    # save with the preserved polygon/height in memory -> refused, nothing written
    user.find(marker="toolbar-save").click()
    await user.should_see("Save Project As")
    set_value(user.find(marker="file-dialog-path"), str(tmp_path))
    user.find(marker="file-dialog-go").click()
    set_value(user.find(marker="file-dialog-name"), "outdoor.json")
    user.find(marker="file-dialog-confirm").click()
    assert any("outdoor Venue" in message for message in user.notify.messages)
    assert not (tmp_path / "outdoor.json").exists()

    # explicit user action clears polygon + height, then the save succeeds
    user.find(marker="venue-clear-outdoor").click()
    await user.should_not_see("Clear polygon and height")
    user.find(marker="toolbar-save").click()
    await user.should_see("Save Project As")
    set_value(user.find(marker="file-dialog-path"), str(tmp_path))
    user.find(marker="file-dialog-go").click()
    set_value(user.find(marker="file-dialog-name"), "outdoor.json")
    user.find(marker="file-dialog-confirm").click()

    saved = load_project(tmp_path / "outdoor.json")
    assert saved.venue.outdoor is True
    assert saved.venue.polygon == []
    assert saved.venue.height_m is None


@pytest.mark.anyio
@pytest.mark.integration
async def test_add_receiver_and_source_then_save(user: User, tmp_path: Path) -> None:
    await user.open("/")
    user.find("New Project").click()
    user.find("Add Receiver").click()
    await user.should_see("Receiver 1")
    user.find("Add Source").click()
    await user.should_see("Source 1")

    user.find(marker="toolbar-save").click()
    await user.should_see("Save Project As")
    set_value(user.find(marker="file-dialog-path"), str(tmp_path))
    user.find(marker="file-dialog-go").click()
    set_value(user.find(marker="file-dialog-name"), "rows.json")
    user.find(marker="file-dialog-confirm").click()

    saved = load_project(tmp_path / "rows.json")
    assert [r.name for r in saved.receivers] == ["Receiver 1"]
    assert [s.name for s in saved.variants[0].sources] == ["Source 1"]
    assert saved.variants[0].sources[0].model == "TestBox"  # first library Model preselected
    assert saved.variants[0].settings.power_w == 100.0  # per-Variant drive power default


@pytest.mark.anyio
@pytest.mark.integration
async def test_save_with_invalid_value_shows_error_and_writes_nothing(
    user: User, tmp_path: Path
) -> None:
    await user.open("/")
    user.find("New Project").click()
    # clear the ear height number input -> binds None -> save validation must catch it
    set_value(user.find("Ear height"), None)

    user.find(marker="toolbar-save").click()
    await user.should_see("Save Project As")
    set_value(user.find(marker="file-dialog-path"), str(tmp_path))
    user.find(marker="file-dialog-go").click()
    set_value(user.find(marker="file-dialog-name"), "invalid.json")
    user.find(marker="file-dialog-confirm").click()

    assert any("ear_height_m" in message for message in user.notify.messages)
    assert not (tmp_path / "invalid.json").exists()


@pytest.mark.anyio
@pytest.mark.integration
async def test_save_dialog_cancel_writes_nothing(user: User, tmp_path: Path) -> None:
    await user.open("/")
    user.find("New Project").click()
    user.find(marker="toolbar-save").click()
    await user.should_see("Save Project As")
    user.find(marker="file-dialog-cancel").click()
    await user.should_not_see("Save Project As")
    assert list(tmp_path.glob("*.json")) == []  # no project file written


@pytest.mark.anyio
async def test_preset_library_error_is_shown_on_the_page(tmp_path: Path) -> None:
    presets = tmp_path / "presets"
    presets.mkdir()
    (presets / "bad.json").write_text("{oops", encoding="utf-8")
    async with user_simulation(root=create_main(presets)) as user:
        await user.open("/")
        await user.should_see("Preset library error")


# ---------------------------------------------------------------------------
# Frequency band text parsing (settings form helpers in coverage_app.main)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text, expected",
    [
        ("", None),
        ("   ", None),
        ("63", [63.0]),
        ("63, 125, 250", [63.0, 125.0, 250.0]),
        ("63 125 250", [63.0, 125.0, 250.0]),
    ],
)
def test_parse_frequency_bands(text: str, expected) -> None:
    assert parse_frequency_bands(text) == expected


def test_parse_frequency_bands_rejects_garbage() -> None:
    with pytest.raises(FormatError, match="invalid frequency bands"):
        parse_frequency_bands("1k")


def test_parse_frequency_bands_rejects_non_positive() -> None:
    with pytest.raises(FormatError, match="> 0"):
        parse_frequency_bands("63, -125")


def test_format_frequency_bands_round_trip() -> None:
    assert format_frequency_bands(None) == ""
    assert format_frequency_bands([63.0, 125.0]) == "63, 125"
    assert parse_frequency_bands(format_frequency_bands([63.0, 125.0])) == [63.0, 125.0]


# ---------------------------------------------------------------------------
# Per-band max SPL text parsing (Model dialog helpers in coverage_app.main)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text, expected",
    [
        ("", None),
        ("   ", None),
        ("63:120", {"63": 120.0}),
        ("63:120, 125:125", {"63": 120.0, "125": 125.0}),
        ("63:120 125:125", {"63": 120.0, "125": 125.0}),
        ("63:120.5", {"63": 120.5}),
    ],
)
def test_parse_band_max_spl(text: str, expected: dict[str, float] | None) -> None:
    assert parse_band_max_spl(text) == expected


def test_parse_band_max_spl_rejects_garbage() -> None:
    with pytest.raises(FormatError, match="invalid per-band max SPL"):
        parse_band_max_spl("63")  # no colon
    with pytest.raises(FormatError, match="not a number"):
        parse_band_max_spl("63:loud")


def test_format_band_max_spl_round_trip() -> None:
    assert format_band_max_spl(None) == ""
    bands = {"63": 120.0, "125": 125.0}
    assert parse_band_max_spl(format_band_max_spl(bands)) == bands
