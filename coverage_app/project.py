"""Project file format, format_version 1 (decision: docs/spec/issues/09-project-format.md).

A Project file is fully self-describing: together with the Model library
(presets/*.json, see models.py) it contains every input a Run needs — Venue,
Audience, Receivers, and per-Variant Sources with all simulation settings.
Missing keys are errors, never silent code defaults (exception: an outdoor
Venue's height_m may be absent on load — outdoor Venues have no height).

Vocabulary per GLOSSARY.md: Project, Venue, Audience, Receiver, Variant,
Source, Model, Aim, Run.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from .jsonval import (
    FormatError,
    check_format_version,
    fail,
    load_json_file,
    optional_number,
    require_bool,
    require_dict,
    require_enum,
    require_key,
    require_list,
    require_number,
    require_str,
    save_json_file,
)

FORMAT_VERSION = 1

WEIGHTINGS = ("none", "A", "C")
SUMMATIONS = ("auto", "incoherent", "coherent")


@dataclass
class Point:
    """One plan-view vertex (x, y in meters)."""

    x: float
    y: float


@dataclass
class Position:
    """Source position in meters (z = height above the ground plane)."""

    x: float
    y: float
    z: float


@dataclass
class Aim:
    """Direction a Source faces: yaw in plan (deg, 0 = +x, CCW) plus downward tilt (pitch, deg)."""

    yaw_deg: float
    pitch_deg: float


@dataclass
class Venue:
    """The physical space: polygon floor plan + one ear height; outdoor = no polygon.

    Indoor Venues also carry height_m (ceiling) — the engine's room-height
    validation input at Run time. Outdoor Venues have no polygon and no
    height (height_m is None).
    """

    outdoor: bool
    polygon: list[Point]
    ear_height_m: float
    height_m: float | None


@dataclass
class Audience:
    """The single plan-view polygon where coverage metrics apply (Project-level, shared).

    ``max_spl_cap_db`` is the Audience-level max-SPL cap (spec ticket 08: an
    event noise norm over the whole Audience) — None = no cap check. It lives
    on the Audience because the Audience is Project-level (GLOSSARY.md), so
    the cap is shared by all Variants, like the polygon itself.
    """

    polygon: list[Point]
    max_spl_cap_db: float | None = None


@dataclass
class Receiver:
    """A named discrete point where SPL is evaluated, with an optional limit."""

    name: str
    x: float
    y: float
    limit_db: float | None = None


@dataclass
class Source:
    """A placed loudspeaker instance referencing a Model by name.

    Drive power is per-Variant (VariantSettings.power_w), matching the
    engine's global amp_power_w and its calibration semantics.
    """

    name: str
    model: str
    position: Position
    aim: Aim
    type: Literal["point"] = "point"  # 'line_array' arrives with ticket 07


@dataclass
class AutoAim:
    """Pitch sweep range for the explicit auto-aim action (never re-solved by a Run)."""

    pitch_min_deg: float
    pitch_max_deg: float
    pitch_step_deg: float


@dataclass
class VariantSettings:
    """All simulation settings of a Variant — every Run input, no code defaults."""

    target_spl_db: float
    power_w: float  # drive power per Source (engine amp_power_w semantics)
    weighting: str  # one of WEIGHTINGS
    grid_step_m: float
    summation: str  # one of SUMMATIONS
    frequency_bands_hz: list[float] | None  # None = broadband
    color_range_min_db: float
    color_range_max_db: float
    air_absorption_db_per_m: float
    auto_aim: AutoAim
    calibrate_avg_db: float | None  # None = no calibration


@dataclass
class Variant:
    """A named alternative design within a Project (same Venue/Audience/Receivers)."""

    name: str
    sources: list[Source]
    settings: VariantSettings


@dataclass
class Project:
    """The top-level unit of work: one Venue plus its Variants and shared settings."""

    name: str
    venue: Venue
    audience: Audience
    receivers: list[Receiver]
    variants: list[Variant]


# ---------------------------------------------------------------------------
# Parsing / validation (dict -> dataclasses)
# ---------------------------------------------------------------------------


def _parse_point(data: Any, source: str, path: str) -> Point:
    d = require_dict(data, source, path)
    return Point(
        x=require_number(require_key(d, "x", source, f"{path}.x"), source, f"{path}.x"),
        y=require_number(require_key(d, "y", source, f"{path}.y"), source, f"{path}.y"),
    )


def _parse_polygon(data: Any, source: str, path: str, *, min_points: int) -> list[Point]:
    items = require_list(data, source, path)
    points = [_parse_point(item, source, f"{path}[{i}]") for i, item in enumerate(items)]
    if len(points) < min_points:
        fail(source, path, f"expected at least {min_points} points, got {len(points)}")
    return points


def _parse_venue(data: Any, source: str, path: str) -> Venue:
    d = require_dict(data, source, path)
    outdoor = require_bool(
        require_key(d, "outdoor", source, f"{path}.outdoor"), source, f"{path}.outdoor"
    )
    polygon = _parse_polygon(
        require_key(d, "polygon", source, f"{path}.polygon"),
        source,
        f"{path}.polygon",
        min_points=0 if outdoor else 3,
    )
    if outdoor and polygon:
        fail(
            source,
            f"{path}.polygon",
            "an outdoor Venue has no polygon (expected an empty list); "
            "clear the polygon points or switch back to indoor",
        )
    ear_height = require_number(
        require_key(d, "ear_height_m", source, f"{path}.ear_height_m"),
        source,
        f"{path}.ear_height_m",
    )
    if ear_height <= 0:
        fail(source, f"{path}.ear_height_m", f"must be > 0, got {ear_height!r}")
    # height_m: required for indoor Venues; null or absent for outdoor ones.
    height = optional_number(d.get("height_m"), source, f"{path}.height_m")
    if outdoor:
        if height is not None:
            fail(
                source,
                f"{path}.height_m",
                f"an outdoor Venue has no height (expected null), got {height!r}; "
                "clear the height field or switch back to indoor",
            )
    else:
        if height is None:
            fail(source, f"{path}.height_m", "an indoor Venue requires height_m (ceiling, in m)")
        if height <= 0:
            fail(source, f"{path}.height_m", f"must be > 0, got {height!r}")
        if ear_height > height:
            fail(
                source,
                f"{path}.ear_height_m",
                f"must be <= height_m ({height}), got {ear_height!r}",
            )
    return Venue(outdoor=outdoor, polygon=polygon, ear_height_m=ear_height, height_m=height)


def _parse_audience(data: Any, source: str, path: str) -> Audience:
    d = require_dict(data, source, path)
    polygon = _parse_polygon(
        require_key(d, "polygon", source, f"{path}.polygon"),
        source,
        f"{path}.polygon",
        min_points=3,
    )
    cap = optional_number(
        require_key(d, "max_spl_cap_db", source, f"{path}.max_spl_cap_db"),
        source,
        f"{path}.max_spl_cap_db",
    )
    return Audience(polygon=polygon, max_spl_cap_db=cap)


def _parse_receivers(data: Any, source: str, path: str) -> list[Receiver]:
    items = require_list(data, source, path)
    receivers = []
    names: set[str] = set()
    for i, item in enumerate(items):
        p = f"{path}[{i}]"
        d = require_dict(item, source, p)
        name = require_str(require_key(d, "name", source, f"{p}.name"), source, f"{p}.name")
        if name in names:
            fail(source, f"{p}.name", f"duplicate Receiver name {name!r}")
        names.add(name)
        receivers.append(
            Receiver(
                name=name,
                x=require_number(require_key(d, "x", source, f"{p}.x"), source, f"{p}.x"),
                y=require_number(require_key(d, "y", source, f"{p}.y"), source, f"{p}.y"),
                limit_db=optional_number(
                    require_key(d, "limit_db", source, f"{p}.limit_db"), source, f"{p}.limit_db"
                ),
            )
        )
    return receivers


def _parse_source(data: Any, source: str, path: str) -> Source:
    d = require_dict(data, source, path)
    name = require_str(require_key(d, "name", source, f"{path}.name"), source, f"{path}.name")
    source_type = require_key(d, "type", source, f"{path}.type")
    if source_type != "point":
        fail(
            source,
            f"{path}.type",
            f"expected 'point', got {source_type!r} (line arrays arrive with ticket 07)",
        )
    model = require_str(require_key(d, "model", source, f"{path}.model"), source, f"{path}.model")
    pos = require_dict(
        require_key(d, "position", source, f"{path}.position"), source, f"{path}.position"
    )
    position = Position(
        x=require_number(
            require_key(pos, "x", source, f"{path}.position.x"), source, f"{path}.position.x"
        ),
        y=require_number(
            require_key(pos, "y", source, f"{path}.position.y"), source, f"{path}.position.y"
        ),
        z=require_number(
            require_key(pos, "z", source, f"{path}.position.z"), source, f"{path}.position.z"
        ),
    )
    aim_d = require_dict(require_key(d, "aim", source, f"{path}.aim"), source, f"{path}.aim")
    aim = Aim(
        yaw_deg=require_number(
            require_key(aim_d, "yaw_deg", source, f"{path}.aim.yaw_deg"),
            source,
            f"{path}.aim.yaw_deg",
        ),
        pitch_deg=require_number(
            require_key(aim_d, "pitch_deg", source, f"{path}.aim.pitch_deg"),
            source,
            f"{path}.aim.pitch_deg",
        ),
    )
    return Source(name=name, model=model, position=position, aim=aim, type="point")


def _parse_bands(data: Any, source: str, path: str) -> list[float] | None:
    if data is None:
        return None  # broadband
    items = require_list(data, source, path)
    if not items:
        fail(source, path, "expected null (broadband) or a non-empty list of frequencies in Hz")
    bands = [require_number(v, source, f"{path}[{i}]") for i, v in enumerate(items)]
    for i, band in enumerate(bands):
        if band <= 0:
            fail(source, f"{path}[{i}]", f"must be > 0, got {band!r}")
    return bands


def _parse_settings(data: Any, source: str, path: str) -> VariantSettings:
    d = require_dict(data, source, path)
    target = require_number(
        require_key(d, "target_spl_db", source, f"{path}.target_spl_db"),
        source,
        f"{path}.target_spl_db",
    )
    power_w = require_number(
        require_key(d, "power_w", source, f"{path}.power_w"), source, f"{path}.power_w"
    )
    if power_w <= 0:
        fail(source, f"{path}.power_w", f"must be > 0, got {power_w!r}")
    weighting = require_enum(
        require_key(d, "weighting", source, f"{path}.weighting"),
        source,
        f"{path}.weighting",
        WEIGHTINGS,
    )
    grid_step = require_number(
        require_key(d, "grid_step_m", source, f"{path}.grid_step_m"), source, f"{path}.grid_step_m"
    )
    if grid_step <= 0:
        fail(source, f"{path}.grid_step_m", f"must be > 0, got {grid_step!r}")
    summation = require_enum(
        require_key(d, "summation", source, f"{path}.summation"),
        source,
        f"{path}.summation",
        SUMMATIONS,
    )
    bands = _parse_bands(
        require_key(d, "frequency_bands_hz", source, f"{path}.frequency_bands_hz"),
        source,
        f"{path}.frequency_bands_hz",
    )
    if summation == "coherent" and bands is None:
        # The engine rejects this at Run time (propagation phase is undefined
        # for broadband), so the schema must reject it too — a Project that
        # cannot Run must not validate.
        fail(
            source,
            f"{path}.summation",
            "summation 'coherent' requires frequency_bands_hz "
            "(propagation phase is undefined for broadband)",
        )
    color = require_list(
        require_key(d, "color_range_db", source, f"{path}.color_range_db"),
        source,
        f"{path}.color_range_db",
    )
    if len(color) != 2:
        fail(source, f"{path}.color_range_db", f"expected exactly [min, max], got {color!r}")
    color_min = require_number(color[0], source, f"{path}.color_range_db[0]")
    color_max = require_number(color[1], source, f"{path}.color_range_db[1]")
    if not color_min < color_max:
        fail(source, f"{path}.color_range_db", f"expected min < max, got {color!r}")
    air = require_number(
        require_key(d, "air_absorption_db_per_m", source, f"{path}.air_absorption_db_per_m"),
        source,
        f"{path}.air_absorption_db_per_m",
    )
    if air < 0:
        fail(source, f"{path}.air_absorption_db_per_m", f"must be >= 0, got {air!r}")
    aa = require_dict(
        require_key(d, "auto_aim", source, f"{path}.auto_aim"), source, f"{path}.auto_aim"
    )
    auto_aim = AutoAim(
        pitch_min_deg=require_number(
            require_key(aa, "pitch_min_deg", source, f"{path}.auto_aim.pitch_min_deg"),
            source,
            f"{path}.auto_aim.pitch_min_deg",
        ),
        pitch_max_deg=require_number(
            require_key(aa, "pitch_max_deg", source, f"{path}.auto_aim.pitch_max_deg"),
            source,
            f"{path}.auto_aim.pitch_max_deg",
        ),
        pitch_step_deg=require_number(
            require_key(aa, "pitch_step_deg", source, f"{path}.auto_aim.pitch_step_deg"),
            source,
            f"{path}.auto_aim.pitch_step_deg",
        ),
    )
    if not 0.0 <= auto_aim.pitch_min_deg <= auto_aim.pitch_max_deg <= 90.0:
        fail(
            source,
            f"{path}.auto_aim",
            "expected 0 <= pitch_min_deg <= pitch_max_deg <= 90, got "
            f"{auto_aim.pitch_min_deg}..{auto_aim.pitch_max_deg}",
        )
    if auto_aim.pitch_step_deg <= 0:
        fail(
            source,
            f"{path}.auto_aim.pitch_step_deg",
            f"must be > 0, got {auto_aim.pitch_step_deg!r}",
        )
    calibrate = optional_number(
        require_key(d, "calibrate_avg_db", source, f"{path}.calibrate_avg_db"),
        source,
        f"{path}.calibrate_avg_db",
    )
    return VariantSettings(
        target_spl_db=target,
        power_w=power_w,
        weighting=weighting,
        grid_step_m=grid_step,
        summation=summation,
        frequency_bands_hz=bands,
        color_range_min_db=color_min,
        color_range_max_db=color_max,
        air_absorption_db_per_m=air,
        auto_aim=auto_aim,
        calibrate_avg_db=calibrate,
    )


def _parse_variant(data: Any, source: str, path: str) -> Variant:
    d = require_dict(data, source, path)
    name = require_str(require_key(d, "name", source, f"{path}.name"), source, f"{path}.name")
    items = require_list(
        require_key(d, "sources", source, f"{path}.sources"), source, f"{path}.sources"
    )
    sources = [_parse_source(item, source, f"{path}.sources[{i}]") for i, item in enumerate(items)]
    names = [s.name for s in sources]
    if len(set(names)) != len(names):
        fail(source, f"{path}.sources", f"duplicate Source names: {names}")
    settings = _parse_settings(
        require_key(d, "settings", source, f"{path}.settings"), source, f"{path}.settings"
    )
    return Variant(name=name, sources=sources, settings=settings)


def project_from_dict(data: Any, *, source: str = "<dict>") -> Project:
    """Validate a parsed JSON document and build a Project; raises FormatError."""
    d = require_dict(data, source, "")
    check_format_version(d, source, FORMAT_VERSION)
    name = require_str(require_key(d, "name", source, "name"), source, "name")
    venue = _parse_venue(require_key(d, "venue", source, "venue"), source, "venue")
    audience = _parse_audience(require_key(d, "audience", source, "audience"), source, "audience")
    receivers = _parse_receivers(
        require_key(d, "receivers", source, "receivers"), source, "receivers"
    )
    items = require_list(require_key(d, "variants", source, "variants"), source, "variants")
    if not items:
        fail(source, "variants", "expected at least one Variant")
    variants = [_parse_variant(item, source, f"variants[{i}]") for i, item in enumerate(items)]
    names = [v.name for v in variants]
    if len(set(names)) != len(names):
        fail(source, "variants", f"duplicate Variant names: {names}")
    return Project(
        name=name, venue=venue, audience=audience, receivers=receivers, variants=variants
    )


# ---------------------------------------------------------------------------
# Serialization (dataclasses -> dict)
# ---------------------------------------------------------------------------


def _point_to_dict(point: Point) -> dict[str, Any]:
    return {"x": point.x, "y": point.y}


def project_to_dict(project: Project) -> dict[str, Any]:
    """Serialize a Project; key order is fixed so output is deterministic."""
    return {
        "format_version": FORMAT_VERSION,
        "name": project.name,
        "venue": {
            "outdoor": project.venue.outdoor,
            "polygon": [_point_to_dict(p) for p in project.venue.polygon],
            "ear_height_m": project.venue.ear_height_m,
            "height_m": project.venue.height_m,
        },
        "audience": {
            "polygon": [_point_to_dict(p) for p in project.audience.polygon],
            "max_spl_cap_db": project.audience.max_spl_cap_db,
        },
        "receivers": [
            {"name": r.name, "x": r.x, "y": r.y, "limit_db": r.limit_db} for r in project.receivers
        ],
        "variants": [
            {
                "name": v.name,
                "sources": [
                    {
                        "name": s.name,
                        "type": s.type,
                        "model": s.model,
                        "position": {"x": s.position.x, "y": s.position.y, "z": s.position.z},
                        "aim": {"yaw_deg": s.aim.yaw_deg, "pitch_deg": s.aim.pitch_deg},
                    }
                    for s in v.sources
                ],
                "settings": {
                    "target_spl_db": v.settings.target_spl_db,
                    "power_w": v.settings.power_w,
                    "weighting": v.settings.weighting,
                    "grid_step_m": v.settings.grid_step_m,
                    "summation": v.settings.summation,
                    "frequency_bands_hz": v.settings.frequency_bands_hz,
                    "color_range_db": [
                        v.settings.color_range_min_db,
                        v.settings.color_range_max_db,
                    ],
                    "air_absorption_db_per_m": v.settings.air_absorption_db_per_m,
                    "auto_aim": {
                        "pitch_min_deg": v.settings.auto_aim.pitch_min_deg,
                        "pitch_max_deg": v.settings.auto_aim.pitch_max_deg,
                        "pitch_step_deg": v.settings.auto_aim.pitch_step_deg,
                    },
                    "calibrate_avg_db": v.settings.calibrate_avg_db,
                },
            }
            for v in project.variants
        ],
    }


# ---------------------------------------------------------------------------
# File I/O
# ---------------------------------------------------------------------------


def load_project(path: Path) -> Project:
    """Read and validate a Project file; raises FormatError on any problem."""
    return project_from_dict(load_json_file(path), source=str(path))


def save_project(project: Project, path: Path, *, model_names: Collection[str]) -> None:
    """Validate and write a Project file (JSON, indent 2, UTF-8).

    The Project is validated with the same rules as on load, and every
    Source's Model reference must resolve against model_names (the preset
    library) — spec ticket 09 requires Project file + preset library together
    to reproduce any Run, so a Project with dangling references is never
    written.
    """
    data = project_to_dict(project)
    project_from_dict(data, source=str(path))  # validate before writing
    missing = unresolved_model_names(project, model_names)
    if missing:
        raise FormatError(
            f"{path}: Source references unknown Model(s): {', '.join(missing)}; "
            f"known Models: {sorted(model_names) or '(none)'}"
        )
    save_json_file(data, path)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


DEFAULT_SOURCE_Z_M = 6.0
"""Default height above the ground plane for a newly placed Source (form and canvas agree)."""


def default_source_position(x: float = 0.0, y: float = 0.0) -> Position:
    """Position for a newly placed Source at plan coordinates (x, y), at the default height."""
    return Position(x, y, DEFAULT_SOURCE_Z_M)


def default_source_aim() -> Aim:
    """Aim for a newly placed Source: horizontal (pitch 0), facing +x (yaw 0)."""
    return Aim(yaw_deg=0.0, pitch_deg=0.0)


def default_variant_settings() -> VariantSettings:
    """Explicit starter settings for a new Variant (all values written to the file)."""
    return VariantSettings(
        target_spl_db=85.0,
        power_w=100.0,
        weighting="none",
        grid_step_m=0.5,
        summation="auto",
        frequency_bands_hz=None,
        color_range_min_db=65.0,
        color_range_max_db=100.0,
        air_absorption_db_per_m=0.0,
        auto_aim=AutoAim(pitch_min_deg=0.0, pitch_max_deg=45.0, pitch_step_deg=1.0),
        calibrate_avg_db=None,
    )


def new_project() -> Project:
    """A starter Project with every field explicit (nothing left to code defaults)."""
    return Project(
        name="Untitled Project",
        venue=Venue(
            outdoor=False,
            polygon=[Point(0.0, 0.0), Point(20.0, 0.0), Point(20.0, 15.0), Point(0.0, 15.0)],
            ear_height_m=1.2,
            height_m=6.0,
        ),
        audience=Audience(
            polygon=[Point(2.0, 2.0), Point(18.0, 2.0), Point(18.0, 13.0), Point(2.0, 13.0)],
            max_spl_cap_db=None,
        ),
        receivers=[],
        variants=[Variant(name="Variant A", sources=[], settings=default_variant_settings())],
    )


def unresolved_model_names(project: Project, known_models: Collection[str]) -> list[str]:
    """Sorted names of Models referenced by Sources but missing from the library."""
    known = set(known_models)
    missing = {s.model for v in project.variants for s in v.sources if s.model not in known}
    return sorted(missing)


def referencing_sources(project: Project, model_name: str) -> list[str]:
    """'Variant/Source' names of the Sources referencing a Model.

    The Project -> Model reference navigation for the preset library UI's
    delete/rename safety (main.py blocks both while the open Project
    references the Model); lives here alongside unresolved_model_names, which
    owns the opposite direction (Project references missing from the library).
    """
    return [
        f"{variant.name}/{source.name}"
        for variant in project.variants
        for source in variant.sources
        if source.model == model_name
    ]
