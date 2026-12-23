"""UI tests for band sweeps (ticket 10) via nicegui.testing.User.

Drives the real page (coverage_app.main.ProjectPage) in NiceGUI's user
simulation: setting Frequency bands switches the Run into band mode, the Run
card's band selector switches the displayed per-band Result (heatmap +
metrics + Receiver table) without a re-Run, headroom displays as n/a in band
mode, a weighting change alters the displayed per-band values (the ticket-05
note, completed here), and Simulate on a saved band Project writes one run
record per band.

End-to-end workflow tests are marked @pytest.mark.integration per AGENTS.md.
All disk assertions use tmp_path. Shared user-simulation drives live in
helpers.py.
"""

from collections.abc import AsyncGenerator
from pathlib import Path

import numpy as np
import pytest
from helpers import (  # noqa: F401  (anyio_backend is a pytest fixture)
    anyio_backend,
    find_one,
    open_new_project_with_source,
    save_project_as,
    select_option,
    set_value,
    wait_until,
    write_seed_model,
)
from nicegui.testing.user import User
from nicegui.testing.user_simulation import user_simulation

import engine
from coverage_app.main import ProjectPage, band_index_for_frequency
from coverage_app.records import list_run_records
from coverage_app.run import Result


@pytest.fixture
async def page(tmp_path: Path) -> AsyncGenerator[tuple[ProjectPage, User]]:
    presets = tmp_path / "presets"
    presets.mkdir()
    write_seed_model(presets)
    project_page = ProjectPage(presets)
    async with user_simulation(root=project_page.build) as user:
        yield project_page, user


async def set_bands(user: User, page: ProjectPage, text: str, first_hz: float | None) -> None:
    """Set the Frequency bands form input and wait for the Run at first_hz
    (None = broadband)."""
    result_before = page.result
    set_value(user.find("Frequency bands"), text)
    await wait_until(
        lambda: (
            page.result is not None
            and page.result is not result_before
            and page.result.freq_hz == first_hz
        )
    )


# ---------------------------------------------------------------------------
# band_index_for_frequency (review fix 3): selection kept by frequency
# ---------------------------------------------------------------------------


def _stub_band(freq_hz: float) -> Result:
    """A minimal per-band Result for band_index_for_frequency unit tests."""
    return Result(
        variant_name="V",
        xs=np.array([0.0]),
        ys=np.array([0.0]),
        spl_db=np.zeros((1, 1)),
        metrics={},
        source_stats=[],
        receivers=[],
        cap_check=None,
        summation="incoherent",
        drive_power_w=1.0,
        target_spl_db=85.0,
        freq_hz=freq_hz,
    )


def test_band_index_for_frequency_exact_match_and_no_selection() -> None:
    bands = [_stub_band(f) for f in (63.0, 125.0, 250.0)]
    assert band_index_for_frequency(bands, 125.0) == 1
    assert band_index_for_frequency(bands, None) == 0  # no prior selection: first band


def test_band_index_for_frequency_fallback_is_nearest() -> None:
    """Judgment call (flagged in main.py): a disappeared frequency falls back
    to the nearest band by absolute difference, ties toward the lower one."""
    bands = [_stub_band(f) for f in (63.0, 125.0, 250.0)]
    assert band_index_for_frequency(bands, 100.0) == 1  # |100-125| < |100-63|
    assert band_index_for_frequency(bands, 200.0) == 2
    assert band_index_for_frequency(bands, 94.0) == 0  # tie 63/125 -> lower (63)


# ---------------------------------------------------------------------------
# Band selector (judgment call (c): dense select on the Run card)
# ---------------------------------------------------------------------------


