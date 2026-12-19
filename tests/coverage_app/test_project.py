"""Unit tests for the Project file format (coverage_app/project.py).

Covers the ticket-02 acceptance criteria at the format level: value-exact
round-trip (save -> reopen preserves every value; re-saving our own output
is byte-identical), format_version validation with clear errors, schema
validation (no silent defaults), Run-validity cross-field rules, save
safety (invalid or non-reproducible Projects are never written), and Model
name reference resolution.
"""

import json
from pathlib import Path

import pytest

from coverage_app.jsonval import FormatError
from coverage_app.project import (
    FORMAT_VERSION,
    Aim,
    Audience,
    Point,
    Position,
    Project,
    Receiver,
    Source,
    Variant,
    Venue,
    default_variant_settings,
    format_frequency_bands,
    load_project,
    new_project,
    parse_frequency_bands,
    project_from_dict,
    project_to_dict,
    save_project,
    unresolved_model_names,
)

RICH_MODELS = ["C5215-W MKIII", "PRX415"]


def _rich_project() -> Project:
    """A Project exercising every field, built through the public dataclasses."""
    project = new_project()
    project.name = "Hall B — kvällskonsert"
    project.venue = Venue(
        outdoor=False,
        polygon=[Point(0, 0), Point(20, 0), Point(20, 15), Point(0, 15), Point(-2, 7)],
        ear_height_m=1.7,
        height_m=8.0,
    )
    project.audience = Audience(polygon=[Point(1, 1), Point(19, 1), Point(19, 14)])
    project.receivers = [
        Receiver(name="Neighbor window", x=25.5, y=-3.0, limit_db=45.0),
        Receiver(name="Stage door", x=-1.0, y=7.0, limit_db=None),
    ]
    variant = project.variants[0]
    variant.name = "Main PA"
    variant.sources = [
        Source(
            name="Left hang",
            model="C5215-W MKIII",
            position=Position(0.0, 7.5, 6.0),
            aim=Aim(yaw_deg=90.0, pitch_deg=12.5),
        ),
        Source(
            name="Right hang",
            model="PRX415",
            position=Position(20.0, 7.5, 6.0),
            aim=Aim(yaw_deg=270.0, pitch_deg=10.0),
        ),
    ]
    settings = variant.settings
    settings.target_spl_db = 93.0
    settings.power_w = 350.0
    settings.weighting = "A"
    settings.grid_step_m = 0.25
    settings.summation = "coherent"
    settings.frequency_bands_hz = [63.0, 125, 250.0]
    settings.color_range_min_db = 70.0
    settings.color_range_max_db = 105.0
    settings.air_absorption_db_per_m = 0.02
    settings.auto_aim.pitch_min_deg = 5.0
    settings.auto_aim.pitch_max_deg = 30.0
    settings.auto_aim.pitch_step_deg = 2.5
    settings.calibrate_avg_db = 90.0
    project.variants.append(
        Variant(name="Delayed fills", sources=[], settings=default_variant_settings())
    )
    return project


# ---------------------------------------------------------------------------
# Round-trip exactness
# ---------------------------------------------------------------------------


def test_save_load_round_trip_is_exact(tmp_path: Path) -> None:
    project = _rich_project()
    path = tmp_path / "project.json"
    save_project(project, path, model_names=RICH_MODELS)
    loaded = load_project(path)
    assert loaded == project


def test_resave_is_byte_identical(tmp_path: Path) -> None:
    project = _rich_project()
    path = tmp_path / "project.json"
    save_project(project, path, model_names=RICH_MODELS)
    first = path.read_bytes()
    save_project(load_project(path), path, model_names=RICH_MODELS)
    assert path.read_bytes() == first


def test_handwritten_file_round_trips_value_exactly(tmp_path: Path) -> None:
    """A hand-written file (ints, nulls, unicode, tight formatting) keeps every value.

    Formatting normalizes to indent 2 on save, so the guarantee is value-exact
    (json.loads equality), not byte-exact.
    """
    text = (
        '{"format_version": 1, "name": "Café", "venue": {"outdoor": true, "polygon": [],'
        ' "ear_height_m": 1.2, "height_m": null}, "audience": {"polygon": [{"x": 0, "y": 0},'
        ' {"x": 10, "y": 0}, {"x": 10, "y": 10}]},'
        ' "receivers": [{"name": "N", "x": 1, "y": 2, "limit_db": null}],'
        ' "variants": [{"name": "V", "sources": [], "settings": {'
        '"target_spl_db": 85, "power_w": 100, "weighting": "none", "grid_step_m": 0.5,'
        ' "summation": "auto", "frequency_bands_hz": null, "color_range_db": [65, 100],'
        ' "air_absorption_db_per_m": 0, "auto_aim": {"pitch_min_deg": 0, "pitch_max_deg": 45,'
        ' "pitch_step_deg": 1}, "calibrate_avg_db": null}}]}'
    )
    path = tmp_path / "hand.json"
    path.write_text(text, encoding="utf-8")
    project = load_project(path)
    assert project.name == "Café"
    assert project.venue.outdoor is True
    assert project.venue.height_m is None
    assert project.receivers[0].limit_db is None
    # ints stay ints, so re-saving reproduces the exact same values
    data = project_to_dict(project)
    assert data["venue"]["ear_height_m"] == 1.2
    assert isinstance(data["variants"][0]["settings"]["target_spl_db"], int)
    save_project(project, path, model_names=[])
    assert json.loads(path.read_text(encoding="utf-8")) == json.loads(text)


