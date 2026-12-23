"""Unit tests for band-mode Runs (coverage_app/run.py, ticket 10).

Seams under test: run_variant_bands (Variant with frequency_bands_hz -> one
Result per band through the shared _run_at_frequency composition),
run_variant's broadband contract, the per-band summation policy, per-band
headroom n/a, weighting value differences in band mode (the ticket-05 note:
weighting physically affects values once a band exists), per-band Receiver
SPL with limit checks, and per-band calibration.

The mapping correctness tests use the engine itself as the source of truth,
the way ticket 04 parity-tested run_variant against engine.run(): for a
rectangular Venue the per-band Results must reproduce engine.run_bands()'s
metrics, per-Source stats, drive power and coverage maps exactly (same grid,
same mask semantics, same physics), because the adapter composes the
engine's lower-level functions rather than re-implementing them.
"""

import csv
import math
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from helpers import METRIC_KEYS, SOURCE_STAT_KEYS, engine_run_config

import engine
from coverage_app.models import PresetLibrary, load_preset_library
from coverage_app.project import (
    Position,
    Project,
    Receiver,
    Source,
    default_source_aim,
    new_project,
)
from coverage_app.run import (
    BandSweepResult,
    Result,
    RunError,
    format_band_label,
    is_band_variant,
    run_variant,
    run_variant_bands,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
PRESETS_DIR = REPO_ROOT / "presets"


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


def _band_project(*sources: Source, bands: list[float]) -> Project:
    project = _project_with_sources(*sources)
    project.variants[0].settings.frequency_bands_hz = bands
    return project


def _assert_optional_approx(got: Any, expected: Any, *, abs: float = 1e-9) -> None:
    """approx comparison that also pins None (band-mode n/a fields)."""
    if expected is None:
        assert got is None
    else:
        assert got == pytest.approx(expected, abs=abs)


# ---------------------------------------------------------------------------
# Result shape (judgment call (a): per-band Results in one BandSweepResult)
# ---------------------------------------------------------------------------


def test_band_run_produces_one_result_per_band_in_order(library: PresetLibrary) -> None:
    bands = [63.0, 125.0, 250.0, 1000.0]
    project = _band_project(_source("Main", "C5215-W MKIII", 10.0, 7.5), bands=bands)
    sweep = run_variant_bands(project, project.variants[0], library)

    assert isinstance(sweep, BandSweepResult)
    assert sweep.variant_name == project.variants[0].name
    assert len(sweep.bands) == len(bands)
    assert [band.freq_hz for band in sweep.bands] == bands
    for band in sweep.bands:
        assert isinstance(band, Result)
        assert band.variant_name == sweep.variant_name
        assert band.spl_db.shape == (len(band.ys), len(band.xs))
        assert band.stale is False
    # grid, mask-derived metrics shape and settings are identical across bands
    first = sweep.bands[0]
    for band in sweep.bands[1:]:
        assert np.array_equal(band.xs, first.xs)
        assert np.array_equal(band.ys, first.ys)
        assert band.metrics["n_points"] == first.metrics["n_points"]
        assert band.target_spl_db == first.target_spl_db


def test_run_variant_refuses_band_variants_with_a_pointer(library: PresetLibrary) -> None:
    project = _band_project(_source("Main", "C5215-W MKIII", 10.0, 7.5), bands=[125.0])
    with pytest.raises(RunError, match="run_variant_bands"):
        run_variant(project, project.variants[0], library)


def test_run_variant_bands_refuses_broadband_variants(library: PresetLibrary) -> None:
    project = _project_with_sources(_source("Main", "C5215-W MKIII", 10.0, 7.5))
    with pytest.raises(RunError, match="run_variant"):
        run_variant_bands(project, project.variants[0], library)


def test_broadband_run_result_has_no_band(library: PresetLibrary) -> None:
    """The broadband path is untouched: run_variant -> Result, freq_hz None."""
    project = _project_with_sources(_source("Main", "C5215-W MKIII", 10.0, 7.5))
    result = run_variant(project, project.variants[0], library)
    assert isinstance(result, Result)
    assert not isinstance(result, BandSweepResult)
    assert result.freq_hz is None


# ---------------------------------------------------------------------------
# Parity vs engine.run_bands() (the CLI band path, used as reference only)
# ---------------------------------------------------------------------------


def _assert_matches_engine_run_bands(
    project: Project, variant: Any, library: PresetLibrary, tmp_path: Path
) -> None:
    """Each per-band Result must reproduce engine.run_bands() exactly."""
    bands = variant.settings.frequency_bands_hz
    assert bands
    sweep = run_variant_bands(project, variant, library)
    config = engine_run_config(project, variant)
    if variant.settings.calibrate_avg_db is not None:
        config["calibrate_avg_db"] = variant.settings.calibrate_avg_db
    outdir = tmp_path / "engine_bands"
    summaries = engine.run_bands(
        config, str(outdir), bands, auto_aim=False, make_png=False, quiet=True
    )
    assert len(summaries) == len(sweep.bands)

    for band_result, summary in zip(sweep.bands, summaries, strict=True):
        freq = band_result.freq_hz
        assert freq is not None
        assert summary["freq_hz"] == pytest.approx(freq)
        # resolved summation policy per band (engine.resolve_summation is the
        # single encoder on both sides)
        assert band_result.summation == engine.resolve_summation(config, freq)
        # drive power actually used (per band under calibration)
        assert band_result.drive_power_w == pytest.approx(summary["amp_power_w"], abs=1e-9)
        # the full metric set, None-aware (rated-power keys are None in band mode)
        expected_metrics = summary["metrics"]
        for key in METRIC_KEYS:
            _assert_optional_approx(band_result.metrics[key], expected_metrics[key], abs=1e-9)
        # per-Source stats mirror engine.run_bands()'s stats too
        assert len(band_result.source_stats) == len(summary["stats"])
        for got, exp in zip(band_result.source_stats, summary["stats"], strict=True):
            assert got["name"] == exp["name"]
            for key in SOURCE_STAT_KEYS:
                _assert_optional_approx(got[key], exp[key], abs=1e-9)
        # full coverage-map parity via the engine's own per-band CSV export
        csv_path = outdir / f"band_{freq:g}hz" / "coverage_points.csv"
        with csv_path.open(newline="", encoding="utf-8") as f:
            rows = list(csv.reader(f))
        assert rows[0][:3] == ["x_m", "y_m", "spl_total_db"]
        values = np.array([[float(row[2]) for row in rows[1:]]])[0]
        expected_map = values.reshape(len(band_result.ys), len(band_result.xs))
        assert band_result.spl_db.shape == expected_map.shape
        assert np.allclose(band_result.spl_db, expected_map, atol=0.005)


def test_band_run_matches_engine_run_bands(library: PresetLibrary, tmp_path: Path) -> None:
    """Two Sources, mixed Models, auto summation, default settings."""
    project = _band_project(
        _source("Left", "C5215-W MKIII", 5.0, 7.5),
        _source("Right", "PRX415", 15.0, 7.5),
        bands=[63.0, 125.0, 250.0, 500.0, 1000.0, 4000.0],
    )
    project.variants[0].sources[1].aim.yaw_deg = 180.0
    project.variants[0].sources[1].aim.pitch_deg = 10.0
    _assert_matches_engine_run_bands(project, project.variants[0], library, tmp_path)


def test_band_run_matches_engine_run_bands_with_weighting_and_air(
    library: PresetLibrary, tmp_path: Path
) -> None:
    """A-weighting and air absorption thread through per band, parity held."""
    project = _band_project(
        _source("Main", "C5215-W MKIII", 10.0, 7.5), bands=[125.0, 1000.0, 8000.0]
    )
    settings = project.variants[0].settings
    settings.weighting = "A"
    settings.air_absorption_db_per_m = 0.02
    settings.grid_step_m = 0.25
    settings.target_spl_db = 90.0
    _assert_matches_engine_run_bands(project, project.variants[0], library, tmp_path)


def test_band_run_matches_engine_run_bands_with_calibration(
    library: PresetLibrary, tmp_path: Path
) -> None:
    """Calibration solves per band on both sides (engine.run_bands -> run per
    band re-solves at the unchanged Aim, exactly like the adapter's solve)."""
    project = _band_project(
        _source("Main", "C5215-W MKIII", 10.0, 7.5), bands=[63.0, 250.0, 2000.0]
    )
    project.variants[0].settings.calibrate_avg_db = 85.0
    _assert_matches_engine_run_bands(project, project.variants[0], library, tmp_path)


def test_band_run_matches_engine_run_bands_explicit_coherent(
    library: PresetLibrary, tmp_path: Path
) -> None:
    """Explicit coherent summation is valid in band mode on both sides."""
    project = _band_project(
        _source("Left", "C5215-W MKIII", 5.0, 7.5),
        _source("Right", "C5215-W MKIII", 15.0, 7.5),
        bands=[125.0, 500.0],
    )
    project.variants[0].settings.summation = "coherent"
    _assert_matches_engine_run_bands(project, project.variants[0], library, tmp_path)


# ---------------------------------------------------------------------------
# Summation policy follows frequency (point sources, ticket 10)
# ---------------------------------------------------------------------------


def test_auto_summation_is_coherent_below_250_hz_and_incoherent_at_and_above(
    library: PresetLibrary,
) -> None:
    """The 250 Hz boundary is strict: 249 coherently, 250 incoherently."""
    project = _band_project(
        _source("Main", "C5215-W MKIII", 10.0, 7.5), bands=[125.0, 249.0, 250.0, 500.0]
    )
    sweep = run_variant_bands(project, project.variants[0], library)
    assert [band.summation for band in sweep.bands] == [
        "coherent",
        "coherent",
        "incoherent",
        "incoherent",
    ]


def test_explicit_summation_policies_apply_to_every_band(library: PresetLibrary) -> None:
    project = _band_project(
        _source("Main", "C5215-W MKIII", 10.0, 7.5), bands=[63.0, 250.0, 4000.0]
    )
    settings = project.variants[0].settings
    settings.summation = "coherent"
    sweep = run_variant_bands(project, project.variants[0], library)
    assert [band.summation for band in sweep.bands] == ["coherent"] * 3
    settings.summation = "incoherent"
    sweep = run_variant_bands(project, project.variants[0], library)
    assert [band.summation for band in sweep.bands] == ["incoherent"] * 3


def test_coherent_summation_changes_values_with_multiple_sources(
    library: PresetLibrary,
) -> None:
    """Auto (coherent at 125 Hz) must differ from explicit incoherent — comb
    filtering appears naturally; with ONE Source both are the same map."""
    two_sources = _band_project(
        _source("Left", "C5215-W MKIII", 5.0, 7.5),
        _source("Right", "C5215-W MKIII", 15.0, 7.5),
        bands=[125.0],
    )
    auto = run_variant_bands(two_sources, two_sources.variants[0], library).bands[0]
    assert auto.summation == "coherent"
    two_sources.variants[0].settings.summation = "incoherent"
    incoherent = run_variant_bands(two_sources, two_sources.variants[0], library).bands[0]
    assert not np.allclose(auto.spl_db, incoherent.spl_db)

    one_source = _band_project(_source("Main", "C5215-W MKIII", 10.0, 7.5), bands=[125.0])
    coherent = run_variant_bands(one_source, one_source.variants[0], library).bands[0]
    one_source.variants[0].settings.summation = "incoherent"
    plain = run_variant_bands(one_source, one_source.variants[0], library).bands[0]
    assert np.allclose(coherent.spl_db, plain.spl_db, atol=1e-9)


# ---------------------------------------------------------------------------
# Per-band headroom is n/a (rated_power_metrics returns None in band mode)
# ---------------------------------------------------------------------------


def test_band_mode_rated_power_metrics_are_none(library: PresetLibrary) -> None:
    project = _band_project(_source("Main", "C5215-W MKIII", 10.0, 7.5), bands=[125.0, 1000.0])
    sweep = run_variant_bands(project, project.variants[0], library)
    for band in sweep.bands:
        assert band.metrics["min_db_at_rated_power"] is None
        assert band.metrics["coverage_at_rated_power_pct"] is None
        assert band.metrics["headroom_at_worst_seat_db"] is None
        # the other decision metrics still exist per band
        assert band.metrics["power_for_worst_seat_target_w"] is not None
        assert band.metrics["avg_db"] is not None
        # per-Source headroom is n/a too (no band_max_spl_db data in the library)
        for stats in band.source_stats:
            assert stats["headroom_db"] is None
            assert stats["max_spl_1m_db"] is None


def test_broadband_rated_power_metrics_still_exist(library: PresetLibrary) -> None:
    """Broadband path unchanged: rated-power figures are computed."""
    project = _project_with_sources(_source("Main", "C5215-W MKIII", 10.0, 7.5))
    result = run_variant(project, project.variants[0], library)
    assert result.metrics["headroom_at_worst_seat_db"] is not None
    assert result.metrics["min_db_at_rated_power"] is not None


# ---------------------------------------------------------------------------
# Weighting value differences in band mode (ticket-05 note, completed here)
# ---------------------------------------------------------------------------


def test_weighting_produces_different_per_band_values(library: PresetLibrary) -> None:
    """A/C/none produce DIFFERENT per-band SPL/metrics (ticket-05 criterion).

    Verified empirically against engine.weighting_db() before pinning: at
    63 Hz A = -26.2 dB, C = -0.8 dB, none = 0 dB, so all three pairwise
    differ by > 0.5 dB at that band.
    """
    project = _band_project(_source("Main", "C5215-W MKIII", 10.0, 7.5), bands=[63.0, 1000.0])
    project.receivers.append(Receiver(name="R", x=12.0, y=8.0))
    settings = project.variants[0].settings

    avgs: dict[str, float] = {}
    receiver_spls: dict[str, float] = {}
    for weighting in ("none", "A", "C"):
        settings.weighting = weighting
        band = run_variant_bands(project, project.variants[0], library).bands[0]
        assert band.freq_hz == 63.0
        avgs[weighting] = band.metrics["avg_db"]
        receiver_spls[weighting] = band.receivers[0].spl_db

    assert abs(avgs["A"] - avgs["none"]) > 20.0
    assert abs(avgs["C"] - avgs["none"]) > 0.5
    assert abs(avgs["A"] - avgs["C"]) > 20.0
    assert abs(receiver_spls["A"] - receiver_spls["none"]) > 20.0
    assert abs(receiver_spls["C"] - receiver_spls["none"]) > 0.5
    # the difference is exactly the weighting curve at the band
    assert receiver_spls["A"] - receiver_spls["none"] == pytest.approx(
        engine.weighting_db(63.0, "A"), abs=1e-9
    )
    assert receiver_spls["C"] - receiver_spls["none"] == pytest.approx(
        engine.weighting_db(63.0, "C"), abs=1e-9
    )


def test_weighting_remains_a_no_op_in_broadband_mode(library: PresetLibrary) -> None:
    """Ticket-05 pass-through pinned: without a band, weighting changes nothing."""
    project = _project_with_sources(_source("Main", "C5215-W MKIII", 10.0, 7.5))
    settings = project.variants[0].settings
    settings.weighting = "none"
    unweighted = run_variant(project, project.variants[0], library)
    settings.weighting = "A"
    weighted = run_variant(project, project.variants[0], library)
    assert weighted.metrics["avg_db"] == pytest.approx(unweighted.metrics["avg_db"], abs=1e-12)
    assert np.array_equal(weighted.spl_db, unweighted.spl_db)


# ---------------------------------------------------------------------------
# Per-band Receiver SPL with limit checks
# ---------------------------------------------------------------------------


def test_receiver_spl_is_per_band_and_matches_the_grid(library: PresetLibrary) -> None:
    """A Receiver on a grid point reports exactly that grid point's value, per band."""
    project = _band_project(_source("Main", "C5215-W MKIII", 10.0, 7.5), bands=[63.0, 4000.0])
    project.receivers.append(Receiver(name="Grid point", x=12.0, y=8.0))
    sweep = run_variant_bands(project, project.variants[0], library)

    spls = []
    for band in sweep.bands:
        ix = int(np.abs(band.xs - 12.0).argmin())
        iy = int(np.abs(band.ys - 8.0).argmin())
        assert band.xs[ix] == pytest.approx(12.0)
        assert band.ys[iy] == pytest.approx(8.0)
        assert len(band.receivers) == 1
        receiver = band.receivers[0]
        assert receiver.spl_db == pytest.approx(band.spl_db[iy, ix], abs=1e-9)
        spls.append(receiver.spl_db)
    # the bands genuinely differ at the Receiver (LF rolloff + pattern)
    assert abs(spls[0] - spls[1]) > 1.0


def test_receiver_limit_checks_are_per_band(library: PresetLibrary) -> None:
    """One Receiver limit can pass in one band and fail in another."""
    project = _band_project(_source("Main", "C5215-W MKIII", 10.0, 7.5), bands=[63.0, 4000.0])
    project.receivers.append(Receiver(name="Neighbor", x=12.0, y=8.0))
    sweep = run_variant_bands(project, project.variants[0], library)
    low, high = (band.receivers[0].spl_db for band in sweep.bands)
    assert low != high

    # limit exactly between the two bands' SPL values
    project.receivers[0].limit_db = (low + high) / 2.0
    sweep = run_variant_bands(project, project.variants[0], library)
    checks = [band.receivers[0].limit for band in sweep.bands]
    louder_index = 0 if low > high else 1
    quieter_index = 1 - louder_index
    louder_check = checks[louder_index]
    quieter_check = checks[quieter_index]
    assert louder_check is not None and quieter_check is not None
    assert louder_check.passed is False
    assert quieter_check.passed is True
    half = abs(low - high) / 2.0
    assert louder_check.margin_db == pytest.approx(-half, abs=1e-9)
    assert quieter_check.margin_db == pytest.approx(half, abs=1e-9)


def test_cap_check_is_per_band(library: PresetLibrary) -> None:
    """The Audience max-SPL cap is evaluated against each band's own max."""
    project = _band_project(_source("Main", "C5215-W MKIII", 10.0, 7.5), bands=[63.0, 4000.0])
    sweep = run_variant_bands(project, project.variants[0], library)
    maxes = [band.metrics["max_db"] for band in sweep.bands]
    assert maxes[0] != maxes[1]

    project.audience.max_spl_cap_db = (maxes[0] + maxes[1]) / 2.0
    sweep = run_variant_bands(project, project.variants[0], library)
    caps = [band.cap_check for band in sweep.bands]
    louder_index = 0 if maxes[0] > maxes[1] else 1
    louder_cap = caps[louder_index]
    quieter_cap = caps[1 - louder_index]
    assert louder_cap is not None and quieter_cap is not None
    assert louder_cap.passed is False
    assert quieter_cap.passed is True


# ---------------------------------------------------------------------------
# Per-band calibration
# ---------------------------------------------------------------------------


def test_calibration_solves_drive_power_per_band(library: PresetLibrary) -> None:
    project = _band_project(_source("Main", "C5215-W MKIII", 10.0, 7.5), bands=[63.0, 1000.0])
    project.variants[0].settings.calibrate_avg_db = 85.0
    sweep = run_variant_bands(project, project.variants[0], library)
    for band in sweep.bands:
        assert band.metrics["avg_db"] == pytest.approx(85.0, abs=1e-6)
    # the solved drive power is per band and differs between bands. Direction
    # (verified empirically): the 63 Hz band needs LESS power — the Model's
    # pattern is omnidirectional at/below pattern_omni_hz (125 Hz), so
    # off-axis losses vanish and the Audience average rises despite the LF
    # rolloff, outweighing the ~-3 dB sensitivity loss at 63 Hz.
    assert sweep.bands[0].drive_power_w < sweep.bands[1].drive_power_w
    assert sweep.bands[0].drive_power_w != project.variants[0].settings.power_w


# ---------------------------------------------------------------------------
# Ephemeral: no disk writes, no CLI entry points
# ---------------------------------------------------------------------------


def test_band_run_writes_nothing_to_disk(
    library: PresetLibrary, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = _band_project(_source("Main", "C5215-W MKIII", 10.0, 7.5), bands=[125.0, 250.0])
    monkeypatch.chdir(tmp_path)
    run_variant_bands(project, project.variants[0], library)
    assert list(tmp_path.iterdir()) == []


def test_band_run_never_calls_the_cli_entry_points(
    library: PresetLibrary, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The adapter composes lower-level engine functions, never run()/run_bands()."""

    def _forbidden(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("CLI entry point called from the app Run path")

    monkeypatch.setattr(engine, "run", _forbidden)
    monkeypatch.setattr(engine, "run_bands", _forbidden)
    monkeypatch.setattr(engine, "write_png", _forbidden)
    monkeypatch.setattr(engine, "write_csvs", _forbidden)
    project = _band_project(_source("Main", "C5215-W MKIII", 10.0, 7.5), bands=[125.0, 250.0])
    sweep = run_variant_bands(project, project.variants[0], library)
    assert all(band.metrics["n_points"] > 0 for band in sweep.bands)


# ---------------------------------------------------------------------------
# Shared band helpers (review fixes 4+5): single-sourced dispatch + labels
# ---------------------------------------------------------------------------


def test_is_band_variant_predicate() -> None:
    """The single band/broadband dispatch predicate used by all four sites."""
    project = new_project()
    variant = project.variants[0]
    assert not is_band_variant(variant)
    variant.settings.frequency_bands_hz = [125.0]
    assert is_band_variant(variant)
    variant.settings.frequency_bands_hz = None
    assert not is_band_variant(variant)


def test_format_band_label_single_sources_the_frequency_formatting() -> None:
    assert format_band_label(None) == ""
    assert format_band_label(None, template=", band {band}") == ""
    assert format_band_label(63.0) == "63 Hz"
    assert format_band_label(63.0, template=", band {band}") == ", band 63 Hz"
    assert format_band_label(125.0, template=" · {band} band") == " · 125 Hz band"
    assert format_band_label(250.0, template="coverage in the {band} band") == (
        "coverage in the 250 Hz band"
    )


# ---------------------------------------------------------------------------
# Failure paths
# ---------------------------------------------------------------------------


def test_band_run_with_unknown_model_is_a_run_error(library: PresetLibrary) -> None:
    project = _band_project(_source("Ghost", "NoSuchBox", 10.0, 7.5), bands=[125.0])
    with pytest.raises(RunError, match="unknown Model"):
        run_variant_bands(project, project.variants[0], library)


def test_band_run_without_sources_is_refused(library: PresetLibrary) -> None:
    project = new_project()
    project.variants[0].settings.frequency_bands_hz = [125.0]
    with pytest.raises(RunError, match="no Sources"):
        run_variant_bands(project, project.variants[0], library)


def test_band_run_validates_inputs_like_broadband(library: PresetLibrary) -> None:
    project = _band_project(_source("Main", "C5215-W MKIII", 10.0, 7.5), bands=[125.0])
    project.variants[0].settings.grid_step_m = 0.0
    with pytest.raises(RunError, match="grid step"):
        run_variant_bands(project, project.variants[0], library)


def test_coherent_summation_without_bands_is_still_refused(library: PresetLibrary) -> None:
    """Explicit coherent requires a band — broadband run_variant still refuses."""
    project = _project_with_sources(_source("Main", "C5215-W MKIII", 10.0, 7.5))
    project.variants[0].settings.summation = "coherent"
    with pytest.raises(RunError, match="coherent"):
        run_variant(project, project.variants[0], library)


def test_band_spl_differs_across_bands(library: PresetLibrary) -> None:
    """Sanity: the bands are physically distinct Runs, not copies.

    Band choice matters: the engine models no HF rolloff, so bands at/above
    pattern_full_hz (1 kHz) are identical without air absorption — the
    distinct physics lives at LF (rolloff, pattern widening).
    """
    project = _band_project(
        _source("Main", "C5215-W MKIII", 10.0, 7.5), bands=[31.5, 250.0, 1000.0]
    )
    # aim the Source on-axis at the far grid point (20, 7.5) so directivity
    # attenuation is ~0 there at every band and the comparison isolates the
    # LF rolloff
    source = project.variants[0].sources[0]
    source.aim.yaw_deg = 0.0
    source.aim.pitch_deg = math.degrees(math.atan2(6.0 - 1.2, 10.0))
    sweep = run_variant_bands(project, project.variants[0], library)
    maps = [band.spl_db for band in sweep.bands]
    assert not np.allclose(maps[0], maps[1])
    assert not np.allclose(maps[1], maps[2])
    low, high = sweep.bands[0], sweep.bands[2]
    ix = int(np.abs(low.xs - 20.0).argmin())
    iy = int(np.abs(low.ys - 7.5).argmin())
    assert low.xs[ix] == pytest.approx(20.0)
    assert low.ys[iy] == pytest.approx(7.5)
    # on-axis at (20, 7.5): the 31.5 Hz band sits ~24 dB below the 1 kHz band
    # (verified empirically; equals the engine's sensitivity_at rolloff)
    assert high.spl_db[iy, ix] - low.spl_db[iy, ix] > 20.0
