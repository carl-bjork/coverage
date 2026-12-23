"""Tests for the one-time config migration script (scripts/migrate_config.py, ticket 13).

The old-format example configs are embedded inline below: they were retired
from the repo root at point-source ship (the CLI that consumed them is gone;
both are recoverable from git history). The migrated files themselves live in
examples/ and are pinned by the load-and-run tests at the bottom — those load
the committed files through the app's own schema and Run adapter.

Naming (GLOSSARY.md, same precedent as the script itself): the old-config
DATA keys ("room", "speakers", ...) stay verbatim — they are the retired
schema being migrated; only Python identifiers use glossary vocabulary.
"""

import importlib.util
import json
from pathlib import Path
from types import ModuleType

import pytest

from coverage_app.models import load_preset_library
from coverage_app.project import load_project, project_from_dict
from coverage_app.run import Result, run_variant

REPO_ROOT = Path(__file__).resolve().parents[1]
EXAMPLES_DIR = REPO_ROOT / "examples"
PRESETS_DIR = REPO_ROOT / "presets"


def _load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "migrate_config", REPO_ROOT / "scripts" / "migrate_config.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


mc = _load_script()

# Shared old-format base of the two pre-migration example configs (they
# differed only in title and speakers); per-case overrides below. Nested
# dicts are shared between the two cases — tests never mutate them.
_OLD_EXAMPLE_BASE = {
    "room": {"length": 30.0, "width": 15.0, "height": 10.0},
    "listener_height": 1.5,
    "audience_area": {"x": [2.0, 28.0], "y": [0.0, 15.0]},
    "grid_step": 0.5,
    "target_spl_db": 85.0,
    "color_range_db": [70.0, 100.0],
    "calibrate_avg_db": 85.0,
    "amp_power_w": 25.0,
    "auto_aim": {
        "enabled": True,
        "pitch_min_deg": 0.0,
        "pitch_max_deg": 45.0,
        "pitch_step_deg": 1.0,
    },
}

# The pre-migration config_example.json (Alternativ A: 4 sources), verbatim.
OLD_CONFIG_A = {
    **_OLD_EXAMPLE_BASE,
    "title": "Alternativ A: 2 högtalare per kortsida (4 st totalt)",
    "speakers": [
        {
            "name": "W1",
            "model": "C5215-W MKIII",
            "position": [0.5, 3.75, 7.0],
            "yaw_deg": 0.0,
            "pitch_deg": 25.0,
        },
        {
            "name": "W2",
            "model": "C5215-W MKIII",
            "position": [0.5, 11.25, 7.0],
            "yaw_deg": 0.0,
            "pitch_deg": 25.0,
        },
        {
            "name": "E1",
            "model": "C5215-W MKIII",
            "position": [29.5, 3.75, 7.0],
            "yaw_deg": 180.0,
            "pitch_deg": 25.0,
        },
        {
            "name": "E2",
            "model": "C5215-W MKIII",
            "position": [29.5, 11.25, 7.0],
            "yaw_deg": 180.0,
            "pitch_deg": 25.0,
        },
    ],
}

# The pre-migration config_example_single.json (Alternativ B: 2 sources), verbatim.
OLD_CONFIG_B = {
    **_OLD_EXAMPLE_BASE,
    "title": "Alternativ B: 1 högtalare per kortsida (2 st totalt)",
    "speakers": [
        {
            "name": "W",
            "model": "C5215-W MKIII",
            "position": [0.5, 7.5, 7.0],
            "yaw_deg": 0.0,
            "pitch_deg": 25.0,
        },
        {
            "name": "E",
            "model": "C5215-W MKIII",
            "position": [29.5, 7.5, 7.0],
            "yaw_deg": 180.0,
            "pitch_deg": 25.0,
        },
    ],
}


def test_example_config_a_converts_to_valid_project():
    data, notes = mc.migrate_config(OLD_CONFIG_A, source="config_example.json")
    project = project_from_dict(data, source="config_example.json")

    assert project.name == "Alternativ A: 2 högtalare per kortsida (4 st totalt)"
    venue = project.venue
    assert venue.outdoor is False
    assert venue.height_m == 10.0
    assert venue.ear_height_m == 1.5
    assert [(p.x, p.y) for p in venue.polygon] == [
        (0.0, 0.0),
        (30.0, 0.0),
        (30.0, 15.0),
        (0.0, 15.0),
    ]
    assert [(p.x, p.y) for p in project.audience.polygon] == [
        (2.0, 0.0),
        (28.0, 0.0),
        (28.0, 15.0),
        (2.0, 15.0),
    ]
    assert project.receivers == []
    assert len(project.variants) == 1
    variant = project.variants[0]
    assert [s.name for s in variant.sources] == ["W1", "W2", "E1", "E2"]
    first = variant.sources[0]
    assert first.model == "C5215-W MKIII"
    assert (first.position.x, first.position.y, first.position.z) == (0.5, 3.75, 7.0)
    assert (first.aim.yaw_deg, first.aim.pitch_deg) == (0.0, 25.0)
    settings = variant.settings
    assert settings.target_spl_db == 85.0
    assert settings.power_w == 25.0  # old global amp_power_w -> per-Variant power_w
    assert settings.calibrate_avg_db == 85.0
    assert settings.grid_step_m == 0.5
    assert settings.weighting == "none"
    assert settings.summation == "auto"
    assert settings.frequency_bands_hz is None  # broadband
    assert (settings.color_range_min_db, settings.color_range_max_db) == (70.0, 100.0)
    assert settings.air_absorption_db_per_m == 0.0
    assert settings.auto_aim.pitch_min_deg == 0.0
    assert settings.auto_aim.pitch_max_deg == 45.0
    assert settings.auto_aim.pitch_step_deg == 1.0
    # auto_aim.enabled has no new-schema home and must be reported
    assert any("auto_aim.enabled" in note for note in notes)