def test_outdoor_venue_height_may_be_absent_on_load() -> None:
    """height_m is required for indoor Venues but null/absent for outdoor ones."""
    data = project_to_dict(new_project())
    data["venue"].update(outdoor=True, polygon=[])
    del data["venue"]["height_m"]
    project = project_from_dict(data)
    assert project.venue.outdoor is True
    assert project.venue.height_m is None
    assert project.venue.polygon == []


def test_new_project_is_valid_and_fully_explicit() -> None:
    """A new Project round-trips and writes every Run input explicitly (no hidden defaults)."""
    project = new_project()
    data = project_to_dict(project)
    assert project_from_dict(data) == project
    assert set(data["venue"]) == {"outdoor", "polygon", "ear_height_m", "height_m"}
    settings = data["variants"][0]["settings"]
    assert set(settings) == {
        "target_spl_db",
        "power_w",
        "weighting",
        "grid_step_m",
        "summation",
        "frequency_bands_hz",
        "color_range_db",
        "air_absorption_db_per_m",
        "auto_aim",
        "calibrate_avg_db",
    }
    assert set(settings["auto_aim"]) == {"pitch_min_deg", "pitch_max_deg", "pitch_step_deg"}
    assert data["format_version"] == FORMAT_VERSION


# ---------------------------------------------------------------------------
# format_version validation
# ---------------------------------------------------------------------------


def _minimal_dict() -> dict:
    return project_to_dict(new_project())


def test_missing_format_version_is_a_clear_error() -> None:
    data = _minimal_dict()
    del data["format_version"]
    with pytest.raises(FormatError, match="format_version"):
        project_from_dict(data, source="proj.json")


@pytest.mark.parametrize("version", [0, 2, 99, "1", 1.0, True, None])
def test_unknown_format_version_is_a_clear_error(version) -> None:
    data = _minimal_dict()
    data["format_version"] = version
    with pytest.raises(FormatError) as excinfo:
        project_from_dict(data, source="proj.json")
    message = str(excinfo.value)
    assert "proj.json" in message
    assert "format_version" in message
    if isinstance(version, int) and not isinstance(version, bool):
        assert "unknown format_version" in message
        assert str(FORMAT_VERSION) in message


def test_load_project_reports_unknown_version_with_file_path(tmp_path: Path) -> None:
    data = _minimal_dict()
    data["format_version"] = 42
    path = tmp_path / "future.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(FormatError, match=r"future\.json.*unknown format_version 42"):
        load_project(path)


def test_invalid_json_is_a_clear_error(tmp_path: Path) -> None:
    path = tmp_path / "broken.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(FormatError, match="invalid JSON"):
        load_project(path)


def test_missing_file_is_a_clear_error(tmp_path: Path) -> None:
    with pytest.raises(FormatError, match="cannot read file"):
        load_project(tmp_path / "nope.json")


