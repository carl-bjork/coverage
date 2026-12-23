#!/usr/bin/env python3
"""
Free-field SPL coverage simulation engine (importable module).

Physics model (as agreed): free-field only.
  - Inverse-square decay from each speaker:  L = sens + 10*log10(P) - 20*log10(r)
  - Constant-directivity horn attenuation: the nominal pattern angles are the
    -6 dB points, so attenuation reaches -6 dB at the pattern edge on each
    axis (~0 dB on-axis, quadratic inside, steeper beyond the edge), axes
    summed and floored at -30 dB. A 360 deg pattern = omnidirectional.
  - LF rolloff in band mode (WI-11): 4th-order high-pass (24 dB/oct below the
    corner) anchored at each preset's published -10 dB point (lf_f10_hz).
  - Summation (WI-11): config "summation" = auto (default) | incoherent |
    coherent. auto = coherent complex pressure sum with propagation phase
    (-2*pi*f*r/c) in band mode below COHERENT_LF_HZ — comb filtering appears
    naturally — and incoherent power sum otherwise (incl. broadband).

This module is the library the app calls in-process: no side effects on
import, and invalid input raises ConfigError instead of exiting. The CLI
wrapper (coverage_sim.py) was retired at point-source ship (ticket 13) —
the NiceGUI app is the only frontend; the wrapper remains recoverable from
git history.

Outputs (written by run()/run_bands()): terminal summary + ASCII heatmap,
PNG map, per-point CSV, summary CSV.
"""

import copy
import csv
import math
import os

import numpy as np


class ConfigError(ValueError):
    """Invalid configuration or invalid engine usage.

    Raised instead of sys.exit so app code can catch and present the error
    (the retired CLI wrapper used to convert it back to a clean exit with
    the same message).
    """


# ----------------------------------------------------------------------------
# Speaker presets (data from RCF datasheet)
# ----------------------------------------------------------------------------
# Max SPL convention (verified against datasheets, see REVIEW.md bug #2):
# manufacturers do NOT agree — RCF quotes a single "max SPL" that equals
# sensitivity + 10log10(PEAK power) (i.e. a peak figure), while JBL quotes
# continuous and peak explicitly. Each preset therefore carries:
#   max_spl_continuous_db - used for all headroom calculations
#   max_spl_peak_db       - reference (None when peak power is unknown)
#   datasheet_max_spl_db  - the quoted figure, reference only
# Continuous/peak values are implied from sensitivity + power ratings
# (rounded to 0.1 dB) unless the datasheet states them explicitly.
# Optional per preset (WI-11): "band_max_spl_db": {freq_hz: unweighted dB SPL}
# — measured per-band max SPL, used for band-mode headroom when present.
# LF rolloff (WI-11): "lf_f10_hz" is the published datasheet frequency-response
# -10 dB low-frequency point; sensitivity_at() models a 4th-order high-pass
# anchored there (24 dB/oct below the corner, corner ~ 1.316 * f10).
SPEAKER_PRESETS = {
    "C5215-W MKIII": {
        "sensitivity_db": 100.0,  # dB SPL @ 1 W / 1 m (datasheet)
        "power_w": 500.0,  # AES/continuous power (datasheet)
        "peak_power_w": 2000.0,  # peak power (datasheet)
        "max_spl_continuous_db": 127.0,  # 100 + 10log10(500 W)
        "max_spl_peak_db": 133.0,  # 100 + 10log10(2000 W) = quoted "max SPL"
        "datasheet_max_spl_db": 133.0,
        "pattern_h_deg": 90.0,  # horizontal dispersion (rotatable horn)
        "pattern_v_deg": 40.0,  # vertical dispersion
        # LF rolloff (WI-11): published frequency response is -10 dB at 48 Hz.
        # The horn still loses pattern control at LF (see pattern_omni_hz).
        "lf_f10_hz": 48.0,
        "pattern_full_hz": 1000.0,  # spec pattern applies at/above this frequency
        "pattern_omni_hz": 125.0,  # omnidirectional at/below this frequency
    },
    "C5215-L MKIII": {
        "sensitivity_db": 101.0,
        "power_w": 500.0,
        "peak_power_w": 2000.0,
        "max_spl_continuous_db": 128.0,
        "max_spl_peak_db": 134.0,
        "datasheet_max_spl_db": 134.0,
        "pattern_h_deg": 60.0,
        "pattern_v_deg": 40.0,
        "lf_f10_hz": 48.0,  # datasheet -10 dB at 48 Hz
        "pattern_full_hz": 1000.0,
        "pattern_omni_hz": 125.0,
    },
    "C3115": {
        # UNVERIFIED: datasheet lookup returned P 3115-T data (a different
        # product); preset values kept as-is. Quoted max 129 dB kept as
        # reference only; continuous implied from 350 W.
        "sensitivity_db": 97.0,
        "power_w": 350.0,
        "peak_power_w": None,
        "max_spl_continuous_db": 122.4,
        "max_spl_peak_db": None,
        "datasheet_max_spl_db": 129.0,
        "pattern_h_deg": 90.0,
        "pattern_v_deg": 70.0,
        "lf_f10_hz": 75.0,  # UNVERIFIED: P 3115-T data (75 Hz -10 dB)
        "pattern_full_hz": 1000.0,
        "pattern_omni_hz": 160.0,
    },
    "COMPACT A 15": {
        "sensitivity_db": 98.0,
        "power_w": 450.0,
        "peak_power_w": 1800.0,
        "max_spl_continuous_db": 124.5,
        "max_spl_peak_db": 130.6,
        "datasheet_max_spl_db": 130.0,
        "pattern_h_deg": 100.0,
        "pattern_v_deg": 60.0,
        "lf_f10_hz": 50.0,  # datasheet -10 dB at 50 Hz
        "pattern_full_hz": 1000.0,
        "pattern_omni_hz": 125.0,
    },
    "PRX415": {
        # JBL PRX415M datasheet states continuous/peak explicitly:
        # 122 dB continuous / 128 dB peak (300 W RMS / 1200 W peak).
        "sensitivity_db": 98.0,
        "power_w": 300.0,
        "peak_power_w": 1200.0,
        "max_spl_continuous_db": 122.0,
        "max_spl_peak_db": 128.0,
        "datasheet_max_spl_db": 128.0,
        "pattern_h_deg": 90.0,
        "pattern_v_deg": 50.0,
        "lf_f10_hz": 55.0,  # JBL PRX415M: 55 Hz -10 dB
        "pattern_full_hz": 1000.0,
        "pattern_omni_hz": 125.0,
    },
    "AC566": {
        # JBL AC566 datasheet states continuous/peak explicitly:
        # 122 dB continuous / 128 dB peak (250 W continuous / 1000 W peak,
        # 500 W program). Sensitivity 98 dB @ 1 W / 1 m; 60x60 degree horn.
        "sensitivity_db": 98.0,
        "power_w": 250.0,
        "peak_power_w": 1000.0,
        "max_spl_continuous_db": 122.0,
        "max_spl_peak_db": 128.0,
        "datasheet_max_spl_db": 128.0,
        "pattern_h_deg": 60.0,
        "pattern_v_deg": 60.0,
        "lf_f10_hz": 60.0,  # JBL AC566: 60 Hz -10 dB (75 Hz -3 dB)
        # Pattern frequencies not published; same values as PRX415 (JBL 15"
        # two-way) — treat as approximate.
        "pattern_full_hz": 1000.0,
        "pattern_omni_hz": 125.0,
    },
    "VEXO115": {
        # Quoted max 127 dB matches the implied CONTINUOUS figure
        # (100 + 10log10(500 W)); peak implied from 2000 W. Source
        # attribution uncertain (mixed retailer data) — approximate.
        "sensitivity_db": 100.0,
        "power_w": 500.0,
        "peak_power_w": 2000.0,
        "max_spl_continuous_db": 127.0,
        "max_spl_peak_db": 133.0,
        "datasheet_max_spl_db": 127.0,
        "pattern_h_deg": 90.0,
        "pattern_v_deg": 70.0,
        "lf_f10_hz": 50.0,  # CAUTION: datasheet figure is 50 Hz at ±3 dB,
        # not -10 dB — treat as approximate
        "pattern_full_hz": 1000.0,
        "pattern_omni_hz": 125.0,
    },
    "C5212-W MKIII": {
        "sensitivity_db": 99.0,
        "power_w": 500.0,
        "peak_power_w": 2000.0,
        "max_spl_continuous_db": 126.0,
        "max_spl_peak_db": 132.0,
        "datasheet_max_spl_db": 132.0,
        "pattern_h_deg": 90.0,
        "pattern_v_deg": 40.0,
        "lf_f10_hz": 54.0,  # datasheet -10 dB at 54 Hz
        "pattern_full_hz": 1000.0,
        "pattern_omni_hz": 125.0,
    },
    "COMPACT C 45": {
        # CAUTION: quoted max 138 dB is +5.5 dB above the implied peak
        # (98 + 10log10(2800 W) = 132.5) — possibly a half-space figure.
        # Unverified; continuous/peak below are implied from power ratings.
        "sensitivity_db": 98.0,
        "power_w": 700.0,
        "peak_power_w": 2800.0,
        "max_spl_continuous_db": 126.5,
        "max_spl_peak_db": 132.5,
        "datasheet_max_spl_db": 138.0,
        "pattern_h_deg": 100.0,
        "pattern_v_deg": 50.0,
        "lf_f10_hz": 48.0,  # datasheet -10 dB at 48 Hz
        "pattern_full_hz": 1000.0,
        "pattern_omni_hz": 125.0,
    },
    "C3110": {
        # power_w corrected 250 -> 300 W per datasheet (300 W RMS / 1200 W
        # peak). Datasheet lists 90x60 (C3110-96) / 120x60 (C3110-126)
        # dispersion; the preset's 90x70 is unverified and kept as-is.
        "sensitivity_db": 96.0,
        "power_w": 300.0,
        "peak_power_w": 1200.0,
        "max_spl_continuous_db": 120.8,
        "max_spl_peak_db": 126.8,
        "datasheet_max_spl_db": 128.0,
        "pattern_h_deg": 90.0,
        "pattern_v_deg": 70.0,
        "lf_f10_hz": 67.0,  # datasheet -10 dB at 67 Hz
        "pattern_full_hz": 1000.0,
        "pattern_omni_hz": 180.0,
    },
}