def test_example_config_b_converts_to_valid_project():
    data, notes = mc.migrate_config(OLD_CONFIG_B, source="config_example_single.json")
    project = project_from_dict(data, source="config_example_single.json")

    assert project.name == "Alternativ B: 1 högtalare per kortsida (2 st totalt)"
    variant = project.variants[0]
    assert [s.name for s in variant.sources] == ["W", "E"]
    assert variant.sources[1].aim.yaw_deg == 180.0
    assert variant.settings.power_w == 25.0
    assert any("auto_aim.enabled" in note for note in notes)


def test_unmapped_old_fields_are_reported():
    old = {
        "room": {"length": 20.0, "width": 10.0, "height": 6.0, "wall_material": "concrete"},
        "amp_power_w": 50.0,
        "future_field": 42,
        "speakers": [
            {
                "name": "S1",
                "model": "C5215-W MKIII",
                "position": [1.0, 1.0, 5.0],
                "yaw_deg": 0.0,
                "pitch_deg": 10.0,
                "delay_ms": 3.0,
            }
        ],
    }
    data, notes = mc.migrate_config(old, source="<test>")
    project_from_dict(data, source="<test>")  # still a valid Project
    joined = "\n".join(notes)
    assert "future_field" in joined
    assert "room.wall_material" in joined
    assert "speakers[0].delay_ms" in joined
    assert "dropped" in joined


def test_absent_optional_keys_get_explicit_old_defaults():
    old = {
        "room": {"length": 20.0, "width": 10.0, "height": 6.0},
        "amp_power_w": 50.0,
        "speakers": [
            {"model": "C5215-W MKIII", "position": [1.0, 1.0, 5.0]},
        ],
    }
    data, notes = mc.migrate_config(old, source="<test>", default_name="minimal")
    project = project_from_dict(data, source="<test>")
    assert project.name == "minimal"  # no title -> the caller's fallback name
    venue = project.venue
    assert venue.ear_height_m == 1.2  # old engine default, written explicitly
    # no audience_area -> the whole venue (old semantics)
    assert [(p.x, p.y) for p in project.audience.polygon] == [
        (0.0, 0.0),
        (20.0, 0.0),
        (20.0, 10.0),
        (0.0, 10.0),
    ]
    variant = project.variants[0]
    entry = variant.sources[0]
    assert entry.name == "Source 1"  # missing name generated
    assert (entry.aim.yaw_deg, entry.aim.pitch_deg) == (0.0, 0.0)
    settings = variant.settings
    assert settings.target_spl_db == 85.0
    assert settings.grid_step_m == 0.5
    assert settings.weighting == "none"
    assert settings.summation == "auto"
    assert settings.frequency_bands_hz is None
    assert settings.calibrate_avg_db is None
    assert (settings.color_range_min_db, settings.color_range_max_db) == (65.0, 100.0)
    joined = "\n".join(notes)
    for key in ("listener_height", "grid_step", "target_spl_db", "weighting", "title"):
        assert key in joined


def test_single_frequency_hz_becomes_one_band():
    old = {
        "room": {"length": 20.0, "width": 10.0, "height": 6.0},
        "amp_power_w": 50.0,
        "frequency_hz": 63,
        "speakers": [{"model": "C5215-W MKIII", "position": [1.0, 1.0, 5.0]}],
    }
    data, _ = mc.migrate_config(old, source="<test>")
    project = project_from_dict(data, source="<test>")
    assert project.variants[0].settings.frequency_bands_hz == [63.0]


def test_list_audience_area_is_rejected():
    old = {
        "room": {"length": 20.0, "width": 10.0, "height": 6.0},
        "amp_power_w": 50.0,
        "audience_area": [{"x": [0.0, 5.0], "y": [0.0, 5.0]}],
        "speakers": [{"model": "C5215-W MKIII", "position": [1.0, 1.0, 5.0]}],
    }
    with pytest.raises(mc.MigrationError, match="single polygon"):
        mc.migrate_config(old, source="<test>")


def _no_amp_power_config(speakers: list[dict]) -> dict:
    return {
        "room": {"length": 20.0, "width": 10.0, "height": 6.0},
        "speakers": speakers,
    }


