"""Unit tests for the Model preset library (coverage_app/models.py).

Covers the ticket-02 acceptance criteria at the library level: presets load
from a presets/ directory, preset files carry format_version (checked with a
clear error on unknown versions), and Sources can reference a Model by name.
Also pins the seeded example presets in the repo's presets/ directory against
engine.SPEAKER_PRESETS (they were derived from it), the ticket-11 Model file
operations (create / duplicate / edit / delete), and the completed migration
of all built-in engine presets into presets/ files.
"""

import json
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

import pytest

import engine
from coverage_app.jsonval import FormatError
from coverage_app.models import (
    FORMAT_VERSION,
    Model,
    create_model,
    delete_model,
    duplicate_model,
    load_model,
    load_preset_library,
    model_from_dict,
    model_to_dict,
    save_model,
    unique_model_name,
    update_model,
)
from coverage_app.project import new_project, project_to_dict, unresolved_model_names

REPO_ROOT = Path(__file__).resolve().parents[2]
REPO_PRESETS = REPO_ROOT / "presets"


def _model(name: str = "TestBox") -> Model:
    return Model(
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
    )


# ---------------------------------------------------------------------------
# Model file schema
# ---------------------------------------------------------------------------


def test_model_dict_round_trip() -> None:
    model = _model()
    assert model_from_dict(model_to_dict(model)) == model


def test_model_optional_fields_may_be_null() -> None:
    data = model_to_dict(_model())
    for key in (
        "peak_power_w",
        "max_spl_peak_db",
        "datasheet_max_spl_db",
        "lf_f10_hz",
        "band_max_spl_db",
    ):
        data[key] = None
    model = model_from_dict(data)
    assert model.peak_power_w is None
    assert model.lf_f10_hz is None
    assert model.band_max_spl_db is None


def test_model_band_max_spl_db() -> None:
    data = model_to_dict(_model())
    data["band_max_spl_db"] = {"63": 120.0, "125": 125}
    model = model_from_dict(data)
    assert model.band_max_spl_db == {"63": 120.0, "125": 125}


def test_model_save_load_round_trip_is_byte_identical(tmp_path: Path) -> None:
    path = tmp_path / "TestBox.json"
    save_model(_model(), path)
    first = path.read_bytes()
    save_model(load_model(path), path)
    assert path.read_bytes() == first


def test_model_missing_format_version() -> None:
    data = model_to_dict(_model())
    del data["format_version"]
    with pytest.raises(FormatError, match="format_version"):
        model_from_dict(data, source="preset.json")


@pytest.mark.parametrize("version", [0, 2, "1", True])
def test_model_unknown_format_version_is_a_clear_error(version) -> None:
    data = model_to_dict(_model())
    data["format_version"] = version
    with pytest.raises(FormatError) as excinfo:
        model_from_dict(data, source="preset.json")
    assert "preset.json" in str(excinfo.value)
    assert "format_version" in str(excinfo.value)


@pytest.mark.parametrize(
    "mutate, match",
    [
        (lambda d: d.pop("name"), "name"),
        (lambda d: d.pop("sensitivity_db"), "sensitivity_db"),
        (lambda d: d.pop("power_w"), "power_w"),
        (lambda d: d.pop("pattern_h_deg"), "pattern_h_deg"),
        (lambda d: d.pop("pattern_full_hz"), "pattern_full_hz"),
        (lambda d: d.pop("band_max_spl_db"), "band_max_spl_db"),
        (lambda d: d.update(name=""), "name"),
        (lambda d: d.update(power_w=0), "power_w"),
        (lambda d: d.update(peak_power_w=-5), "peak_power_w"),
        (lambda d: d.update(pattern_h_deg=0), "pattern_h_deg"),
        (lambda d: d.update(pattern_h_deg=400), "pattern_h_deg"),
        (lambda d: d.update(pattern_v_deg=-10), "pattern_v_deg"),
        (lambda d: d.update(lf_f10_hz=0), "lf_f10_hz"),
        (lambda d: d.update(pattern_full_hz=0), "pattern_full_hz"),
        (lambda d: d.update(pattern_omni_hz=-1), "pattern_omni_hz"),
        (lambda d: d.update(band_max_spl_db={"63": "loud"}), "band_max_spl_db"),
        (lambda d: d.update(sensitivity_db=True), "sensitivity_db"),
    ],
)
def test_model_invalid_values_are_errors(mutate, match: str) -> None:
    data = model_to_dict(_model())
    mutate(data)
    with pytest.raises(FormatError, match=match):
        model_from_dict(data)


def test_save_model_refuses_invalid_model(tmp_path: Path) -> None:
    model = _model()
    model.power_w = 0.0
    with pytest.raises(FormatError, match="power_w"):
        save_model(model, tmp_path / "bad.json")
    assert not (tmp_path / "bad.json").exists()


# ---------------------------------------------------------------------------
# Preset library loading
# ---------------------------------------------------------------------------


