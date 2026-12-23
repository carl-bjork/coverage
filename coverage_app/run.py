"""Run adapter: Project schema -> engine calls -> in-memory Result (ticket 04).

The engine's run()/run_bands() are CLI-oriented: they validate a config dict,
write maps/CSVs/PNGs to an outdir and print summaries. For in-process app use
this module composes the engine's lower-level importable functions instead
(build_grid, speaker_maps, combine_maps, metrics, resolve_summation,
solve_power_for_avg_db, auto_aim_sweep) — all pure numpy, no disk I/O, so
automatic re-simulations during editing produce ephemeral in-memory Results only
(spec ticket 12; persistence is records.py, ticket 06). engine.py itself is
not modified.

Scope (ticket 04): broadband Runs. Scope (ticket 10): band-mode Runs — a
Variant with frequency_bands_hz set runs through run_variant_bands(), which
loops the bands through the SAME per-frequency composition
(_run_at_frequency) with freq_hz set per band (grid, mask, Models, settings
identical; summation resolved per band via engine.resolve_summation;
calibration solves per band, like engine.run_bands()). run_variant() keeps
its broadband contract (-> Result) and refuses band Variants with a pointer
to run_variant_bands(): a union return type would force every existing
broadband call site (50 in tests/) to narrow, which the mypy gate over all
files forbids without an out-of-scope test rewrite. Runs never re-solve
auto-aim: the Aim stored on each Source is used as-is (spec ticket 12). The
explicit auto-aim action is auto_aim_source() below (ticket 09) — the only
writer of solved Aim; it stays broadband-only (band Variants are refused).

Scope (ticket 05): the Result carries the full decision-metric catalog of
spec ticket 08 — the 8 Audience metrics, per-Receiver SPL with optional
limit checks, and the Audience-level max-SPL cap check. The Audience metric
composition mirrors engine.run() EXACTLY (engine.metrics() plus the WI-09
decision keys: worst-seat power solve, rated_power_metrics() figures,
per_speaker_stats()), so app metrics are semantically identical to the CLI.
Receiver SPL is evaluated through the same engine map functions on a 1x1
grid at the Receiver's coordinates, so the physics matches the grid
computation exactly. Line Array per-Element + array-total power metrics are
ticket 07; per-band metrics are ticket 10 (below).

Scope (ticket 10): band-mode Runs produce one Result per frequency band
(BandSweepResult), each carrying its band in ``freq_hz``, its own resolved
summation and its own drive power. Per-band headroom is n/a —
rated_power_metrics() returns None in band mode (per-band max SPL is not
modeled, WI-11) — and the UI displays n/a rather than computing a broadband
headroom for a band. Weighting physically affects values in band mode
(engine.weighting_db() returns 0 dB only without a band).

Schema -> engine mapping (judgment calls, flagged for review):
- Venue window: the engine grid is a rectangle from the origin
  (build_grid(room, step) with room["length"]/room["width"]). An indoor Venue
  maps to its polygon's bounding box (the grid is shifted to the box origin
  afterwards, so Sources keep world coordinates). An outdoor Venue has no
  polygon — the window is the bounding box of the Audience polygon plus all
  Source positions, padded by OUTDOOR_PAD_M on every side (an unbounded
  ground plane needs *some* finite window; the Audience + Sources are the
  content that must be covered).
- Validation mirrors engine.validate_config semantics but in world
  coordinates (the engine validates against an origin-framed room rectangle):
  indoor — ear height within (0, height_m], Source z within [0, height_m],
  Source plan position inside the Venue bounding box; outdoor — ear height
  > 0, Source z >= 0 (above the ground plane, no ceiling).
- Audience mask: engine.audience_mask only accepts rectangles, but the
  Project Audience is an arbitrary polygon, so the mask is computed here
  (vectorized ray casting, boundary points included — matching the engine's
  inclusive rectangle semantics).
- Model -> engine preset: Model fields mirror engine.SPEAKER_PRESETS entries
  (see models.py), so the mapping is a field-by-field copy into the engine's
  preset dict shape.
- Calibration (calibrate_avg_db set): the drive power is solved with
  engine.solve_power_for_avg_db at the stored Aim. The engine's run() solves
  twice (provisional power for its auto-aim sweep, then exact re-calibration);
  Runs never auto-aim, so one solve at the final Aim is exact.
- Weighting: passed through to the engine with the Run's freq_hz. In
  broadband mode the engine's weighting_db() returns 0 dB for any weighting
  (no band to weight), so A/C weighting is a no-op there; in band mode
  (ticket 10) it physically shifts every per-band level.

Vocabulary per GLOSSARY.md: Project, Variant, Venue, Audience, Source, Model,
Aim, Run, Result, Metric.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

import engine

from .jsonval import FormatError
from .models import Model, PresetLibrary
from .project import Point, Project, Source, Variant, VariantSettings, Venue

OUTDOOR_PAD_M = 5.0
"""World-margin added on every side of an outdoor Venue's Run window (m).