@pytest.mark.anyio
@pytest.mark.integration
async def test_band_selector_switches_heatmap_and_metrics_without_a_rerun(
    page: tuple[ProjectPage, User],
) -> None:
    project_page, user = page
    await open_new_project_with_source(user, project_page)
    await set_bands(user, project_page, "63, 125, 250", 63.0)

    # the selector appears with one option per band; band 0 is displayed
    selector = find_one(user, "run-band-select")
    assert list(selector.options) == [0, 1, 2]
    result = project_page.result
    assert result is not None and result.freq_hz == 63.0
    await user.should_see("band 63 Hz")
    figure = find_one(user, "run-heatmap").figure
    assert figure["data"][0]["z"] == result.spl_db.tolist()
    assert find_one(user, "run-metric-avg_db").text == f"{result.metrics['avg_db']:.1f}"

    # switching bands is display-only: same per-band Results, no re-Run
    bands_before = project_page._band_results  # pylint: disable=protected-access
    assert bands_before is not None and len(bands_before) == 3
    select_option(user, "run-band-select", 1)
    await wait_until(
        lambda: project_page.result is not None and project_page.result.freq_hz == 125.0
    )
    assert project_page._band_results is bands_before  # pylint: disable=protected-access
    result = project_page.result
    assert result is bands_before[1]
    await user.should_see("band 125 Hz")
    figure = find_one(user, "run-heatmap").figure
    assert figure["data"][0]["z"] == result.spl_db.tolist()
    assert find_one(user, "run-metric-avg_db").text == f"{result.metrics['avg_db']:.1f}"
    # the heatmap title names the band
    assert "125 Hz band" in figure["layout"]["title"]["text"]

    # and back to band 0
    select_option(user, "run-band-select", 0)
    await wait_until(
        lambda: project_page.result is not None and project_page.result.freq_hz == 63.0
    )
    assert project_page.result is bands_before[0]


@pytest.mark.anyio
@pytest.mark.integration
async def test_broadband_variant_shows_no_band_selector(
    page: tuple[ProjectPage, User],
) -> None:
    project_page, user = page
    await open_new_project_with_source(user, project_page)
    await user.should_see(marker="run-heatmap")
    await user.should_not_see(marker="run-band-select")
    result = project_page.result
    assert result is not None and result.freq_hz is None


@pytest.mark.anyio
@pytest.mark.integration
async def test_clearing_bands_returns_to_broadband(page: tuple[ProjectPage, User]) -> None:
    project_page, user = page
    await open_new_project_with_source(user, project_page)
    await set_bands(user, project_page, "63, 125", 63.0)
    await user.should_see(marker="run-band-select")

    await set_bands(user, project_page, "", None)
    result = project_page.result
    assert result is not None and result.freq_hz is None
    await user.should_not_see(marker="run-band-select")


# ---------------------------------------------------------------------------
# Per-band metrics: headroom n/a
# ---------------------------------------------------------------------------


@pytest.mark.anyio
@pytest.mark.integration
async def test_band_mode_shows_headroom_as_not_available(
    page: tuple[ProjectPage, User],
) -> None:
    project_page, user = page
    await open_new_project_with_source(user, project_page)
    await set_bands(user, project_page, "63, 125", 63.0)

    # rated-power figures are n/a per band (rated_power_metrics returns None
    # in band mode) — displayed as n/a, not computed from broadband data
    for key in (
        "headroom_at_worst_seat_db",
        "min_db_at_rated_power",
        "coverage_at_rated_power_pct",
    ):
        assert find_one(user, f"run-metric-{key}").text == "n/a"
    # the other catalog metrics still show numbers
    result = project_page.result
    assert result is not None
    assert find_one(user, "run-metric-avg_db").text == f"{result.metrics['avg_db']:.1f}"
    assert find_one(user, "run-metric-std_db").text == f"{result.metrics['std_db']:.2f}"


# ---------------------------------------------------------------------------
# Per-band Receiver table
# ---------------------------------------------------------------------------


