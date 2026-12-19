"""Unit tests for the Run adapter (coverage_app/run.py, ticket 04).

Seams under test: run_variant (Project schema -> engine calls -> in-memory
Result), model_to_engine_preset (Model -> engine preset dict), and
audience_polygon_mask (arbitrary polygon -> grid mask).

The mapping correctness tests use the engine itself as the source of truth:
for a rectangular Venue the adapter's Result must reproduce engine.run()'s
metrics exactly (same grid, same mask semantics, same physics), because the
adapter composes the engine's lower-level functions rather than re-
implementing them.
"""

import tempfile
from pathlib import Path
from typing import Any, cast

import numpy as np
import pytest

import engine
from coverage_app.models import PresetLibrary, load_model, load_preset_library
from coverage_app.project import (
    Point,
    Position,
    Project,
    Source,
    Variant,
    default_source_aim,
    new_project,
)
from coverage_app.run import (
    OUTDOOR_PAD_M,
    Result,
    RunError,
    audience_polygon_mask,
    model_to_engine_preset,
    run_variant,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
PRESETS_DIR = REPO_ROOT / "presets"

METRIC_KEYS = (
    "min_db",
    "max_db",
    "avg_db",
    "mean_of_db",
    "uniformity_db",
    "std_db",
    "within_pm3db_pct",
    "within_pm6db_pct",
    "coverage_pct",
    "n_points",
    "grid_points",
)


@pytest.fixture
def library() -> PresetLibrary:
    return load_preset_library(PRESETS_DIR)


def _project_with_sources(*sources: Source) -> Project:
    project = new_project()
    project.variants[0].sources.extend(sources)
    return project


def _source(name: str, model: str, x: float, y: float, z: float = 6.0) -> Source:
    return Source(
        name=name,
        model=model,
        position=Position(x, y, z),
        aim=default_source_aim(),
    )


def _engine_config(project: Project, variant: Variant) -> dict:
    """The engine.run() config equivalent to the adapter's mapping of a rect Venue."""
    venue = project.venue
    xs = [p.x for p in venue.polygon]
    ys = [p.y for p in venue.polygon]
    settings = variant.settings
    return {
        "room": {
            "length": max(xs) - min(xs),
            "width": max(ys) - min(ys),
            "height": venue.height_m,
        },
        "listener_height": venue.ear_height_m,
        "grid_step": settings.grid_step_m,
        "target_spl_db": settings.target_spl_db,
        "weighting": settings.weighting,
        "summation": settings.summation,
        "amp_power_w": settings.power_w,
        "air_absorption_db_per_m": settings.air_absorption_db_per_m,
        "audience_area": {
            "x": [
                min(p.x for p in project.audience.polygon),
                max(p.x for p in project.audience.polygon),
            ],
            "y": [
                min(p.y for p in project.audience.polygon),
                max(p.y for p in project.audience.polygon),
            ],
        },
        "speakers": [
            {
                "name": s.name,
                "model": s.model,
                "position": [s.position.x, s.position.y, s.position.z],
                "yaw_deg": s.aim.yaw_deg,
                "pitch_deg": s.aim.pitch_deg,
            }
            for s in variant.sources
        ],
    }


def _assert_matches_engine_run(project: Project, variant: Variant, library: PresetLibrary) -> None:
    """The adapter Result must reproduce engine.run() metrics exactly (rect Venue)."""
    result = run_variant(project, variant, library)
    with tempfile.TemporaryDirectory() as outdir:
        summary = engine.run(
            _engine_config(project, variant), outdir, auto_aim=False, make_png=False, quiet=True
        )
    expected = summary["metrics"]
    for key in METRIC_KEYS:
        assert result.metrics[key] == pytest.approx(expected[key], abs=1e-9), key


# ---------------------------------------------------------------------------
# Schema -> engine mapping correctness (engine.run() as source of truth)
# ---------------------------------------------------------------------------


def test_single_source_matches_engine_run(library: PresetLibrary) -> None:
    project = _project_with_sources(_source("Main", "C5215-W MKIII", 10.0, 7.5))
    _assert_matches_engine_run(project, project.variants[0], library)


def test_two_sources_mixed_models_match_engine_run(library: PresetLibrary) -> None:
    project = _project_with_sources(
        _source("Left", "C5215-W MKIII", 5.0, 7.5),
        _source("Right", "PRX415", 15.0, 7.5),
    )
    variant = project.variants[0]
    variant.sources[1].aim.yaw_deg = 180.0
    variant.sources[1].aim.pitch_deg = 10.0
    _assert_matches_engine_run(project, variant, library)


def test_air_absorption_and_grid_step_map_to_engine(library: PresetLibrary) -> None:
    project = _project_with_sources(_source("Main", "C5215-W MKIII", 10.0, 7.5))
    settings = project.variants[0].settings
    settings.air_absorption_db_per_m = 0.02
    settings.grid_step_m = 0.25
    settings.target_spl_db = 90.0
    _assert_matches_engine_run(project, project.variants[0], library)


def test_result_shape_and_fields(library: PresetLibrary) -> None:
    project = _project_with_sources(_source("Main", "C5215-W MKIII", 10.0, 7.5))
    variant = project.variants[0]
    result = run_variant(project, variant, library)
    assert isinstance(result, Result)
    assert result.variant_name == variant.name
    assert result.spl_db.shape == (len(result.ys), len(result.xs))
    assert result.summation == "incoherent"  # broadband auto resolves to incoherent
    assert result.drive_power_w == variant.settings.power_w  # no calibration
    assert result.target_spl_db == variant.settings.target_spl_db
    assert result.stale is False
    # the grid covers the Venue bounding box (new_project: 20 x 15 m from the origin)
    assert result.xs[0] == pytest.approx(0.0)
    assert result.xs[-1] == pytest.approx(20.0)
    assert result.ys[0] == pytest.approx(0.0)
    assert result.ys[-1] == pytest.approx(15.0)


def test_calibration_solves_drive_power_for_audience_average(library: PresetLibrary) -> None:
    project = _project_with_sources(_source("Main", "C5215-W MKIII", 10.0, 7.5))
    variant = project.variants[0]
    variant.settings.calibrate_avg_db = 85.0
    result = run_variant(project, variant, library)
    assert result.metrics["avg_db"] == pytest.approx(85.0, abs=1e-6)
    assert result.drive_power_w != variant.settings.power_w
    assert result.drive_power_w > 0


# ---------------------------------------------------------------------------
# Ephemeral: no disk writes, no CLI entry points
# ---------------------------------------------------------------------------


def test_run_writes_nothing_to_disk(library: PresetLibrary, tmp_path: Path, monkeypatch) -> None:
    project = _project_with_sources(_source("Main", "C5215-W MKIII", 10.0, 7.5))
    monkeypatch.chdir(tmp_path)
    run_variant(project, project.variants[0], library)
    assert list(tmp_path.iterdir()) == []  # no outdir, no results/, no CSV/PNG


def test_run_never_calls_the_cli_entry_points(library: PresetLibrary, monkeypatch) -> None:
    """The adapter composes lower-level engine functions, never run()/run_bands()."""

    def _forbidden(*args, **kwargs):  # type: ignore[no-untyped-def]
        raise AssertionError("CLI entry point called from the app Run path")

    monkeypatch.setattr(engine, "run", _forbidden)
    monkeypatch.setattr(engine, "run_bands", _forbidden)
    monkeypatch.setattr(engine, "write_png", _forbidden)
    monkeypatch.setattr(engine, "write_csvs", _forbidden)
    project = _project_with_sources(_source("Main", "C5215-W MKIII", 10.0, 7.5))
    result = run_variant(project, project.variants[0], library)
    assert result.metrics["n_points"] > 0


# ---------------------------------------------------------------------------
# Venue mapping: indoor bounding box vs outdoor content window
# ---------------------------------------------------------------------------


def _outdoor_project(*sources: Source) -> Project:
    project = new_project()
    project.venue.outdoor = True
    project.venue.polygon = []
    project.venue.height_m = None
    project.variants[0].sources.extend(sources)
    return project


def test_outdoor_window_is_audience_and_sources_plus_pad(library: PresetLibrary) -> None:
    # new_project audience: x 2..18, y 2..13; source at (10, 7.5)
    project = _outdoor_project(_source("Main", "C5215-W MKIII", 10.0, 7.5))
    result = run_variant(project, project.variants[0], library)
    assert result.xs[0] == pytest.approx(2.0 - OUTDOOR_PAD_M)
    assert result.xs[-1] == pytest.approx(18.0 + OUTDOOR_PAD_M)
    assert result.ys[0] == pytest.approx(2.0 - OUTDOOR_PAD_M)
    assert result.ys[-1] == pytest.approx(13.0 + OUTDOOR_PAD_M)
    assert result.metrics["n_points"] > 0


def test_outdoor_window_grows_with_sources_outside_the_audience(library: PresetLibrary) -> None:
    project = _outdoor_project(_source("Far", "C5215-W MKIII", 30.0, 7.5))
    result = run_variant(project, project.variants[0], library)
    assert result.xs[-1] == pytest.approx(30.0 + OUTDOOR_PAD_M)


def test_outdoor_venue_has_no_ceiling_validation(library: PresetLibrary) -> None:
    # z above any indoor height is fine outdoors (unbounded ground plane)
    project = _outdoor_project(_source("High", "C5215-W MKIII", 10.0, 7.5, z=12.0))
    result = run_variant(project, project.variants[0], library)
    assert result.metrics["n_points"] > 0


def test_outdoor_source_below_ground_plane_is_refused(library: PresetLibrary) -> None:
    project = _outdoor_project(_source("Buried", "C5215-W MKIII", 10.0, 7.5, z=-1.0))
    with pytest.raises(RunError, match="below the ground plane"):
        run_variant(project, project.variants[0], library)


def test_indoor_source_outside_venue_window_is_refused(library: PresetLibrary) -> None:
    project = _project_with_sources(_source("Outside", "C5215-W MKIII", 25.0, 7.5))
    with pytest.raises(RunError, match="outside the Venue window"):
        run_variant(project, project.variants[0], library)


def test_indoor_source_above_ceiling_is_refused(library: PresetLibrary) -> None:
    project = _project_with_sources(_source("TooHigh", "C5215-W MKIII", 10.0, 7.5, z=7.0))
    with pytest.raises(RunError, match="outside the Venue"):
        run_variant(project, project.variants[0], library)


def test_indoor_ear_height_above_ceiling_is_refused(library: PresetLibrary) -> None:
    project = _project_with_sources(_source("Main", "C5215-W MKIII", 10.0, 7.5))
    project.venue.ear_height_m = 7.0  # venue height is 6.0
    with pytest.raises(RunError, match="above the Venue height"):
        run_variant(project, project.variants[0], library)


def test_non_rectangular_indoor_venue_uses_its_bounding_box(library: PresetLibrary) -> None:
    project = _project_with_sources(_source("Main", "C5215-W MKIII", 10.0, 7.5))
    project.venue.polygon = [
        Point(0.0, 0.0),
        Point(20.0, 0.0),
        Point(20.0, 15.0),
        Point(10.0, 15.0),
        Point(10.0, 8.0),
        Point(0.0, 8.0),
    ]
    result = run_variant(project, project.variants[0], library)
    assert result.xs[-1] == pytest.approx(20.0)
    assert result.ys[-1] == pytest.approx(15.0)


# ---------------------------------------------------------------------------
# Model resolution and preset mapping
# ---------------------------------------------------------------------------


def test_unknown_model_reference_is_a_run_error(library: PresetLibrary) -> None:
    project = _project_with_sources(_source("Ghost", "NoSuchBox", 10.0, 7.5))
    with pytest.raises(RunError, match="unknown Model"):
        run_variant(project, project.variants[0], library)


@pytest.mark.parametrize("model_name", ["C5215-W MKIII", "PRX415"])
def test_model_to_engine_preset_matches_engine_presets(model_name: str) -> None:
    """Models mirroring an engine.SPEAKER_PRESETS entry must map field-for-field."""
    model = load_model(PRESETS_DIR / f"{model_name}.json")
    mapped = model_to_engine_preset(model)
    # the legacy engine module is untyped; its preset dicts infer as object
    preset = cast(dict[str, Any], engine.SPEAKER_PRESETS[model_name])
    for key, value in preset.items():
        assert mapped[key] == value, key
    # keys the engine preset does not carry are reference-only Model fields
    assert mapped["band_max_spl_db"] == model.band_max_spl_db


def test_model_to_engine_preset_copies_every_field() -> None:
    model = load_model(PRESETS_DIR / "C5215-W MKIII.json")
    mapped = model_to_engine_preset(model)
    assert mapped["sensitivity_db"] == model.sensitivity_db
    assert mapped["power_w"] == model.power_w
    assert mapped["pattern_h_deg"] == model.pattern_h_deg
    assert mapped["pattern_v_deg"] == model.pattern_v_deg
    assert mapped["lf_f10_hz"] == model.lf_f10_hz
    assert mapped["pattern_full_hz"] == model.pattern_full_hz
    assert mapped["pattern_omni_hz"] == model.pattern_omni_hz


# ---------------------------------------------------------------------------
# Run input validation (failure paths)
# ---------------------------------------------------------------------------


def test_band_sweep_settings_are_refused(library: PresetLibrary) -> None:
    project = _project_with_sources(_source("Main", "C5215-W MKIII", 10.0, 7.5))
    project.variants[0].settings.frequency_bands_hz = [125.0, 250.0]
    with pytest.raises(RunError, match="ticket 10"):
        run_variant(project, project.variants[0], library)


def test_coherent_broadband_summation_is_refused(library: PresetLibrary) -> None:
    project = _project_with_sources(_source("Main", "C5215-W MKIII", 10.0, 7.5))
    project.variants[0].settings.summation = "coherent"
    with pytest.raises(RunError, match="coherent"):
        run_variant(project, project.variants[0], library)


def test_variant_without_sources_is_refused(library: PresetLibrary) -> None:
    project = new_project()
    with pytest.raises(RunError, match="no Sources"):
        run_variant(project, project.variants[0], library)


def test_non_positive_drive_power_is_refused(library: PresetLibrary) -> None:
    project = _project_with_sources(_source("Main", "C5215-W MKIII", 10.0, 7.5))
    project.variants[0].settings.power_w = 0.0
    with pytest.raises(RunError, match="drive power"):
        run_variant(project, project.variants[0], library)


def test_non_positive_grid_step_is_refused(library: PresetLibrary) -> None:
    project = _project_with_sources(_source("Main", "C5215-W MKIII", 10.0, 7.5))
    project.variants[0].settings.grid_step_m = 0.0
    with pytest.raises(RunError, match="grid step"):
        run_variant(project, project.variants[0], library)


def test_audience_polygon_with_too_few_points_is_refused(library: PresetLibrary) -> None:
    project = _project_with_sources(_source("Main", "C5215-W MKIII", 10.0, 7.5))
    project.audience.polygon = [Point(2.0, 2.0), Point(18.0, 2.0)]
    with pytest.raises(RunError, match="Audience polygon"):
        run_variant(project, project.variants[0], library)


def test_audience_outside_the_window_is_refused(library: PresetLibrary) -> None:
    project = _project_with_sources(_source("Main", "C5215-W MKIII", 10.0, 7.5))
    project.audience.polygon = [Point(30.0, 30.0), Point(32.0, 30.0), Point(32.0, 32.0)]
    with pytest.raises(RunError, match="covers no grid points"):
        run_variant(project, project.variants[0], library)


# ---------------------------------------------------------------------------
# audience_polygon_mask
# ---------------------------------------------------------------------------


def test_rectangle_polygon_mask_matches_engine_rectangle_mask() -> None:
    xs = np.linspace(0.0, 20.0, 41)
    ys = np.linspace(0.0, 15.0, 31)
    polygon = [Point(2.0, 2.0), Point(18.0, 2.0), Point(18.0, 13.0), Point(2.0, 13.0)]
    mask = audience_polygon_mask(xs, ys, polygon)
    expected = engine.audience_mask(xs, ys, {"x": [2.0, 18.0], "y": [2.0, 13.0]})
    assert mask.shape == expected.shape
    assert np.array_equal(mask, expected)  # boundary points included, like the engine


def test_triangle_mask_interior_exterior_and_boundary() -> None:
    xs = np.arange(0.0, 11.0, 1.0)  # integer grid: mask[iy, ix] = point (x=ix, y=iy)
    ys = np.arange(0.0, 11.0, 1.0)
    polygon = [Point(0.0, 0.0), Point(10.0, 0.0), Point(0.0, 10.0)]
    mask = audience_polygon_mask(xs, ys, polygon)
    assert mask[0, 0]  # vertex (0, 0) is on the boundary
    assert mask[0, 5]  # (5, 0) on the bottom edge
    assert mask[10, 0]  # (0, 10) top vertex
    assert mask[5, 5]  # (5, 5) on the hypotenuse (x + y = 10) -> boundary
    assert mask[2, 2]  # (2, 2) interior (below the hypotenuse)
    assert not mask[10, 10]  # (10, 10) exterior
    assert not mask[8, 8]  # (8, 8) exterior (above the hypotenuse)
    assert mask.dtype == bool


def test_concave_polygon_mask_excludes_the_notch() -> None:
    xs = np.arange(0.0, 11.0, 1.0)  # integer grid: mask[iy, ix] = point (x=ix, y=iy)
    ys = np.arange(0.0, 11.0, 1.0)
    # L-shape: full square minus the upper-right quadrant notch
    polygon = [
        Point(0.0, 0.0),
        Point(10.0, 0.0),
        Point(10.0, 5.0),
        Point(5.0, 5.0),
        Point(5.0, 10.0),
        Point(0.0, 10.0),
    ]
    mask = audience_polygon_mask(xs, ys, polygon)
    assert mask[2, 8]  # (8, 2) inside the lower bar
    assert mask[8, 2]  # (2, 8) inside the left bar
    assert mask[5, 8]  # (8, 5) on the notch's bottom edge -> boundary
    assert mask[8, 5]  # (5, 8) on the notch's left edge -> boundary
    assert mask[5, 5]  # (5, 5) is the concave vertex -> boundary, included
    assert not mask[8, 8]  # (8, 8) inside the notch -> outside the polygon
    assert not mask[10, 10]  # (10, 10) outside the polygon entirely