An outdoor Venue is an unbounded ground plane, so the Run window is derived
from the content (Audience polygon + Source positions) plus this pad.
"""

MASK_BOUNDARY_EPS_M = 1e-9
"""Tolerance for treating a grid point as lying on the Audience polygon boundary."""


class RunError(ValueError):
    """A Run cannot execute with the current Project/Variant state.

    Raised instead of crashing the UI: the page presents the message and
    keeps the previous Result marked stale (spec ticket 12).
    """


def is_band_variant(variant: Variant) -> bool:
    """Whether the Variant runs in band mode: frequency_bands_hz set (ticket 10).

    The single band/broadband dispatch predicate (GLOSSARY.md: a band-mode
    Run produces one Result per Band). run_variant(), run_variant_bands(),
    auto_aim_source() and the page (main.py) all dispatch through it so the
    sites cannot drift apart (review fix).
    """
    return bool(variant.settings.frequency_bands_hz)


def format_band_label(freq_hz: float | None, *, template: str = "{band}") -> str:
    """Display label of a Band; '' when broadband (freq_hz None) (ticket 10).

    Single source of the band-label conditional and the frequency formatting
    across the Run status, heatmap title, band selector and run-record list
    (main.py) and the record PNG title (records.py) — review fix. Site-specific
    wording stays at the call site via ``template``: ``{band}`` is replaced by
    the formatted frequency (e.g. '63 Hz'), so
    ``format_band_label(63.0, template=", band {band}")`` is ', band 63 Hz'.
    """
    if freq_hz is None:
        return ""
    return template.format(band=f"{freq_hz:g} Hz")


@dataclass
class LimitCheck:
    """One SPL value evaluated against a limit: pass/fail + margin in dB.

    Margin sign convention (spec ticket 08 requires "pass/fail + margin in
    dB" without pinning the sign; this is the app's convention, flagged for
    review): ``margin_db = limit_db - value_db``, so the margin is >= 0
    exactly when the limit holds — pass when ``value_db <= limit_db``
    (a value exactly at the limit passes with margin 0).
    """

    limit_db: float
    value_db: float
    margin_db: float
    passed: bool


def check_limit(value_db: float, limit_db: float | None) -> LimitCheck | None:
    """Evaluate one SPL value against an optional limit; None when no limit is set."""
    if limit_db is None:
        return None
    margin_db = limit_db - value_db
    return LimitCheck(
        limit_db=limit_db,
        value_db=value_db,
        margin_db=margin_db,
        passed=margin_db >= 0.0,
    )


@dataclass
class ReceiverResult:
    """One Receiver's evaluation in a Run: SPL at the discrete point + optional limit check."""

    name: str
    x: float
    y: float
    spl_db: float
    limit: LimitCheck | None  # None when the Receiver has no limit_db set


