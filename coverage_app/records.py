"""Run records: persisted Results in results/ next to the Project file (ticket 06).

The Simulate button executes a fresh Run and writes a run record; automatic
re-simulations during editing stay ephemeral (in-memory only, spec ticket 12)
and never reach this module. Each run record is a timestamped subdirectory
holding the artifacts of one persisted Result:

    results/<project-file-stem>/<YYYYMMDD-HHMMSS>-<variant-slug>/
        inputs.json    what was run (inputs snapshot, see below)
        metrics.json   the Result's Metrics, Receiver checks, cap check
        metrics.csv    the full Metric set as CSV (user ruling: JSON and CSV)
        coverage.csv   the coverage map, one row per grid point
        coverage.png   the coverage map, rendered server-side via matplotlib
    results/<project-file-stem>/index.json
                       the lightweight run-record list the UI displays

Judgment calls (flagged for review):

- **Metadata list location (spec 09 vs ticket 06).** Spec ticket 09 says "a
  run record in the Project file noting what was run", while ticket 06 puts
  records in results/ and has the UI list them. This module follows ticket 06:
  the list lives in results/ as index.json, NOT in the Project file — spec 09's
  own structure decision says "the Project file stores inputs only", and
  rewriting the Project file on every Simulate would entangle run records with
  unsaved edits and save-time validation. The "noting what was run" half is
  satisfied by inputs.json inside each run directory. User ruling (ticket 06
  code review): accepted as a spec-09 amendment — the list stays in
  results/<project-stem>/index.json.
- **Metrics as JSON and CSV (user ruling, spec-09 amendment).** Ticket 06 says
  "metrics as JSON"; spec 09 says "metrics as JSON/CSV". User ruling (ticket 06
  code review): write both — metrics.json (the full Result document) and
  metrics.csv (the full Metric set as metric,value rows, the engine's
  summary.csv convention).
- **Per-Project subdirectory.** results/ sits next to the Project file, but
  the run records live one level down in a subdirectory named after the
  Project file's stem, so two Project files sharing one directory never mix
  their records (the UI lists *the Project's* saved run records).
- **Inputs snapshot.** inputs.json embeds the full Project document (the
  canonical project_to_dict serialization), the resolved Run parameters
  (summation, drive power actually used, target SPL) and the referenced Models
  (model_to_dict each) — so a run record alone reproduces its Run exactly,
  independent of later preset-library edits (spec ticket 09 determinism:
  Project file + preset library together reproduce any Run).
- **Writers.** The PNG reuses engine.write_png read-only (identical rendering
  to the CLI, matplotlib Agg server-side, no engine changes). The map CSV is
  written here instead of reusing engine.write_csvs: that writer needs
  per-Source maps, which the ephemeral Result deliberately does not retain
  (recomputing them would duplicate the Run's compute); the engine's
  summary.csv is not reused either — Metrics live in metrics.json and
  metrics.csv per the user ruling above.
- **No partial run directories.** If an artifact write fails after mkdir, the
  partial run directory is removed before the error is re-raised (review fix);
  the index is written last and stays clean.
- **Index consistency.** index.json is written after the artifacts; listing
  skips entries whose run directory was deleted manually, so manual cleanup
  never breaks the UI list.
- **Band-mode Runs (ticket 10).** Judgment call (flagged for review): a
  Simulate on a band Variant writes ONE run record PER BAND (the UI loops
  the BandSweepResult's per-band Results through write_run_record), not one
  record holding all bands. Each band Result is a complete Result, so every
  record stays self-describing with the existing artifact set; the band is
  carried in the run-directory name (-<freq>hz suffix), in inputs.json
  (run.freq_hz — the embedded Project document already captures
  frequency_bands_hz), in metrics.json (freq_hz) and in the index entry
  (freq_hz, optional on read so pre-ticket-10 index.json files still parse).
  Automatic re-simulations stay ephemeral regardless. The UI writes the set
  through write_run_records(), which extends the no-partial-record invariant
  to the whole band set: a failure on band N removes the run directories
  written during that Simulate attempt and restores the index (review fix).

Vocabulary per GLOSSARY.md: Project, Variant, Source, Model, Run, Result,
Metric.
"""

from __future__ import annotations

import csv
import re
import shutil
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np

import engine

from .jsonval import (
    FormatError,
    check_format_version,
    load_json_file,
    optional_number,
    require_dict,
    require_key,
    require_list,
    require_number,
    require_str,
    save_json_file,
)
from .models import PresetLibrary, model_to_dict
from .project import Project, Variant, project_to_dict
from .run import Result, audience_polygon_mask, format_band_label

FORMAT_VERSION = 1

RESULTS_DIR_NAME = "results"
INDEX_FILE_NAME = "index.json"

