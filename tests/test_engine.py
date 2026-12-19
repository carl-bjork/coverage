"""Regression tests for the engine module (engine.py).

Seams under test (public module functions): weighting_db, combine, aim_vector,
off_axis_angles, directivity_attenuation, speaker_spl_map, metrics, run,
per_speaker_stats.

Expected values come from independent sources of truth — IEC 61672 tabulated
weightings, the inverse-square law, hand-computed geometry, and manufacturer
datasheets — never from re-running the implementation's own formula.

Tests that pin behavior scheduled to change carry a comment referencing the
work item (WI-xx in WORK_ITEMS.md) that will turn them red first.
"""

import copy
import math

import numpy as np
import pytest

import engine

# ---------------------------------------------------------------------------
# Frequency weighting — IEC 61672 tabulated values (tolerance 0.15 dB)
# ---------------------------------------------------------------------------

IEC_A = {63: -26.2, 125: -16.1, 250: -8.6, 500: -3.2, 1000: 0.0, 2000: 1.2, 4000: 1.0, 8000: -1.1}
IEC_C = {63: -0.8, 125: -0.2, 250: 0.0, 500: 0.0, 1000: 0.0, 2000: -0.2, 4000: -0.8, 8000: -3.0}


@pytest.mark.parametrize("f,expected", sorted(IEC_A.items()))
def test_weighting_a_matches_iec61672(f, expected):
    assert engine.weighting_db(f, "A") == pytest.approx(expected, abs=0.15)


@pytest.mark.parametrize("f,expected", sorted(IEC_C.items()))
def test_weighting_c_matches_iec61672(f, expected):
    assert engine.weighting_db(f, "C") == pytest.approx(expected, abs=0.15)


def test_weighting_none_and_unknown_freq():
    assert engine.weighting_db(1000.0, "none") == 0.0
    assert engine.weighting_db(None, "A") == 0.0
    assert engine.weighting_db(1000.0, None) == 0.0


# ---------------------------------------------------------------------------
# Inverse-square law and power scaling (speaker_spl_map, on-axis points)
# ---------------------------------------------------------------------------


def _on_axis_map(power_w):
    """Single speaker at origin-ish, listener plane at same height, yaw=0.

    Grid points (x, 0, 5) lie exactly on the forward axis, so directivity
    attenuation is 0 dB and SPL = sens + 10log10(P) - 20log10(r).
    xs starts at 5 m so no grid point coincides with the speaker (which
    would give a zero-length direction vector).
    """
    xs = np.array([5.0, 10.0, 20.0])
    ys = np.array([0.0, 10.0, 20.0])
    sp = {"name": "S", "position": [0.0, 0.0, 5.0], "yaw_deg": 0.0, "pitch_deg": 0.0}
    preset = engine.SPEAKER_PRESETS["C5215-W MKIII"]  # sensitivity 100 dB @ 1 W / 1 m
    return engine.speaker_spl_map(sp, preset, xs, ys, 5.0, power_w)


def test_inverse_square_on_axis():
    m = _on_axis_map(1.0)
    # point (10, 0): r = 10 m -> 100 - 20*log10(10) = 80.0 dB
    assert m[0, 1] == pytest.approx(80.0, abs=1e-9)
    # point (20, 0): r = 20 m -> 100 - 20*log10(20) = 73.979 dB
    assert m[0, 2] == pytest.approx(100.0 - 20.0 * math.log10(20.0), abs=1e-9)


def test_distance_doubling_costs_6_db():
    m = _on_axis_map(1.0)
    assert m[0, 1] - m[0, 2] == pytest.approx(20.0 * math.log10(2.0), abs=1e-9)


def test_power_doubling_adds_3_db_everywhere():
    m1 = _on_axis_map(1.0)
    m2 = _on_axis_map(2.0)
    assert np.allclose(m2 - m1, 10.0 * math.log10(2.0), atol=1e-9)


# ---------------------------------------------------------------------------
# Incoherent power summation (combine)
# ---------------------------------------------------------------------------


def test_combine_two_equal_sources_adds_3_db():
    a = np.full((3, 3), 80.0)
    total = engine.combine([a, a])
    assert np.allclose(total, 80.0 + 10.0 * math.log10(2.0), atol=1e-9)


