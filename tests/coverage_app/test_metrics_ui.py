"""UI tests for the metric catalog + Receivers (ticket 05).

Drives the real page (coverage_app.main.ProjectPage) in NiceGUI's user
simulation: the 8 Audience metrics of spec ticket 08 displayed for the
current Result, the Receiver table (SPL, limit, pass/fail + margin), the
Audience-level max-SPL cap check row, metric updates on re-simulation, and
that a weighting change (a Run input) triggers a fresh Run.

End-to-end workflow tests are marked @pytest.mark.integration per AGENTS.md.
"""

import asyncio
from collections.abc import AsyncGenerator, Callable
from pathlib import Path

import pytest
from nicegui.testing.user import User
from nicegui.testing.user_simulation import user_simulation
from test_run_ui import (
    _write_seed_model,
    find_one,
    open_new_project_with_source,
    select_option,
    set_value,
    wait_until,
)

from coverage_app.main import ProjectPage

AUDIENCE_METRIC_KEYS = (
    "power_for_worst_seat_target_w",
    "coverage_at_rated_power_pct",
    "min_db_at_rated_power",
    "headroom_at_worst_seat_db",
    "std_db",
    "within_pm3db_pct",
    "within_pm6db_pct",
    "avg_db",
)


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
async def page(tmp_path: Path) -> AsyncGenerator[tuple[ProjectPage, User]]:
    presets = tmp_path / "presets"
    presets.mkdir()
    _write_seed_model(presets)
    project_page = ProjectPage(presets)
    async with user_simulation(root=project_page.build) as user:
        yield project_page, user


# ---------------------------------------------------------------------------
# Audience metrics display
# ---------------------------------------------------------------------------


@pytest.mark.anyio
@pytest.mark.integration
async def test_eight_audience_metrics_are_displayed(page: tuple[ProjectPage, User]) -> None:
    project_page, user = page
    await open_new_project_with_source(user, project_page)
    result = project_page.result
    assert result is not None

    # all 8 spec-08 Audience metrics are rendered, values matching the Result
    for key in AUDIENCE_METRIC_KEYS:
        label = find_one(user, f"run-metric-{key}")
        value = result.metrics[key]
        assert value is not None  # broadband: rated-power figures exist
        assert label.text == f"{value:.1f}" or label.text == f"{value:.2f}"


@pytest.mark.anyio
@pytest.mark.integration
async def test_metrics_update_on_resimulation(page: tuple[ProjectPage, User]) -> None:
    project_page, user = page
    await open_new_project_with_source(user, project_page)
    result_before = project_page.result
    assert result_before is not None
    avg_before = find_one(user, "run-metric-avg_db").text

    # a Run-input edit (drive power) re-simulates and the metrics follow
    set_value(user.find("Drive power"), 250.0)
    await wait_until(
        lambda: (
            project_page.result is not None
            and project_page.result is not result_before
            and project_page.result.drive_power_w == 250.0
        )
    )
    result = project_page.result
    assert result is not None
    avg_after = find_one(user, "run-metric-avg_db").text
    assert avg_after != avg_before
    assert avg_after == f"{result.metrics['avg_db']:.1f}"


def _fresh_result_predicate(page: ProjectPage, previous: object) -> Callable[[], bool]:
    """Predicate for wait_until: the page's Result is a new object."""

    def predicate() -> bool:
        return page.result is not None and page.result is not previous

    return predicate


@pytest.mark.anyio
@pytest.mark.integration
async def test_weighting_change_triggers_a_fresh_run(page: tuple[ProjectPage, User]) -> None:
    """Metrics follow the Run's weighting setting: every change re-simulates.

    CONFLICT SURFACED (ticket-05 review item 4 asked for differing SPL values
    across weightings): in BROADBAND mode that is physically impossible — the
    engine's weighting_db() returns 0 dB when freq_hz is None (no band to
    weight), so none/A/C produce bit-identical SPL values (verified
    empirically against engine.run()) until band sweeps arrive (ticket 10;
    the Run refuses bands today). Per AGENTS.md this is surfaced rather than
    silently chosen. What is pinned here is the wiring at its strongest
    honest extent: each weighting change triggers a fresh Run, the setting is
    stored on the Variant, and the displayed metrics are re-rendered from the
    fresh Result. The weighting value's pass-through into every engine level
    computation is pinned in test_run.py (test_weighting_is_passed_through_
    to_the_engine).
    """
    project_page, user = page
    await open_new_project_with_source(user, project_page)

    for weighting in ("A", "C", "none"):
        result_before = project_page.result
        assert result_before is not None
        select_option(user, "settings-weighting", weighting)
        await wait_until(_fresh_result_predicate(project_page, result_before))
        project = project_page.project
        assert project is not None
        assert project.variants[0].settings.weighting == weighting
        # the displayed metrics are re-rendered from the fresh Result
        result = project_page.result
        assert result is not None
        assert find_one(user, "run-metric-avg_db").text == f"{result.metrics['avg_db']:.1f}"
        assert (
            find_one(user, "run-metric-power_for_worst_seat_target_w").text
            == f"{result.metrics['power_for_worst_seat_target_w']:.1f}"
        )