@pytest.mark.anyio
@pytest.mark.integration
async def test_receiver_table_follows_the_selected_band(
    page: tuple[ProjectPage, User],
) -> None:
    project_page, user = page
    await open_new_project_with_source(user, project_page)
    user.find("Add Receiver").click()
    await wait_until(
        lambda: project_page.result is not None and len(project_page.result.receivers) == 1
    )
    set_value(user.find(marker="form-receiver-x-0"), 12.0)
    set_value(user.find(marker="form-receiver-y-0"), 8.0)
    await set_bands(user, project_page, "63, 4000", 63.0)

    bands = project_page._band_results  # pylint: disable=protected-access
    assert bands is not None and len(bands) == 2
    low_spl, high_spl = (band.receivers[0].spl_db for band in bands)
    assert low_spl != high_spl

    # band 0 displayed: the table shows band 0's Receiver SPL
    assert find_one(user, "run-receiver-spl-0").text == f"{low_spl:.1f}"
    select_option(user, "run-band-select", 1)
    await wait_until(
        lambda: project_page.result is not None and project_page.result.freq_hz == 4000.0
    )
    assert find_one(user, "run-receiver-spl-0").text == f"{high_spl:.1f}"

    # a limit between the two bands' values passes in one band, fails in the other
    set_value(user.find(marker="form-receiver-limit-0"), (low_spl + high_spl) / 2.0)

    def limit_set() -> bool:
        result = project_page.result
        return (
            result is not None and bool(result.receivers) and result.receivers[0].limit is not None
        )

    await wait_until(limit_set)
    bands = project_page._band_results  # pylint: disable=protected-access
    assert bands is not None
    louder = 0 if low_spl > high_spl else 1
    # the re-Run kept the selected band (index 1); check both bands' checks
    assert bands[louder].receivers[0].limit is not None
    assert bands[louder].receivers[0].limit.passed is False  # type: ignore[union-attr]
    assert bands[1 - louder].receivers[0].limit is not None
    assert bands[1 - louder].receivers[0].limit.passed is True  # type: ignore[union-attr]
    # the displayed band's row shows its own pass/FAIL
    displayed = project_page.result
    assert displayed is not None
    expected = (
        "FAIL"
        if displayed.receivers[0].limit and not displayed.receivers[0].limit.passed
        else "pass"
    )
    assert find_one(user, "run-receiver-status-0").text == expected


# ---------------------------------------------------------------------------
# Weighting value differences in band mode (ticket-05 note)
# ---------------------------------------------------------------------------


@pytest.mark.anyio
@pytest.mark.integration
async def test_weighting_change_alters_displayed_per_band_values(
    page: tuple[ProjectPage, User],
) -> None:
    project_page, user = page
    await open_new_project_with_source(user, project_page)
    await set_bands(user, project_page, "63, 1000", 63.0)

    unweighted = project_page.result
    assert unweighted is not None and unweighted.freq_hz == 63.0
    avg_before = find_one(user, "run-metric-avg_db").text

    # A-weighting is a Run input: a fresh band Run, displayed band kept
    select_option(user, "settings-weighting", "A")
    await wait_until(
        lambda: project_page.result is not None and project_page.result is not unweighted
    )
    weighted = project_page.result
    assert weighted is not None and weighted.freq_hz == 63.0  # band selection preserved
    avg_after = find_one(user, "run-metric-avg_db").text
    assert avg_after == f"{weighted.metrics['avg_db']:.1f}"
    # at 63 Hz A-weighting is about -26 dB (verified empirically): the
    # displayed per-band values genuinely change, unlike broadband mode
    assert abs(weighted.metrics["avg_db"] - unweighted.metrics["avg_db"]) > 20.0
    assert avg_after != avg_before
    assert weighted.metrics["avg_db"] - unweighted.metrics["avg_db"] == pytest.approx(
        engine.weighting_db(63.0, "A"), abs=1e-6
    )


# ---------------------------------------------------------------------------
# Simulate on a band Variant writes one run record per band
# ---------------------------------------------------------------------------


