"""Unit tests for run records (coverage_app/records.py, ticket 06).

Seams under test: write_run_record (Result -> results/ artifacts + index
entry), list_run_records (index.json -> the UI's run-record list), and the
inputs snapshot's determinism guarantee (spec ticket 09: the snapshot alone
reproduces the Run exactly). All disk assertions use tmp_path.
"""

import csv
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from helpers import snapshot_tree

import coverage_app.records as records_module
from coverage_app.jsonval import FormatError, load_json_file
from coverage_app.models import PresetLibrary, load_preset_library, model_from_dict
from coverage_app.project import (
    Position,
    Project,
    Receiver,
    Source,
    Variant,
    default_source_aim,
    new_project,
    project_from_dict,
    save_project,
)
from coverage_app.records import (
    CATALOG_METRIC_KEYS,
    INDEX_FILE_NAME,
    RESULTS_DIR_NAME,
    list_run_records,
    results_dir,
    write_run_record,
    write_run_records,
)
from coverage_app.run import Result, run_variant, run_variant_bands

REPO_ROOT = Path(__file__).resolve().parents[2]
PRESETS_DIR = REPO_ROOT / "presets"


@pytest.fixture
def library() -> PresetLibrary:
    return load_preset_library(PRESETS_DIR)


def _source(name: str, model: str, x: float, y: float, z: float = 6.0) -> Source:
    return Source(name=name, model=model, position=Position(x, y, z), aim=default_source_aim())


def _project() -> Project:
    project = new_project()
    project.name = "Hall"
    project.receivers.append(Receiver(name="Neighbor window", x=25.0, y=7.5, limit_db=70.0))
    project.audience.max_spl_cap_db = 100.0
    project.variants[0].sources.append(_source("Main", "C5215-W MKIII", 10.0, 7.5))
    return project


@pytest.fixture
def saved(tmp_path: Path, library: PresetLibrary) -> tuple[Project, Path, Result]:
    """A saved Project file plus one computed Result of its first Variant."""
    project = _project()
    path = tmp_path / "hall.json"
    save_project(project, path, model_names=library.names)
    result = run_variant(project, project.variants[0], library)
    return project, path, result


# ---------------------------------------------------------------------------
# write_run_record: artifacts
# ---------------------------------------------------------------------------


def test_write_run_record_creates_all_artifacts(
    saved: tuple[Project, Path, Result], library: PresetLibrary
) -> None:
    project, path, result = saved
    record = write_run_record(project, project.variants[0], result, path, library)

    run_dir = results_dir(path) / record.dir_name
    assert run_dir.is_dir()
    assert results_dir(path) == path.parent / RESULTS_DIR_NAME / "hall"
    for name in ("inputs.json", "metrics.json", "metrics.csv", "coverage.csv", "coverage.png"):
        assert (run_dir / name).is_file(), f"missing artifact {name}"
    # a real PNG (magic bytes), rendered server-side via matplotlib
    assert (run_dir / "coverage.png").read_bytes().startswith(b"\x89PNG\r\n\x1a\n")