def test_combine_single_map_passthrough():
    a = np.array([[70.0, 80.0], [90.0, 100.0]])
    assert np.allclose(engine.combine([a]), a)


def test_combine_ten_equal_sources_adds_10_db():
    a = np.full((2, 2), 70.0)
    total = engine.combine([a] * 10)
    assert np.allclose(total, 80.0, atol=1e-9)


# ---------------------------------------------------------------------------
# Geometry helpers
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "yaw,pitch,expected",
    [
        (0, 0, [1.0, 0.0, 0.0]),
        (90, 0, [0.0, 1.0, 0.0]),
        (180, 0, [-1.0, 0.0, 0.0]),
        (270, 0, [0.0, -1.0, 0.0]),
        (0, 90, [0.0, 0.0, -1.0]),  # pitch positive = down
        (0, -90, [0.0, 0.0, 1.0]),
    ],
)
def test_aim_vector_cardinal(yaw, pitch, expected):
    v = engine.aim_vector(yaw, pitch)
    assert np.allclose(v, expected, atol=1e-9)
    assert np.linalg.norm(v) == pytest.approx(1.0, abs=1e-9)


def test_off_axis_angles_known_directions():
    fwd = engine.aim_vector(0, 0)  # +x
    dirs = np.array(
        [
            [1.0, 0.0, 0.0],  # straight ahead
            [0.0, 1.0, 0.0],  # 90 deg to the side
            [0.0, 0.0, 1.0],  # straight up
            [1.0, 0.0, -1.0],  # 45 deg below the axis
        ]
    )
    th, tv = engine.off_axis_angles(dirs, fwd)
    assert abs(th[0]) < 1e-9 and abs(tv[0]) < 1e-9
    assert abs(abs(th[1]) - 90.0) < 1e-9 and abs(tv[1]) < 1e-9
    assert abs(th[2]) < 1e-9 and abs(tv[2] - 90.0) < 1e-9
    assert abs(th[3]) < 1e-9 and abs(tv[3] + 45.0) < 1e-9


# ---------------------------------------------------------------------------
# Directivity — behavioral invariants (must survive the WI-02 edge fix)
# ---------------------------------------------------------------------------


def test_directivity_on_axis_is_zero():
    att = engine.directivity_attenuation(np.array([0.0]), np.array([0.0]), 90.0, 40.0)
    assert att[0] == 0.0


def test_directivity_never_positive_and_floored():
    th = np.linspace(-180.0, 180.0, 721)
    tv = np.linspace(-90.0, 90.0, 361)
    TH, TV = np.meshgrid(th, tv, indexing="ij")
    att = engine.directivity_attenuation(TH.ravel(), TV.ravel(), 90.0, 40.0)
    assert att.max() <= 0.0
    assert att.min() >= engine.MIN_ATTENUATION_DB


def test_directivity_monotonic_off_axis():
    th = np.linspace(0.0, 180.0, 181)
    att = engine.directivity_attenuation(th, np.zeros_like(th), 90.0, 40.0)
    assert np.all(np.diff(att) <= 1e-9)


def test_directivity_behind_speaker_strongly_attenuated():
    att = engine.directivity_attenuation(np.array([180.0]), np.array([0.0]), 90.0, 40.0)
    assert att[0] <= -10.0


def test_directivity_omni_pattern_has_no_attenuation():
    """Documented semantics of pattern_omni_hz: 360 deg pattern = no attenuation."""
    th = np.linspace(-180.0, 180.0, 37)
    tv = np.linspace(-90.0, 90.0, 19)
    TH, TV = np.meshgrid(th, tv, indexing="ij")
    att = engine.directivity_attenuation(TH.ravel(), TV.ravel(), 360.0, 360.0)
    assert np.allclose(att, 0.0)


# WI-02 (red first): a horn's nominal coverage angle is defined by its -6 dB
# points, so the attenuation AT the edge angle must be -6 dB, not 0 dB.
def test_directivity_minus_6db_at_nominal_pattern_edge():
    att_h = engine.directivity_attenuation(np.array([45.0]), np.array([0.0]), 90.0, 40.0)
    att_v = engine.directivity_attenuation(np.array([0.0]), np.array([20.0]), 90.0, 40.0)
    assert att_h[0] == pytest.approx(-6.0, abs=1e-9)
    assert att_v[0] == pytest.approx(-6.0, abs=1e-9)


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------


