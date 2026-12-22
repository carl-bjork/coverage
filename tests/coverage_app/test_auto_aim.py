"""Unit tests for the explicit auto-aim action (coverage_app/run.py, ticket 09).

Seams under test: auto_aim_source (Project schema -> engine.auto_aim_sweep ->
solved Aim pitch written into the Source), its composition of the engine
inputs (mirroring run_variant), and the invariant that Runs never re-solve
Aim (spec ticket 12: manual aim edits are never overwritten).

The composition tests use the engine itself as the source of truth: the
adapter's solved pitch must match a direct engine.auto_aim_sweep call built
from the same inputs, because the adapter composes the engine's function
rather than re-implementing it (engine.py is not modified).
"""

from dataclasses import replace
from pathlib import Path
from typing import Any, cast

import numpy as np
import pytest

import engine
from coverage_app.editor import FloorPlanEditor
from coverage_app.models import PresetLibrary, default_model
from coverage_app.project import (
    Aim,
    AutoAim,
    Position,
    Project,
    Source,
    load_project,
    new_project,
    save_project,
)
from coverage_app.run import (
    RunError,
    audience_polygon_mask,
    auto_aim_source,
    model_to_engine_preset,
    run_variant,
)


@pytest.fixture
def library() -> PresetLibrary:
    return PresetLibrary({"TestBox": default_model("TestBox")})


def _source(name: str, x: float, y: float, yaw_deg: float, pitch_deg: float = 0.0) -> Source:
    return Source(
        name=name,
        model="TestBox",
        position=Position(x, y, 6.0),
        aim=Aim(yaw_deg=yaw_deg, pitch_deg=pitch_deg),
    )


def _project(*sources: Source) -> Project:
    project = new_project()
    project.variants[0].sources.extend(sources)
    return project


def _direct_sweep(
    project: Project, target: Source, library: PresetLibrary
) -> tuple[float, list[dict[str, Any]]]:
    """Replicate the adapter's engine inputs and call engine.auto_aim_sweep directly.

    Indoor-Venue window (new_project() is indoor); returns the target's solved
    pitch (source_dicts[0], target-first ordering) and the mutated engine
    input dicts. The engine itself is the source of truth for the composition.
    """
    variant = project.variants[0]
    settings = variant.settings
    venue = project.venue
    ordered = [target] + [s for s in variant.sources if s is not target]
    # named source_dicts per GLOSSARY.md (same precedent as run.py): the
    # engine's input dicts keep their pre-glossary names under the engine.py
    # exception; they are passed positionally, as the engine API expects
    source_dicts: list[dict[str, Any]] = [
        {
            "name": s.name,
            "position": [s.position.x, s.position.y, s.position.z],
            "yaw_deg": s.aim.yaw_deg,
            "pitch_deg": s.aim.pitch_deg,
        }
        for s in ordered
    ]
    presets = [model_to_engine_preset(library.require(s.model)) for s in ordered]
    xs_v = [p.x for p in venue.polygon]
    ys_v = [p.y for p in venue.polygon]
    x0, x1, y0, y1 = min(xs_v), max(xs_v), min(ys_v), max(ys_v)
    xs, ys = engine.build_grid({"length": x1 - x0, "width": y1 - y0}, settings.grid_step_m)
    xs = xs + x0
    ys = ys + y0
    mask = audience_polygon_mask(xs, ys, project.audience.polygon)
    engine.auto_aim_sweep(
        source_dicts,
        presets,
        xs,
        ys,
        venue.ear_height_m,
        settings.power_w,
        None,
        settings.weighting,
        settings.target_spl_db,
        {
            "pitch_min_deg": settings.auto_aim.pitch_min_deg,
            "pitch_max_deg": settings.auto_aim.pitch_max_deg,
            "pitch_step_deg": settings.auto_aim.pitch_step_deg,
        },
        quiet=True,
        mask=mask,
        air_db_per_m=settings.air_absorption_db_per_m,
        summation="incoherent",
    )
    return float(source_dicts[0]["pitch_deg"]), source_dicts


# ---------------------------------------------------------------------------
# Solved Aim written into the Source
# ---------------------------------------------------------------------------