# ---------------------------------------------------------------------------
# Receiver table
# ---------------------------------------------------------------------------


@pytest.mark.anyio
@pytest.mark.integration
async def test_receiver_name_edit_does_not_resimulate_but_table_follows(
    page: tuple[ProjectPage, User],
) -> None:
    """A Receiver name is not a Run input (ticket 04 precedent, like Source
    names): the edit must not re-simulate, but the Run card's Receiver table
    follows the rename immediately."""
    project_page, user = page
    await open_new_project_with_source(user, project_page)
    user.find("Add Receiver").click()
    await wait_until(
        lambda: project_page.result is not None and len(project_page.result.receivers) == 1
    )
    result_before = project_page.result
    assert result_before is not None
    assert find_one(user, "run-receiver-name-0").text == "Receiver 1"

    set_value(user.find(marker="form-receiver-name-0"), "Neighbor window")

    # let any (wrongly) scheduled re-Run execute, then compare
    await asyncio.sleep(0.25)
    assert project_page.result is result_before  # no re-simulation
    # the table label follows the rename at once
    assert find_one(user, "run-receiver-name-0").text == "Neighbor window"
    project = project_page.project
    assert project is not None
    assert project.receivers[0].name == "Neighbor window"


@pytest.mark.anyio
@pytest.mark.integration
async def test_receiver_table_renders_spl_limit_and_check(page: tuple[ProjectPage, User]) -> None:
    project_page, user = page
    await open_new_project_with_source(user, project_page)

    # no Receivers yet: no table
    await user.should_not_see(marker="run-receiver-0")

    user.find("Add Receiver").click()
    await wait_until(
        lambda: project_page.result is not None and len(project_page.result.receivers) == 1
    )
    await user.should_see(marker="run-receiver-0")
    # default Receiver has no limit: the row shows "no limit"
    await user.should_see("no limit")

    # edit the Receiver through the form: name, position, limit (all Run inputs)
    set_value(user.find(marker="form-receiver-name-0"), "Neighbor window")
    set_value(user.find(marker="form-receiver-x-0"), 12.0)
    set_value(user.find(marker="form-receiver-y-0"), 8.0)
    await wait_until(
        lambda: (
            project_page.result is not None
            and len(project_page.result.receivers) > 0
            and project_page.result.receivers[0].x == 12.0
            and project_page.result.receivers[0].y == 8.0
        )
    )
    result = project_page.result
    assert result is not None
    receiver = result.receivers[0]
    assert receiver.name == "Neighbor window"
    assert find_one(user, "run-receiver-spl-0").text == f"{receiver.spl_db:.1f}"

    # set a limit far above the SPL: pass with a positive margin
    set_value(user.find(marker="form-receiver-limit-0"), receiver.spl_db + 5.0)
    await wait_until(
        lambda: (
            project_page.result is not None
            and len(project_page.result.receivers) > 0
            and project_page.result.receivers[0].limit is not None
        )
    )
    result = project_page.result
    assert result is not None
    check = result.receivers[0].limit
    assert check is not None and check.passed
    assert find_one(user, "run-receiver-status-0").text == "pass"
    assert find_one(user, "run-receiver-margin-0").text == f"{check.margin_db:+.1f}"

    # drop the limit below the SPL: FAIL with a negative margin
    set_value(user.find(marker="form-receiver-limit-0"), receiver.spl_db - 10.0)
    await wait_until(
        lambda: (
            project_page.result is not None
            and len(project_page.result.receivers) > 0
            and project_page.result.receivers[0].limit is not None
            and not project_page.result.receivers[0].limit.passed
        )
    )
    assert find_one(user, "run-receiver-status-0").text == "FAIL"


# ---------------------------------------------------------------------------
# Audience-level max-SPL cap check
# ---------------------------------------------------------------------------


@pytest.mark.anyio
@pytest.mark.integration
async def test_cap_check_row_pass_and_fail(page: tuple[ProjectPage, User]) -> None:
    project_page, user = page
    await open_new_project_with_source(user, project_page)
    result = project_page.result
    assert result is not None

    # no cap set: the row says so
    assert find_one(user, "run-cap-check").text == "Audience max-SPL cap: not set"
    assert result.cap_check is None

    # cap above the Run's max Audience SPL: pass
    max_db = result.metrics["max_db"]
    set_value(user.find(marker="form-audience-cap"), max_db + 3.0)
    await wait_until(
        lambda: project_page.result is not None and project_page.result.cap_check is not None
    )
    cap = project_page.result.cap_check  # type: ignore[union-attr]
    assert cap is not None and cap.passed
    text = find_one(user, "run-cap-check").text
    assert "pass" in text
    assert f"{cap.margin_db:+.1f}" in text

    # cap below the max: FAIL
    set_value(user.find(marker="form-audience-cap"), max_db - 3.0)
    await wait_until(
        lambda: (
            project_page.result is not None
            and project_page.result.cap_check is not None
            and not project_page.result.cap_check.passed
        )
    )
    text = find_one(user, "run-cap-check").text
    assert "FAIL" in text
