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

import math
import tempfile
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

import numpy as np
import pytest

import engine
from coverage_app.models import (
    Model,
    PresetLibrary,
    load_model,
    load_preset_library,
    save_model,
    update_model,
)
from coverage_app.project import (
    Point,
    Position,
    Project,
    Receiver,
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
    check_limit,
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
    # WI-09 / spec-08 decision keys, composed by engine.run() exactly like the adapter
    "power_for_worst_seat_target_w",
    "min_db_at_rated_power",
    "coverage_at_rated_power_pct",
    "headroom_at_worst_seat_db",
)

SOURCE_STAT_KEYS = (
    "pitch_deg",
    "driven_spl_1m_db",
    "max_spl_1m_db",
    "headroom_db",
    "spl_min_audience_db",
    "spl_max_audience_db",
    "max_spl_at_farthest_point_db",
)
"""Per-Source stat keys (GLOSSARY vocabulary; mirrors engine.per_speaker_stats(),
which keeps its pre-glossary name under the engine.py exception)."""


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
    # per-Source stats mirror engine.run()'s stats too (same composition)
    assert len(result.source_stats) == len(summary["stats"])
    for got, exp in zip(result.source_stats, summary["stats"], strict=True):
        assert got["name"] == exp["name"]
        for key in SOURCE_STAT_KEYS:
            assert got[key] == pytest.approx(exp[key], abs=1e-9), key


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


# ---------------------------------------------------------------------------
# Receivers (ticket 05): discrete-point SPL through the engine map functions
# ---------------------------------------------------------------------------


def test_receiver_spl_equals_grid_value_at_matching_coordinates(
    library: PresetLibrary,
) -> None:
    """A Receiver on a grid point reports exactly that grid point's SPL.

    The Receiver is evaluated as a 1x1 grid through the same engine map
    functions, so the physics is identical to the grid computation.
    """
    project = _project_with_sources(_source("Main", "C5215-W MKIII", 10.0, 7.5))
    project.receivers.append(Receiver(name="Grid point", x=12.0, y=8.0))
    result = run_variant(project, project.variants[0], library)
    ix = int(np.abs(result.xs - 12.0).argmin())
    iy = int(np.abs(result.ys - 8.0).argmin())
    assert result.xs[ix] == pytest.approx(12.0)
    assert result.ys[iy] == pytest.approx(8.0)
    assert len(result.receivers) == 1
    receiver = result.receivers[0]
    assert receiver.name == "Grid point"
    assert receiver.spl_db == pytest.approx(result.spl_db[iy, ix], abs=1e-9)


def test_receiver_spl_matches_analytic_on_axis_free_field(library: PresetLibrary) -> None:
    """Physics pin: on-axis, the Receiver SPL is sens + 10log10(P) - 20log10(r)."""
    project = _project_with_sources(_source("Main", "C5215-W MKIII", 10.0, 7.5))
    variant = project.variants[0]
    # aim the Source exactly at the Receiver point (ear height 1.2 m):
    # direction (6, 0, -4.8), so yaw 0 and pitch = atan2(4.8, 6)
    variant.sources[0].aim.yaw_deg = 0.0
    variant.sources[0].aim.pitch_deg = math.degrees(math.atan2(4.8, 6.0))
    project.receivers.append(Receiver(name="On axis", x=16.0, y=7.5))
    result = run_variant(project, variant, library)
    r = math.hypot(6.0, 4.8)
    preset = cast(dict[str, Any], engine.SPEAKER_PRESETS["C5215-W MKIII"])
    expected = (
        preset["sensitivity_db"]
        + 10.0 * math.log10(variant.settings.power_w)
        - 20.0 * math.log10(r)
    )
    assert result.receivers[0].spl_db == pytest.approx(expected, abs=1e-9)