@pytest.mark.anyio
@pytest.mark.integration
async def test_simulate_on_band_variant_writes_one_record_per_band(
    page: tuple[ProjectPage, User], tmp_path: Path
) -> None:
    project_page, user = page
    await open_new_project_with_source(user, project_page)
    await set_bands(user, project_page, "63, 125", 63.0)
    path = await save_project_as(user, tmp_path)

    user.find(marker="run-simulate").click()
    await wait_until(lambda: len(list_run_records(path)) == 2)
    records = list_run_records(path)
    assert [record.freq_hz for record in records] == [63.0, 125.0]
    assert any("one per frequency band" in m for m in user.notify.messages)

    # the Run card lists both band records with their frequencies
    await user.should_see("63 Hz band")
    await user.should_see("125 Hz band")
    # per-band records show n/a for the rated-power catalog metrics
    assert find_one(user, "run-record-metric-headroom_at_worst_seat_db-0").text.endswith("n/a")


# ---------------------------------------------------------------------------
# Review fixes: failure paths and selection stability
# ---------------------------------------------------------------------------


@pytest.mark.anyio
@pytest.mark.integration
async def test_failed_band_to_broadband_switch_keeps_previous_band_results_stale(
    page: tuple[ProjectPage, User],
) -> None:
    """Spec 12 item 8 regression (review fix 1): a failed band->broadband
    switch must keep the previous per-band Results, ALL stale-marked — the
    Run state is only reassigned on success, so the failed switch cannot
    discard all bands but the displayed one."""
    project_page, user = page
    await open_new_project_with_source(user, project_page)
    await set_bands(user, project_page, "63, 125", 63.0)

    # coherent summation is valid in band mode: a fresh, unstale band Run
    result_before = project_page.result
    select_option(user, "settings-summation", "coherent")
    await wait_until(
        lambda: project_page.result is not None and project_page.result is not result_before
    )
    bands_before = project_page._band_results  # pylint: disable=protected-access
    displayed_before = project_page.result
    assert bands_before is not None and len(bands_before) == 2
    assert displayed_before is not None and not displayed_before.stale

    # clearing the bands makes the Run broadband — and coherent-without-bands
    # is refused, so the switch FAILS. The previous per-band Results must be
    # kept, all stale-marked (review fix 1; the old code nulled _band_results
    # before the Run raised and kept only the displayed band).
    set_value(user.find("Frequency bands"), "")
    await wait_until(
        lambda: any("Run failed" in m and "coherent" in m for m in user.notify.messages)
    )
    assert project_page._band_results is bands_before  # pylint: disable=protected-access
    assert all(band.stale for band in bands_before)
    assert project_page.result is displayed_before
    assert displayed_before.stale
    await user.should_see(marker="run-stale")
    await user.should_see(marker="run-band-select")  # the kept band set still renders
    await user.should_see("Run failed")


@pytest.mark.anyio
@pytest.mark.integration
async def test_band_selection_follows_frequency_when_the_band_list_changes(
    page: tuple[ProjectPage, User],
) -> None:
    """Review fix 3: the band selection is kept by frequency, not list
    position, so editing the band list cannot silently change the displayed
    band."""
    project_page, user = page
    await open_new_project_with_source(user, project_page)
    await set_bands(user, project_page, "63, 125, 250", 63.0)
    select_option(user, "run-band-select", 1)  # 125 Hz
    await wait_until(
        lambda: project_page.result is not None and project_page.result.freq_hz == 125.0
    )

    # insert a band before the selected one: index-based selection would
    # silently switch the display to 63 Hz
    result_before = project_page.result
    set_value(user.find("Frequency bands"), "31.5, 63, 125, 250")
    await wait_until(
        lambda: project_page.result is not None and project_page.result is not result_before
    )
    result = project_page.result
    assert result is not None and result.freq_hz == 125.0
    assert find_one(user, "run-band-select").value == 2  # 125 Hz at its new position

    # remove the selected frequency: fallback to the nearest band (flagged
    # judgment call) — |125-63| < |250-125|, so 63 Hz is displayed
    result_before = project_page.result
    set_value(user.find("Frequency bands"), "63, 250")
    await wait_until(
        lambda: project_page.result is not None and project_page.result is not result_before
    )
    result = project_page.result
    assert result is not None and result.freq_hz == 63.0