@dataclass
class Result:
    """The output of one Run: coverage map + Metric values (GLOSSARY.md).

    Ephemeral by construction: produced in memory by run_variant(), written
    nowhere (persisted run records: records.py, ticket 06). ``stale`` is set by
    the page when a later Run fails — the previous Result is kept but marked
    stale (spec ticket 12).
    """

    variant_name: str
    xs: np.ndarray  # grid x coordinates (m), len = spl_db.shape[1]
    ys: np.ndarray  # grid y coordinates (m), len = spl_db.shape[0]
    spl_db: np.ndarray  # total SPL map (dB), shape (len(ys), len(xs)), meshgrid indexing="xy"
    metrics: dict[str, Any]  # engine.run()'s full metric set over the Audience mask (see below)
    # Per-Source levels at the Run's drive power. Named source_stats per
    # GLOSSARY.md (Source; the avoid-list bans "Speaker" in new app code) —
    # it mirrors engine.per_speaker_stats(), which keeps its pre-glossary
    # name under the engine.py exception (AGENTS.md); the naming conflict is
    # documented here instead of silently chosen.
    source_stats: list[dict[str, Any]]
    receivers: list[ReceiverResult]  # discrete-point SPL per Project Receiver
    cap_check: LimitCheck | None  # Audience max-SPL cap vs the Run's max Audience SPL
    summation: str  # resolved summation policy ("incoherent" for broadband)
    drive_power_w: float  # per-Source drive power actually used (after calibration)
    target_spl_db: float
    freq_hz: float | None = None  # None = broadband; set on per-band Results (ticket 10)
    stale: bool = False

    # ``metrics`` key sets (mirroring engine.run()'s summary dict):
    # - engine.metrics(): min_db, max_db, avg_db, mean_of_db, uniformity_db,
    #   std_db, within_pm3db_pct, within_pm6db_pct, coverage_pct, n_points,
    #   grid_points — all at the Run's drive power, over the Audience mask.
    # - WI-09 / spec-08 decision keys: power_for_worst_seat_target_w,
    #   min_db_at_rated_power, coverage_at_rated_power_pct,
    #   headroom_at_worst_seat_db (the last three are None in band mode,
    #   where rated_power_metrics() returns None — ticket 10).


@dataclass
class BandSweepResult:
    """The output of a band-mode Run of a Variant (ticket 10): per-band Results.

    ``bands`` is parallel to the Variant's ``frequency_bands_hz``, in order.
    Each Result carries its band in ``freq_hz`` plus its own resolved
    summation policy and drive power (calibration solves per band, like
    engine.run_bands()); grid, mask, Models and settings are identical
    across bands. Judgment call (flagged for review): per-band Result
    objects inside one container, rather than a bands list on Result —
    the broadband Result shape stays untouched and every per-band Result
    remains a complete, self-describing Result (records.py persists each
    band as its own run record).
    """

    variant_name: str
    bands: list[Result]


def band_index_for_freqs(freqs: Sequence[float], selected: float | None) -> int:
    """The index of the Band to display for a selected frequency, over raw
    frequencies (ticket 10, review fix 3; single owner of the by-frequency Band
    selection semantic — band_index_for_frequency() delegates to it for
    per-band Results, the Compare tab for the selector options built from
    Variant settings).

    Exact match wins; when the selected frequency no longer exists, the nearest
    Band by absolute frequency difference wins (ties toward the lower
    frequency — judgment call, flagged for review); with no prior selection
    (None), the first Band. Raises ValueError when ``freqs`` is empty.
    """
    if not freqs:
        raise ValueError("no Bands to select from")
    if selected is None:
        return 0
    for i, freq in enumerate(freqs):
        if freq == selected:
            return i
    return min(range(len(freqs)), key=lambda i: (abs(freqs[i] - selected), freqs[i]))


def band_index_for_frequency(bands: list[Result], freq_hz: float | None) -> int:
    """The Band to display for a selected frequency (ticket 10, review fix 3).

    Callers (the editor page, the Compare tab) keep their band selection by
    FREQUENCY, not list position, so editing the band list cannot silently
    change the displayed band. The selection semantic itself (exact match,
    nearest fallback with ties toward the lower frequency, no selection ->
    first Band) lives in band_index_for_freqs() — this wrapper only adapts
    per-band Results to raw frequencies. Raises ValueError when ``bands`` is
    empty.
    """
    if not bands:
        raise ValueError("no Bands to select from")
    freqs = []
    for band in bands:
        assert band.freq_hz is not None  # per-band Results always carry their Band
        freqs.append(band.freq_hz)
    return band_index_for_freqs(freqs, freq_hz)


def model_to_engine_preset(model: Model) -> dict[str, object]:
    """Map a Model to the engine's preset dict shape (field-by-field copy)."""
    return {
        "sensitivity_db": model.sensitivity_db,
        "power_w": model.power_w,
        "peak_power_w": model.peak_power_w,
        "max_spl_continuous_db": model.max_spl_continuous_db,
        "max_spl_peak_db": model.max_spl_peak_db,
        "datasheet_max_spl_db": model.datasheet_max_spl_db,
        "pattern_h_deg": model.pattern_h_deg,
        "pattern_v_deg": model.pattern_v_deg,
        "lf_f10_hz": model.lf_f10_hz,
        "pattern_full_hz": model.pattern_full_hz,
        "pattern_omni_hz": model.pattern_omni_hz,
        "band_max_spl_db": model.band_max_spl_db,
    }