def test_absent_amp_power_w_single_model_writes_model_rating_explicitly():
    """Old engine default (engine.py): the single Model's continuous rating."""
    old = _no_amp_power_config([{"model": "C5215-W MKIII", "position": [1.0, 1.0, 5.0]}])
    data, notes = mc.migrate_config(
        old, source="<test>", model_power_ratings={"C5215-W MKIII": 500.0}
    )
    project = project_from_dict(data, source="<test>")
    assert project.variants[0].settings.power_w == 500.0
    assert any("continuous rating" in note and "500.0" in note for note in notes)


def test_absent_amp_power_w_single_model_without_ratings_is_rejected():
    old = _no_amp_power_config([{"model": "C5215-W MKIII", "position": [1.0, 1.0, 5.0]}])
    with pytest.raises(mc.MigrationError, match="amp_power_w"):
        mc.migrate_config(old, source="<test>")


def test_absent_amp_power_w_multi_model_is_rejected():
    """One per-Variant power_w cannot represent per-model ratings (old engine
    raised ConfigError for the same input)."""
    old = _no_amp_power_config(
        [
            {"model": "C5215-W MKIII", "position": [1.0, 1.0, 5.0]},
            {"model": "VEXO115", "position": [2.0, 1.0, 5.0]},
        ]
    )
    with pytest.raises(mc.MigrationError, match="amp_power_w"):
        mc.migrate_config(
            old,
            source="<test>",
            model_power_ratings={"C5215-W MKIII": 500.0, "VEXO115": 300.0},
        )


def test_auto_aim_behavior_note_emitted_when_auto_aim_absent():
    """The old default was enabled=True even with no auto_aim key (engine.py),
    so old runs auto-aimed; the note must fire in that case too."""
    old = {
        "room": {"length": 20.0, "width": 10.0, "height": 6.0},
        "amp_power_w": 50.0,
        "speakers": [{"model": "C5215-W MKIII", "position": [1.0, 1.0, 5.0]}],
    }
    _, notes = mc.migrate_config(old, source="<test>")
    joined = "\n".join(notes)
    assert "auto-aim behavior change" in joined
    assert "old INPUTS" in joined


def test_auto_aim_behavior_note_skipped_when_enabled_false():
    """With enabled explicitly false, old runs kept the config pitch — no
    behavioral-change note (the enabled key itself is still reported dropped)."""
    old = {
        "room": {"length": 20.0, "width": 10.0, "height": 6.0},
        "amp_power_w": 50.0,
        "auto_aim": {"enabled": False},
        "speakers": [{"model": "C5215-W MKIII", "position": [1.0, 1.0, 5.0]}],
    }
    _, notes = mc.migrate_config(old, source="<test>")
    joined = "\n".join(notes)
    assert "auto-aim behavior change" not in joined
    assert "auto_aim.enabled" in joined


def test_main_writes_a_loadable_project(tmp_path, capsys):
    old_path = tmp_path / "old.json"
    old_path.write_text(json.dumps(OLD_CONFIG_A), encoding="utf-8")
    out_path = tmp_path / "project.json"
    assert mc.main(["migrate_config.py", str(old_path), str(out_path)]) == 0
    assert "auto_aim.enabled" in capsys.readouterr().out
    # the written file loads through the app's own loader
    project = load_project(out_path)
    assert project.name == OLD_CONFIG_A["title"]


def test_main_uses_preset_rating_when_amp_power_w_absent(tmp_path):
    """End-to-end wiring: main() passes the preset library's continuous
    ratings, so a single-Model config without amp_power_w migrates with the
    real rating (C5215-W MKIII: 500 W continuous per presets/)."""
    old = _no_amp_power_config([{"model": "C5215-W MKIII", "position": [1.0, 1.0, 5.0]}])
    old_path = tmp_path / "old.json"
    old_path.write_text(json.dumps(old), encoding="utf-8")
    out_path = tmp_path / "project.json"
    assert mc.main(["migrate_config.py", str(old_path), str(out_path)]) == 0
    project = load_project(out_path)
    assert project.variants[0].settings.power_w == 500.0


@pytest.mark.integration
@pytest.mark.parametrize(
    ("filename", "source_count"),
    [("project_example.json", 4), ("project_example_single.json", 2)],
)
def test_migrated_examples_load_and_run_in_the_app(filename, source_count):
    """The committed migrated examples load via the app schema and a Variant Runs."""
    path = EXAMPLES_DIR / filename
    assert path.exists(), f"{path} missing — run scripts/migrate_config.py on the old examples"
    project = load_project(path)
    assert len(project.variants) == 1
    variant = project.variants[0]
    assert len(variant.sources) == source_count

    library = load_preset_library(PRESETS_DIR)
    result = run_variant(project, variant, library)
    assert isinstance(result, Result)
    assert result.variant_name == variant.name
    assert result.spl_db.shape == (len(result.ys), len(result.xs))
    assert result.drive_power_w > 0.0  # calibration solved a real drive power
    assert result.metrics["avg_db"] == pytest.approx(85.0, abs=0.5)  # calibrate_avg_db 85
    assert result.metrics["n_points"] > 0
    assert len(result.source_stats) == source_count
