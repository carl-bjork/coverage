"""Tests for compare_speakers.py.

WI-07 (red first): the comparison script must use the same auto-aim methodology
as engine.run() instead of silently using the config's fixed pitches.
WI-08: metrics must respect the configured audience area.
"""

import copy

import compare_speakers as c


def _cfg():
    return {
        "room": {"length": 20.0, "width": 20.0, "height": 10.0},
        "listener_height": 1.5,
        "grid_step": 2.0,
        "target_spl_db": 85.0,
        "auto_aim": {
            "enabled": True,
            "pitch_min_deg": 0.0,
            "pitch_max_deg": 10.0,
            "pitch_step_deg": 5.0,
        },
        "speakers": [
            {
                "name": "S1",
                "model": "C5215-W MKIII",
                "position": [1.0, 10.0, 6.0],
                "yaw_deg": 0.0,
                "pitch_deg": 25.0,
            },
        ],
    }


def test_simulate_applies_auto_aim_within_sweep_range():
    cfg = _cfg()
    original = copy.deepcopy(cfg)
    total, m, power_w, xs, ys, speakers, room, color_range, target, lz, mask = c.simulate(
        cfg, "C5215-W MKIII", None, "none"
    )
    pitches = [sp["pitch_deg"] for sp in speakers]
    # config pitch 25 deg is outside the 0..10 sweep: auto-aim must have run
    assert all(0.0 <= p <= 10.0 for p in pitches)
    # and the caller's config must not be mutated
    assert cfg == original


def test_simulate_metrics_respect_audience_area():
    cfg = _cfg()
    cfg["auto_aim"] = {"enabled": False}
    cfg["audience_area"] = {"x": [0.0, 10.0], "y": [0.0, 20.0]}  # left half
    total, m, power_w, xs, ys, speakers, room, color_range, target, lz, mask = c.simulate(
        cfg, "C5215-W MKIII", None, "none"
    )
    assert 0 < m["n_points"] < m["grid_points"]
    assert mask is not None and not mask.all()