def audience_polygon_mask(xs: np.ndarray, ys: np.ndarray, polygon: list[Point]) -> np.ndarray:
    """Boolean mask over the grid for an arbitrary Audience polygon.

    Vectorized even-odd ray casting; points on the polygon boundary count as
    inside (the engine's rectangle mask is inclusive too). Shape matches
    np.meshgrid(xs, ys, indexing="xy"): (len(ys), len(xs)).
    """
    gx, gy = np.meshgrid(xs, ys, indexing="xy")
    px = gx.ravel()
    py = gy.ravel()
    inside = np.zeros(px.shape, dtype=bool)
    on_boundary = np.zeros(px.shape, dtype=bool)
    n = len(polygon)
    for i in range(n):
        x1, y1 = polygon[i].x, polygon[i].y
        x2, y2 = polygon[(i + 1) % n].x, polygon[(i + 1) % n].y
        # ray casting: does the edge cross the horizontal ray from the point toward +x?
        crosses = (y1 > py) != (y2 > py)
        with np.errstate(divide="ignore", invalid="ignore"):
            x_intersect = (x2 - x1) * (py - y1) / (y2 - y1) + x1
        inside ^= crosses & (px < x_intersect)
        # boundary inclusion: distance from the point to the segment <= eps
        # (accumulated separately: a later edge's ray-casting toggle must not
        # flip a boundary point back off)
        dx, dy = x2 - x1, y2 - y1
        seg_len_sq = dx * dx + dy * dy
        if seg_len_sq <= 0.0:
            on_segment = (px == x1) & (py == y1)
        else:
            t = np.clip(((px - x1) * dx + (py - y1) * dy) / seg_len_sq, 0.0, 1.0)
            on_segment = (px - (x1 + t * dx)) ** 2 + (
                py - (y1 + t * dy)
            ) ** 2 <= MASK_BOUNDARY_EPS_M**2
        on_boundary |= on_segment
    return (inside | on_boundary).reshape(gx.shape)


def _point_spl_db(
    source_dicts: list[dict[str, Any]],
    presets: list[dict[str, Any]],
    x: float,
    y: float,
    listener_z: float,
    drive_power_w: float,
    freq_hz: float | None,
    weighting: str,
    air_db_per_m: float,
    summation: str,
) -> float:
    """Total SPL at one discrete point (a Receiver), in dB.

    Evaluated as a 1x1 grid through the same engine map functions the Run
    grid uses (speaker_maps + combine_maps at the Run's drive power, freq_hz,
    weighting, air absorption and summation), so the physics matches the
    grid computation exactly — a Receiver sitting on a grid point reports
    exactly that grid point's value. The point may lie anywhere (e.g. a
    neighbour's window outside the Venue); it is independent of the Run
    window. In band mode (ticket 10) freq_hz is the band, so the Receiver
    SPL is per-band like the grid values.
    """
    maps = engine.speaker_maps(
        source_dicts,
        presets,
        np.array([x]),
        np.array([y]),
        listener_z,
        drive_power_w,
        freq_hz,
        weighting,
        air_db_per_m=air_db_per_m,
        summation=summation,
    )
    return float(engine.combine_maps(maps, summation)[0, 0])


def _run_window(project: Project, variant: Variant) -> tuple[float, float, float, float]:
    """World-coordinate Run window (x0, y0, x1, y1) for the Variant's Venue.

    Indoor: the Venue polygon's bounding box. Outdoor: the bounding box of
    the Audience polygon plus all Source positions, padded by OUTDOOR_PAD_M.
    """
    venue = project.venue
    if not venue.outdoor:
        if len(venue.polygon) < 3:
            raise RunError("an indoor Venue needs a polygon with at least 3 points")
        xs = [p.x for p in venue.polygon]
        ys = [p.y for p in venue.polygon]
        x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
        if x1 - x0 <= 0.0 or y1 - y0 <= 0.0:
            raise RunError("the Venue polygon is degenerate (zero width or height)")
        return x0, y0, x1, y1
    xs = [p.x for p in project.audience.polygon] + [s.position.x for s in variant.sources]
    ys = [p.y for p in project.audience.polygon] + [s.position.y for s in variant.sources]
    if not xs:
        raise RunError("an outdoor Venue needs an Audience polygon or Sources to bound the Run")
    return (
        min(xs) - OUTDOOR_PAD_M,
        min(ys) - OUTDOOR_PAD_M,
        max(xs) + OUTDOOR_PAD_M,
        max(ys) + OUTDOOR_PAD_M,
    )