def weighting_db(freq_hz, weighting):
    """IEC 61672 A- or C-weighting correction (dB) at a frequency.

    A-weighting approximates the ear's ~40-phon equal-loudness curve (0 dB at
    1 kHz, about -26 dB at 63 Hz); C-weighting is nearly flat, used for peaks.
    """
    if weighting is None or weighting.upper() == "NONE" or freq_hz is None:
        return 0.0
    f2 = freq_hz * freq_hz
    if weighting.upper() == "A":
        ra = (12194.0**2 * f2 * f2) / (
            (f2 + 20.598**2) * math.sqrt((f2 + 107.652**2) * (f2 + 737.862**2)) * (f2 + 12194.0**2)
        )
        return 20.0 * math.log10(ra) + 2.0
    if weighting.upper() == "C":
        rc = (12194.0**2 * f2) / ((f2 + 20.598**2) * (f2 + 12194.0**2))
        return 20.0 * math.log10(rc) + 0.062
    raise ConfigError(f"Unknown weighting '{weighting}'. Use none, A or C.")


def sensitivity_at(preset, freq_hz):
    """Approximate 1 W/1 m sensitivity at a given frequency (dB).

    Broadband (freq_hz None) returns the datasheet mid-band figure. In band
    mode the LF response is a 4th-order (24 dB/oct) high-pass anchored so the
    model hits -10 dB exactly at the preset's published lf_f10_hz (WI-11):
    corner fc = lf_f10_hz * 9**(1/8) ~ 1.316 * f10.
    """
    if freq_hz is None:
        return preset["sensitivity_db"]
    f10 = preset.get("lf_f10_hz")
    if not f10:
        return preset["sensitivity_db"]
    fc = f10 * 9.0 ** (1.0 / 8.0)
    x8 = (freq_hz / fc) ** 8
    return preset["sensitivity_db"] + 10.0 * math.log10(x8 / (1.0 + x8))


def pattern_at(preset, freq_hz):
    """Approximate (h, v) dispersion in degrees at a given frequency.

    Full spec pattern at/above pattern_full_hz, widening linearly (in log f)
    to omnidirectional (180 deg half-angle -> no attenuation) at pattern_omni_hz.
    """
    if freq_hz is None or freq_hz >= preset["pattern_full_hz"]:
        return preset["pattern_h_deg"], preset["pattern_v_deg"]
    if freq_hz <= preset["pattern_omni_hz"]:
        return 360.0, 360.0
    t = math.log2(preset["pattern_full_hz"] / freq_hz) / math.log2(
        preset["pattern_full_hz"] / preset["pattern_omni_hz"]
    )
    h = preset["pattern_h_deg"] + (360.0 - preset["pattern_h_deg"]) * t
    v = preset["pattern_v_deg"] + (360.0 - preset["pattern_v_deg"]) * t
    return h, v


