"""Shared helpers for the coverage_app test modules (review fix, ticket 06 follow-up).

The NiceGUI user-simulation drives (set_value, find_one, canvas_mouse,
select_option), the polling wait_until, the seed Model writer, the
disk-tree snapshot, the new-Project-with-Source workflow starter and the
anyio backend fixture were duplicated across test modules (and
test_metrics_ui.py imported them cross-file from test_run_ui). They live
here once; each test module imports what it uses:

    from helpers import find_one, set_value, wait_until

Importing the anyio_backend fixture into a test module registers it there
(pytest collects fixtures from the module namespace); the import carries a
noqa because the fixture is used by pytest, not by module code.
"""

import asyncio
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from nicegui.testing.user import User
from nicegui.testing.user_interaction import UserInteraction

from coverage_app.main import ProjectPage
from coverage_app.models import default_model, save_model
from coverage_app.project import Project, Variant
from coverage_app.run import Result


def write_seed_model(directory: Path, name: str = "TestBox") -> None:
    """Write a seed Model into a presets directory (values: models.default_model)."""
    save_model(default_model(name), directory / f"{name}.json")


def find_one(user: User, marker: str) -> Any:
    """The single element carrying the marker (asserts uniqueness)."""
    elements = list(user.find(marker=marker).elements)
    assert len(elements) == 1, (
        f"expected exactly one element marked {marker!r}, got {len(elements)}"
    )
    return elements[0]


def set_value(interaction: UserInteraction, value: Any) -> None:
    """Set a value element's value through its browser event (exactly one element expected)."""
    elements = list(interaction.elements)
    assert len(elements) == 1, f"expected exactly one element, got {len(elements)}"
    element = elements[0]
    interaction.trigger(f"update:{element.VALUE_PROP}", value)


def canvas_mouse(user: User, event_type: str, px: float, py: float, buttons: int = 0) -> None:
    """Send a mouse event to the canvas, like the browser would (image pixels)."""
    user.find(marker="fp-canvas").trigger(
        "mouse",
        {
            "mouse_event_type": event_type,
            "image_x": px,
            "image_y": py,
            "button": 0,
            "buttons": buttons,
        },
    )


def select_option(user: User, marker: str, option: Any) -> None:
    """Choose a ui.select option like the browser does: update:model-value with
    {'value': <option index>, 'label': <label>} (a plain string would be treated
    as a new-value entry, which plain selects reject). ``option`` is the
    options-dict KEY (the model value; int keys work too, e.g. the Run card's
    band selector)."""
    select = find_one(user, marker)  # Any: the ui.select element
    index = list(select.options).index(option)  # dict options keep their key order
    user.find(marker=marker).trigger(
        f"update:{select.VALUE_PROP}", {"value": index, "label": option}
    )