def test_metrics_constant_map():
    m = np.full((4, 5), 90.0)
    r = engine.metrics(m, None, None, 85.0)
    assert r["min_db"] == r["max_db"] == 90.0
    assert r["avg_db"] == 90.0  # any average of a constant map is the constant
    assert r["uniformity_db"] == 0.0
    assert r["coverage_pct"] == 100.0
    assert r["n_points"] == 20


def test_metrics_below_target_zero_coverage():
    m = np.full((4, 5), 80.0)
    r = engine.metrics(m, None, None, 85.0)
    assert r["coverage_pct"] == 0.0


# WI-05 (red first): "average SPL" must be the energetic average
# 10*log10(mean(10^(L/10))), not the arithmetic mean of dB values.
# For levels [80, 100] dB: mean power = (1e8 + 1e10)/2 = 5.05e9 -> 97.033 dB.
# (Arithmetic mean of dB would give 90 dB — wrong.)
def test_metrics_avg_is_energetic():
    m = np.array([[80.0, 100.0]])
    r = engine.metrics(m, None, None, 85.0)
    assert r["avg_db"] == pytest.approx(97.033, abs=1e-3)


# ---------------------------------------------------------------------------
# End-to-end: calibration reaches the requested average (definition-agnostic)
# ---------------------------------------------------------------------------


def _small_config():
    return {
        "room": {"length": 20.0, "width": 20.0, "height": 10.0},
        "listener_height": 1.5,
        "grid_step": 2.0,
        "target_spl_db": 85.0,
        "calibrate_avg_db": 85.0,
        "auto_aim": {"enabled": False},
        "speakers": [
            {
                "name": "S1",
                "model": "C5215-W MKIII",
                "position": [1.0, 10.0, 6.0],
                "yaw_deg": 0.0,
                "pitch_deg": 20.0,
            },
        ],
    }


def test_calibration_reaches_target_average(tmp_path):
    res = engine.run(_small_config(), str(tmp_path), auto_aim=False, make_png=False, quiet=True)
    assert abs(res["metrics"]["avg_db"] - 85.0) < 1e-6
    assert (tmp_path / "coverage_points.csv").exists()
    assert (tmp_path / "summary.csv").exists()


# ---------------------------------------------------------------------------
# Per-speaker stats
# ---------------------------------------------------------------------------


def _stats_inputs(power_w, freq_hz=None, weighting=None):
    xs = np.array([5.0, 10.0, 20.0])
    ys = np.array([0.0, 10.0, 20.0])
    sp = {
        "name": "S",
        "model": "C5215-W MKIII",
        "position": [0.0, 0.0, 5.0],
        "yaw_deg": 0.0,
        "pitch_deg": 0.0,
    }
    preset = engine.SPEAKER_PRESETS["C5215-W MKIII"]
    m = engine.speaker_spl_map(sp, preset, xs, ys, 5.0, power_w, freq_hz, weighting)
    return [sp], [preset], [m], xs, ys


# WI-03 (red first): the C5215-W datasheet quotes 500 W RMS / 2000 W peak and
# "max SPL 133 dB" — which equals 100 + 10log10(2000), i.e. the PEAK figure.
# Continuous max is 100 + 10log10(500) = 127 dB. Headroom must use continuous.
def test_preset_carries_continuous_and_peak_max_spl():
    preset = engine.SPEAKER_PRESETS["C5215-W MKIII"]
    assert preset["max_spl_continuous_db"] == pytest.approx(127.0, abs=0.05)
    assert preset["max_spl_peak_db"] == pytest.approx(133.0, abs=0.05)


def test_headroom_uses_continuous_max_spl():
    speakers, presets, maps, xs, ys = _stats_inputs(500.0)
    stats = engine.per_speaker_stats(speakers, presets, maps, xs, ys, 5.0, 500.0)
    # driven at 500 W = 100 + 10log10(500) = 126.99 dB -> headroom vs 127 dB ~ 0
    assert stats[0]["driven_spl_1m_db"] == pytest.approx(126.99, abs=0.05)
    assert stats[0]["headroom_db"] == pytest.approx(0.0, abs=0.05)