def _validate_run_inputs(project: Project, variant: Variant) -> None:
    """Mirror engine.validate_config semantics in world coordinates; raises RunError."""
    venue = project.venue
    settings = variant.settings
    if not variant.sources:
        raise RunError(f"Variant {variant.name!r} has no Sources to run")
    if settings.grid_step_m is None or settings.grid_step_m <= 0:
        raise RunError(f"grid step must be > 0, got {settings.grid_step_m!r}")
    if settings.power_w is None or settings.power_w <= 0:
        raise RunError(f"drive power must be > 0, got {settings.power_w!r}")
    if venue.ear_height_m is None or venue.ear_height_m <= 0:
        raise RunError(f"ear height must be > 0, got {venue.ear_height_m!r}")
    if len(project.audience.polygon) < 3:
        raise RunError("the Audience polygon needs at least 3 points")
    if venue.outdoor:
        for source in variant.sources:
            z = source.position.z
            if z is None or z < 0:
                raise RunError(
                    f"Source {source.name!r} at z={z!r} is below the ground plane (z must be >= 0)"
                )
    else:
        height = venue.height_m
        if height is None or height <= 0:
            raise RunError(f"an indoor Venue requires a height, got {height!r}")
        if venue.ear_height_m > height:
            raise RunError(
                f"ear height {venue.ear_height_m} m is above the Venue height {height} m"
            )
        for source in variant.sources:
            z = source.position.z
            if z is None or not 0.0 <= z <= height:
                raise RunError(
                    f"Source {source.name!r} at z={z!r} is outside the Venue (height {height} m)"
                )


def _check_sources_in_window(
    variant: Variant, venue: Venue, x0: float, y0: float, x1: float, y1: float
) -> None:
    """Indoor: Sources must lie inside the Venue bounding box (engine room-rect
    semantics); outdoor Venues have no window constraint. Raises RunError."""
    if venue.outdoor:
        return
    for source in variant.sources:
        if not (x0 <= source.position.x <= x1 and y0 <= source.position.y <= y1):
            raise RunError(
                f"Source {source.name!r} at ({source.position.x}, {source.position.y}) "
                f"is outside the Venue window ({x0:g}..{x1:g} x {y0:g}..{y1:g} m)"
            )


@dataclass
class EngineInputs:
    """The engine-level inputs shared by a Run and the auto-aim solve.

    Built once per call by _build_engine_inputs() so run_variant(),
    run_variant_bands() and auto_aim_source() compose the engine identically
    and cannot drift apart. ``source_dicts`` and ``presets`` are parallel
    lists in Variant Source order (auto_aim_source() reorders them
    target-first, see there). The summation policy is NOT part of these
    inputs: it is resolved per frequency (engine.resolve_summation) by each
    Run — broadband Runs and auto-aim at freq_hz None, band Runs per band
    (ticket 10).
    """

    source_dicts: list[dict[str, Any]]  # one engine input dict per Source
    presets: list[dict[str, Any]]  # engine preset dicts, parallel to source_dicts
    xs: np.ndarray  # Run grid x coordinates (m), world coordinates
    ys: np.ndarray  # Run grid y coordinates (m), world coordinates
    mask: np.ndarray  # Audience polygon mask over the grid


def _resolve_summation(settings: VariantSettings, freq_hz: float | None) -> str:
    """The Run's summation policy at one frequency; ConfigError -> RunError.

    auto = coherent below engine.COHERENT_LF_HZ (250 Hz) in band mode,
    incoherent otherwise; explicit coherent requires a band (the Project
    schema already rejects coherent-without-bands on load/save — ticket 10
    relies on engine.resolve_summation as the single encoder of the policy).
    """
    try:
        return engine.resolve_summation({"summation": settings.summation}, freq_hz)
    except engine.ConfigError as e:
        raise RunError(str(e)) from e