EDGE_ATTENUATION_DB = 6.0  # attenuation AT the nominal pattern edge:
# coverage angles are defined by the -6 dB points
BEYOND_EDGE_DB_PER_HALF = 12.0  # additional dB lost per half-angle-width beyond the edge
MIN_ATTENUATION_DB = -30.0
NEAR_FIELD_WARN_M = 1.0  # warn when grid points come closer than this to a box
COHERENT_LF_HZ = 250.0  # default-on coherent summation below this (band mode, WI-11)
LF_CAVEAT_HZ = 200.0  # print free-field LF caveats below this (WI-11)
SPEED_OF_SOUND = 343.0  # m/s, propagation phase in coherent summation
ASCII_RAMP = " .:-=+*#%@"


# ----------------------------------------------------------------------------
# Geometry helpers
# ----------------------------------------------------------------------------
def aim_vector(yaw_deg, pitch_deg):
    """Unit vector for yaw (deg, 0 = +x, CCW toward +y) and pitch (deg, + = down)."""
    yaw = math.radians(yaw_deg)
    pitch = math.radians(pitch_deg)
    return np.array(
        [
            math.cos(pitch) * math.cos(yaw),
            math.cos(pitch) * math.sin(yaw),
            -math.sin(pitch),
        ]
    )


def off_axis_angles(directions, forward):
    """Signed horizontal/vertical off-axis angles (deg), vectorized.

    `directions`: (N, 3) array; returns (theta_h, theta_v) arrays of N.
    """
    f = forward / np.linalg.norm(forward)
    z_up = np.array([0.0, 0.0, 1.0])
    right = np.cross(f, z_up)
    n = np.linalg.norm(right)
    right = right / n if n > 1e-9 else np.array([0.0, 1.0, 0.0])
    up = np.cross(right, f)
    norms = np.linalg.norm(directions, axis=1, keepdims=True)
    # Zero-length directions (grid point exactly at the speaker) are treated as
    # on-axis instead of producing NaN (WI-13).
    safe = np.where(norms > 1e-12, norms, 1.0)
    d = np.where(norms > 1e-12, directions / safe, f)
    df = d @ f
    dr = d @ right
    du = d @ up
    theta_h = np.degrees(np.arctan2(dr, df))
    theta_v = np.degrees(np.arctan2(du, np.hypot(df, dr)))
    return theta_h, theta_v


def _axis_attenuation(theta, half_angle):
    """Attenuation (dB, <= 0) for one axis, given the pattern half-angle.

    The nominal coverage angle is defined by its -6 dB points: attenuation
    is ~0 dB on-axis, reaches -EDGE_ATTENUATION_DB exactly at the edge
    angle (quadratic inside the pattern), and falls faster beyond the edge.
    A half-angle >= 180 deg means an omnidirectional pattern (cf.
    pattern_omni_hz): no attenuation anywhere.
    """
    theta = np.asarray(theta, dtype=float)
    if half_angle >= 180.0 or half_angle <= 0.0:
        return np.zeros_like(theta)
    a = np.abs(theta)
    inside = -EDGE_ATTENUATION_DB * (a / half_angle) ** 2
    beyond = -EDGE_ATTENUATION_DB - BEYOND_EDGE_DB_PER_HALF * ((a - half_angle) / half_angle)
    return np.where(a <= half_angle, inside, beyond)


def directivity_attenuation(theta_h, theta_v, pattern_h, pattern_v):
    """Approximate CD-horn attenuation in dB (<= 0), vectorized.

    Per-axis attenuation (see _axis_attenuation) summed over the horizontal
    and vertical axis, floored at MIN_ATTENUATION_DB.
    """
    att = _axis_attenuation(theta_h, pattern_h / 2.0) + _axis_attenuation(theta_v, pattern_v / 2.0)
    return np.maximum(MIN_ATTENUATION_DB, att)


# ----------------------------------------------------------------------------
# Core simulation
# ----------------------------------------------------------------------------
def build_grid(room, step):
    nx = int(round(room["length"] / step)) + 1
    ny = int(round(room["width"] / step)) + 1
    xs = np.linspace(0.0, room["length"], nx)
    ys = np.linspace(0.0, room["width"], ny)
    return xs, ys


def listener_grid_distances(xs, ys, listener_z, position):
    """Distance (m) from a source position to every listener-plane grid point."""
    gx, gy = np.meshgrid(xs, ys, indexing="xy")
    pos = np.asarray(position, dtype=float)
    return np.sqrt((gx - pos[0]) ** 2 + (gy - pos[1]) ** 2 + (listener_z - pos[2]) ** 2)


def speaker_spl_map(
    speaker, preset, xs, ys, listener_z, amp_power_w, freq_hz=None, weighting=None, air_db_per_m=0.0
):
    """SPL contribution (dB) of one speaker over the listener-plane grid.

    `air_db_per_m` adds optional air absorption (dB per meter, WI-13); typical
    values at 20 °C / 50 % RH: ~0.01 dB/m at 4 kHz, ~0.03 dB/m at 8 kHz.
    """
    pos = np.array(speaker["position"], dtype=float)
    fwd = aim_vector(speaker.get("yaw_deg", 0.0), speaker.get("pitch_deg", 0.0))
    pat_h, pat_v = pattern_at(preset, freq_hz)
    gx, gy = np.meshgrid(xs, ys, indexing="xy")
    d = np.stack(
        [
            (gx - pos[0]).ravel(),
            (gy - pos[1]).ravel(),
            np.full(gx.size, listener_z - pos[2]),
        ],
        axis=1,
    )
    r = np.maximum(np.linalg.norm(d, axis=1), 0.1)  # avoid singularity at the speaker itself
    spl = (
        sensitivity_at(preset, freq_hz)
        + weighting_db(freq_hz, weighting)
        + 10.0 * math.log10(amp_power_w)
        - 20.0 * np.log10(r)
        - air_db_per_m * r
    )
    th, tv = off_axis_angles(d, fwd)
    spl += directivity_attenuation(th, tv, pat_h, pat_v)
    return spl.reshape(gx.shape)