def test_solved_pitch_written_to_source_yaw_and_position_kept(library: PresetLibrary) -> None:
    source = _source("S1", 0.0, 0.0, yaw_deg=36.87)
    project = _project(source)
    variant = project.variants[0]

    auto_aim_source(project, variant, library, source)

    assert 0.0 < source.aim.pitch_deg <= 45.0  # default sweep range 0..45 deg
    assert source.aim.yaw_deg == pytest.approx(36.87)  # the sweep solves pitch only
    assert (source.position.x, source.position.y, source.position.z) == (0.0, 0.0, 6.0)


def test_solved_pitch_matches_direct_engine_sweep(library: PresetLibrary) -> None:
    """The adapter's composition must reproduce a direct engine sweep exactly."""
    source = _source("S1", 0.0, 0.0, yaw_deg=36.87)
    project = _project(source)
    expected_pitch, _ = _direct_sweep(project, source, library)

    auto_aim_source(project, project.variants[0], library, source)

    assert source.aim.pitch_deg == pytest.approx(expected_pitch)


def test_solved_aim_improves_the_run_objective(library: PresetLibrary) -> None:
    """Behavioral check: the solved Aim is at least as good as the initial one
    on the sweep's lexicographic objective (coverage >= target, then min SPL)."""
    source = _source("S1", 0.0, 0.0, yaw_deg=36.87)
    project = _project(source)
    variant = project.variants[0]
    before = run_variant(project, variant, library)

    auto_aim_source(project, variant, library, source)
    after = run_variant(project, variant, library)

    cov_before, cov_after = before.metrics["coverage_pct"], after.metrics["coverage_pct"]
    min_before, min_after = before.metrics["min_db"], after.metrics["min_db"]
    assert cov_after > cov_before or (cov_after == cov_before and min_after >= min_before)
    assert after.source_stats[0]["pitch_deg"] == pytest.approx(source.aim.pitch_deg)


# ---------------------------------------------------------------------------
# Sweep parameter wiring (judgment calls, flagged for review)
# ---------------------------------------------------------------------------


def test_sweep_range_comes_from_variant_auto_aim_settings(library: PresetLibrary) -> None:
    source = _source("S1", 0.0, 0.0, yaw_deg=36.87)
    project = _project(source)
    variant = project.variants[0]

    # a degenerate range pins the solved pitch exactly
    variant.settings.auto_aim = AutoAim(pitch_min_deg=30.0, pitch_max_deg=30.0, pitch_step_deg=1.0)
    auto_aim_source(project, variant, library, source)
    assert source.aim.pitch_deg == pytest.approx(30.0)

    # the step quantizes the solved pitch to the swept values
    variant.settings.auto_aim = AutoAim(pitch_min_deg=0.0, pitch_max_deg=45.0, pitch_step_deg=15.0)
    source.aim.pitch_deg = 0.0
    auto_aim_source(project, variant, library, source)
    assert source.aim.pitch_deg in (0.0, 15.0, 30.0, 45.0)