def _build_engine_inputs(
    project: Project, variant: Variant, library: PresetLibrary
) -> EngineInputs:
    """Map the Project schema onto the engine's input dicts and arrays.

    Shared by run_variant() (ticket 04), run_variant_bands() (ticket 10) and
    auto_aim_source() (ticket 09): the Source -> engine dict mapping, the Run
    window/grid, the indoor window check and the Audience mask are built
    exactly once here so the call sites cannot drift apart. The summation
    policy is resolved per frequency by the callers (_resolve_summation) —
    band Runs resolve it per band. Raises RunError on any problem (unknown
    Model, bad window, empty mask).

    Naming (GLOSSARY.md, same precedent as Result.source_stats): the engine
    input dicts are named source_dicts — the avoid-list bans "Speaker" in
    new app code — while the engine functions consuming them keep their
    pre-glossary names (speaker_maps, per_speaker_stats, auto_aim_sweep)
    under the engine.py exception (AGENTS.md). The dicts are passed to
    those functions positionally, exactly as the engine API expects.
    """
    settings = variant.settings
    venue = project.venue
    source_dicts: list[dict[str, Any]] = []
    presets: list[dict[str, Any]] = []
    for source in variant.sources:
        try:
            model = library.require(source.model)
        except FormatError as e:
            raise RunError(str(e)) from e
        source_dicts.append(
            {
                "name": source.name,
                "position": [source.position.x, source.position.y, source.position.z],
                "yaw_deg": source.aim.yaw_deg,
                "pitch_deg": source.aim.pitch_deg,
            }
        )
        presets.append(model_to_engine_preset(model))

    x0, y0, x1, y1 = _run_window(project, variant)
    xs, ys = engine.build_grid({"length": x1 - x0, "width": y1 - y0}, settings.grid_step_m)
    xs = xs + x0  # shift the origin-framed engine grid into world coordinates
    ys = ys + y0
    _check_sources_in_window(variant, venue, x0, y0, x1, y1)

    mask = audience_polygon_mask(xs, ys, project.audience.polygon)
    if not mask.any():
        raise RunError("the Audience polygon covers no grid points")
    return EngineInputs(
        source_dicts=source_dicts,
        presets=presets,
        xs=xs,
        ys=ys,
        mask=mask,
    )