def combine(maps):
    """Incoherent sum of per-speaker SPL maps."""
    power = sum(10.0 ** (m / 10.0) for m in maps)
    return 10.0 * np.log10(power)


def energetic_mean_db(map_db):
    """Energetic (power) average of a dB map: 10*log10(mean(10^(L/10))).

    This is the physically meaningful "average SPL" — the arithmetic mean of
    dB values underestimates it whenever the map is non-uniform.
    """
    arr = np.asarray(map_db, dtype=float)
    return float(10.0 * np.log10(np.mean(10.0 ** (arr / 10.0))))


def resolve_summation(config, freq_hz):
    """Summation mode (WI-11). Config "summation": "auto" (default) |
    "incoherent" | "coherent". auto = coherent in band mode below
    COHERENT_LF_HZ, incoherent otherwise (broadband has no well-defined
    phase). Explicit "coherent" requires a frequency band."""
    mode = str(config.get("summation") or "auto").lower()
    if mode not in ("auto", "incoherent", "coherent"):
        raise ConfigError(f"Unknown summation '{mode}'. Use auto, incoherent or coherent.")
    if mode == "auto":
        return "coherent" if (freq_hz is not None and freq_hz < COHERENT_LF_HZ) else "incoherent"
    if mode == "coherent" and freq_hz is None:
        raise ConfigError(
            "summation='coherent' requires a frequency band "
            "(--frequency-hz); propagation phase is undefined for broadband"
        )
    return mode


def speaker_pressure_map(
    speaker, preset, xs, ys, listener_z, amp_power_w, freq_hz, weighting=None, air_db_per_m=0.0
):
    """Complex pressure (relative units) of one speaker over the grid, with
    propagation phase -2*pi*f*r/c (WI-11). |p| in dB equals speaker_spl_map;
    used for coherent summation in band mode. Directivity is magnitude-only
    (no phase) — a documented approximation."""
    spl = speaker_spl_map(
        speaker,
        preset,
        xs,
        ys,
        listener_z,
        amp_power_w,
        freq_hz,
        weighting,
        air_db_per_m=air_db_per_m,
    )
    r = listener_grid_distances(xs, ys, listener_z, speaker["position"])
    phase = -2.0 * math.pi * freq_hz * r / SPEED_OF_SOUND
    amp = 10.0 ** (spl / 20.0)
    return amp * np.exp(1j * phase)


def combine_coherent(pressure_maps):
    """Coherent sum of complex pressure maps -> dB SPL map (WI-11)."""
    total = sum(pressure_maps)
    return 20.0 * np.log10(np.maximum(np.abs(total), 1e-12))


def speaker_maps(
    speakers,
    presets,
    xs,
    ys,
    listener_z,
    amp_power_w,
    freq_hz,
    weighting,
    air_db_per_m=0.0,
    summation="incoherent",
):
    """Per-speaker maps: complex pressure in coherent mode, dB SPL otherwise."""
    if summation == "coherent":
        return [
            speaker_pressure_map(
                sp,
                pr,
                xs,
                ys,
                listener_z,
                amp_power_w,
                freq_hz,
                weighting,
                air_db_per_m=air_db_per_m,
            )
            for sp, pr in zip(speakers, presets, strict=True)
        ]
    return [
        speaker_spl_map(
            sp, pr, xs, ys, listener_z, amp_power_w, freq_hz, weighting, air_db_per_m=air_db_per_m
        )
        for sp, pr in zip(speakers, presets, strict=True)
    ]


def combine_maps(maps, summation):
    """Combine per-speaker maps according to the summation mode (WI-11)."""
    return combine_coherent(maps) if summation == "coherent" else combine(maps)


def maps_to_db(maps, summation):
    """Per-speaker maps as dB SPL (magnitude in coherent mode) for output."""
    if summation == "coherent":
        return [20.0 * np.log10(np.maximum(np.abs(m), 1e-12)) for m in maps]
    return maps


def metrics(total_map, xs, ys, target_db, mask=None):
    """Summary metrics over the audience area (mask) or the whole grid."""
    arr = np.asarray(total_map, dtype=float)
    if mask is None:
        mask = np.ones(arr.shape, dtype=bool)
    sel = arr[mask]
    return {
        "min_db": float(sel.min()),
        "max_db": float(sel.max()),
        "avg_db": energetic_mean_db(sel),
        "mean_of_db": float(sel.mean()),  # arithmetic mean of dB, reference only
        "uniformity_db": float(sel.max() - sel.min()),
        "std_db": float(sel.std()),
        "within_pm3db_pct": 100.0 * float((np.abs(sel - target_db) <= 3.0).mean()),
        "within_pm6db_pct": 100.0 * float((np.abs(sel - target_db) <= 6.0).mean()),
        "coverage_pct": 100.0 * float((sel >= target_db).mean()),
        "n_points": int(mask.sum()),
        "grid_points": int(arr.size),
    }


def per_speaker_stats(
    speakers, presets, maps, xs, ys, listener_z, amp_power_w, freq_hz=None, weighting=None
):
    """Per-speaker levels over the grid.

    In band mode (freq_hz set) the driven level uses the band sensitivity and
    frequency weighting, and the max-SPL / headroom fields are None: per-band
    max SPL is not modeled yet (see WORK_ITEMS.md WI-11), so comparing a band
    level against the broadband continuous max would be meaningless.
    """
    stats = []
    for sp, preset, m in zip(speakers, presets, maps, strict=True):
        r = listener_grid_distances(xs, ys, listener_z, sp["position"])
        driven_1m = (
            sensitivity_at(preset, freq_hz)
            + weighting_db(freq_hz, weighting)
            + 10.0 * math.log10(amp_power_w)
        )
        if freq_hz is None:
            cont_max = preset["max_spl_continuous_db"]  # headroom vs CONTINUOUS max
            max_1m = cont_max
            headroom = cont_max - driven_1m
            # Directivity-aware (WI-13): map value at the farthest point plus
            # headroom. The old distance-only formula ignored off-axis loss.
            idx = np.unravel_index(int(np.argmax(r)), r.shape)
            farthest = float(m[idx] + headroom)
        else:
            # Band mode (WI-11): headroom only when the preset carries measured
            # per-band max SPL ("band_max_spl_db": {freq_hz: unweighted dB}).
            band_max = None
            for k, v in (preset.get("band_max_spl_db") or {}).items():
                if float(k) == float(freq_hz):
                    band_max = float(v)
            if band_max is not None:
                # band max figures are unweighted; compare against the
                # unweighted band driven level
                driven_unweighted = sensitivity_at(preset, freq_hz) + 10.0 * math.log10(amp_power_w)
                max_1m = band_max
                headroom = band_max - driven_unweighted
                farthest = None
            else:
                max_1m = headroom = farthest = None
        stats.append(
            {
                "name": sp.get("name", "?"),
                "pitch_deg": sp.get("pitch_deg", 0.0),
                "driven_spl_1m_db": driven_1m,
                "max_spl_1m_db": max_1m,
                "headroom_db": headroom,
                "spl_min_audience_db": float(m.min()),
                "spl_max_audience_db": float(m.max()),
                "max_spl_at_farthest_point_db": farthest,
            }
        )
    return stats