CATALOG_METRIC_KEYS = (
    "power_for_worst_seat_target_w",
    "coverage_at_rated_power_pct",
    "min_db_at_rated_power",
    "headroom_at_worst_seat_db",
    "std_db",
    "within_pm3db_pct",
    "within_pm6db_pct",
    "avg_db",
)
"""The 8 Audience Metrics of the spec-08 catalog, carried in each index entry.

This tuple is the storage contract of index.json — it is what the UI's
run-record list shows (review fix: the full catalog, not a headline subset).
Labels and formats are presentation and live in main.py's AUDIENCE_METRICS;
keep the two in sync (a test asserts it). Values may be None (band mode,
ticket 10)."""


@dataclass
class RunRecord:
    """Lightweight metadata of one persisted Run — one entry of results/index.json.

    The artifacts (inputs snapshot, maps, full Metrics) live in the run
    directory ``dir_name``; this dataclass is what the UI lists.
    """

    dir_name: str
    timestamp: str  # ISO 8601, UTC
    variant_name: str
    summation: str
    drive_power_w: float  # per-Source drive power actually used (after calibration)
    target_spl_db: float
    metrics: dict[str, Any]  # the catalog Metrics (CATALOG_METRIC_KEYS), values may be None
    freq_hz: float | None = None  # None = broadband record; set on per-band records (ticket 10)


def results_dir(project_path: Path) -> Path:
    """The directory holding the Project's run records: results/<project-stem>/."""
    return project_path.parent / RESULTS_DIR_NAME / project_path.stem


# ---------------------------------------------------------------------------
# Writing a run record
# ---------------------------------------------------------------------------