# ---------------------------------------------------------------------------
# Schema validation — missing keys and bad values are errors, never defaults
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "mutate, match",
    [
        (lambda d: d.pop("name"), "name"),
        (lambda d: d.pop("venue"), "venue"),
        (lambda d: d["venue"].pop("ear_height_m"), "ear_height_m"),
        (lambda d: d["venue"].pop("height_m"), "height_m"),  # indoor requires it
        (lambda d: d["venue"].pop("polygon"), "polygon"),
        (lambda d: d.pop("audience"), "audience"),
        (lambda d: d.pop("receivers"), "receivers"),
        (lambda d: d.pop("variants"), "variants"),
        (lambda d: d["variants"][0].pop("settings"), "settings"),
        (lambda d: d["variants"][0]["settings"].pop("target_spl_db"), "target_spl_db"),
        (lambda d: d["variants"][0]["settings"].pop("power_w"), "power_w"),
        (lambda d: d["variants"][0]["settings"].pop("weighting"), "weighting"),
        (lambda d: d["variants"][0]["settings"].pop("grid_step_m"), "grid_step_m"),
        (lambda d: d["variants"][0]["settings"].pop("summation"), "summation"),
        (lambda d: d["variants"][0]["settings"].pop("frequency_bands_hz"), "frequency_bands_hz"),
        (lambda d: d["variants"][0]["settings"].pop("color_range_db"), "color_range_db"),
        (
            lambda d: d["variants"][0]["settings"].pop("air_absorption_db_per_m"),
            "air_absorption_db_per_m",
        ),
        (lambda d: d["variants"][0]["settings"].pop("auto_aim"), "auto_aim"),
        (lambda d: d["variants"][0]["settings"].pop("calibrate_avg_db"), "calibrate_avg_db"),
        (lambda d: d["variants"][0].pop("sources"), "sources"),
    ],
)
def test_missing_keys_are_errors(mutate, match: str) -> None:
    data = _minimal_dict()
    mutate(data)
    with pytest.raises(FormatError, match=match):
        project_from_dict(data)


@pytest.mark.parametrize(
    "mutate, match",
    [
        (lambda d: d.update(name=""), "name"),
        (lambda d: d.update(name=5), "name"),
        (lambda d: d["venue"].update(outdoor="yes"), "outdoor"),
        (lambda d: d["venue"].update(ear_height_m=0), "ear_height_m"),
        (lambda d: d["venue"].update(ear_height_m=-1.2), "ear_height_m"),
        (lambda d: d["venue"].update(ear_height_m=99), "ear_height_m"),  # above height_m
        (lambda d: d["venue"].update(height_m=None), "height_m"),  # indoor requires it
        (lambda d: d["venue"].update(height_m=0), "height_m"),
        (lambda d: d["venue"].update(polygon=[]), "polygon"),  # indoor needs >= 3 points
        (lambda d: d["venue"].update(polygon=[{"x": 0, "y": 0}]), "polygon"),
        (lambda d: d["venue"].update(outdoor=True), "polygon"),  # outdoor with polygon
        (
            lambda d: d["venue"].update(outdoor=True, polygon=[], height_m=6.0),
            "height_m",
        ),  # outdoor with height
        (lambda d: d["audience"].update(polygon=[]), "polygon"),
        (lambda d: d["audience"]["polygon"][0].update(x="0"), "x"),
        (lambda d: d["audience"]["polygon"][0].update(x=True), "x"),  # bool is not a number
        (
            lambda d: d.update(receivers=[{"name": "A", "x": 0, "y": 0, "limit_db": 45}] * 2),
            "duplicate",
        ),
        (lambda d: d.update(variants=[]), "variants"),
        (
            lambda d: d.update(variants=[d["variants"][0], dict(d["variants"][0])]),
            "duplicate",
        ),
        (lambda d: d["variants"][0]["settings"].update(power_w=0), "power_w"),
        (lambda d: d["variants"][0]["settings"].update(power_w=-5), "power_w"),
        (lambda d: d["variants"][0]["settings"].update(weighting="B"), "weighting"),
        (lambda d: d["variants"][0]["settings"].update(weighting="a"), "weighting"),
        (lambda d: d["variants"][0]["settings"].update(grid_step_m=0), "grid_step_m"),
        (lambda d: d["variants"][0]["settings"].update(grid_step_m=-0.5), "grid_step_m"),
        (lambda d: d["variants"][0]["settings"].update(summation="maybe"), "summation"),
        # cross-field: coherent summation is undefined for broadband (engine rejects it)
        (lambda d: d["variants"][0]["settings"].update(summation="coherent"), "coherent"),
        (
            lambda d: d["variants"][0]["settings"].update(frequency_bands_hz=[]),
            "frequency_bands_hz",
        ),
        (
            lambda d: d["variants"][0]["settings"].update(frequency_bands_hz=[0]),
            "frequency_bands_hz",
        ),
        (
            lambda d: d["variants"][0]["settings"].update(frequency_bands_hz="63"),
            "frequency_bands_hz",
        ),
        (lambda d: d["variants"][0]["settings"].update(color_range_db=[65]), "color_range_db"),
        (lambda d: d["variants"][0]["settings"].update(color_range_db=[100, 65]), "color_range_db"),
        (
            lambda d: d["variants"][0]["settings"].update(air_absorption_db_per_m=-0.1),
            "air_absorption_db_per_m",
        ),
        (
            lambda d: d["variants"][0]["settings"]["auto_aim"].update(pitch_max_deg=120),
            "auto_aim",
        ),
        (
            lambda d: d["variants"][0]["settings"]["auto_aim"].update(
                pitch_min_deg=50, pitch_max_deg=10
            ),
            "auto_aim",
        ),
        (
            lambda d: d["variants"][0]["settings"]["auto_aim"].update(pitch_step_deg=0),
            "pitch_step_deg",
        ),
    ],
)
def test_invalid_values_are_errors(mutate, match: str) -> None:
    data = _minimal_dict()
    mutate(data)
    with pytest.raises(FormatError, match=match):
        project_from_dict(data)