# ----------------------------------------------------------------------------
# Output
# ----------------------------------------------------------------------------
def ascii_heatmap(total_map, xs, ys, target_db):
    hi = math.ceil(total_map.max())
    lines = []
    for j in range(total_map.shape[0] - 1, -1, -1):  # north (max y) at top
        row = []
        for i in range(total_map.shape[1]):
            v = total_map[j, i]
            if v < target_db:
                row.append(" ")
            else:
                t = min(1.0, (v - target_db) / max(1.0, hi - target_db))
                row.append(ASCII_RAMP[min(len(ASCII_RAMP) - 1, 1 + int(t * (len(ASCII_RAMP) - 2)))])
        lines.append("".join(row))
    header = f"ASCII map: y from {ys[-1]:.1f} m (top) to {ys[0]:.1f} m, x from {xs[0]:.1f} to {xs[-1]:.1f} m | blank = below {target_db:.0f} dB target"
    return header + "\n" + "\n".join(lines)


def _sv(x, decimals=1):
    """Format a number with Swedish decimal comma."""
    return f"{x:.{decimals}f}".replace(".", ",")


def write_png(
    total_map, speakers, xs, ys, room, target_db, path, color_range=None, title=None, mask=None
):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(12, 6.5))
    vmin, vmax = color_range if color_range else (target_db - 20.0, target_db + 15.0)
    im = ax.imshow(
        total_map,
        origin="lower",
        extent=[xs[0], xs[-1], ys[0], ys[-1]],
        cmap="inferno",
        aspect="equal",
        vmin=vmin,
        vmax=vmax,
    )
    fig.colorbar(im, ax=ax, label="SPL (dB)")
    gx, gy = np.meshgrid(xs, ys, indexing="xy")
    if mask is not None and not mask.all():
        # shade the non-audience area and outline the audience boundary (WI-08)
        overlay = np.zeros((*mask.shape, 4))
        overlay[~mask] = (1.0, 1.0, 1.0, 0.45)
        ax.imshow(
            overlay, origin="lower", extent=[xs[0], xs[-1], ys[0], ys[-1]], aspect="equal", zorder=2
        )
        ax.contour(
            gx,
            gy,
            mask.astype(float),
            levels=[0.5],
            colors="white",
            linewidths=1.0,
            linestyles="dashed",
            zorder=3,
        )
        ax.plot(
            [],
            [],
            color="white",
            linewidth=1.0,
            linestyle="dashed",
            label="Publikyta (audience area)",
        )
    ax.contour(gx, gy, total_map, levels=[target_db], colors="cyan", linewidths=1.5, zorder=4)
    ax.plot(
        [],
        [],
        color="cyan",
        linewidth=1.5,
        label=f"{_sv(target_db, 0)} dB mållinje (gräns för täckning)",
    )
    ax.legend(loc="upper right", fontsize=8)
    for sp in speakers:
        ax.plot(
            sp["position"][0],
            sp["position"][1],
            marker="s",
            color="cyan",
            markersize=9,
            markeredgecolor="white",
        )
        ax.annotate(
            sp.get("name", ""),
            (sp["position"][0], sp["position"][1]),
            color="white",
            fontsize=8,
            ha="center",
            va="bottom",
        )
    ax.set_xlabel("x (m)")
    ax.set_ylabel("y (m)")
    ear_h = room.get("listener_height", 1.2)
    default_title = f"Täckning vid {_sv(ear_h)} m öronhöjd – mål {_sv(target_db, 0)} dB"
    ax.set_title(title if title else default_title, fontsize=12)
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def _fmt1(v):
    """Format a nullable stat for CSV output."""
    return "n/a" if v is None else f"{v:.1f}"


def write_csvs(outdir, total_map, per_speaker_maps, speakers, xs, ys, summary, stats):
    pts_path = os.path.join(outdir, "coverage_points.csv")
    with open(pts_path, "w", newline="") as f:
        w = csv.writer(f)
        header = ["x_m", "y_m", "spl_total_db"] + [
            f"spl_{s.get('name', i)}_db" for i, s in enumerate(speakers)
        ]
        w.writerow(header)
        for j in range(len(ys)):
            for i in range(len(xs)):
                w.writerow(
                    [f"{xs[i]:.2f}", f"{ys[j]:.2f}", f"{total_map[j, i]:.2f}"]
                    + [f"{m[j, i]:.2f}" for m in per_speaker_maps]
                )
    sum_path = os.path.join(outdir, "summary.csv")
    with open(sum_path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["metric", "value"])
        for k, v in summary.items():
            w.writerow([k, "n/a" if v is None else v])
        w.writerow([])
        w.writerow(
            [
                "speaker",
                "pitch_deg",
                "driven_spl_1m_db",
                "max_spl_continuous_1m_db",
                "headroom_db",
                "spl_min_audience_db",
                "spl_max_audience_db",
                "max_spl_at_farthest_point_db",
            ]
        )
        for s in stats:
            w.writerow(
                [
                    s["name"],
                    s["pitch_deg"],
                    _fmt1(s["driven_spl_1m_db"]),
                    _fmt1(s["max_spl_1m_db"]),
                    _fmt1(s["headroom_db"]),
                    _fmt1(s["spl_min_audience_db"]),
                    _fmt1(s["spl_max_audience_db"]),
                    _fmt1(s["max_spl_at_farthest_point_db"]),
                ]
            )
    return pts_path, sum_path