# WI-04 (red first): in band mode the driven level must use the band sensitivity
# and weighting, and headroom must be suppressed (per-band max SPL is not
# modeled yet, see WI-11) instead of comparing against the broadband figure.
def test_band_mode_driven_level_uses_band_sensitivity_and_weighting():
    speakers, presets, maps, xs, ys = _stats_inputs(100.0, freq_hz=63.0, weighting="A")
    stats = engine.per_speaker_stats(
        speakers, presets, maps, xs, ys, 5.0, 100.0, freq_hz=63.0, weighting="A"
    )
    preset = presets[0]
    expected = (
        engine.sensitivity_at(preset, 63.0)
        + engine.weighting_db(63.0, "A")
        + 10.0 * math.log10(100.0)
    )
    assert stats[0]["driven_spl_1m_db"] == pytest.approx(expected, abs=1e-9)
    assert stats[0]["headroom_db"] is None


def test_broadband_mode_still_reports_headroom():
    speakers, presets, maps, xs, ys = _stats_inputs(100.0)
    stats = engine.per_speaker_stats(speakers, presets, maps, xs, ys, 5.0, 100.0)
    assert stats[0]["headroom_db"] is not None


# ---------------------------------------------------------------------------
# WI-06 (red first): run()/run_bands() must not mutate the caller's config
# (auto-aim writes pitch_deg; run() also wrote listener_height into room).
# ---------------------------------------------------------------------------


def _aim_config():
    cfg = _small_config()
    cfg["auto_aim"] = {
        "enabled": True,
        "pitch_min_deg": 0.0,
        "pitch_max_deg": 10.0,
        "pitch_step_deg": 5.0,
    }
    return cfg


def test_run_does_not_mutate_input_config(tmp_path):
    cfg = _aim_config()
    original = copy.deepcopy(cfg)
    engine.run(cfg, str(tmp_path), auto_aim=True, make_png=False, quiet=True)
    assert cfg == original


def test_run_bands_does_not_mutate_input_config(tmp_path):
    cfg = _aim_config()
    original = copy.deepcopy(cfg)
    engine.run_bands(cfg, str(tmp_path), [125.0, 250.0], auto_aim=True, make_png=False)
    assert cfg == original


# ---------------------------------------------------------------------------
# WI-08 (red first): audience area — mask helper, masked metrics, run() wiring
# ---------------------------------------------------------------------------


def test_audience_mask_rectangle():
    xs = np.array([0.0, 5.0, 10.0])
    ys = np.array([0.0, 5.0, 10.0])
    mask = engine.audience_mask(xs, ys, {"x": [2.0, 8.0], "y": [0.0, 10.0]})
    assert mask.shape == (3, 3)
    assert mask[:, 1].all()  # x = 5 column inside
    assert not mask[:, 0].any() and not mask[:, 2].any()


def test_audience_mask_list_unions_rectangles():
    xs = np.array([0.0, 5.0, 10.0])
    ys = np.array([0.0, 5.0, 10.0])
    mask = engine.audience_mask(
        xs, ys, [{"x": [0.0, 2.0], "y": [0.0, 10.0]}, {"x": [8.0, 10.0], "y": [0.0, 10.0]}]
    )
    assert mask[:, 0].all() and mask[:, 2].all() and not mask[:, 1].any()


def test_audience_mask_none_is_full_grid():
    xs = np.array([0.0, 5.0])
    ys = np.array([0.0, 5.0])
    assert engine.audience_mask(xs, ys, None).all()


def test_metrics_with_audience_mask():
    m = np.array([[80.0, 90.0], [100.0, 110.0]])
    mask = np.array([[True, True], [False, False]])  # only first row counts
    r = engine.metrics(m, None, None, 85.0, mask=mask)
    assert r["n_points"] == 2
    assert r["grid_points"] == 4
    assert r["min_db"] == 80.0 and r["max_db"] == 90.0
    assert r["coverage_pct"] == pytest.approx(50.0)
    assert r["avg_db"] == pytest.approx(engine.energetic_mean_db(np.array([80.0, 90.0])))