def _run_at_frequency(
    project: Project,
    variant: Variant,
    inputs: EngineInputs,
    freq_hz: float | None,
) -> Result:
    """One Run of the Variant at a single frequency (None = broadband).

    The shared per-frequency composition (ticket 10): everything from the
    calibration solve through the Result, with freq_hz threaded into every
    engine call and the summation policy resolved at this frequency. Grid,
    mask, Models and settings come from ``inputs`` (built once per Run), so
    a band sweep loops its bands through this exact composition — the same
    calls run_variant() makes for broadband. Rated-power figures are None in
    band mode (rated_power_metrics() returns None — per-band max SPL is not
    modeled, WI-11); the Receiver SPL and cap check are per-band like the
    grid values.
    """
    settings = variant.settings
    venue = project.venue
    source_dicts = inputs.source_dicts
    presets = inputs.presets
    xs, ys = inputs.xs, inputs.ys
    mask = inputs.mask
    summation = _resolve_summation(settings, freq_hz)

    listener_z = venue.ear_height_m
    weighting = settings.weighting
    air = settings.air_absorption_db_per_m
    if settings.calibrate_avg_db is not None:
        # one exact solve at the stored Aim (Runs never auto-aim, so no
        # provisional solve is needed — see module docstring); per band in
        # band mode, like engine.run_bands() -> run() per band
        drive_power_w = engine.solve_power_for_avg_db(
            source_dicts,
            presets,
            xs,
            ys,
            listener_z,
            freq_hz,
            weighting,
            settings.calibrate_avg_db,
            mask=mask,
            air_db_per_m=air,
            summation=summation,
        )
    else:
        drive_power_w = settings.power_w

    maps = engine.speaker_maps(
        source_dicts,
        presets,
        xs,
        ys,
        listener_z,
        drive_power_w,
        freq_hz,
        weighting,
        air_db_per_m=air,
        summation=summation,
    )
    total = engine.combine_maps(maps, summation)
    target = settings.target_spl_db
    metrics = engine.metrics(total, xs, ys, target, mask=mask)
    # Decision metrics (WI-09 / spec ticket 08) — composition mirrored
    # EXACTLY from engine.run() so app metrics are semantically identical
    # to the CLI (verified metric-for-metric in tests).
    metrics["power_for_worst_seat_target_w"] = drive_power_w * 10.0 ** (
        (target - metrics["min_db"]) / 10.0
    )
    rated = engine.rated_power_metrics(
        source_dicts,
        presets,
        xs,
        ys,
        listener_z,
        freq_hz,
        weighting,
        target,
        mask=mask,
        air_db_per_m=air,
        summation=summation,
    )
    if rated is not None:
        metrics["min_db_at_rated_power"] = rated["min_db"]
        metrics["coverage_at_rated_power_pct"] = rated["coverage_pct"]
        metrics["headroom_at_worst_seat_db"] = rated["min_db"] - target
    else:
        # band mode (ticket 10): per-band rated power / max SPL is not
        # modeled (WI-11), so the rated-power figures are n/a
        metrics["min_db_at_rated_power"] = None
        metrics["coverage_at_rated_power_pct"] = None
        metrics["headroom_at_worst_seat_db"] = None
    # mirrors engine.run()'s stats composition; engine function name kept as
    # the reference (engine.py exception), app-side name is source_stats
    source_stats = engine.per_speaker_stats(
        source_dicts,
        presets,
        engine.maps_to_db(maps, summation),
        xs,
        ys,
        listener_z,
        drive_power_w,
        freq_hz,
        weighting,
    )
    receivers = []
    for receiver in project.receivers:
        spl_db = _point_spl_db(
            source_dicts,
            presets,
            receiver.x,
            receiver.y,
            listener_z,
            drive_power_w,
            freq_hz,
            weighting,
            air,
            summation,
        )
        receivers.append(
            ReceiverResult(
                name=receiver.name,
                x=receiver.x,
                y=receiver.y,
                spl_db=spl_db,
                limit=check_limit(spl_db, receiver.limit_db),
            )
        )
    # Audience-level max-SPL cap (spec ticket 08) vs the Run's maximum SPL
    # over the Audience (metrics["max_db"] is masked to the Audience polygon)
    cap_check = check_limit(float(metrics["max_db"]), project.audience.max_spl_cap_db)
    return Result(
        variant_name=variant.name,
        xs=xs,
        ys=ys,
        spl_db=total,
        metrics=metrics,
        source_stats=source_stats,
        receivers=receivers,
        cap_check=cap_check,
        summation=summation,
        drive_power_w=drive_power_w,
        target_spl_db=target,
        freq_hz=freq_hz,
    )


def run_variant(project: Project, variant: Variant, library: PresetLibrary) -> Result:
    """Execute one broadband Run of a Variant, in process, writing nothing to disk.

    Composes the engine's lower-level functions (no run()/run_bands(), no
    outdir) through _run_at_frequency at freq_hz None. A Variant with
    frequency_bands_hz set is refused with a pointer to run_variant_bands()
    (judgment call, flagged in the module docstring: run_variant keeps its
    -> Result contract so the mypy gate over all existing broadband call
    sites stays green). Raises RunError when the Run cannot execute;
    engine.ConfigError is re-raised as RunError so the page has a single
    exception type.
    """
    if is_band_variant(variant):
        raise RunError(
            f"Variant {variant.name!r} has frequency bands set — use run_variant_bands() "
            "for a band-mode Run (one Result per band)"
        )
    _validate_run_inputs(project, variant)
    inputs = _build_engine_inputs(project, variant, library)
    return _run_at_frequency(project, variant, inputs, None)


def run_variant_bands(
    project: Project, variant: Variant, library: PresetLibrary
) -> BandSweepResult:
    """Execute a band-mode Run of a Variant: one Result per frequency band.

    Loops the Variant's frequency_bands_hz through the SAME per-frequency
    composition run_variant() uses (_run_at_frequency), with freq_hz set per
    band — grid, mask, Models and settings identical across bands; summation
    resolved per band via engine.resolve_summation (auto = coherent below
    250 Hz in band mode, incoherent otherwise; explicit coherent requires a
    band); calibration solves per band, like engine.run_bands(). Parity-
    tested against engine.run_bands() on equivalent configs (tests/). The
    engine's run_bands() itself is never called (CLI entry point). Raises
    RunError when the Variant has no bands or the Run cannot execute.
    """
    if not is_band_variant(variant):
        raise RunError(
            f"Variant {variant.name!r} has no frequency bands — use run_variant() "
            "for a broadband Run"
        )
    bands = variant.settings.frequency_bands_hz
    assert bands  # is_band_variant above guarantees a non-empty list
    _validate_run_inputs(project, variant)
    inputs = _build_engine_inputs(project, variant, library)
    return BandSweepResult(
        variant_name=variant.name,
        bands=[_run_at_frequency(project, variant, inputs, float(f)) for f in bands],
    )


