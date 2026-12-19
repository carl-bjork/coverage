"""Unit tests for the Model preset library (coverage_app/models.py).

Covers the ticket-02 acceptance criteria at the library level: presets load
from a presets/ directory, preset files carry format_version (checked with a
clear error on unknown versions), and Sources can reference a Model by name.
Also pins the seeded example presets in the repo's presets/ directory against
engine.SPEAKER_PRESETS (they were derived from it).
"""

import json
from pathlib import Path
from typing import Any, cast

import pytest

import engine
from coverage_app.jsonval import FormatError
from coverage_app.models import (
    FORMAT_VERSION,
    Model,
    load_model,
    load_preset_library,
    model_from_dict,
    model_to_dict,
    save_model,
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
            "power_w": 300,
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
# Seeded example presets in the repo (derived from engine.SPEAKER_PRESETS)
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