def test_run_with_audience_area(tmp_path):
    cfg = _small_config()
    cfg["audience_area"] = {"x": [0.0, 10.0], "y": [0.0, 20.0]}  # left half of 20x20
    res = engine.run(cfg, str(tmp_path), auto_aim=False, make_png=False, quiet=True)
    m = res["metrics"]
    assert 0 < m["n_points"] < m["grid_points"]


def test_calibration_targets_audience_average(tmp_path):
    """With an audience area, calibrate_avg_db must be solved over the audience
    (not the whole grid), so the reported audience avg equals the target."""
    cfg = _small_config()
    cfg["audience_area"] = {"x": [0.0, 10.0], "y": [0.0, 20.0]}
    res = engine.run(cfg, str(tmp_path), auto_aim=False, make_png=False, quiet=True)
    assert abs(res["metrics"]["avg_db"] - 85.0) < 1e-6


# ---------------------------------------------------------------------------
# WI-09 (red first): decision metrics — std / ±X dB uniformity, worst-seat
# power, coverage and headroom at continuous rated power.
# ---------------------------------------------------------------------------


def test_metrics_std_and_within_band():
    r = engine.metrics(np.array([[82.0, 88.0]]), None, None, 85.0)
    assert r["std_db"] == pytest.approx(3.0)
    assert r["within_pm3db_pct"] == pytest.approx(100.0)  # |82-85|=3, |88-85|=3
    assert r["within_pm6db_pct"] == pytest.approx(100.0)
    r2 = engine.metrics(np.array([[80.0, 90.0]]), None, None, 85.0)
    assert r2["within_pm3db_pct"] == pytest.approx(0.0)  # both 5 dB off
    assert r2["within_pm6db_pct"] == pytest.approx(100.0)


def test_run_reports_decision_metrics(tmp_path):
    res = engine.run(_small_config(), str(tmp_path), auto_aim=False, make_png=False, quiet=True)
    m = res["metrics"]
    # SPL scales as 10log10(P): worst-seat power = P * 10^((target - min)/10)
    expected = res["amp_power_w"] * 10.0 ** ((85.0 - m["min_db"]) / 10.0)
    assert m["power_for_worst_seat_target_w"] == pytest.approx(expected, rel=1e-9)
    assert m["coverage_at_rated_power_pct"] is not None
    assert m["min_db_at_rated_power"] is not None
    assert m["headroom_at_worst_seat_db"] == pytest.approx(m["min_db_at_rated_power"] - 85.0)


def test_band_mode_suppresses_rated_power_metrics(tmp_path):
    cfg = _small_config()
    cfg["frequency_hz"] = 125.0
    res = engine.run(cfg, str(tmp_path), auto_aim=False, make_png=False, quiet=True)
    # per-band rated power is not modeled (WI-11) -> suppress, but worst-seat
    # power (pure level scaling) is still valid
    assert res["metrics"]["coverage_at_rated_power_pct"] is None
    assert res["metrics"]["power_for_worst_seat_target_w"] is not None


# ---------------------------------------------------------------------------
# WI-13 (red first): cleanup bundle
# ---------------------------------------------------------------------------


def test_coincident_grid_point_does_not_produce_nan():
    """A grid point exactly at the speaker position must not poison the map."""
    xs = np.array([0.0, 10.0])
    ys = np.array([0.0, 10.0])
    sp = {"name": "S", "position": [0.0, 0.0, 5.0], "yaw_deg": 0.0, "pitch_deg": 0.0}
    preset = engine.SPEAKER_PRESETS["C5215-W MKIII"]
    m = engine.speaker_spl_map(sp, preset, xs, ys, 5.0, 1.0)  # (0,0,5) == speaker pos
    assert not np.isnan(m).any()


def test_near_field_warning_printed(tmp_path, capsys):
    cfg = _small_config()
    cfg["speakers"][0]["position"] = [0.5, 10.0, 1.5]  # 0.5 m from a grid point
    engine.run(cfg, str(tmp_path), auto_aim=False, make_png=False, quiet=False)
    assert "near field" in capsys.readouterr().out.lower()


def _farthest_stats(yaw_deg):
    xs = np.array([5.0, 10.0, 20.0])
    ys = np.array([0.0])
    sp = {"name": "S", "position": [0.0, 0.0, 5.0], "yaw_deg": yaw_deg, "pitch_deg": 0.0}
    preset = engine.SPEAKER_PRESETS["C5215-W MKIII"]
    m = engine.speaker_spl_map(sp, preset, xs, ys, 5.0, 100.0)
    stats = engine.per_speaker_stats([sp], [preset], [m], xs, ys, 5.0, 100.0)[0]
    return stats, preset