async def wait_until(predicate: Callable[[], bool], timeout: float = 5.0) -> None:
    """Poll until the predicate holds (lets scheduled re-Run tasks execute)."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while not predicate():
        if loop.time() > deadline:
            raise AssertionError("condition not met within timeout")
        await asyncio.sleep(0.02)


def snapshot_tree(root: Path) -> list[str]:
    """Sorted relative paths of everything under root (disk-write assertions)."""
    return sorted(str(p.relative_to(root)) for p in root.rglob("*"))


async def open_new_project_with_source(user: User, page: ProjectPage) -> None:
    """New Project + one Source (default position inside the Venue) + first auto re-Run."""
    await user.open("/")
    user.find("New Project").click()
    await user.should_see("Floor-plan editor")
    user.find("Add Source").click()
    await wait_until(lambda: page.result is not None)


async def save_project_as(user: User, directory: Path, name: str = "hall.json") -> Path:
    """Save through the Save As dialog, like the browser would (shared by the
    run-record and band UI tests; originates from test_main.py's round-trip)."""
    user.find(marker="toolbar-save").click()
    await user.should_see("Save Project As")
    set_value(user.find(marker="file-dialog-path"), str(directory))
    user.find(marker="file-dialog-go").click()
    set_value(user.find(marker="file-dialog-name"), name)
    user.find(marker="file-dialog-confirm").click()
    path = directory / name
    assert path.exists(), "project file was not written"
    return path


def engine_run_config(project: Project, variant: Variant) -> dict[str, Any]:
    """The engine.run()/run_bands() config equivalent to the adapter's mapping.

    Shared by the Run-adapter parity tests: for a rectangular Venue rooted at
    the origin (new_project()'s Venue) the adapter's Result must reproduce the
    engine's metrics exactly, because the adapter composes the engine's
    lower-level functions rather than re-implementing them (test_run.py
    broadband vs engine.run(); test_bands.py band mode vs engine.run_bands(),
    which sets frequency_hz per band itself — the config carries none).
    """
    venue = project.venue
    xs = [p.x for p in venue.polygon]
    ys = [p.y for p in venue.polygon]
    settings = variant.settings
    return {
        "room": {
            "length": max(xs) - min(xs),
            "width": max(ys) - min(ys),
            "height": venue.height_m,
        },
        "listener_height": venue.ear_height_m,
        "grid_step": settings.grid_step_m,
        "target_spl_db": settings.target_spl_db,
        "weighting": settings.weighting,
        "summation": settings.summation,
        "amp_power_w": settings.power_w,
        "air_absorption_db_per_m": settings.air_absorption_db_per_m,
        "audience_area": {
            "x": [
                min(p.x for p in project.audience.polygon),
                max(p.x for p in project.audience.polygon),
            ],
            "y": [
                min(p.y for p in project.audience.polygon),
                max(p.y for p in project.audience.polygon),
            ],
        },
        "speakers": [
            {
                "name": s.name,
                "model": s.model,
                "position": [s.position.x, s.position.y, s.position.z],
                "yaw_deg": s.aim.yaw_deg,
                "pitch_deg": s.aim.pitch_deg,
            }
            for s in variant.sources
        ],
    }


METRIC_KEYS = (
    "min_db",
    "max_db",
    "avg_db",
    "mean_of_db",
    "uniformity_db",
    "std_db",
    "within_pm3db_pct",
    "within_pm6db_pct",
    "coverage_pct",
    "n_points",
    "grid_points",
    # WI-09 / spec-08 decision keys, composed by engine.run() exactly like the adapter
    "power_for_worst_seat_target_w",
    "min_db_at_rated_power",
    "coverage_at_rated_power_pct",
    "headroom_at_worst_seat_db",
)
"""The full Metric key set of a Result (engine.run()'s summary dict shape).

Shared by the Run-adapter parity tests (test_run.py broadband, test_bands.py
per band). Values may be None in band mode (the rated-power keys, ticket 10).
"""

SOURCE_STAT_KEYS = (
    "pitch_deg",
    "driven_spl_1m_db",
    "max_spl_1m_db",
    "headroom_db",
    "spl_min_audience_db",
    "spl_max_audience_db",
    "max_spl_at_farthest_point_db",
)
"""Per-Source stat keys (GLOSSARY vocabulary; mirrors engine.per_speaker_stats(),
which keeps its pre-glossary name under the engine.py exception). Values may
be None in band mode (headroom fields, ticket 10)."""


def make_stub_result(
    variant_name: str = "V",
    *,
    xs: list[float] | None = None,
    ys: list[float] | None = None,
    spl_db: list[list[float]] | None = None,
    metrics: dict[str, Any] | None = None,
    target_spl_db: float = 85.0,
    freq_hz: float | None = None,
) -> Result:
    """A minimal in-memory Result for compare-logic tests (no engine Run).

    Defaults: a 2x2 grid at 80..83 dB; ``metrics`` always carries the two keys
    the small-multiple title reads (coverage_pct, avg_db) plus any overrides.
    Shared by the compare unit tests and the compare UI tests that monkeypatch
    the Run adapters with crafted Metric values.
    """
    return Result(
        variant_name=variant_name,
        xs=np.array(xs if xs is not None else [0.0, 1.0]),
        ys=np.array(ys if ys is not None else [0.0, 1.0]),
        spl_db=np.array(spl_db if spl_db is not None else [[80.0, 81.0], [82.0, 83.0]]),
        metrics={"coverage_pct": 50.0, "avg_db": 82.0, **(metrics or {})},
        source_stats=[],
        receivers=[],
        cap_check=None,
        summation="incoherent",
        drive_power_w=1.0,
        target_spl_db=target_spl_db,
        freq_hz=freq_hz,
    )


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"