# ----------------------------------------------------------------------------
# Main
# ----------------------------------------------------------------------------
def coverage_pct(map_db, target_db, mask=None):
    """Percentage of points (optionally masked to the audience) at/above target."""
    covered = np.asarray(map_db) >= target_db
    if mask is None:
        return 100.0 * float(covered.mean())
    return 100.0 * float((covered & mask).sum()) / float(mask.sum())


def solve_power_for_avg_db(
    speakers,
    presets,
    xs,
    ys,
    listener_z,
    freq_hz,
    weighting,
    target_avg_db,
    mask=None,
    air_db_per_m=0.0,
    summation="incoherent",
):
    """Power per speaker so the energetic average SPL equals target_avg_db.

    SPL scales exactly as 10*log10(P): evaluate at 1 W and solve analytically.
    With `mask`, the average is taken over the audience area only (WI-08).
    Exact in coherent mode too: a common power scale scales all pressures
    by sqrt(P), so the summed level still shifts by 10*log10(P) (WI-11).
    """
    maps_1w = speaker_maps(
        speakers, presets, xs, ys, listener_z, 1.0, freq_hz, weighting, air_db_per_m, summation
    )
    total_1w = combine_maps(maps_1w, summation)
    avg_1w = energetic_mean_db(total_1w[mask] if mask is not None else total_1w)
    return 10.0 ** ((target_avg_db - avg_1w) / 10.0)


def auto_aim_sweep(
    speakers,
    presets,
    xs,
    ys,
    listener_z,
    amp_power_w,
    freq_hz,
    weighting,
    target_db,
    aa=None,
    quiet=False,
    mask=None,
    air_db_per_m=0.0,
    summation="incoherent",
):
    """Greedy per-speaker pitch sweep maximizing coverage >= target_db.

    Mutates each speaker's pitch_deg in place (callers pass a copy) and returns
    the per-speaker maps (as dB) at the final aim. `aa` may hold pitch_min_deg,
    pitch_max_deg, pitch_step_deg. With `mask`, coverage and the tie-break min
    SPL are computed over the audience area only (WI-08).
    """
    aa = aa or {}
    p_min = aa.get("pitch_min_deg", 0.0)
    p_max = aa.get("pitch_max_deg", 45.0)
    p_step = aa.get("pitch_step_deg", 1.0)
    current_maps = speaker_maps(
        speakers,
        presets,
        xs,
        ys,
        listener_z,
        amp_power_w,
        freq_hz,
        weighting,
        air_db_per_m,
        summation,
    )
    for i, sp in enumerate(speakers):
        best_pitch, best_cov, best_min = sp.get("pitch_deg", 0.0), -1.0, -1.0
        p = p_min
        while p <= p_max + 1e-9:
            sp["pitch_deg"] = p
            current_maps[i] = speaker_maps(
                [sp],
                [presets[i]],
                xs,
                ys,
                listener_z,
                amp_power_w,
                freq_hz,
                weighting,
                air_db_per_m,
                summation,
            )[0]
            tot = combine_maps(current_maps, summation)
            cov = coverage_pct(tot, target_db, mask)
            tmin = float(tot[mask].min()) if mask is not None else float(tot.min())
            if cov > best_cov + 1e-9 or (abs(cov - best_cov) < 1e-9 and tmin > best_min):
                best_cov, best_min, best_pitch = cov, tmin, p
            p += p_step
        sp["pitch_deg"] = best_pitch
        current_maps[i] = speaker_maps(
            [sp],
            [presets[i]],
            xs,
            ys,
            listener_z,
            amp_power_w,
            freq_hz,
            weighting,
            air_db_per_m,
            summation,
        )[0]
        if not quiet:
            print(
                f"  {sp.get('name', '?'):>6}: best pitch = {best_pitch:5.1f} deg "
                f"(coverage {best_cov:5.1f}%, min SPL {best_min:5.1f} dB)"
            )
    return maps_to_db(current_maps, summation)


def rated_power_metrics(
    speakers,
    presets,
    xs,
    ys,
    listener_z,
    freq_hz,
    weighting,
    target_db,
    mask=None,
    air_db_per_m=0.0,
    summation="incoherent",
):
    """Metrics with every box driven at its continuous rated power (power_w).

    Returns None in band mode: per-band rated power / max SPL is not modeled
    (WI-11), so a single-band "rated power" figure would be meaningless.
    """
    if freq_hz is not None:
        return None
    # Each box at its OWN continuous rating (per-preset power_w), so build the
    # maps per speaker rather than via the scalar-power speaker_maps helper.
    if summation == "coherent":
        maps = [
            speaker_pressure_map(
                sp,
                pr,
                xs,
                ys,
                listener_z,
                pr["power_w"],
                freq_hz,
                weighting,
                air_db_per_m=air_db_per_m,
            )
            for sp, pr in zip(speakers, presets, strict=True)
        ]
    else:
        maps = [
            speaker_spl_map(
                sp,
                pr,
                xs,
                ys,
                listener_z,
                pr["power_w"],
                freq_hz,
                weighting,
                air_db_per_m=air_db_per_m,
            )
            for sp, pr in zip(speakers, presets, strict=True)
        ]
    return metrics(combine_maps(maps, summation), xs, ys, target_db, mask=mask)


def audience_mask(xs, ys, audience_area):
    """Boolean mask over the grid for the configured audience area (WI-08).

    `audience_area` is a rectangle {"x": [x0, x1], "y": [y0, y1]} or a list of
    rectangles (union). None/absent -> whole grid (all True).
    """
    gx, gy = np.meshgrid(xs, ys, indexing="xy")
    if not audience_area:
        return np.ones(gx.shape, dtype=bool)
    rects = audience_area if isinstance(audience_area, list) else [audience_area]
    mask = np.zeros(gx.shape, dtype=bool)
    for r in rects:
        x0, x1 = r["x"]
        y0, y1 = r["y"]
        mask |= (gx >= x0) & (gx <= x1) & (gy >= y0) & (gy <= y1)
    return mask