def auto_aim_source(
    project: Project, variant: Variant, library: PresetLibrary, source: Source
) -> None:
    """Explicit auto-aim action (ticket 09): solve one point Source's Aim pitch.

    Composes engine.auto_aim_sweep from the same engine inputs run_variant()
    builds (_build_engine_inputs: Run window/grid, Audience mask, resolved
    Models, Variant settings) — engine.py is not modified. The engine sweep
    solves PITCH only (greedy per-Source sweep maximizing Audience coverage
    >= target; yaw stays as stored) and mutates the pitch_deg of the input
    dicts it is given, so they are copies here: only the target Source's
    solved pitch is written back into the Project. Every other Source keeps
    its stored Aim, and Runs never re-solve — manual aim edits are never
    overwritten (spec ticket 12).

    Judgment calls (flagged for review):
    - Coverage objective: the sweep maximizes coverage of the TOTAL map, so
      all of the Variant's Sources are passed with the target FIRST — the
      engine solves the input dicts in list order, so the target is solved
      against the other Sources at their stored Aim. The remaining dicts
      are swept too (on copies) but their solved pitches are discarded.
    - Drive power during the sweep is the Variant's power_w, NOT the
      calibration solve (calibrate_avg_db): calibration is a separate
      concern and a Run re-solves power at the final Aim anyway.
    - The sweep range comes from the Variant's stored auto_aim settings
      (pitch_min_deg/pitch_max_deg/pitch_step_deg) — the settings form
      already edits them (wired up here; ticket 04 had deferred this).
    - Broadband only (judgment call, ticket 10, flagged for review): a
      Variant with frequency_bands_hz set is still refused — auto-aim solves
      one broadband pitch per Source and a per-band aim policy is undecided;
      band sweeps themselves run through run_variant_bands(). Line Array
      auto-aim is deferred to the pinned 07/08 effort.
    """
    if is_band_variant(variant):
        raise RunError(
            "auto-aim is broadband only — band sweeps are not supported for auto-aim "
            "(ticket 10); clear Frequency bands to auto-aim"
        )
    _validate_run_inputs(project, variant)
    if source.type != "point":
        raise RunError(
            f"Source {source.name!r} is a {source.type!r} — Line Array auto-aim "
            "is deferred to the line-array effort (tickets 07/08)"
        )
    if not any(s is source for s in variant.sources):
        raise RunError(f"Source {source.name!r} is not part of Variant {variant.name!r}")
    settings = variant.settings
    venue = project.venue
    inputs = _build_engine_inputs(project, variant, library)
    summation = _resolve_summation(settings, None)  # broadband (bands refused above)

    # target FIRST (see docstring): the engine solves the input dicts in
    # list order, so the target is solved against the others at their
    # stored Aim. The dicts are copies — the engine mutates pitch_deg in
    # place and only the target's solved pitch is read back.
    index = next(i for i, s in enumerate(variant.sources) if s is source)
    source_dicts = inputs.source_dicts
    presets = inputs.presets
    source_dicts.insert(0, source_dicts.pop(index))
    presets.insert(0, presets.pop(index))

    engine.auto_aim_sweep(
        source_dicts,
        presets,
        inputs.xs,
        inputs.ys,
        venue.ear_height_m,
        settings.power_w,
        None,  # broadband (freq_hz); band sweeps are refused above (ticket 10)
        settings.weighting,
        settings.target_spl_db,
        {
            "pitch_min_deg": settings.auto_aim.pitch_min_deg,
            "pitch_max_deg": settings.auto_aim.pitch_max_deg,
            "pitch_step_deg": settings.auto_aim.pitch_step_deg,
        },
        quiet=True,  # app code never prints (AGENTS.md logging standard)
        mask=inputs.mask,
        air_db_per_m=settings.air_absorption_db_per_m,
        summation=summation,
    )
    # the engine solved the target first (list order); write back ONLY its pitch
    source.aim.pitch_deg = float(source_dicts[0]["pitch_deg"])