def test_receiver_outside_the_run_window_still_evaluates(library: PresetLibrary) -> None:
    """Receivers are independent of the Run window (e.g. a neighbour's window)."""
    project = _project_with_sources(_source("Main", "C5215-W MKIII", 10.0, 7.5))
    project.receivers.append(Receiver(name="Neighbor", x=25.5, y=-3.0))
    result = run_variant(project, project.variants[0], library)
    assert len(result.receivers) == 1
    spl = result.receivers[0].spl_db
    assert math.isfinite(spl)
    # same value as a direct engine 1x1 evaluation at those coordinates
    variant = project.variants[0]
    source = variant.sources[0]
    speakers = [
        {
            "name": source.name,
            "position": [source.position.x, source.position.y, source.position.z],
            "yaw_deg": source.aim.yaw_deg,
            "pitch_deg": source.aim.pitch_deg,
        }
    ]
    presets = [model_to_engine_preset(library.require(source.model))]
    maps = engine.speaker_maps(
        speakers,
        presets,
        np.array([25.5]),
        np.array([-3.0]),
        project.venue.ear_height_m,
        variant.settings.power_w,
        None,
        variant.settings.weighting,
        air_db_per_m=variant.settings.air_absorption_db_per_m,
        summation="incoherent",
    )
    expected = float(engine.combine_maps(maps, "incoherent")[0, 0])
    assert spl == pytest.approx(expected, abs=1e-9)


def test_receiver_without_limit_has_no_check(library: PresetLibrary) -> None:
    project = _project_with_sources(_source("Main", "C5215-W MKIII", 10.0, 7.5))
    project.receivers.append(Receiver(name="R", x=12.0, y=8.0, limit_db=None))
    result = run_variant(project, project.variants[0], library)
    assert result.receivers[0].limit is None


def test_receiver_limit_check_pass_fail_and_margin(library: PresetLibrary) -> None:
    project = _project_with_sources(_source("Main", "C5215-W MKIII", 10.0, 7.5))
    project.receivers.append(Receiver(name="R", x=12.0, y=8.0, limit_db=None))
    spl = run_variant(project, project.variants[0], library).receivers[0].spl_db

    # exactly at the limit: pass, margin 0
    project.receivers[0].limit_db = spl
    check = run_variant(project, project.variants[0], library).receivers[0].limit
    assert check is not None
    assert check.passed is True
    assert check.margin_db == pytest.approx(0.0, abs=1e-9)
    assert check.limit_db == pytest.approx(spl)

    # 10 dB over the limit: fail, negative margin
    project.receivers[0].limit_db = spl - 10.0
    check = run_variant(project, project.variants[0], library).receivers[0].limit
    assert check is not None
    assert check.passed is False
    assert check.margin_db == pytest.approx(-10.0, abs=1e-9)

    # 5 dB under the limit: pass, positive margin
    project.receivers[0].limit_db = spl + 5.0
    check = run_variant(project, project.variants[0], library).receivers[0].limit
    assert check is not None
    assert check.passed is True
    assert check.margin_db == pytest.approx(5.0, abs=1e-9)


def test_check_limit_margin_sign_convention() -> None:
    """margin = limit - value; pass when value <= limit (margin >= 0).

    Spec ticket 08 requires pass/fail + margin in dB without pinning the sign;
    this is the app's convention (flagged in the ticket report).
    """
    at = check_limit(80.0, 80.0)
    assert at is not None and at.passed and at.margin_db == 0.0
    under = check_limit(75.0, 80.0)
    assert under is not None and under.passed and under.margin_db == 5.0
    over = check_limit(85.0, 80.0)
    assert over is not None and not over.passed and over.margin_db == -5.0
    assert check_limit(85.0, None) is None


# ---------------------------------------------------------------------------
# Audience-level max-SPL cap (ticket 05)
# ---------------------------------------------------------------------------


def test_cap_check_is_none_when_no_cap_is_set(library: PresetLibrary) -> None:
    project = _project_with_sources(_source("Main", "C5215-W MKIII", 10.0, 7.5))
    result = run_variant(project, project.variants[0], library)
    assert result.cap_check is None


def test_cap_check_pass_fail_and_margin(library: PresetLibrary) -> None:
    project = _project_with_sources(_source("Main", "C5215-W MKIII", 10.0, 7.5))
    max_db = run_variant(project, project.variants[0], library).metrics["max_db"]

    # cap exactly at the Run's max Audience SPL: pass, margin 0
    project.audience.max_spl_cap_db = max_db
    cap = run_variant(project, project.variants[0], library).cap_check
    assert cap is not None
    assert cap.value_db == pytest.approx(max_db, abs=1e-9)
    assert cap.limit_db == pytest.approx(max_db)
    assert cap.passed is True
    assert cap.margin_db == pytest.approx(0.0, abs=1e-9)

    # cap 3 dB below the max: fail, margin -3
    project.audience.max_spl_cap_db = max_db - 3.0
    cap = run_variant(project, project.variants[0], library).cap_check
    assert cap is not None
    assert cap.passed is False
    assert cap.margin_db == pytest.approx(-3.0, abs=1e-9)

    # cap 3 dB above the max: pass, margin +3
    project.audience.max_spl_cap_db = max_db + 3.0
    cap = run_variant(project, project.variants[0], library).cap_check
    assert cap is not None
    assert cap.passed is True
    assert cap.margin_db == pytest.approx(3.0, abs=1e-9)