def validate_config(config):
    """Input validation (WI-13). Raises ConfigError with a clear message on
    invalid input.

    This is also what makes room.height meaningful: speaker z and listener
    height are checked against the ceiling.
    """
    room = config.get("room", {})
    for key in ("length", "width", "height"):
        if room.get(key, 0) <= 0:
            raise ConfigError(f"Invalid room {key}: {room.get(key)!r} (must be > 0)")
    step = config.get("grid_step", 0.5)
    if step <= 0:
        raise ConfigError(f"Invalid grid_step: {step!r} (must be > 0)")
    lz = config.get("listener_height", 1.2)
    if not 0.0 <= lz <= room["height"]:
        raise ConfigError(f"Invalid listener_height {lz} m (room height is {room['height']} m)")
    for sp in config.get("speakers", []):
        x, y, z = sp["position"]
        if not (
            0.0 <= x <= room["length"] and 0.0 <= y <= room["width"] and 0.0 <= z <= room["height"]
        ):
            raise ConfigError(
                f"Speaker '{sp.get('name', '?')}' at {sp['position']} is outside "
                f"the room ({room['length']} x {room['width']} x {room['height']} m)"
            )
    aa = config.get("auto_aim") or {}
    p_min = aa.get("pitch_min_deg", 0.0)
    p_max = aa.get("pitch_max_deg", 45.0)
    if not (0.0 <= p_min <= p_max <= 90.0):
        raise ConfigError(
            f"Invalid auto_aim pitch range {p_min}..{p_max} deg (must be within 0..90)"
        )


def run(config, outdir, auto_aim=True, make_png=True, quiet=False):
    # Work on a deep copy: auto-aim writes pitch_deg and listener_height is
    # stored into room — the caller's config must never be mutated (WI-06).
    config = copy.deepcopy(config)
    validate_config(config)
    room = config["room"]
    listener_z = config.get("listener_height", 1.2)
    room["listener_height"] = listener_z
    step = config.get("grid_step", 0.5)
    target_db = config.get("target_spl_db", 85.0)
    freq_hz = config.get("frequency_hz")  # None = broadband (mid-band sensitivity)
    weighting = config.get("weighting", "none")  # none | A | C
    wtag = weighting.upper() if weighting and weighting.upper() != "NONE" else "unweighted"
    summation = resolve_summation(config, freq_hz)  # WI-11: coherent default at LF
    speakers = config["speakers"]
    presets = []
    for sp in speakers:
        model = sp.get("model", "C5215-W MKIII")
        if model not in SPEAKER_PRESETS:
            raise ConfigError(f"Unknown speaker model '{model}'. Known: {list(SPEAKER_PRESETS)}")
        presets.append(SPEAKER_PRESETS[model])

    if "amp_power_w" in config:
        amp_power_w = config["amp_power_w"]
    else:
        # Default to the actual model's continuous rating, not a hardcoded
        # C5215 value (WI-13). Mixing models at one drive level needs an
        # explicit amp_power_w.
        models = {sp.get("model", "C5215-W MKIII") for sp in speakers}
        if len(models) > 1:
            raise ConfigError("amp_power_w must be set explicitly when mixing speaker models")
        amp_power_w = presets[0]["power_w"]

    xs, ys = build_grid(room, step)

    cal_avg = config.get("calibrate_avg_db")
    mask = audience_mask(xs, ys, config.get("audience_area"))
    air = config.get("air_absorption_db_per_m", 0.0)

    # Near-field caution (WI-13): the inverse-square model is invalid close in
    for sp in speakers:
        r = listener_grid_distances(xs, ys, listener_z, sp["position"])
        if r.min() < NEAR_FIELD_WARN_M and not quiet:
            print(
                f"WARNING: grid points as close as {r.min():.2f} m to speaker "
                f"'{sp.get('name', '?')}' — inverse-square model is invalid "
                f"in the near field"
            )

    if cal_avg is not None:
        # provisional power so the auto-aim sweep is meaningful
        amp_power_w = solve_power_for_avg_db(
            speakers,
            presets,
            xs,
            ys,
            listener_z,
            freq_hz,
            weighting,
            cal_avg,
            mask=mask,
            air_db_per_m=air,
            summation=summation,
        )

    if auto_aim and config.get("auto_aim", {}).get("enabled", True):
        if not quiet:
            print(f"Auto-aim sweep (pitch per speaker, maximizing coverage >= {target_db:.0f} dB):")
        auto_aim_sweep(
            speakers,
            presets,
            xs,
            ys,
            listener_z,
            amp_power_w,
            freq_hz,
            weighting,
            target_db,
            config.get("auto_aim"),
            quiet=quiet,
            mask=mask,
            air_db_per_m=air,
            summation=summation,
        )
        if not quiet:
            print()

    if cal_avg is not None:
        # exact re-calibration at the final aim angles
        amp_power_w = solve_power_for_avg_db(
            speakers,
            presets,
            xs,
            ys,
            listener_z,
            freq_hz,
            weighting,
            cal_avg,
            mask=mask,
            air_db_per_m=air,
            summation=summation,
        )
        sens = presets[0]["sensitivity_db"]
        if not quiet:
            print(
                f"Calibrated drive: {amp_power_w:.1f} W/speaker -> avg SPL {cal_avg:.0f} dB "
                f"(per-box 1 m level {sens + 10.0 * math.log10(amp_power_w):.1f} dB)\n"
            )

    raw_maps = speaker_maps(
        speakers, presets, xs, ys, listener_z, amp_power_w, freq_hz, weighting, air, summation
    )
    total = combine_maps(raw_maps, summation)
    per_speaker_maps = maps_to_db(raw_maps, summation)
    m = metrics(total, xs, ys, target_db, mask=mask)
    # Decision metrics (WI-09)
    m["power_for_worst_seat_target_w"] = amp_power_w * 10.0 ** ((target_db - m["min_db"]) / 10.0)
    rated = rated_power_metrics(
        speakers,
        presets,
        xs,
        ys,
        listener_z,
        freq_hz,
        weighting,
        target_db,
        mask=mask,
        air_db_per_m=air,
        summation=summation,
    )
    if rated is not None:
        m["min_db_at_rated_power"] = rated["min_db"]
        m["coverage_at_rated_power_pct"] = rated["coverage_pct"]
        m["headroom_at_worst_seat_db"] = rated["min_db"] - target_db
    else:
        m["min_db_at_rated_power"] = None
        m["coverage_at_rated_power_pct"] = None
        m["headroom_at_worst_seat_db"] = None
    stats = per_speaker_stats(
        speakers, presets, per_speaker_maps, xs, ys, listener_z, amp_power_w, freq_hz, weighting
    )

    os.makedirs(outdir, exist_ok=True)
    pts_path, sum_path = write_csvs(outdir, total, per_speaker_maps, speakers, xs, ys, m, stats)
    png_path = None
    if make_png:
        png_path = os.path.join(outdir, "coverage_map.png")
        color_range = config.get("color_range_db")
        title = config.get("title")
        if freq_hz:
            title = (title + " | " if title else "") + f"{freq_hz:g} Hz, dB({wtag})"
        write_png(
            total, speakers, xs, ys, room, target_db, png_path, color_range, title=title, mask=mask
        )

    band = f"{freq_hz:.0f} Hz" if freq_hz else "broadband"
    if not quiet:
        print(
            f"Room: {room['length']} x {room['width']} x {room['height']} m | "
            f"grid {step} m | ear height {listener_z} m | target {target_db:.0f} dB({wtag}) | "
            f"band: {band} | summation: {summation} | drive {amp_power_w:.1f} W/speaker"
        )
        print(
            f"Points: {m['n_points']} audience of {m['grid_points']} grid | "
            f"min {m['min_db']:.1f} | max {m['max_db']:.1f} | "
            f"avg {m['avg_db']:.1f} dB | uniformity {m['uniformity_db']:.1f} dB "
            f"(std {m['std_db']:.1f}) | coverage >= {target_db:.0f} dB: {m['coverage_pct']:.1f}%"
        )
        print(
            f"Within ±3 dB of target: {m['within_pm3db_pct']:.1f}% | "
            f"±6 dB: {m['within_pm6db_pct']:.1f}% | "
            f"power for worst seat >= target: {m['power_for_worst_seat_target_w']:.1f} W/box "
            f"(average needs {amp_power_w:.1f} W)"
        )
        if m["coverage_at_rated_power_pct"] is not None:
            print(
                f"At continuous rated power: min {m['min_db_at_rated_power']:.1f} dB | "
                f"coverage {m['coverage_at_rated_power_pct']:.1f}% | "
                f"headroom at worst seat {m['headroom_at_worst_seat_db']:.1f} dB"
            )
        else:
            print(
                "At continuous rated power: n/a in band mode "
                "(per-band rated power not modeled, WI-11)"
            )
        if freq_hz is not None and freq_hz < LF_CAVEAT_HZ:
            print(
                f"\nCaveats at {freq_hz:g} Hz (free-field model): room modes and "
                f"boundary reinforcement (+3-6 dB near walls/floor) are NOT modeled; "
                f"summation is {summation}. Treat LF results as relative comparisons."
            )
        print("\nPer-speaker levels:")
        for s in stats:
            base = (
                f"  {s['name']:>6}: pitch {s['pitch_deg']:5.1f} deg | "
                f"driven {s['driven_spl_1m_db']:.1f} dB @1m | "
                f"audience {s['spl_min_audience_db']:.1f}-{s['spl_max_audience_db']:.1f} dB"
            )
            if s["headroom_db"] is None:
                print(
                    base + " | headroom n/a in band mode "
                    "(no band_max_spl_db data for this preset, WI-11)"
                )
            else:
                print(
                    base + f" | vs continuous max {s['max_spl_1m_db']:.0f} dB "
                    f"(headroom {s['headroom_db']:.1f} dB) | "
                    f"max possible at farthest point {s['max_spl_at_farthest_point_db']:.1f} dB"
                )
        print("\n" + ascii_heatmap(total, xs, ys, target_db))
        print(f"\nWrote: {png_path or '(png disabled)'}, {pts_path}, {sum_path}")
    return {"metrics": m, "amp_power_w": amp_power_w, "stats": stats, "band": band}