def test_coherent_summation_with_bands_is_valid() -> None:
    data = _minimal_dict()
    data["variants"][0]["settings"].update(summation="coherent", frequency_bands_hz=[63.0, 125.0])
    project = project_from_dict(data)
    assert project.variants[0].settings.summation == "coherent"
    assert project.variants[0].settings.frequency_bands_hz == [63.0, 125.0]


def test_source_validation() -> None:
    data = _minimal_dict()
    source = {
        "name": "Main",
        "type": "point",
        "model": "TestBox",
        "position": {"x": 0, "y": 0, "z": 6},
        "aim": {"yaw_deg": 90, "pitch_deg": 10},
    }
    data["variants"][0]["sources"] = [source]
    project = project_from_dict(data)
    assert project.variants[0].sources[0].model == "TestBox"

    bad = dict(source, type="line_array")
    data["variants"][0]["sources"] = [bad]
    with pytest.raises(FormatError, match="type"):
        project_from_dict(data)

    data["variants"][0]["sources"] = [dict(source, model="")]
    with pytest.raises(FormatError, match="model"):
        project_from_dict(data)

    data["variants"][0]["sources"] = [dict(source, position={"x": 0, "y": 0})]
    with pytest.raises(FormatError, match="z"):
        project_from_dict(data)

    data["variants"][0]["sources"] = [source, dict(source)]
    with pytest.raises(FormatError, match="duplicate Source names"):
        project_from_dict(data)


def test_save_refuses_to_write_an_invalid_project(tmp_path: Path) -> None:
    project = new_project()
    project.variants[0].settings.grid_step_m = 0.0  # type: ignore[assignment]
    path = tmp_path / "invalid.json"
    with pytest.raises(FormatError, match="grid_step_m"):
        save_project(project, path, model_names=[])
    assert not path.exists()


def test_save_refuses_a_project_with_a_cleared_number(tmp_path: Path) -> None:
    """A number input cleared in the UI binds None; saving must fail clearly, not write null."""
    project = new_project()
    project.venue.ear_height_m = None  # type: ignore[assignment]
    with pytest.raises(FormatError, match="ear_height_m"):
        save_project(project, tmp_path / "invalid.json", model_names=[])


def test_save_refuses_a_project_that_cannot_run(tmp_path: Path) -> None:
    """Cross-field rule: coherent summation without bands is rejected on save too."""
    project = new_project()
    project.variants[0].settings.summation = "coherent"  # bands are null (broadband)
    path = tmp_path / "cannot-run.json"
    with pytest.raises(FormatError, match="coherent"):
        save_project(project, path, model_names=[])
    assert not path.exists()


# ---------------------------------------------------------------------------
# Save safety: Model references must resolve against the preset library
# ---------------------------------------------------------------------------


def test_save_refuses_dangling_model_references(tmp_path: Path) -> None:
    project = _rich_project()
    path = tmp_path / "project.json"
    with pytest.raises(FormatError) as excinfo:
        save_project(project, path, model_names=["C5215-W MKIII"])  # PRX415 missing
    message = str(excinfo.value)
    assert "unknown Model" in message
    assert "PRX415" in message
    assert not path.exists()


def test_save_accepts_resolvable_model_references(tmp_path: Path) -> None:
    project = _rich_project()
    path = tmp_path / "project.json"
    save_project(project, path, model_names=RICH_MODELS)
    assert load_project(path) == project


# ---------------------------------------------------------------------------
# Model name reference resolution
# ---------------------------------------------------------------------------


def test_unresolved_model_names_lists_missing_references() -> None:
    project = _rich_project()
    assert unresolved_model_names(project, RICH_MODELS) == []
    assert unresolved_model_names(project, ["C5215-W MKIII"]) == ["PRX415"]
    assert unresolved_model_names(project, []) == ["C5215-W MKIII", "PRX415"]


def test_unresolved_model_names_ignores_variants_without_sources() -> None:
    project = new_project()
    assert unresolved_model_names(project, []) == []


# ---------------------------------------------------------------------------
# Frequency band text parsing (settings form)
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