def test_farthest_point_on_axis_matches_naive_formula():
    # facing +x: farthest point (20,0,5) is on-axis, so directivity ~0 dB and
    # the directivity-aware value must equal cont_max - 20log10(r)
    s, preset = _farthest_stats(0.0)
    naive = preset["max_spl_continuous_db"] - 20.0 * math.log10(20.0)
    assert s["max_spl_at_farthest_point_db"] == pytest.approx(naive, abs=0.01)


def test_farthest_point_behind_speaker_is_directivity_limited():
    # facing -x: the farthest point is directly behind -> heavy attenuation,
    # so the achievable max must be far below the naive distance-only formula
    s, preset = _farthest_stats(180.0)
    naive = preset["max_spl_continuous_db"] - 20.0 * math.log10(20.0)
    assert s["max_spl_at_farthest_point_db"] < naive - 10.0


def test_validation_speaker_outside_room(tmp_path):
    cfg = _small_config()
    cfg["speakers"][0]["position"] = [25.0, 10.0, 6.0]  # room length is 20 m
    with pytest.raises(engine.ConfigError):
        engine.run(cfg, str(tmp_path), auto_aim=False, make_png=False, quiet=True)


def test_validation_speaker_above_ceiling(tmp_path):
    cfg = _small_config()
    cfg["speakers"][0]["position"] = [1.0, 10.0, 12.0]  # room height is 10 m
    with pytest.raises(engine.ConfigError):
        engine.run(cfg, str(tmp_path), auto_aim=False, make_png=False, quiet=True)


def test_validation_listener_height_outside_room(tmp_path):
    cfg = _small_config()
    cfg["listener_height"] = 15.0  # room height is 10 m
    with pytest.raises(engine.ConfigError):
        engine.run(cfg, str(tmp_path), auto_aim=False, make_png=False, quiet=True)


def test_validation_bad_grid_step(tmp_path):
    cfg = _small_config()
    cfg["grid_step"] = 0.0
    with pytest.raises(engine.ConfigError):
        engine.run(cfg, str(tmp_path), auto_aim=False, make_png=False, quiet=True)


def test_default_power_uses_actual_model(tmp_path):
    cfg = _small_config()
    cfg.pop("calibrate_avg_db")
    cfg["speakers"][0]["model"] = "PRX415"  # 300 W, not the C5215's 500 W
    res = engine.run(cfg, str(tmp_path), auto_aim=False, make_png=False, quiet=True)
    assert res["amp_power_w"] == pytest.approx(300.0)


def test_mixed_models_require_explicit_power(tmp_path):
    cfg = _small_config()
    cfg.pop("calibrate_avg_db")
    cfg["speakers"][0]["model"] = "PRX415"
    cfg["speakers"].append(
        {
            "name": "S2",
            "model": "C5215-W MKIII",
            "position": [15.0, 10.0, 6.0],
            "yaw_deg": 180.0,
            "pitch_deg": 20.0,
        }
    )
    with pytest.raises(engine.ConfigError):
        engine.run(cfg, str(tmp_path), auto_aim=False, make_png=False, quiet=True)


def test_air_absorption_kwarg_attenuates_with_distance():
    xs = np.array([5.0, 10.0, 20.0])
    ys = np.array([0.0, 10.0, 20.0])
    sp = {"name": "S", "position": [0.0, 0.0, 5.0], "yaw_deg": 0.0, "pitch_deg": 0.0}
    preset = engine.SPEAKER_PRESETS["C5215-W MKIII"]
    m0 = engine.speaker_spl_map(sp, preset, xs, ys, 5.0, 1.0)
    m1 = engine.speaker_spl_map(sp, preset, xs, ys, 5.0, 1.0, air_db_per_m=0.1)
    assert m0[0, 1] - m1[0, 1] == pytest.approx(0.1 * 10.0, abs=1e-9)  # r = 10 m
    assert m0[0, 2] - m1[0, 2] == pytest.approx(0.1 * 20.0, abs=1e-9)  # r = 20 m