DEFAULT_BANDS_HZ = [63, 125, 250, 500, 1000, 2000, 4000, 8000]


def write_band_chart(results, target_db, path):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    bands = [r["freq_hz"] for r in results]
    watts = [r["amp_power_w"] for r in results]
    cov = [r["metrics"]["coverage_pct"] for r in results]
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(12, 4.5))
    a1.bar([str(b) for b in bands], watts, color="steelblue")
    a1.set_yscale("log")
    a1.set_xlabel("Frekvensband (Hz)")
    a1.set_ylabel(f"Nödvändig effekt per högtalare (W), mål {_sv(target_db, 0)} dB snitt")
    a1.set_title("Effektbehov per frekvensband")
    a1.grid(axis="y", alpha=0.3)
    a2.bar([str(b) for b in bands], cov, color="darkorange")
    a2.axhline(100, color="gray", linewidth=0.8)
    a2.set_xlabel("Frekvensband (Hz)")
    a2.set_ylabel(f"Täckning ≥ {_sv(target_db, 0)} dB (%)")
    a2.set_ylim(0, 105)
    a2.set_title("Täckning per frekvensband")
    a2.grid(axis="y", alpha=0.3)
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def run_bands(config, outdir, bands, auto_aim=True, make_png=True, quiet=False):
    """Sweep frequency bands, writing per-band results plus a summary CSV/chart.

    With quiet=True (app use) nothing is printed; the default False keeps
    the historical console output, mirroring run().
    """
    results = []
    for f in bands:
        cfg = copy.deepcopy(config)  # shallow copy would share the speakers list (WI-06)
        cfg["frequency_hz"] = float(f)
        sub = os.path.join(outdir, f"band_{f:g}hz")
        res = run(cfg, sub, auto_aim=auto_aim, make_png=make_png, quiet=True)
        res["freq_hz"] = f
        results.append(res)
        m = res["metrics"]
        if not quiet:
            print(
                f"  {f:>6.0f} Hz: drive {res['amp_power_w']:6.1f} W/box | min {m['min_db']:5.1f} | "
                f"max {m['max_db']:5.1f} | coverage {m['coverage_pct']:5.1f}%"
            )
    csv_path = os.path.join(outdir, "bands_summary.csv")
    with open(csv_path, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(
            [
                "freq_hz",
                "amp_power_w_per_box",
                "min_db",
                "max_db",
                "avg_db",
                "uniformity_db",
                "coverage_pct",
            ]
        )
        for r in results:
            m = r["metrics"]
            w.writerow(
                [
                    r["freq_hz"],
                    f"{r['amp_power_w']:.2f}",
                    f"{m['min_db']:.2f}",
                    f"{m['max_db']:.2f}",
                    f"{m['avg_db']:.2f}",
                    f"{m['uniformity_db']:.2f}",
                    f"{m['coverage_pct']:.2f}",
                ]
            )
    chart_path = os.path.join(outdir, "bands_overview.png")
    write_band_chart(results, config.get("target_spl_db", 85.0), chart_path)
    if not quiet:
        print(f"\nWrote: {csv_path}, {chart_path} (+ per-band folders band_*hz/)")
    return results