def test_failed_artifact_write_leaves_no_partial_run_directory(
    saved: tuple[Project, Path, Result],
    library: PresetLibrary,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Review fix: a failed artifact write must not orphan a partial run directory.

    The index is written after the artifacts and stays clean; the disk must
    stay clean too. Simulated by making the PNG writer (the last artifact)
    fail after the earlier artifacts were already written.
    """
    project, path, result = saved

    def boom(*args: object, **kwargs: object) -> None:
        raise FormatError("simulated PNG write failure")

    monkeypatch.setattr(records_module, "_write_coverage_png", boom)
    with pytest.raises(FormatError, match="simulated PNG write failure"):
        write_run_record(project, project.variants[0], result, path, library)

    out_root = results_dir(path)
    assert out_root.is_dir()
    assert [p for p in out_root.iterdir() if p.is_dir()] == []  # no partial run dir
    assert list_run_records(path) == []  # index clean (never written)


def test_coverage_csv_matches_the_result_map(
    saved: tuple[Project, Path, Result], library: PresetLibrary
) -> None:
    project, path, result = saved
    record = write_run_record(project, project.variants[0], result, path, library)
    csv_path = results_dir(path) / record.dir_name / "coverage.csv"

    with csv_path.open(newline="", encoding="utf-8") as f:
        rows = list(csv.reader(f))
    assert rows[0] == ["x_m", "y_m", "spl_db"]
    assert len(rows) - 1 == len(result.xs) * len(result.ys)
    # spot-check the first and last grid points against the Result's map
    first = rows[1]
    assert float(first[0]) == pytest.approx(result.xs[0], abs=0.005)
    assert float(first[1]) == pytest.approx(result.ys[0], abs=0.005)
    assert float(first[2]) == pytest.approx(result.spl_db[0, 0], abs=0.005)
    last = rows[-1]
    assert float(last[0]) == pytest.approx(result.xs[-1], abs=0.005)
    assert float(last[1]) == pytest.approx(result.ys[-1], abs=0.005)
    assert float(last[2]) == pytest.approx(result.spl_db[-1, -1], abs=0.005)


def test_metrics_json_carries_the_full_result(
    saved: tuple[Project, Path, Result], library: PresetLibrary
) -> None:
    project, path, result = saved
    record = write_run_record(project, project.variants[0], result, path, library)
    doc = load_json_file(results_dir(path) / record.dir_name / "metrics.json")

    assert doc["format_version"] == 1
    assert doc["variant"] == project.variants[0].name
    for key, value in result.metrics.items():
        if value is None:
            assert doc["metrics"][key] is None
        else:
            assert doc["metrics"][key] == pytest.approx(value)
    assert len(doc["source_stats"]) == len(result.source_stats)
    assert doc["source_stats"][0]["name"] == result.source_stats[0]["name"]
    # Receiver check with limit, and the Audience cap check
    assert len(doc["receivers"]) == 1
    receiver = doc["receivers"][0]
    assert receiver["name"] == "Neighbor window"
    assert receiver["spl_db"] == pytest.approx(result.receivers[0].spl_db)
    limit = result.receivers[0].limit
    assert limit is not None
    assert receiver["limit"]["limit_db"] == 70.0
    assert receiver["limit"]["passed"] is limit.passed
    cap = result.cap_check
    assert cap is not None
    assert doc["cap_check"]["limit_db"] == 100.0
    assert doc["cap_check"]["passed"] is cap.passed


def test_metrics_csv_carries_the_full_metric_set(
    saved: tuple[Project, Path, Result], library: PresetLibrary
) -> None:
    """User ruling (spec-09 amendment): metrics as JSON *and* CSV — metrics.csv
    holds every Metric of the Result as metric,value rows ("n/a" for None)."""
    project, path, result = saved
    record = write_run_record(project, project.variants[0], result, path, library)
    csv_path = results_dir(path) / record.dir_name / "metrics.csv"

    with csv_path.open(newline="", encoding="utf-8") as f:
        rows = list(csv.reader(f))
    assert rows[0] == ["metric", "value"]
    written = {row[0]: row[1] for row in rows[1:]}
    assert set(written) == set(result.metrics)
    for key, value in result.metrics.items():
        if value is None:
            assert written[key] == "n/a"
        else:
            assert float(written[key]) == pytest.approx(value)


def test_inputs_snapshot_contents(
    saved: tuple[Project, Path, Result], library: PresetLibrary
) -> None:
    project, path, result = saved
    variant = project.variants[0]
    record = write_run_record(project, variant, result, path, library)
    doc = load_json_file(results_dir(path) / record.dir_name / "inputs.json")

    assert doc["format_version"] == 1
    assert doc["variant"] == variant.name
    # the resolved Run parameters (what was actually run, after calibration)
    assert doc["run"]["summation"] == result.summation
    assert doc["run"]["drive_power_w"] == pytest.approx(result.drive_power_w)
    assert doc["run"]["target_spl_db"] == pytest.approx(result.target_spl_db)
    # the embedded Project document round-trips through the Project schema
    snapshot_project = project_from_dict(doc["project"])
    assert snapshot_project.name == project.name
    assert snapshot_project.venue.ear_height_m == project.venue.ear_height_m
    assert [p.x for p in snapshot_project.audience.polygon] == [
        p.x for p in project.audience.polygon
    ]
    assert snapshot_project.receivers[0].name == "Neighbor window"
    snap_variant = next(v for v in snapshot_project.variants if v.name == variant.name)
    assert snap_variant.sources[0].model == "C5215-W MKIII"
    assert snap_variant.settings.grid_step_m == variant.settings.grid_step_m
    # the referenced Models are embedded, so the record survives preset edits
    assert set(doc["models"]) == {"C5215-W MKIII"}
    model = model_from_dict(doc["models"]["C5215-W MKIII"])
    assert model.name == "C5215-W MKIII"
    assert model.sensitivity_db == library.require("C5215-W MKIII").sensitivity_db


def test_inputs_snapshot_reproduces_the_run_exactly(
    saved: tuple[Project, Path, Result], library: PresetLibrary
) -> None:
    """Spec ticket 09 determinism: the snapshot alone re-runs to the same Metrics."""
    project, path, result = saved
    record = write_run_record(project, project.variants[0], result, path, library)
    doc = load_json_file(results_dir(path) / record.dir_name / "inputs.json")

    snapshot_project = project_from_dict(doc["project"])
    snapshot_library = PresetLibrary(
        {name: model_from_dict(m) for name, m in doc["models"].items()}
    )
    variant = next(v for v in snapshot_project.variants if v.name == doc["variant"])
    rerun = run_variant(snapshot_project, variant, snapshot_library)

    assert rerun.metrics == result.metrics
    assert rerun.spl_db.shape == result.spl_db.shape
    assert (rerun.spl_db == result.spl_db).all()
    assert rerun.drive_power_w == result.drive_power_w
    assert [r.spl_db for r in rerun.receivers] == [r.spl_db for r in result.receivers]


# ---------------------------------------------------------------------------
# The run-record list (index.json)
# ---------------------------------------------------------------------------


def test_list_run_records_returns_written_records_oldest_first(
    saved: tuple[Project, Path, Result], library: PresetLibrary
) -> None:
    project, path, result = saved
    variant = project.variants[0]
    first = write_run_record(
        project, variant, result, path, library, now=datetime(2026, 12, 18, 10, 0, tzinfo=UTC)
    )
    second = write_run_record(
        project, variant, result, path, library, now=datetime(2026, 12, 18, 11, 0, tzinfo=UTC)
    )

    records = list_run_records(path)
    assert [r.dir_name for r in records] == [first.dir_name, second.dir_name]
    assert records[0].timestamp == "2026-12-18T10:00:00+00:00"
    assert records[1].variant_name == variant.name
    assert records[1].summation == result.summation
    assert records[1].drive_power_w == pytest.approx(result.drive_power_w)
    assert records[1].target_spl_db == pytest.approx(result.target_spl_db)
    # the catalog Metrics carried in the index entry for list display
    assert set(records[0].metrics) == set(CATALOG_METRIC_KEYS)
    assert records[0].metrics["avg_db"] == pytest.approx(result.metrics["avg_db"])
    assert records[0].metrics["std_db"] == pytest.approx(result.metrics["std_db"])


def test_same_timestamp_collision_gets_a_suffix(
    saved: tuple[Project, Path, Result], library: PresetLibrary
) -> None:
    project, path, result = saved
    now = datetime(2026, 12, 18, 10, 0, tzinfo=UTC)
    first = write_run_record(project, project.variants[0], result, path, library, now=now)
    second = write_run_record(project, project.variants[0], result, path, library, now=now)
    assert first.dir_name != second.dir_name
    assert second.dir_name == first.dir_name + "-2"
    assert len(list_run_records(path)) == 2


def test_run_dir_name_is_timestamped_with_variant_slug(
    saved: tuple[Project, Path, Result], library: PresetLibrary
) -> None:
    project, path, result = saved
    project.variants[0].name = "Variant A (main PA)"
    record = write_run_record(
        project,
        project.variants[0],
        result,
        path,
        library,
        now=datetime(2026, 12, 18, 10, 30, 22, tzinfo=UTC),
    )
    assert record.dir_name == "20261218-103022-variant-a-main-pa"


def test_list_run_records_empty_without_results_dir(tmp_path: Path) -> None:
    assert list_run_records(tmp_path / "hall.json") == []


def test_list_run_records_skips_manually_deleted_run_dirs(
    saved: tuple[Project, Path, Result], library: PresetLibrary
) -> None:
    project, path, result = saved
    record = write_run_record(project, project.variants[0], result, path, library)
    run_dir = results_dir(path) / record.dir_name
    for child in run_dir.iterdir():
        child.unlink()
    run_dir.rmdir()
    assert list_run_records(path) == []


def test_list_run_records_rejects_a_corrupt_index(
    saved: tuple[Project, Path, Result], library: PresetLibrary
) -> None:
    project, path, result = saved
    write_run_record(project, project.variants[0], result, path, library)
    index_path = results_dir(path) / "index.json"
    index_path.write_text('{"format_version": 1, "runs": [{"dir": 42}]}', encoding="utf-8")
    with pytest.raises(FormatError):
        list_run_records(path)


def test_list_run_records_rejects_an_unknown_format_version(
    saved: tuple[Project, Path, Result], library: PresetLibrary
) -> None:
    project, path, result = saved
    write_run_record(project, project.variants[0], result, path, library)
    index_path = results_dir(path) / "index.json"
    doc = json.loads(index_path.read_text(encoding="utf-8"))
    doc["format_version"] = 99
    index_path.write_text(json.dumps(doc), encoding="utf-8")
    with pytest.raises(FormatError):
        list_run_records(path)


# ---------------------------------------------------------------------------
# Ephemerality: Runs themselves never write to disk
# ---------------------------------------------------------------------------


def test_run_variant_writes_nothing_to_disk(tmp_path: Path, library: PresetLibrary) -> None:
    """Automatic re-simulations stay ephemeral: a Run touches no disk (ticket 06)."""
    project = _project()
    before = snapshot_tree(tmp_path)
    run_variant(project, project.variants[0], library)
    run_variant(project, project.variants[0], library)
    assert snapshot_tree(tmp_path) == before


def test_write_run_record_is_the_only_disk_writer(
    saved: tuple[Project, Path, Result], library: PresetLibrary, tmp_path: Path
) -> None:
    """After write_run_record, exactly the expected tree exists — nothing else."""
    project, path, result = saved
    write_run_record(project, project.variants[0], result, path, library)
    tree = snapshot_tree(tmp_path)
    assert tree == sorted(
        [
            "hall.json",
            RESULTS_DIR_NAME,
            f"{RESULTS_DIR_NAME}/hall",
            f"{RESULTS_DIR_NAME}/hall/index.json",
            *[f"{RESULTS_DIR_NAME}/hall/{name}" for name in _run_dir_entries(results_dir(path))],
        ]
    )


def _run_dir_entries(out_root: Path) -> list[str]:
    entries = []
    for run_dir in sorted(p for p in out_root.iterdir() if p.is_dir()):
        entries.append(run_dir.name)
        entries.extend(f"{run_dir.name}/{child.name}" for child in sorted(run_dir.iterdir()))
    return entries


# ---------------------------------------------------------------------------
# Band-mode records (ticket 10): one record per band
# ---------------------------------------------------------------------------


def _band_project() -> Project:
    project = _project()
    project.variants[0].settings.frequency_bands_hz = [63.0, 125.0]
    return project


def test_band_results_write_one_band_suffixed_record_per_band(
    tmp_path: Path, library: PresetLibrary
) -> None:
    """Judgment call (ticket 10): Simulate on a band Variant writes one run
    record per band; each record carries its band in the directory name, the
    inputs snapshot, metrics.json and the index entry."""
    project = _band_project()
    path = tmp_path / "hall.json"
    save_project(project, path, model_names=library.names)
    variant = project.variants[0]
    sweep = run_variant_bands(project, variant, library)
    now = datetime(2026, 12, 21, 10, 0, tzinfo=UTC)

    records = [
        write_run_record(project, variant, band, path, library, now=now) for band in sweep.bands
    ]
    assert [record.dir_name for record in records] == [
        "20261221-100000-variant-a-63hz",
        "20261221-100000-variant-a-125hz",
    ]
    assert [record.freq_hz for record in records] == [63.0, 125.0]

    for record, band in zip(records, sweep.bands, strict=True):
        run_dir = results_dir(path) / record.dir_name
        for name in ("inputs.json", "metrics.json", "metrics.csv", "coverage.csv", "coverage.png"):
            assert (run_dir / name).is_file(), f"missing artifact {name}"
        inputs = load_json_file(run_dir / "inputs.json")
        assert inputs["run"]["freq_hz"] == pytest.approx(band.freq_hz)
        assert inputs["run"]["summation"] == band.summation
        metrics_doc = load_json_file(run_dir / "metrics.json")
        assert metrics_doc["freq_hz"] == pytest.approx(band.freq_hz)
        assert metrics_doc["metrics"]["headroom_at_worst_seat_db"] is None  # n/a in band mode

    # the index lists every band record with its frequency
    listed = list_run_records(path)
    assert [record.freq_hz for record in listed] == [63.0, 125.0]
    assert [record.dir_name for record in listed] == [record.dir_name for record in records]


def test_band_record_inputs_snapshot_reproduces_the_band_run(
    tmp_path: Path, library: PresetLibrary
) -> None:
    """Spec ticket 09 determinism holds per band: the snapshot re-runs to the
    same per-band Metrics."""
    project = _band_project()
    path = tmp_path / "hall.json"
    save_project(project, path, model_names=library.names)
    variant = project.variants[0]
    sweep = run_variant_bands(project, variant, library)
    record = write_run_record(project, variant, sweep.bands[0], path, library)
    doc = load_json_file(results_dir(path) / record.dir_name / "inputs.json")

    snapshot_project = project_from_dict(doc["project"])
    snapshot_library = PresetLibrary(
        {name: model_from_dict(m) for name, m in doc["models"].items()}
    )
    snap_variant = next(v for v in snapshot_project.variants if v.name == doc["variant"])
    rerun = run_variant_bands(snapshot_project, snap_variant, snapshot_library)
    assert rerun.bands[0].metrics == sweep.bands[0].metrics
    assert (rerun.bands[0].spl_db == sweep.bands[0].spl_db).all()


def test_index_entries_without_freq_hz_still_parse(
    saved: tuple[Project, Path, Result], library: PresetLibrary
) -> None:
    """Backward compatibility: index.json written before band records existed
    (no freq_hz key) still lists, meaning broadband (None)."""
    project, path, result = saved
    write_run_record(project, project.variants[0], result, path, library)
    index_path = results_dir(path) / "index.json"
    doc = json.loads(index_path.read_text(encoding="utf-8"))
    for run in doc["runs"]:
        del run["freq_hz"]
    index_path.write_text(json.dumps(doc), encoding="utf-8")

    records = list_run_records(path)
    assert len(records) == 1
    assert records[0].freq_hz is None


# ---------------------------------------------------------------------------
# write_run_records: the band set's no-partial-record invariant (review fix 2)
# ---------------------------------------------------------------------------


def test_band_record_set_failure_removes_the_partial_set(
    tmp_path: Path, library: PresetLibrary, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failure on band N of a multi-band Simulate removes the run
    directories written during that attempt and restores the index — no
    partial set remains; records from earlier Simulates are untouched."""
    project = _band_project()
    path = tmp_path / "hall.json"
    save_project(project, path, model_names=library.names)
    variant = project.variants[0]
    sweep = run_variant_bands(project, variant, library)

    # a prior record (an earlier Simulate) that must survive the failed set
    prior = write_run_record(project, variant, sweep.bands[0], path, library)

    real_png = records_module._write_coverage_png

    def fail_on_125hz(p: Path, proj: Project, var: Variant, result: Result) -> None:
        if result.freq_hz == 125.0:
            raise FormatError("simulated PNG write failure")
        real_png(p, proj, var, result)

    monkeypatch.setattr(records_module, "_write_coverage_png", fail_on_125hz)

    with pytest.raises(FormatError, match="simulated PNG write failure"):
        write_run_records(project, variant, sweep.bands, path, library)

    # only the prior record remains — on disk and in the index
    assert [r.dir_name for r in list_run_records(path)] == [prior.dir_name]
    run_dirs = sorted(p.name for p in results_dir(path).iterdir() if p.is_dir())
    assert run_dirs == [prior.dir_name]
    index_doc = json.loads((results_dir(path) / INDEX_FILE_NAME).read_text(encoding="utf-8"))
    assert [run["dir"] for run in index_doc["runs"]] == [prior.dir_name]


def test_band_record_set_failure_without_prior_records_leaves_no_trace(
    tmp_path: Path, library: PresetLibrary, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With no prior records, a failed band set leaves no index and no run
    directories at all."""
    project = _band_project()
    path = tmp_path / "hall.json"
    save_project(project, path, model_names=library.names)
    variant = project.variants[0]
    sweep = run_variant_bands(project, variant, library)

    def fail_always(*args: object, **kwargs: object) -> None:
        raise FormatError("simulated PNG write failure")

    monkeypatch.setattr(records_module, "_write_coverage_png", fail_always)

    with pytest.raises(FormatError, match="simulated PNG write failure"):
        write_run_records(project, variant, sweep.bands, path, library)

    assert list_run_records(path) == []
    out_root = results_dir(path)
    assert not (out_root / INDEX_FILE_NAME).exists()
    assert not out_root.is_dir() or list(out_root.iterdir()) == []
