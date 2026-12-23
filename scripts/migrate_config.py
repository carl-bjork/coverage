#!/usr/bin/env python3
"""One-time migration of old CLI config files to the Project format (ticket 13).

The CLI (coverage_sim.py) is retired at point-source ship, so the old config
format has no consumer any more. This script converts ONE old-format config
JSON into a format_version 1 Project file (coverage_app/project.py). It was
run once on the example configs; there is deliberately NO permanent
compatibility layer — the old files are recoverable from git history.

Usage:
    .venv/bin/python scripts/migrate_config.py OLD_CONFIG.json OUTPUT_PROJECT.json

Old key -> new schema mapping (deliberate decisions, flagged for review):

- room {length, width, height} -> Venue: outdoor=false, polygon = the
  rectangle [(0,0),(L,0),(L,W),(0,W)] (the old format only knew rectangles
  rooted at the origin), height_m = height.
- listener_height -> Venue.ear_height_m (old engine default 1.2 when absent,
  written explicitly and noted).
- audience_area {x: [x0,x1], y: [y0,y1]} -> Audience polygon (rectangle).
  Absent -> the whole Venue rectangle (old semantics: metrics over the whole
  venue), noted. The old "list of rectangles" form has no new-schema home
  (the Audience is a single polygon, GLOSSARY.md) -> MigrationError.
- title -> Project.name (fallback: the output file stem). The old title was
  a PNG figure title; the Project name is the closest new-schema concept.
- speakers[] -> the single Variant's sources[]: name/model/position/
  yaw_deg/pitch_deg -> name/model/position {x,y,z}/aim {yaw_deg,pitch_deg},
  type "point". A missing name becomes "Source <i+1>", a missing model the
  old engine default "C5215-W MKIII" (both noted).
- amp_power_w -> VariantSettings.power_w. JUDGMENT CALL (flagged): drive
  power is per-Variant in the new schema (GLOSSARY.md: Source) while the old
  config had one global value per run; each old config migrates to exactly
  ONE Variant, so the mapping is 1:1 and the engine semantics (global
  amp_power_w, overridden by calibration) are preserved. When amp_power_w is
  absent the old engine defaulted to the single Model's continuous rating
  (engine.py: mixing Models without an explicit amp_power_w was already a
  hard error there) — mirrored here: single-Model config -> that rating
  written explicitly as power_w (noted); multi-Model config ->
  MigrationError (one per-Variant value cannot represent per-model ratings).
- calibrate_avg_db -> VariantSettings.calibrate_avg_db, same override
  semantics: when set, a Run solves the drive power and power_w is the
  fallback (engine.run() behaved identically).
- target_spl_db / grid_step / weighting / summation / air_absorption_db_per_m
  / color_range_db -> the same-named VariantSettings fields. Absent keys get
  the OLD ENGINE defaults written explicitly (85.0 / 0.5 / "none" / "auto" /
  0.0 / [target-20, target+15]) — the new schema forbids silent code
  defaults, so the migration makes them explicit (each noted).
- frequency_bands -> frequency_bands_hz; frequency_hz (single band) ->
  frequency_bands_hz = [f]; neither -> null (broadband).
- auto_aim {pitch_min_deg, pitch_max_deg, pitch_step_deg} ->
  VariantSettings.auto_aim (old defaults 0 / 45 / 1). auto_aim.enabled has
  NO new-schema home: in the app auto-aim is an explicit per-Source action,
  never re-solved by a Run (spec tickets 09/12) — dropped and reported.
  BEHAVIORAL NOTE (reported whenever old runs would have auto-aimed, i.e.
  enabled not explicitly false — the old default was True even with no
  auto_aim key, engine.py): old CLI runs auto-aimed and overrode the config
  pitch angles, so a migrated Project reproduces the old INPUTS (stored
  Aim), not the old output maps; re-run the per-Source auto-aim action in
  the app to reproduce old outputs.
- Receivers: the old format had no receiver concept -> receivers: [].
- The old config describes one source layout -> exactly one Variant, named
  "Variant A" (the new_project() starter convention).

Any other old key (top-level, inside the old room section, or inside a
source entry) is reported in the returned notes as having no new-schema home
and is dropped. Unrepresentable input raises MigrationError. The produced
dict is validated with coverage_app.project.project_from_dict and written
via save_project (which also checks every Source's Model resolves against
presets/) before anything hits disk.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any, NoReturn

REPO_ROOT = Path(__file__).resolve().parents[1]

OLD_DEFAULT_MODEL = "C5215-W MKIII"  # engine.py's default when "model" is absent
OLD_DEFAULT_LISTENER_HEIGHT_M = 1.2
OLD_DEFAULT_GRID_STEP_M = 0.5
OLD_DEFAULT_TARGET_SPL_DB = 85.0
OLD_DEFAULT_AUTO_AIM = {"pitch_min_deg": 0.0, "pitch_max_deg": 45.0, "pitch_step_deg": 1.0}

# Naming (GLOSSARY.md, same precedent as source_dicts in coverage_app/run.py):
# the old-config DATA keys ("room", "speakers", "audience_area", ...) are read
# verbatim — they are the retired schema being migrated, and messages that
# point into the old file must keep the old key names. Only the Python
# identifiers below use glossary vocabulary (Venue/Source), so this NEW code
# coins no avoid-list terms.
TOP_LEVEL_KEYS = {
    "room",
    "title",
    "listener_height",
    "audience_area",
    "grid_step",
    "target_spl_db",
    "color_range_db",
    "calibrate_avg_db",
    "amp_power_w",
    "air_absorption_db_per_m",
    "summation",
    "weighting",
    "frequency_hz",
    "frequency_bands",
    "auto_aim",
    "speakers",
}
OLD_VENUE_KEYS = {"length", "width", "height"}
OLD_SOURCE_KEYS = {"name", "model", "position", "yaw_deg", "pitch_deg"}


class MigrationError(ValueError):
    """An old config value has no representable home in the Project schema."""


def _fail(source: str, what: str) -> NoReturn:
    raise MigrationError(f"{source}: {what}")


def _number(value: Any, source: str, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        _fail(source, f"{what} must be a number, got {value!r}")
    return float(value)


def _rect_polygon(x0: float, y0: float, x1: float, y1: float) -> list[dict[str, float]]:
    return [
        {"x": x0, "y": y0},
        {"x": x1, "y": y0},
        {"x": x1, "y": y1},
        {"x": x0, "y": y1},
    ]


def _migrate_venue_section(old: dict[str, Any], source: str, notes: list[str]) -> dict[str, Any]:
    section = old.get("room")
    if not isinstance(section, dict):
        _fail(source, "'room' must be an object with length/width/height")
    for key in section:
        if key not in OLD_VENUE_KEYS:
            notes.append(f"room.{key}: no new-schema home; dropped")
    dims = {}
    for key in ("length", "width", "height"):
        value = _number(section.get(key), source, f"room.{key}")
        if value <= 0:
            _fail(source, f"room.{key} must be > 0, got {value!r}")
        dims[key] = value
    length, width, height = dims["length"], dims["width"], dims["height"]

    if "listener_height" in old:
        ear = _number(old["listener_height"], source, "listener_height")
    else:
        ear = OLD_DEFAULT_LISTENER_HEIGHT_M
        notes.append(f"listener_height: absent — old engine default {ear} m written explicitly")
    if not 0.0 < ear <= height:
        _fail(source, f"listener_height {ear} m outside the venue height {height} m")

    return {
        "outdoor": False,
        "polygon": _rect_polygon(0.0, 0.0, length, width),
        "ear_height_m": ear,
        "height_m": height,
    }


def _migrate_audience(
    old: dict[str, Any], source: str, notes: list[str], venue_polygon: list[dict[str, float]]
) -> list[dict[str, float]]:
    area = old.get("audience_area")
    if area is None:
        notes.append(
            "audience_area: absent — old semantics covered the whole venue; "
            "the Audience polygon is the Venue rectangle"
        )
        return [dict(p) for p in venue_polygon]
    if isinstance(area, list):
        _fail(
            source,
            "audience_area as a list of rectangles has no new-schema home (the "
            "Audience is a single polygon, GLOSSARY.md) — merge the rectangles "
            "into one polygon by hand",
        )
    if not isinstance(area, dict):
        _fail(source, f"audience_area must be an object, got {area!r}")
    xs, ys = area.get("x"), area.get("y")
    if not isinstance(xs, list) or len(xs) != 2 or not isinstance(ys, list) or len(ys) != 2:
        _fail(source, f"audience_area needs x: [x0, x1] and y: [y0, y1], got {area!r}")
    x0 = _number(xs[0], source, "audience_area.x[0]")
    x1 = _number(xs[1], source, "audience_area.x[1]")
    y0 = _number(ys[0], source, "audience_area.y[0]")
    y1 = _number(ys[1], source, "audience_area.y[1]")
    if not x0 < x1 or not y0 < y1:
        _fail(source, f"audience_area must satisfy x0 < x1 and y0 < y1, got {area!r}")
    return _rect_polygon(x0, y0, x1, y1)


def _migrate_source_entries(
    old: dict[str, Any], source: str, notes: list[str]
) -> list[dict[str, Any]]:
    entries = old.get("speakers")
    if not isinstance(entries, list):
        _fail(source, "'speakers' must be a list")
    if not entries:
        notes.append("speakers: empty — the migrated Variant has no Sources and cannot Run")
    sources = []
    for i, entry in enumerate(entries):
        what = f"speakers[{i}]"  # old-file path, kept verbatim for messages
        if not isinstance(entry, dict):
            _fail(source, f"{what} must be an object, got {entry!r}")
        for key in entry:
            if key not in OLD_SOURCE_KEYS:
                notes.append(f"{what}.{key}: no new-schema home; dropped")
        name = entry.get("name")
        if name is None:
            name = f"Source {i + 1}"
            notes.append(f"{what}.name: absent — named {name!r}")
        model = entry.get("model")
        if model is None:
            model = OLD_DEFAULT_MODEL
            notes.append(f"{what}.model: absent — old engine default {model!r} written")
        position = entry.get("position")
        if not isinstance(position, list) or len(position) != 3:
            _fail(source, f"{what}.position must be [x, y, z], got {position!r}")
        x, y, z = (_number(v, source, f"{what}.position[{j}]") for j, v in enumerate(position))
        yaw = _number(entry.get("yaw_deg", 0.0), source, f"{what}.yaw_deg")
        pitch = _number(entry.get("pitch_deg", 0.0), source, f"{what}.pitch_deg")
        sources.append(
            {
                "name": str(name),
                "type": "point",
                "model": str(model),
                "position": {"x": x, "y": y, "z": z},
                "aim": {"yaw_deg": yaw, "pitch_deg": pitch},
            }
        )
    return sources


def _migrate_settings(
    old: dict[str, Any],
    source: str,
    notes: list[str],
    sources: list[dict[str, Any]],
    model_power_ratings: Mapping[str, float] | None,
) -> dict[str, Any]:
    def defaulted(key: str, default: Any) -> Any:
        if key in old:
            return old[key]
        notes.append(f"{key}: absent — old engine default {default!r} written explicitly")
        return default

    target = _number(defaulted("target_spl_db", OLD_DEFAULT_TARGET_SPL_DB), source, "target_spl_db")

    if "amp_power_w" in old:
        power_w = _number(old["amp_power_w"], source, "amp_power_w")
    else:
        # Mirror the old engine default (engine.py run()): absent amp_power_w
        # meant the single Model's continuous rating; mixing Models without an
        # explicit amp_power_w was already a hard error there.
        models = {s["model"] for s in sources}
        if len(models) > 1:
            _fail(
                source,
                "amp_power_w is absent and the config mixes Models "
                f"({sorted(models)}) — the old engine required an explicit "
                "amp_power_w when mixing models, and one per-Variant power_w "
                "cannot represent per-model ratings; set power_w by hand in "
                "the migrated Project file",
            )
        if not models:
            _fail(
                source,
                "amp_power_w is absent and there are no Sources to take a "
                "Model rating from — set power_w by hand in the migrated "
                "Project file",
            )
        model = next(iter(models))
        rating = (model_power_ratings or {}).get(model)
        if rating is None:
            _fail(
                source,
                f"amp_power_w is absent and the continuous rating of Model "
                f"{model!r} is unavailable (pass model_power_ratings) — set "
                "power_w by hand in the migrated Project file",
            )
        power_w = rating
        notes.append(
            f"amp_power_w: absent — old engine default (the single Model's "
            f"continuous rating, {rating} W) written explicitly"
        )
    if power_w <= 0:
        _fail(source, f"amp_power_w must be > 0, got {power_w!r}")

    color = old.get("color_range_db")
    if color is None:
        color = [target - 20.0, target + 15.0]
        notes.append(
            f"color_range_db: absent — old PNG default [target-20, target+15] "
            f"= {color} written explicitly"
        )
    if not isinstance(color, list) or len(color) != 2:
        _fail(source, f"color_range_db must be [min, max], got {color!r}")
    color_min = _number(color[0], source, "color_range_db[0]")
    color_max = _number(color[1], source, "color_range_db[1]")

    bands = old.get("frequency_bands")
    if bands is None and "frequency_hz" in old:
        bands = [old["frequency_hz"]]
        notes.append("frequency_hz: single band migrated to frequency_bands_hz = [f]")
    if bands is not None:
        if not isinstance(bands, list) or not bands:
            _fail(source, f"frequency_bands must be a non-empty list, got {bands!r}")
        bands = [_number(b, source, f"frequency_bands[{i}]") for i, b in enumerate(bands)]

    auto_aim = old.get("auto_aim")
    if auto_aim is None:
        auto_aim = {}
    if not isinstance(auto_aim, dict):
        _fail(source, f"auto_aim must be an object, got {auto_aim!r}")
    if "enabled" in auto_aim:
        notes.append(
            "auto_aim.enabled: dropped — the app runs auto-aim as an explicit "
            "per-Source action, never automatically at Run time (spec tickets "
            "09/12); the sweep range is kept in settings.auto_aim"
        )
    if auto_aim.get("enabled", True):
        # The old default was enabled=True even with no auto_aim key at all
        # (engine.py: config.get("auto_aim", {}).get("enabled", True)), so old
        # CLI runs auto-aimed and overrode the config pitch angles.
        notes.append(
            "auto-aim behavior change: old CLI runs auto-aimed by default and "
            "overrode the config pitch angles — the migrated Project "
            "reproduces the old INPUTS (stored Aim), not the old output maps; "
            "re-run the per-Source auto-aim action in the app to reproduce "
            "old outputs"
        )
    aa = {
        key: _number(auto_aim.get(key, default), source, f"auto_aim.{key}")
        for key, default in OLD_DEFAULT_AUTO_AIM.items()
    }

    calibrate = old.get("calibrate_avg_db")
    if calibrate is not None:
        calibrate = _number(calibrate, source, "calibrate_avg_db")

    return {
        "target_spl_db": target,
        "power_w": power_w,
        "weighting": str(defaulted("weighting", "none")),
        "grid_step_m": _number(
            defaulted("grid_step", OLD_DEFAULT_GRID_STEP_M), source, "grid_step"
        ),
        "summation": str(defaulted("summation", "auto")),
        "frequency_bands_hz": bands,
        "color_range_db": [color_min, color_max],
        "air_absorption_db_per_m": _number(
            defaulted("air_absorption_db_per_m", 0.0), source, "air_absorption_db_per_m"
        ),
        "auto_aim": aa,
        "calibrate_avg_db": calibrate,
    }


def migrate_config(
    old: Any,
    *,
    source: str = "<config>",
    default_name: str = "Migrated Project",
    model_power_ratings: Mapping[str, float] | None = None,
) -> tuple[dict[str, Any], list[str]]:
    """Convert one old-format config dict to a Project dict (format_version 1).

    Returns (project_dict, notes) — notes lists every dropped/unmapped old
    field and every explicit default, for the caller to report. Raises
    MigrationError when a value has no representable new-schema home.
    ``model_power_ratings`` maps Model name -> continuous power rating (W)
    and is only needed when the old config omits amp_power_w (the old engine
    default was the single Model's continuous rating); the CLI below passes
    the preset library's ratings. The returned dict is NOT yet validated;
    callers writing files should pass it through
    coverage_app.project.project_from_dict (the CLI below does).
    """
    if not isinstance(old, dict):
        _fail(source, f"expected a JSON object, got {type(old).__name__}")
    notes: list[str] = []
    for key in old:
        if key not in TOP_LEVEL_KEYS:
            notes.append(f"{key!r}: no new-schema home; dropped")

    venue = _migrate_venue_section(old, source, notes)
    audience_polygon = _migrate_audience(old, source, notes, venue["polygon"])
    sources = _migrate_source_entries(old, source, notes)
    settings = _migrate_settings(old, source, notes, sources, model_power_ratings)

    name = old.get("title")
    if name is None:
        name = default_name
        notes.append(f"title: absent — Project named {name!r} (the output file stem)")

    project = {
        "format_version": 1,
        "name": str(name),
        "venue": venue,
        "audience": {"polygon": audience_polygon, "max_spl_cap_db": None},
        "receivers": [],  # the old format had no receiver concept
        "variants": [
            {
                "name": "Variant A",  # one old config = one layout = one Variant
                "sources": sources,
                "settings": settings,
            }
        ],
    }
    return project, notes


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print("usage: migrate_config.py OLD_CONFIG.json OUTPUT_PROJECT.json")
        return 2
    old_path, out_path = Path(argv[1]), Path(argv[2])
    old = json.loads(old_path.read_text(encoding="utf-8"))

    # The preset library provides the Model continuous ratings the old engine
    # defaulted to when amp_power_w was absent, and validates that every
    # Source's Model resolves — a migrated file that would not load in the
    # app is never written.
    sys.path.insert(0, str(REPO_ROOT))
    from coverage_app.models import load_preset_library
    from coverage_app.project import project_from_dict, save_project

    library = load_preset_library(REPO_ROOT / "presets")
    ratings = {model.name: model.power_w for model in library}
    data, notes = migrate_config(
        old,
        source=str(old_path),
        default_name=out_path.stem,
        model_power_ratings=ratings,
    )
    project = project_from_dict(data, source=str(out_path))
    save_project(project, out_path, model_names=library.names)

    print(f"migrated {old_path} -> {out_path}")
    for note in notes:
        print(f"  note: {note}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
