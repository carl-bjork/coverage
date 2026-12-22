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

import pytest
from nicegui.testing.user import User
from nicegui.testing.user_interaction import UserInteraction

from coverage_app.main import ProjectPage
from coverage_app.models import Model, save_model


def write_seed_model(directory: Path, name: str = "TestBox") -> None:
    """Write the seed TestBox Model into a presets directory."""
    save_model(
        Model(
            name=name,
            sensitivity_db=98.0,
            power_w=300.0,
            peak_power_w=1200.0,
            max_spl_continuous_db=122.0,
            max_spl_peak_db=128.0,
            datasheet_max_spl_db=128.0,
            pattern_h_deg=90.0,
            pattern_v_deg=50.0,
            lf_f10_hz=55.0,
            pattern_full_hz=1000.0,
            pattern_omni_hz=125.0,
            band_max_spl_db=None,
        ),
        directory / f"{name}.json",
    )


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


def select_option(user: User, marker: str, option: str) -> None:
    """Choose a ui.select option like the browser does: update:model-value with
    {'value': <option index>, 'label': <label>} (a plain string would be treated
    as a new-value entry, which plain selects reject)."""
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


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"