def test_run_passes_air_absorption_from_config(tmp_path):
    cfg = _small_config()
    cfg.pop("calibrate_avg_db")
    cfg["amp_power_w"] = 100.0
    cfg["air_absorption_db_per_m"] = 0.1
    res = engine.run(cfg, str(tmp_path), auto_aim=False, make_png=False, quiet=True)
    cfg2 = copy.deepcopy(cfg)
    cfg2.pop("air_absorption_db_per_m")
    res2 = engine.run(cfg2, str(tmp_path) + "_noair", auto_aim=False, make_png=False, quiet=True)
    assert res["metrics"]["min_db"] < res2["metrics"]["min_db"]
    assert res["metrics"]["max_db"] < res2["metrics"]["max_db"]


# ---------------------------------------------------------------------------
# WI-11 (red first): LF model rework
#   a) vented-box rolloff: 4th-order HP anchored at the published -10 dB point
#   b) coherent summation default-on below 250 Hz in band mode
#   c) per-band max SPL plumbing + LF caveats
# ---------------------------------------------------------------------------


def test_lf_preset_carries_published_f10():
    # Datasheet frequency response (-10 dB) low-frequency points (WI-11)
    expected_f10 = {
        "C5215-W MKIII": 48.0,
        "C5215-L MKIII": 48.0,
        "C5212-W MKIII": 54.0,
        "COMPACT C 45": 48.0,
        "COMPACT A 15": 50.0,
        "PRX415": 55.0,
        "C3110": 67.0,
    }
    for model, f10 in expected_f10.items():
        assert engine.SPEAKER_PRESETS[model]["lf_f10_hz"] == pytest.approx(f10)


def test_lf_rolloff_hits_minus_10db_at_datasheet_point():
    preset = engine.SPEAKER_PRESETS["C5215-W MKIII"]  # published f10 = 48 Hz
    assert engine.sensitivity_at(preset, 48.0) == pytest.approx(
        preset["sensitivity_db"] - 10.0, abs=1e-6
    )


def test_lf_rolloff_asymptotic_24db_per_octave():
    # 4th-order high-pass: 80 dB/decade = 24.08 dB/oct well below the corner
    preset = engine.SPEAKER_PRESETS["C5215-W MKIII"]
    fc = preset["lf_f10_hz"] * 9.0 ** (1.0 / 8.0)
    d1 = engine.sensitivity_at(preset, fc / 4.0)
    d2 = engine.sensitivity_at(preset, fc / 8.0)
    assert (d1 - d2) == pytest.approx(24.08, abs=0.1)


def test_lf_rolloff_at_63hz_is_a_few_db_not_eight():
    # f10 = 48 Hz -> corner ~63 Hz -> only ~3 dB down at 63 Hz (old model: 8 dB)
    preset = engine.SPEAKER_PRESETS["C5215-W MKIII"]
    drop = preset["sensitivity_db"] - engine.sensitivity_at(preset, 63.0)
    assert 2.0 < drop < 4.0


def test_broadband_and_hf_sensitivity_unchanged():
    preset = engine.SPEAKER_PRESETS["C5215-W MKIII"]
    assert engine.sensitivity_at(preset, None) == preset["sensitivity_db"]
    assert engine.sensitivity_at(preset, 1000.0) == pytest.approx(preset["sensitivity_db"], abs=0.1)


def test_resolve_summation_auto_defaults():
    assert engine.resolve_summation({}, 63.0) == "coherent"  # default-on at LF
    assert engine.resolve_summation({}, 125.0) == "coherent"
    assert engine.resolve_summation({}, 250.0) == "incoherent"  # boundary
    assert engine.resolve_summation({}, 1000.0) == "incoherent"
    assert engine.resolve_summation({}, None) == "incoherent"  # broadband
    assert engine.resolve_summation({"summation": "incoherent"}, 63.0) == "incoherent"
    assert engine.resolve_summation({"summation": "coherent"}, 500.0) == "coherent"
    with pytest.raises(engine.ConfigError):
        engine.resolve_summation({"summation": "coherent"}, None)  # no phase broadband
    with pytest.raises(engine.ConfigError):
        engine.resolve_summation({"summation": "bogus"}, 63.0)