def _variant_slug(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return slug or "variant"


def _run_dir_name(
    timestamp: datetime, variant_name: str, taken: set[str], freq_hz: float | None = None
) -> str:
    """Timestamped run-directory name; -2, -3, ... suffixes on collision.

    Band-mode records (ticket 10) carry their band: a -<freq>hz suffix
    appended before any collision suffix, so one Simulate's per-band records
    get distinct, self-describing directory names.
    """
    base = f"{timestamp:%Y%m%d-%H%M%S}-{_variant_slug(variant_name)}"
    if freq_hz is not None:
        base = f"{base}-{freq_hz:g}hz"
    name = base
    suffix = 2
    while name in taken:
        name = f"{base}-{suffix}"
        suffix += 1
    return name


def _jsonable(value: Any) -> Any:
    """Recursively convert numpy scalars/arrays to plain JSON types."""
    if isinstance(value, dict):
        return {key: _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if isinstance(value, np.ndarray):
        return [_jsonable(item) for item in value.tolist()]
    if isinstance(value, np.generic):
        return value.item()
    return value


def _inputs_snapshot(
    project: Project, variant: Variant, result: Result, library: PresetLibrary
) -> dict[str, Any]:
    """What was run: the full Project document, the resolved Run parameters, the Models.

    Self-describing per spec ticket 09: loading the embedded Project document
    and Models and re-running the named Variant reproduces the Run exactly.
    """
    models = {}
    for source in variant.sources:
        if source.model not in models:
            models[source.model] = model_to_dict(library.require(source.model))
    return {
        "format_version": FORMAT_VERSION,
        "variant": variant.name,
        "run": {
            "summation": result.summation,
            "drive_power_w": result.drive_power_w,
            "target_spl_db": result.target_spl_db,
            "freq_hz": result.freq_hz,  # None = broadband; per-band records carry the band
        },
        "project": project_to_dict(project),
        "models": models,
    }


def _metrics_document(variant: Variant, result: Result) -> dict[str, Any]:
    """The Result's Metrics as JSON: Audience metrics, per-Source stats, Receiver checks."""

    def limit_dict(limit: Any) -> dict[str, Any] | None:
        if limit is None:
            return None
        return {
            "limit_db": limit.limit_db,
            "value_db": limit.value_db,
            "margin_db": limit.margin_db,
            "passed": limit.passed,
        }

    return {
        "format_version": FORMAT_VERSION,
        "variant": variant.name,
        "freq_hz": result.freq_hz,  # None = broadband; per-band records carry the band
        "metrics": _jsonable(result.metrics),
        "source_stats": _jsonable(result.source_stats),
        "receivers": [
            {
                "name": receiver.name,
                "x": receiver.x,
                "y": receiver.y,
                "spl_db": receiver.spl_db,
                "limit": limit_dict(receiver.limit),
            }
            for receiver in result.receivers
        ],
        "cap_check": limit_dict(result.cap_check),
    }


def _write_coverage_csv(path: Path, result: Result) -> None:
    """The coverage map as CSV: one row per grid point (engine-style formatting)."""
    try:
        with path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(["x_m", "y_m", "spl_db"])
            for j, y in enumerate(result.ys):
                for i, x in enumerate(result.xs):
                    writer.writerow([f"{x:.2f}", f"{y:.2f}", f"{result.spl_db[j, i]:.2f}"])
    except OSError as e:
        raise FormatError(f"{path}: cannot write file: {e}") from e


def _write_metrics_csv(path: Path, result: Result) -> None:
    """The full Metric set as CSV: metric,value rows (engine summary.csv convention).

    User ruling (ticket 06 code review, spec-09 amendment): metrics are written
    as JSON *and* CSV — metrics.json keeps the full Result document, this file
    carries every Metric of result.metrics ("n/a" for None, like the engine).
    """
    try:
        with path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(["metric", "value"])
            for key, value in result.metrics.items():
                writer.writerow([key, "n/a" if value is None else value])
    except OSError as e:
        raise FormatError(f"{path}: cannot write file: {e}") from e


def _write_coverage_png(path: Path, project: Project, variant: Variant, result: Result) -> None:
    """The coverage map as PNG, via the engine's writer (read-only reuse).

    engine.write_png renders server-side with matplotlib's Agg backend and
    produces byte-comparable output to the CLI's PNG export; the Audience mask
    is recomputed here because the ephemeral Result does not retain it.
    """
    # The payload shape (keys "name"/"position") is forced by the engine's
    # write_png API — the keys stay as the engine expects, but the local name
    # is GLOSSARY-compliant (Source); the engine's pre-glossary "speakers"
    # identifier is not copied into new code (AGENTS.md engine exception).
    source_dicts = [
        {"name": source.name, "position": [source.position.x, source.position.y, source.position.z]}
        for source in variant.sources
    ]
    settings = variant.settings
    mask = audience_polygon_mask(result.xs, result.ys, project.audience.polygon)
    band_text = format_band_label(result.freq_hz, template=", {band} band")
    try:
        engine.write_png(
            result.spl_db,
            source_dicts,
            result.xs,
            result.ys,
            {"listener_height": project.venue.ear_height_m},
            result.target_spl_db,
            path,
            color_range=(settings.color_range_min_db, settings.color_range_max_db),
            title=(
                f"{variant.name} — coverage at {project.venue.ear_height_m:g} m ear height"
                f"{band_text}, target {result.target_spl_db:g} dB"
            ),
            mask=mask,
        )
    except OSError as e:
        raise FormatError(f"{path}: cannot write file: {e}") from e


def write_run_record(
    project: Project,
    variant: Variant,
    result: Result,
    project_path: Path,
    library: PresetLibrary,
    *,
    now: datetime | None = None,
) -> RunRecord:
    """Persist an already-computed Result as a run record next to the Project file.

    Writes the run directory (inputs.json, metrics.json, metrics.csv,
    coverage.csv, coverage.png) and appends the record's metadata to
    index.json. ``now`` injects the timestamp (tests); default is the
    current UTC time. A per-band Result (freq_hz set, ticket 10) writes a
    band-suffixed record; the caller (the UI's Simulate on a band Variant)
    loops the band Results through this function once per band. Raises
    FormatError on any read/write/validation problem; a failed artifact
    write removes the partial run directory again (no orphans on disk).
    """
    timestamp = now if now is not None else datetime.now(UTC)
    out_root = results_dir(project_path)
    index = _load_index(out_root)
    taken = {entry["dir"] for entry in index["runs"]}
    if out_root.is_dir():
        taken |= {p.name for p in out_root.iterdir() if p.is_dir()}
    dir_name = _run_dir_name(timestamp, variant.name, taken, result.freq_hz)
    run_dir = out_root / dir_name
    try:
        run_dir.mkdir(parents=True, exist_ok=False)
    except OSError as e:
        raise FormatError(f"{run_dir}: cannot create run record directory: {e}") from e

    try:
        save_json_file(_inputs_snapshot(project, variant, result, library), run_dir / "inputs.json")
        save_json_file(_metrics_document(variant, result), run_dir / "metrics.json")
        _write_metrics_csv(run_dir / "metrics.csv", result)
        _write_coverage_csv(run_dir / "coverage.csv", result)
        _write_coverage_png(run_dir / "coverage.png", project, variant, result)
    except Exception:
        # review fix: an artifact write failure must not leave an orphaned
        # partial run directory on disk (the index is written afterwards and
        # stays clean) — remove the partial directory, then re-raise
        shutil.rmtree(run_dir, ignore_errors=True)
        raise

    record = RunRecord(
        dir_name=dir_name,
        timestamp=timestamp.isoformat(),
        variant_name=variant.name,
        summation=result.summation,
        drive_power_w=result.drive_power_w,
        target_spl_db=result.target_spl_db,
        metrics=_jsonable({key: result.metrics.get(key) for key in CATALOG_METRIC_KEYS}),
        freq_hz=result.freq_hz,
    )
    # index last: a failed artifact write must not leave a dangling index entry
    index["runs"].append(_record_to_dict(record))
    save_json_file(index, out_root / INDEX_FILE_NAME)
    return record


def write_run_records(
    project: Project,
    variant: Variant,
    results: list[Result],
    project_path: Path,
    library: PresetLibrary,
    *,
    now: datetime | None = None,
) -> list[RunRecord]:
    """Persist a Run's Results as run records — one per Result (band mode: one
    record per Band, ticket 10; the UI's Simulate passes the band Results).

    Extends the ticket-06 no-partial-record invariant to the whole set
    (review fix): if any record fails, every run directory written during
    THIS call is removed again and the index is restored to its prior state,
    so a failed multi-band Simulate leaves no partial set behind. Records
    written by earlier calls are untouched. ``now`` injects the timestamp
    (tests); all records of one call share it (their directory names differ
    by the band suffix). Raises FormatError on any problem.
    """
    timestamp = now if now is not None else datetime.now(UTC)
    out_root = results_dir(project_path)
    index_path = out_root / INDEX_FILE_NAME
    index_existed = index_path.exists()
    index_before = _load_index(out_root)  # fail fast on a corrupt index, before writing
    written: list[RunRecord] = []
    try:
        for result in results:
            written.append(
                write_run_record(project, variant, result, project_path, library, now=timestamp)
            )
    except Exception:
        for record in written:
            shutil.rmtree(out_root / record.dir_name, ignore_errors=True)
        if index_existed:
            save_json_file(index_before, index_path)
        else:
            index_path.unlink(missing_ok=True)
        raise
    return written


# ---------------------------------------------------------------------------
# The run-record list (index.json)
# ---------------------------------------------------------------------------


def _record_to_dict(record: RunRecord) -> dict[str, Any]:
    return {
        "dir": record.dir_name,
        "timestamp": record.timestamp,
        "variant": record.variant_name,
        "summation": record.summation,
        "drive_power_w": record.drive_power_w,
        "target_spl_db": record.target_spl_db,
        "metrics": dict(record.metrics),
        "freq_hz": record.freq_hz,
    }


_RECORD_FIELD_SPECS = (
    # (index.json key, RunRecord attribute, validator) — reviewed fix: one
    # field-spec loop instead of six near-identical require_str/require_number
    # blocks
    ("dir", "dir_name", require_str),
    ("timestamp", "timestamp", require_str),
    ("variant", "variant_name", require_str),
    ("summation", "summation", require_str),
    ("drive_power_w", "drive_power_w", require_number),
    ("target_spl_db", "target_spl_db", require_number),
)


def _parse_record(data: Any, source: str, path: str) -> RunRecord:
    d = require_dict(data, source, path)
    fields: dict[str, Any] = {
        attr: validate(require_key(d, key, source, f"{path}.{key}"), source, f"{path}.{key}")
        for key, attr, validate in _RECORD_FIELD_SPECS
    }
    metrics_data = require_dict(
        require_key(d, "metrics", source, f"{path}.metrics"), source, f"{path}.metrics"
    )
    fields["metrics"] = {
        key: optional_number(
            require_key(metrics_data, key, source, f"{path}.metrics.{key}"),
            source,
            f"{path}.metrics.{key}",
        )
        for key in CATALOG_METRIC_KEYS
    }
    # freq_hz is optional on read: index.json files written before band
    # records existed (ticket 10) have no key and mean broadband (None).
    fields["freq_hz"] = optional_number(d.get("freq_hz"), source, f"{path}.freq_hz")
    return RunRecord(**fields)


def _load_index(out_root: Path) -> dict[str, Any]:
    """Read and validate index.json; a missing file means an empty record list."""
    path = out_root / INDEX_FILE_NAME
    if not path.exists():
        return {"format_version": FORMAT_VERSION, "runs": []}
    data = load_json_file(path)
    source = str(path)
    d = require_dict(data, source, "")
    check_format_version(d, source, FORMAT_VERSION)
    runs = require_list(require_key(d, "runs", source, "runs"), source, "runs")
    for i, item in enumerate(runs):
        _parse_record(item, source, f"runs[{i}]")
    return d


def list_run_records(project_path: Path) -> list[RunRecord]:
    """The Project's saved run records, oldest first; [] when none exist.

    Entries whose run directory was deleted manually are skipped — the index
    is authoritative but tolerant of cleanup outside the app. Raises
    FormatError when index.json exists but is invalid.
    """
    out_root = results_dir(project_path)
    if not (out_root / INDEX_FILE_NAME).exists():
        return []
    index = _load_index(out_root)
    source = str(out_root / INDEX_FILE_NAME)
    records = []
    for i, item in enumerate(index["runs"]):
        record = _parse_record(item, source, f"runs[{i}]")
        if (out_root / record.dir_name).is_dir():
            records.append(record)
    return records