def test_library_loads_all_json_files_indexed_by_name(tmp_path: Path) -> None:
    save_model(_model("Alpha"), tmp_path / "a.json")
    save_model(_model("Beta"), tmp_path / "b.json")
    (tmp_path / "notes.txt").write_text("ignored", encoding="utf-8")
    library = load_preset_library(tmp_path)
    assert sorted(library.names) == ["Alpha", "Beta"]
    assert library.get("Alpha").name == "Alpha"  # type: ignore[union-attr]
    assert "Beta" in library
    assert len(library) == 2
    assert library.get("Nope") is None


def test_library_require_raises_for_unknown_name(tmp_path: Path) -> None:
    save_model(_model("Alpha"), tmp_path / "a.json")
    library = load_preset_library(tmp_path)
    with pytest.raises(FormatError, match="unknown Model 'Nope'"):
        library.require("Nope")
    assert library.require("Alpha").name == "Alpha"


def test_library_missing_directory_is_a_clear_error(tmp_path: Path) -> None:
    with pytest.raises(FormatError, match="not a directory"):
        load_preset_library(tmp_path / "nope")


def test_library_duplicate_model_names_are_an_error(tmp_path: Path) -> None:
    save_model(_model("Alpha"), tmp_path / "a.json")
    save_model(_model("Alpha"), tmp_path / "b.json")
    with pytest.raises(FormatError, match="duplicate Model name"):
        load_preset_library(tmp_path)


def test_library_bad_file_is_a_clear_error(tmp_path: Path) -> None:
    (tmp_path / "bad.json").write_text("{oops", encoding="utf-8")
    with pytest.raises(FormatError, match="invalid JSON"):
        load_preset_library(tmp_path)


def test_library_empty_directory_gives_empty_library(tmp_path: Path) -> None:
    library = load_preset_library(tmp_path)
    assert library.names == []
    assert len(library) == 0


def test_library_preset_with_unknown_format_version(tmp_path: Path) -> None:
    data = model_to_dict(_model())
    data["format_version"] = 7
    (tmp_path / "future.json").write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(FormatError, match=r"future\.json.*unknown format_version 7"):
        load_preset_library(tmp_path)


# ---------------------------------------------------------------------------
# Source -> Model name reference (Project + library together)
# ---------------------------------------------------------------------------


def test_source_references_model_by_name(tmp_path: Path) -> None:
    save_model(_model("TestBox"), tmp_path / "TestBox.json")
    library = load_preset_library(tmp_path)

    project = new_project()
    data = project_to_dict(project)
    data["variants"][0]["sources"] = [
        {
            "name": "Main",
            "type": "point",
            "model": "TestBox",
            "position": {"x": 0, "y": 0, "z": 6},
            "aim": {"yaw_deg": 0, "pitch_deg": 10},
        }
    ]
    from coverage_app.project import project_from_dict

    project = project_from_dict(data)
    assert unresolved_model_names(project, library.names) == []
    model = library.require(project.variants[0].sources[0].model)
    assert model.sensitivity_db == 98.0

    data["variants"][0]["sources"][0]["model"] = "NoSuchBox"
    project = project_from_dict(data)
    assert unresolved_model_names(project, library.names) == ["NoSuchBox"]


# ---------------------------------------------------------------------------
# Model file operations (ticket 11: preset library editing)
# ---------------------------------------------------------------------------


def test_unique_model_name() -> None:
    assert unique_model_name("Box", []) == "Box"
    assert unique_model_name("Box", ["Box"]) == "Box copy"
    assert unique_model_name("Box", ["Box", "Box copy"]) == "Box copy 2"
    assert unique_model_name("Box", ["Box", "Box copy", "Box copy 2"]) == "Box copy 3"
    assert unique_model_name("Box", ["Other"]) == "Box"


def test_create_model_writes_file_with_format_version(tmp_path: Path) -> None:
    path = create_model(tmp_path, _model("NewBox"))
    assert path == tmp_path / "NewBox.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["format_version"] == FORMAT_VERSION
    assert data["name"] == "NewBox"
    assert load_preset_library(tmp_path).require("NewBox").sensitivity_db == 98.0


def test_create_model_refuses_duplicate_name(tmp_path: Path) -> None:
    create_model(tmp_path, _model("Box"))
    with pytest.raises(FormatError, match="already exists"):
        create_model(tmp_path, _model("Box"))
    assert sorted(p.name for p in tmp_path.glob("*.json")) == ["Box.json"]


@pytest.mark.parametrize("name", ["a/b", "a\\b", ".", ".."])
def test_create_model_refuses_path_unsafe_names(tmp_path: Path, name: str) -> None:
    with pytest.raises(FormatError, match="file name"):
        create_model(tmp_path, _model(name))
    assert list(tmp_path.glob("*.json")) == []


def test_create_model_validates_before_writing(tmp_path: Path) -> None:
    model = _model("Bad")
    model.power_w = 0.0
    with pytest.raises(FormatError, match="power_w"):
        create_model(tmp_path, model)
    assert not (tmp_path / "Bad.json").exists()