def test_coherent_sum_colocated_sources_add_6db():
    # Two identical co-located sources: pressures add in phase -> +6.02 dB
    # (incoherent power sum would give +3.01 dB)
    xs = np.array([5.0, 10.0, 20.0])
    ys = np.array([0.0, 10.0, 20.0])
    preset = engine.SPEAKER_PRESETS["C5215-W MKIII"]
    sp = {"name": "S", "position": [0.0, 0.0, 5.0], "yaw_deg": 0.0, "pitch_deg": 0.0}
    p1 = engine.speaker_pressure_map(sp, preset, xs, ys, 5.0, 1.0, 63.0)
    tot = engine.combine_coherent([p1, p1])
    single_db = engine.speaker_spl_map(sp, preset, xs, ys, 5.0, 1.0, 63.0)
    assert np.allclose(tot, single_db + 20.0 * math.log10(2.0), atol=1e-6)


def test_coherent_sum_opposite_phase_cancels():
    p = np.ones((2, 2), dtype=complex)
    tot = engine.combine_coherent([p, -p])
    assert np.all(tot < -100.0)  # near-total cancellation (numerical floor)


def test_run_coherent_default_at_lf_colocated_speakers(tmp_path):
    # End-to-end: two co-located boxes at 63 Hz. Default (auto) summation must
    # be coherent -> +6.02 dB over one box; explicit incoherent -> +3.01 dB.
    cfg = _small_config()
    cfg.pop("calibrate_avg_db")
    cfg["amp_power_w"] = 100.0
    cfg["frequency_hz"] = 63.0
    twin = copy.deepcopy(cfg["speakers"][0])
    twin["name"] = "S2"
    cfg["speakers"].append(twin)
    res_coh = engine.run(cfg, str(tmp_path), auto_aim=False, make_png=False, quiet=True)
    cfg2 = copy.deepcopy(cfg)
    cfg2["summation"] = "incoherent"
    res_inc = engine.run(cfg2, str(tmp_path) + "_inc", auto_aim=False, make_png=False, quiet=True)
    # coherent minus incoherent = 6.02 - 3.01 = 3.01 dB at every point
    assert (res_coh["metrics"]["min_db"] - res_inc["metrics"]["min_db"]) == pytest.approx(
        3.01, abs=0.05
    )


def test_band_max_spl_table_enables_band_headroom():
    preset = dict(engine.SPEAKER_PRESETS["C5215-W MKIII"])
    preset["band_max_spl_db"] = {63.0: 110.0}  # user-measured value (WI-11 plumbing)
    speakers, presets, maps, xs, ys = _stats_inputs(100.0, freq_hz=63.0, weighting="A")
    stats = engine.per_speaker_stats(
        speakers, [preset], maps, xs, ys, 5.0, 100.0, freq_hz=63.0, weighting="A"
    )
    assert stats[0]["max_spl_1m_db"] == 110.0
    # headroom vs the UNWEIGHTED band driven level (band max figures are unweighted)
    driven_unweighted = engine.sensitivity_at(preset, 63.0) + 10.0 * math.log10(100.0)
    assert stats[0]["headroom_db"] == pytest.approx(110.0 - driven_unweighted)


def test_band_mode_without_band_max_data_still_suppresses_headroom():
    speakers, presets, maps, xs, ys = _stats_inputs(100.0, freq_hz=63.0, weighting="A")
    stats = engine.per_speaker_stats(
        speakers, presets, maps, xs, ys, 5.0, 100.0, freq_hz=63.0, weighting="A"
    )
    assert stats[0]["headroom_db"] is None


def test_lf_caveat_printed_in_band_mode(tmp_path, capsys):
    cfg = _small_config()
    cfg["frequency_hz"] = 63.0
    engine.run(cfg, str(tmp_path), auto_aim=False, make_png=False, quiet=False)
    out = capsys.readouterr().out.lower()
    # distinctive phrase that cannot appear in tmp paths or file names
    assert "boundary reinforcement" in out and "room modes" in out


def test_no_lf_caveat_above_threshold(tmp_path, capsys):
    cfg = _small_config()
    cfg["frequency_hz"] = 1000.0
    engine.run(cfg, str(tmp_path), auto_aim=False, make_png=False, quiet=False)
    assert "boundary reinforcement" not in capsys.readouterr().out.lower()