def test_sweep_composition_mirrors_run_inputs(
    library: PresetLibrary, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Spy on engine.auto_aim_sweep: the adapter must pass exactly the inputs a
    Run builds — Variant power/target/weighting/air, broadband (freq None),
    the Audience mask over the Run window grid, quiet, resolved summation."""
    captured: dict[str, Any] = {}
    real_sweep = engine.auto_aim_sweep

    def spy(*args: Any, **kwargs: Any) -> Any:
        captured["args"] = args
        captured["kwargs"] = kwargs
        return real_sweep(*args, **kwargs)

    monkeypatch.setattr(engine, "auto_aim_sweep", spy)

    source = _source("S1", 0.0, 0.0, yaw_deg=36.87)
    other = _source("S2", 20.0, 15.0, yaw_deg=-135.0, pitch_deg=7.0)
    project = _project(source, other)
    variant = project.variants[0]
    settings = variant.settings

    auto_aim_source(project, variant, library, source)

    args, kwargs = captured["args"], captured["kwargs"]
    source_dicts, presets, xs, ys, listener_z, amp_power_w, freq_hz, weighting, target_db = args[:9]
    assert [s["name"] for s in source_dicts] == ["S1", "S2"]  # target FIRST
    assert len(presets) == 2
    assert listener_z == pytest.approx(project.venue.ear_height_m)
    assert amp_power_w == pytest.approx(settings.power_w)
    assert freq_hz is None  # broadband
    assert weighting == settings.weighting
    assert target_db == pytest.approx(settings.target_spl_db)
    assert kwargs["quiet"] is True
    assert kwargs["air_db_per_m"] == pytest.approx(settings.air_absorption_db_per_m)
    assert kwargs["summation"] == "incoherent"  # 'auto' resolves to incoherent broadband
    assert args[9] == {  # aa dict, passed positionally
        "pitch_min_deg": settings.auto_aim.pitch_min_deg,
        "pitch_max_deg": settings.auto_aim.pitch_max_deg,
        "pitch_step_deg": settings.auto_aim.pitch_step_deg,
    }
    # the mask restricts coverage/tie-break to the Audience polygon over the
    # Run window grid (world coordinates, venue bounding box for indoor)
    mask = kwargs["mask"]
    assert mask is not None
    assert mask.shape == (len(ys), len(xs))
    expected_mask = audience_polygon_mask(xs, ys, project.audience.polygon)
    assert np.array_equal(mask, expected_mask)
    assert 0 < int(mask.sum()) < int(mask.size)  # Audience smaller than the window
    assert float(xs.min()) >= 0.0 and float(xs.max()) <= 20.0  # world-shifted grid


def test_sweep_drive_power_is_variant_power_not_calibration(
    library: PresetLibrary, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Judgment call (flagged): the sweep runs at the Variant's power_w; the
    calibration solve (calibrate_avg_db) is separate and not conflated."""
    captured: dict[str, Any] = {}
    real_sweep = engine.auto_aim_sweep

    def spy(*args: Any, **kwargs: Any) -> Any:
        captured["amp_power_w"] = args[5]
        return real_sweep(*args, **kwargs)

    monkeypatch.setattr(engine, "auto_aim_sweep", spy)

    source = _source("S1", 0.0, 0.0, yaw_deg=36.87)
    project = _project(source)
    variant = project.variants[0]
    variant.settings.calibrate_avg_db = 85.0

    auto_aim_source(project, variant, library, source)
    assert captured["amp_power_w"] == pytest.approx(variant.settings.power_w)

    # the distinction is real: a Run with calibration solves a different power
    result = run_variant(project, variant, library)
    assert result.drive_power_w != pytest.approx(variant.settings.power_w)


# ---------------------------------------------------------------------------
# Per-Source scope: other Sources keep their stored Aim
# ---------------------------------------------------------------------------


def test_other_sources_keep_stored_aim_and_target_solved_first(library: PresetLibrary) -> None:
    """Auto-aim on one Source must not touch the others, and the target is
    solved against the others at their STORED Aim (target-first ordering)."""
    first = _source("S1", 0.0, 0.0, yaw_deg=36.87, pitch_deg=11.0)
    second = _source("S2", 20.0, 15.0, yaw_deg=-135.0, pitch_deg=7.0)
    project = _project(first, second)
    variant = project.variants[0]

    expected_second, _ = _direct_sweep(project, second, library)
    auto_aim_source(project, variant, library, second)

    assert second.aim.pitch_deg == pytest.approx(expected_second)
    assert first.aim.pitch_deg == pytest.approx(11.0)  # untouched
    assert first.aim.yaw_deg == pytest.approx(36.87)
    assert second.aim.yaw_deg == pytest.approx(-135.0)  # pitch only

    # solving the FIRST source sees the second at its stored pitch (7.0),
    # not at any previously solved value
    first.aim.pitch_deg = 0.0
    second.aim.pitch_deg = 7.0
    expected_first, _ = _direct_sweep(project, first, library)
    auto_aim_source(project, variant, library, first)
    assert first.aim.pitch_deg == pytest.approx(expected_first)
    assert second.aim.pitch_deg == pytest.approx(7.0)


# ---------------------------------------------------------------------------
# Runs never re-solve Aim (spec ticket 12 invariant)
# ---------------------------------------------------------------------------


def test_runs_never_resolve_aim(library: PresetLibrary, monkeypatch: pytest.MonkeyPatch) -> None:
    """A Run after a manual aim edit keeps the manual Aim and never calls the
    sweep — auto re-simulations must not overwrite manual aim."""

    def fail_sweep(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("a Run re-solved auto-aim")

    monkeypatch.setattr(engine, "auto_aim_sweep", fail_sweep)

    source = _source("S1", 0.0, 0.0, yaw_deg=36.87, pitch_deg=17.0)
    project = _project(source)
    variant = project.variants[0]

    result = run_variant(project, variant, library)

    assert source.aim.pitch_deg == pytest.approx(17.0)
    assert result.source_stats[0]["pitch_deg"] == pytest.approx(17.0)


# ---------------------------------------------------------------------------
# Persistence: the solved Aim round-trips through the Project file
# ---------------------------------------------------------------------------


def test_solved_aim_persists_in_project_file(library: PresetLibrary, tmp_path: Path) -> None:
    source = _source("S1", 0.0, 0.0, yaw_deg=36.87)
    project = _project(source)
    auto_aim_source(project, project.variants[0], library, source)
    solved = source.aim.pitch_deg
    assert solved > 0.0

    path = tmp_path / "hall.json"
    save_project(project, path, model_names=library.names)
    loaded = load_project(path)

    loaded_source = loaded.variants[0].sources[0]
    assert loaded_source.aim.pitch_deg == pytest.approx(solved)
    assert loaded_source.aim.yaw_deg == pytest.approx(36.87)


# ---------------------------------------------------------------------------
# Refusals (scope boundaries)
# ---------------------------------------------------------------------------


def test_auto_aim_refuses_band_sweep_variant(library: PresetLibrary) -> None:
    """Broadband only — band sweeps are ticket 10, refused like a Run."""
    source = _source("S1", 0.0, 0.0, yaw_deg=36.87)
    project = _project(source)
    variant = project.variants[0]
    variant.settings.frequency_bands_hz = [63.0, 125.0]

    with pytest.raises(RunError, match="band sweeps"):
        auto_aim_source(project, variant, library, source)
    assert source.aim.pitch_deg == pytest.approx(0.0)  # unchanged on refusal


def test_auto_aim_refuses_source_outside_variant(library: PresetLibrary) -> None:
    member = _source("S1", 0.0, 0.0, yaw_deg=36.87)
    outsider = _source("S2", 5.0, 5.0, yaw_deg=0.0)
    project = _project(member)

    with pytest.raises(RunError, match="not part of Variant"):
        auto_aim_source(project, project.variants[0], library, outsider)


def test_auto_aim_refuses_line_array_source(library: PresetLibrary) -> None:
    """Point sources only — Line Array auto-aim is deferred to tickets 07/08."""
    # cast: simulates the ticket-07 schema state, which the Literal does not allow yet
    source = replace(_source("S1", 0.0, 0.0, yaw_deg=36.87), type=cast(Any, "line_array"))
    project = _project(source)

    with pytest.raises(RunError, match="07/08"):
        auto_aim_source(project, project.variants[0], library, source)


def test_auto_aim_refuses_unknown_model(library: PresetLibrary) -> None:
    source = _source("S1", 0.0, 0.0, yaw_deg=36.87)
    source.model = "NoSuchBox"
    project = _project(source)

    with pytest.raises(RunError, match="unknown Model"):
        auto_aim_source(project, project.variants[0], library, source)


# ---------------------------------------------------------------------------
# Editor row edits (review fix: explicit field handling)
# ---------------------------------------------------------------------------


def test_editor_row_change_rejects_unknown_field() -> None:
    """Review fix: _on_row_change must not silently write pitch (or any Aim
    component) for an unrecognized field string — it raises ValueError and
    writes nothing (judgment call: fail fast on internal misuse)."""
    editor = FloorPlanEditor(PresetLibrary({}), on_commit=lambda: None, on_auto_aim=lambda s: None)
    source = Source(name="S1", model="TestBox", position=Position(0.0, 0.0, 6.0), aim=Aim(0.0, 0.0))

    with pytest.raises(ValueError, match="unknown Source row field"):
        editor._on_row_change(source, "bogus", 1.0)  # pylint: disable=protected-access

    assert source.aim.pitch_deg == pytest.approx(0.0)  # nothing written
    assert source.aim.yaw_deg == pytest.approx(0.0)