def test_cap_check_tracks_the_run_max_over_the_audience(library: PresetLibrary) -> None:
    """The cap value is the Run's maximum SPL over the Audience mask."""
    project = _project_with_sources(_source("Main", "C5215-W MKIII", 10.0, 7.5))
    project.audience.max_spl_cap_db = 200.0  # far above: always passes
    result = run_variant(project, project.variants[0], library)
    assert result.cap_check is not None
    assert result.cap_check.value_db == pytest.approx(result.metrics["max_db"], abs=1e-9)
    # and it follows re-simulation: more drive power raises the max
    project.variants[0].settings.power_w = 400.0
    louder = run_variant(project, project.variants[0], library)
    assert louder.cap_check is not None
    assert louder.cap_check.value_db > result.cap_check.value_db


# ---------------------------------------------------------------------------
# Weighting follow-through (ticket 05: metrics follow the Run's weighting)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("weighting", ["A", "C"])
def test_weighting_is_passed_through_to_the_engine(
    library: PresetLibrary, monkeypatch: pytest.MonkeyPatch, weighting: str
) -> None:
    """The Run's weighting setting reaches every engine level computation.

    In BROADBAND mode the engine's weighting_db() returns 0 dB for any
    weighting (freq_hz is None — there is no band to weight), so none/A/C
    produce identical SPL values until band sweeps arrive (ticket 10);
    verified empirically against engine.run(). What is pinnable here is the
    wiring: the Variant's weighting flows into the engine unchanged, via
    weighting_db — the single funnel every level computation passes through
    (speaker_spl_map, per_speaker_stats, the rated-power maps).
    """
    project = _project_with_sources(_source("Main", "C5215-W MKIII", 10.0, 7.5))
    project.variants[0].settings.weighting = weighting
    seen: list[Any] = []
    real_weighting_db = engine.weighting_db

    def spy(freq_hz: Any, w: Any) -> float:
        seen.append(w)
        return real_weighting_db(freq_hz, w)

    monkeypatch.setattr(engine, "weighting_db", spy)
    run_variant(project, project.variants[0], library)
    assert seen  # the engine was actually asked (grid, rated power, stats)
    assert all(w == weighting for w in seen)


# ---------------------------------------------------------------------------
# Model edit propagation (ticket 11)
# ---------------------------------------------------------------------------


def _test_model(name: str = "TestBox", sensitivity_db: float = 98.0) -> Model:
    return Model(
        name=name,
        sensitivity_db=sensitivity_db,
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


def test_model_edit_propagates_to_a_rerun(tmp_path: Path) -> None:
    """Ticket 11 propagation proof at the Run level.

    Sources reference Models by name and Runs resolve them from the library at
    Run time, so editing the Model file and reloading the library makes the
    next Run of the same Project reflect the new Model values.
    """
    presets = tmp_path / "presets"
    presets.mkdir()
    save_model(_test_model(), presets / "TestBox.json")
    project = _project_with_sources(_source("Main", "TestBox", 10.0, 7.5))
    variant = project.variants[0]

    before = run_variant(project, variant, load_preset_library(presets))

    # the edit the preset editor performs on save (models.update_model)
    update_model(presets, replace(_test_model(), sensitivity_db=104.0), original_name="TestBox")

    after = run_variant(project, variant, load_preset_library(presets))
    # +6 dB sensitivity shifts every SPL value by exactly +6 dB
    assert after.metrics["min_db"] == pytest.approx(before.metrics["min_db"] + 6.0)
    assert after.metrics["max_db"] == pytest.approx(before.metrics["max_db"] + 6.0)
    assert after.metrics["avg_db"] == pytest.approx(before.metrics["avg_db"] + 6.0)