def test_update_model_edits_in_place_keeping_the_file_name(tmp_path: Path) -> None:
    # a file whose name differs from the Model name keeps it on a plain edit
    save_model(_model("Box"), tmp_path / "odd-name.json")
    path = update_model(tmp_path, replace(_model("Box"), sensitivity_db=101.0), original_name="Box")
    assert path == tmp_path / "odd-name.json"
    assert load_model(path).sensitivity_db == 101.0
    assert sorted(p.name for p in tmp_path.glob("*.json")) == ["odd-name.json"]


def test_update_model_rename_moves_the_file(tmp_path: Path) -> None:
    create_model(tmp_path, _model("Box"))
    path = update_model(tmp_path, replace(_model("Box"), name="Box II"), original_name="Box")
    assert path == tmp_path / "Box II.json"
    assert not (tmp_path / "Box.json").exists()
    assert load_preset_library(tmp_path).names == ["Box II"]


def test_update_model_refuses_rename_onto_existing_name(tmp_path: Path) -> None:
    create_model(tmp_path, _model("Box"))
    create_model(tmp_path, _model("Other"))
    with pytest.raises(FormatError, match="already exists"):
        update_model(tmp_path, replace(_model("Box"), name="Other"), original_name="Box")
    assert load_preset_library(tmp_path).names == ["Box", "Other"]  # untouched


def test_update_model_unknown_original_name(tmp_path: Path) -> None:
    with pytest.raises(FormatError, match="no Model file defines"):
        update_model(tmp_path, _model("Box"), original_name="Ghost")


def test_duplicate_model_uses_unique_names(tmp_path: Path) -> None:
    create_model(tmp_path, _model("Box"))
    first = duplicate_model(tmp_path, "Box")
    second = duplicate_model(tmp_path, "Box")
    assert first.name == "Box copy"
    assert second.name == "Box copy 2"
    library = load_preset_library(tmp_path)
    assert sorted(library.names) == ["Box", "Box copy", "Box copy 2"]
    assert library.require("Box copy").sensitivity_db == 98.0  # values copied
    assert library.require("Box copy") is not library.require("Box")


def test_duplicate_model_unknown_name(tmp_path: Path) -> None:
    with pytest.raises(FormatError, match="no Model file defines"):
        duplicate_model(tmp_path, "Ghost")


def test_delete_model_removes_the_file(tmp_path: Path) -> None:
    create_model(tmp_path, _model("Box"))
    delete_model(tmp_path, "Box")
    assert list(tmp_path.glob("*.json")) == []


def test_delete_model_unknown_name(tmp_path: Path) -> None:
    with pytest.raises(FormatError, match="no Model file defines"):
        delete_model(tmp_path, "Ghost")


# ---------------------------------------------------------------------------
# Repo presets/ files (derived from engine.SPEAKER_PRESETS; migration: ticket 11)
# ---------------------------------------------------------------------------


def test_seeded_repo_presets_load() -> None:
    library = load_preset_library(REPO_PRESETS)
    assert len(library) >= 1
    for name in library.names:
        assert library.require(name).name == name


def test_seeded_repo_presets_match_engine_speaker_presets() -> None:
    """The seed files must carry exactly the engine.SPEAKER_PRESETS values they derive from."""
    library = load_preset_library(REPO_PRESETS)
    assert library.names, "expected at least one seeded example preset in presets/"
    for name in library.names:
        assert name in engine.SPEAKER_PRESETS, f"seed {name!r} is not an engine preset"
        preset = cast(dict[str, Any], engine.SPEAKER_PRESETS[name])  # engine.py is unannotated
        model = library.require(name)
        assert model.sensitivity_db == preset["sensitivity_db"]
        assert model.power_w == preset["power_w"]
        assert model.peak_power_w == preset.get("peak_power_w")
        assert model.max_spl_continuous_db == preset["max_spl_continuous_db"]
        assert model.max_spl_peak_db == preset.get("max_spl_peak_db")
        assert model.datasheet_max_spl_db == preset.get("datasheet_max_spl_db")
        assert model.pattern_h_deg == preset["pattern_h_deg"]
        assert model.pattern_v_deg == preset["pattern_v_deg"]
        assert model.lf_f10_hz == preset.get("lf_f10_hz")
        assert model.pattern_full_hz == preset["pattern_full_hz"]
        assert model.pattern_omni_hz == preset["pattern_omni_hz"]
        assert model.band_max_spl_db == preset.get("band_max_spl_db")


def test_seeded_repo_presets_carry_format_version() -> None:
    for path in sorted(REPO_PRESETS.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        assert data["format_version"] == FORMAT_VERSION, path


def test_all_engine_presets_are_migrated_into_repo_presets() -> None:
    """Ticket 11: every engine.SPEAKER_PRESETS entry lives as a presets/ file.

    Together with test_seeded_repo_presets_match_engine_speaker_presets (which
    checks every file field-by-field against the engine) this pins the
    migration in both directions: no engine preset missing, no extra file.
    """
    library = load_preset_library(REPO_PRESETS)
    assert set(library.names) == set(engine.SPEAKER_PRESETS)
