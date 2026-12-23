"""UI tests for the Compare tab (ticket 12, spec 13) via nicegui.testing.User.

Drives the real page (coverage_app.main.ProjectPage) in NiceGUI's user
simulation: the Compare tab renders next to the Editor tab, the Variant
checkboxes select which Variants compare, the Compare button runs all selected
Variants sequentially as one action with the "Simulating…" flash, the table
shows the 8 Audience Metrics with the best value per row highlighted, the A−B
difference map renders for a selected pair on a 0-centered diverging scale,
and band Variants compare per Band through one shared band selector.

End-to-end workflow tests are marked @pytest.mark.integration per AGENTS.md.
All disk assertions use tmp_path. Shared user-simulation drives live in
helpers.py.
"""

import copy
from collections.abc import AsyncGenerator
from pathlib import Path

import numpy as np
import pytest
from helpers import (  # noqa: F401  (anyio_backend is a pytest fixture)
    anyio_backend,
    find_one,
    make_stub_result,
    open_new_project_with_source,
    select_option,
    set_value,
    snapshot_tree,
    wait_until,
    write_seed_model,
)
from nicegui.testing.user import User
from nicegui.testing.user_simulation import user_simulation

import coverage_app.compare as compare_module
from coverage_app.compare import COMPARE_METRICS, best_value_index
from coverage_app.main import ProjectPage
from coverage_app.models import PresetLibrary
from coverage_app.project import Project, Variant
from coverage_app.run import Result


@pytest.fixture
async def page(tmp_path: Path) -> AsyncGenerator[tuple[ProjectPage, User]]:
    presets = tmp_path / "presets"
    presets.mkdir()
    write_seed_model(presets)
    project_page = ProjectPage(presets)
    async with user_simulation(root=project_page.build) as user:
        yield project_page, user


async def open_project_with_two_variants(
    user: User, page: ProjectPage, *, second_power_w: float = 250.0
) -> None:
    """New Project + one Source in the first Variant + a second Variant added
    through the UI, then given its own Source and drive power directly on the
    model (the settings forms are not variant-indexed for user simulation;
    compare reads the model at Run time, so this is exactly what a user's
    edits would produce).
    """
    await open_new_project_with_source(user, page)
    user.find("Add Variant").click()
    await user.should_see("Variant 2")
    project = page.project
    assert project is not None and len(project.variants) == 2
    first, second = project.variants
    assert first.sources, "the first Variant needs its Source"
    second.sources.append(copy.deepcopy(first.sources[0]))
    second.settings.power_w = second_power_w


def status_text(user: User) -> str:
    try:
        return find_one(user, "compare-status").text
    except AssertionError:
        return ""


async def wait_for_compared(user: User) -> None:
    await wait_until(lambda: status_text(user).startswith("Compared"))


def diff_map_title(user: User) -> str:
    try:
        figure = find_one(user, "compare-diff-map").figure
    except AssertionError:
        return ""
    return figure["layout"]["title"]["text"]


# ---------------------------------------------------------------------------
# Smoke: tab structure and empty states
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_compare_tab_empty_state_without_project(
    page: tuple[ProjectPage, User],
) -> None:
    _, user = page
    await user.open("/")
    await user.should_see(marker="page-tab-editor")
    await user.should_see(marker="page-tab-compare")
    await user.should_see(marker="compare-empty")
    await user.should_not_see(marker="compare-run")
    # switching to the Compare tab re-renders it from current Project state
    set_value(user.find(marker="page-tabs"), "compare")
    await user.should_see(marker="compare-empty")


@pytest.mark.anyio
@pytest.mark.integration
async def test_compare_tab_lists_variant_checkboxes_and_compare_button(
    page: tuple[ProjectPage, User],
) -> None:
    project_page, user = page
    await open_project_with_two_variants(user, project_page)
    find_one(user, "compare-variant-0")
    find_one(user, "compare-variant-1")
    find_one(user, "compare-run")
    # nothing run yet: the press-Compare hint, no maps, no table
    await user.should_see(marker="compare-hint")
    await user.should_not_see(marker="compare-map-0")
    await user.should_not_see(marker="compare-table")


# ---------------------------------------------------------------------------
# Checkbox selection and the sequential Compare action
# ---------------------------------------------------------------------------


@pytest.mark.anyio
@pytest.mark.integration
async def test_unchecked_variants_are_not_compared(
    page: tuple[ProjectPage, User],
) -> None:
    project_page, user = page
    await open_project_with_two_variants(user, project_page)
    user.find(marker="compare-variant-1").click()  # uncheck Variant 2
    await user.should_not_see(marker="compare-no-selection")  # one is still selected
    user.find(marker="compare-run").click()
    await wait_for_compared(user)

    # only the checked Variant was run and is displayed
    assert status_text(user) == "Compared 1 Variant sequentially"
    find_one(user, "compare-map-0")
    await user.should_not_see(marker="compare-map-1")
    # a single displayed Variant: table without best highlight, no pair map
    await user.should_see(marker="compare-table")
    await user.should_not_see(marker="compare-best-avg_db")
    await user.should_see("Run at least two Variants")


@pytest.mark.anyio
@pytest.mark.integration
async def test_compare_with_no_variant_selected_notifies(
    page: tuple[ProjectPage, User],
) -> None:
    project_page, user = page
    await open_project_with_two_variants(user, project_page)
    user.find(marker="compare-variant-0").click()
    user.find(marker="compare-variant-1").click()
    await user.should_see(marker="compare-no-selection")
    user.find(marker="compare-run").click()
    await wait_until(lambda: any("Select at least one Variant" in m for m in user.notify.messages))
    await user.should_not_see(marker="compare-map-0")


@pytest.mark.anyio
@pytest.mark.integration
async def test_compare_button_runs_selected_variants_sequentially_with_flash(
    page: tuple[ProjectPage, User], monkeypatch: pytest.MonkeyPatch
) -> None:
    project_page, user = page
    await open_project_with_two_variants(user, project_page)
    calls: list[tuple[str, str]] = []
    real_run_variant = compare_module.run_variant

    def spy(project: Project, variant: Variant, library: PresetLibrary) -> Result:
        # spec 13: EACH sequential Run gets its own flash — the status label
        # names the Variant being run and updates per iteration (review fix)
        calls.append((variant.name, find_one(user, "compare-status").text))
        return real_run_variant(project, variant, library)

    monkeypatch.setattr(compare_module, "run_variant", spy)

    user.find(marker="compare-run").click()
    await wait_until(lambda: len(calls) == 2)
    await wait_for_compared(user)
    # one action, both selected Variants, in Project order, each with its own
    # flash naming the Variant being run
    assert calls == [
        ("Variant A", "Simulating… Variant A (1/2)"),
        ("Variant 2", "Simulating… Variant 2 (2/2)"),
    ]
    assert status_text(user) == "Compared 2 Variants sequentially"


# ---------------------------------------------------------------------------
# Small multiples, table, difference map (real Runs)
# ---------------------------------------------------------------------------


@pytest.mark.anyio
@pytest.mark.integration
async def test_compare_renders_small_multiples_table_and_difference_map(
    page: tuple[ProjectPage, User],
) -> None:
    project_page, user = page
    await open_project_with_two_variants(user, project_page)
    user.find(marker="compare-run").click()
    await wait_for_compared(user)

    # small multiples on the SHARED color scale (judgment call (a): union of
    # the displayed Variants' configured color ranges — both default 65..100)
    map0 = find_one(user, "compare-map-0").figure["data"][0]
    map1 = find_one(user, "compare-map-1").figure["data"][0]
    assert (map0["zmin"], map0["zmax"]) == (65.0, 100.0)
    assert (map1["zmin"], map1["zmax"]) == (65.0, 100.0)
    assert map0["z"] != map1["z"]  # different drive power -> different maps

    # the table shows exactly the 8 Audience Metrics as rows, one best cell each
    for metric in COMPARE_METRICS:
        await user.should_see(marker=f"compare-row-{metric.key}")
        await user.should_see(marker=f"compare-best-{metric.key}")

    # the highlighted column matches best_value_index over the actual Results
    entries = {
        id(v): results
        for v, results in project_page._compare._results  # pylint: disable=protected-access
    }
    project = project_page.project
    assert project is not None
    displayed = [entries[id(v)][0] for v in project.variants]
    for metric in COMPARE_METRICS:
        values = [r.metrics.get(metric.key) for r in displayed]
        targets = [r.target_spl_db for r in displayed]
        best = best_value_index(values, metric.direction, targets)
        assert best is not None
        cell = find_one(user, f"compare-best-{metric.key}")
        assert f"compare-cell-{metric.key}-{best}" in cell._markers  # pylint: disable=protected-access

    # difference map: A−B of the two displayed maps, 0-centered diverging scale
    diff = find_one(user, "compare-diff-map").figure["data"][0]
    assert diff["z"] == (np.array(map0["z"]) - np.array(map1["z"])).tolist()
    assert diff["zmid"] == 0.0
    assert diff["zmin"] == -diff["zmax"]
    assert diff["zmax"] > 0.0


@pytest.mark.anyio
@pytest.mark.integration
async def test_table_highlights_the_best_value_per_proposed_direction(
    page: tuple[ProjectPage, User], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Crafted Metric values pin every proposed best-value direction (judgment
    call (c)) end-to-end through the table rendering."""
    project_page, user = page
    await open_project_with_two_variants(user, project_page)
    metrics_a = {
        "power_for_worst_seat_target_w": 100.0,
        "coverage_at_rated_power_pct": 90.0,
        "min_db_at_rated_power": 70.0,
        "headroom_at_worst_seat_db": 5.0,
        "std_db": 4.0,
        "within_pm3db_pct": 50.0,
        "within_pm6db_pct": 95.0,
        "avg_db": 84.0,
    }
    metrics_b = {
        "power_for_worst_seat_target_w": 50.0,  # low wins -> column 1
        "coverage_at_rated_power_pct": 80.0,  # high wins -> column 0
        "min_db_at_rated_power": 75.0,  # high -> column 1
        "headroom_at_worst_seat_db": -3.0,  # high -> column 0
        "std_db": 2.0,  # low -> column 1
        "within_pm3db_pct": 60.0,  # high -> column 1
        "within_pm6db_pct": 90.0,  # high -> column 0
        "avg_db": 90.0,  # target 85: |84-85| < |90-85| -> column 0
    }

    def fake_run(project: Project, variant: Variant, library: PresetLibrary) -> Result:
        metrics = metrics_a if variant.name == "Variant A" else metrics_b
        return make_stub_result(variant.name, metrics=metrics, target_spl_db=85.0)

    monkeypatch.setattr(compare_module, "run_variant", fake_run)
    user.find(marker="compare-run").click()
    await wait_for_compared(user)

    expected_best_column = {
        "power_for_worst_seat_target_w": 1,
        "coverage_at_rated_power_pct": 0,
        "min_db_at_rated_power": 1,
        "headroom_at_worst_seat_db": 0,
        "std_db": 1,
        "within_pm3db_pct": 1,
        "within_pm6db_pct": 0,
        "avg_db": 0,
    }
    for key, column in expected_best_column.items():
        best = find_one(user, f"compare-best-{key}")
        assert f"compare-cell-{key}-{column}" in best._markers  # pylint: disable=protected-access
        other = find_one(user, f"compare-cell-{key}-{1 - column}")
        assert f"compare-best-{key}" not in other._markers  # pylint: disable=protected-access


# ---------------------------------------------------------------------------
# Difference map pair selector and grid mismatch
# ---------------------------------------------------------------------------


@pytest.mark.anyio
@pytest.mark.integration
async def test_difference_map_pair_selector(page: tuple[ProjectPage, User]) -> None:
    project_page, user = page
    await open_project_with_two_variants(user, project_page)
    user.find(marker="compare-run").click()
    await wait_for_compared(user)

    # default pair: the first two displayed Variants, A−B in that order
    assert diff_map_title(user).startswith("Variant A − Variant 2")

    # picking the same Variant for both sides shows a caption instead of a map
    select_option(user, "compare-pair-a", "Variant 2")
    await wait_until(lambda: diff_map_title(user) == "")
    await user.should_see("Pick two different Variants")

    # a valid pair renders again, in the selected order
    select_option(user, "compare-pair-b", "Variant A")
    await wait_until(lambda: diff_map_title(user).startswith("Variant 2 − Variant A"))


@pytest.mark.anyio
@pytest.mark.integration
async def test_difference_map_refuses_different_run_grids(
    page: tuple[ProjectPage, User],
) -> None:
    project_page, user = page
    await open_project_with_two_variants(user, project_page)
    project = project_page.project
    assert project is not None
    project.variants[1].settings.grid_step_m = 1.0  # a different Run grid
    user.find(marker="compare-run").click()
    await wait_for_compared(user)

    await user.should_see("same Run grid")
    await user.should_not_see(marker="compare-diff-map")
    # small multiples and table still render on their own grids
    find_one(user, "compare-map-0")
    find_one(user, "compare-map-1")
    await user.should_see(marker="compare-table")


# ---------------------------------------------------------------------------
# Band Variants: one shared band selector (judgment call (b))
# ---------------------------------------------------------------------------


@pytest.mark.anyio
@pytest.mark.integration
async def test_band_variant_compares_per_band_with_a_shared_selector(
    page: tuple[ProjectPage, User],
) -> None:
    project_page, user = page
    await open_project_with_two_variants(user, project_page)
    project = project_page.project
    assert project is not None
    project.variants[0].settings.frequency_bands_hz = [63.0, 125.0]  # band mode
    # A-weighting shifts per-band levels (with weighting "none" the engine's
    # per-band maps are identical — same reason test_bands_ui.py uses "A")
    project.variants[0].settings.weighting = "A"

    user.find(marker="compare-run").click()
    await wait_for_compared(user)

    # one shared selector over the union of the selected band Variants' Bands
    selector = find_one(user, "compare-band-select")
    assert list(selector.options) == [63.0, 125.0]
    assert selector.value == 63.0  # no prior selection: the first (lowest) Band

    # the band Variant's small multiple shows the selected Band; the broadband
    # Variant is unaffected by the selector
    title0 = find_one(user, "compare-map-0").figure["layout"]["title"]["text"]
    assert "band 63 Hz" in title0
    title1 = find_one(user, "compare-map-1").figure["layout"]["title"]["text"]
    assert "band" not in title1

    # rated-power Metrics are n/a in band mode
    assert find_one(user, "compare-cell-headroom_at_worst_seat_db-0").text == "n/a"
    assert find_one(user, "compare-cell-coverage_at_rated_power_pct-0").text == "n/a"

    # review fix (cross-frequency guard): the shown Variants are at mixed
    # frequencies (63 Hz band vs broadband), so best-value highlighting is off
    # — the values still display, with a caption
    await user.should_see(marker="compare-table-mixed-freq")
    for metric in COMPARE_METRICS:
        await user.should_not_see(marker=f"compare-best-{metric.key}")
    assert find_one(user, "compare-cell-std_db-0").text != "n/a"
    assert find_one(user, "compare-cell-std_db-1").text != "n/a"

    # review fix (cross-frequency guard): the default pair mixes a per-band
    # map with a broadband map — the difference map refuses it with a caption
    await user.should_see("same frequency")
    await user.should_not_see(marker="compare-diff-map")

    # switching the shared Band re-renders the band Variant's map (display-only)
    z_before = find_one(user, "compare-map-0").figure["data"][0]["z"]
    select_option(user, "compare-band-select", 125.0)
    await wait_until(
        lambda: "band 125 Hz" in find_one(user, "compare-map-0").figure["layout"]["title"]["text"]
    )
    z_after = find_one(user, "compare-map-0").figure["data"][0]["z"]
    assert z_after != z_before


@pytest.mark.anyio
@pytest.mark.integration
async def test_difference_map_refuses_a_pair_at_different_bands(
    page: tuple[ProjectPage, User],
) -> None:
    """Review fix (cross-frequency guard): two band Variants whose shared
    selector resolution lands on DIFFERENT Bands cannot be subtracted."""
    project_page, user = page
    await open_project_with_two_variants(user, project_page)
    project = project_page.project
    assert project is not None
    first, second = project.variants
    first.settings.frequency_bands_hz = [63.0, 125.0]
    first.settings.weighting = "A"
    second.settings.frequency_bands_hz = [250.0, 500.0]  # disjoint Bands
    second.settings.weighting = "A"

    user.find(marker="compare-run").click()
    await wait_for_compared(user)

    # the shared selector defaults to the lowest frequency (63 Hz); the first
    # Variant shows it exactly, the second falls back to its nearest Band
    # (250 Hz) — the shared nearest-band semantic (review fix: one owner)
    assert "band 63 Hz" in find_one(user, "compare-map-0").figure["layout"]["title"]["text"]
    assert "band 250 Hz" in find_one(user, "compare-map-1").figure["layout"]["title"]["text"]

    # 63 Hz vs 250 Hz: the difference map refuses the pair with a caption
    await user.should_see("same frequency")
    await user.should_not_see(marker="compare-diff-map")
    # and the table shows no best-value highlighting at mixed frequencies
    await user.should_see(marker="compare-table-mixed-freq")
    await user.should_not_see(marker="compare-best-std_db")


@pytest.mark.anyio
@pytest.mark.integration
async def test_same_frequency_band_pair_renders_map_and_highlighting(
    page: tuple[ProjectPage, User],
) -> None:
    """Positive case for the cross-frequency guards: two band Variants at the
    SAME displayed Band compare normally — difference map renders and the
    table highlights best values (rated-power rows stay n/a for both)."""
    project_page, user = page
    await open_project_with_two_variants(user, project_page)
    project = project_page.project
    assert project is not None
    for variant in project.variants:
        variant.settings.frequency_bands_hz = [63.0, 125.0]
        variant.settings.weighting = "A"

    user.find(marker="compare-run").click()
    await wait_for_compared(user)

    # both Variants display the same Band (63 Hz, the selector default)
    assert "band 63 Hz" in find_one(user, "compare-map-0").figure["layout"]["title"]["text"]
    assert "band 63 Hz" in find_one(user, "compare-map-1").figure["layout"]["title"]["text"]

    # same frequency, same grid: the A−B map renders, 0-centered
    diff = find_one(user, "compare-diff-map").figure["data"][0]
    assert diff["zmid"] == 0.0
    assert diff["zmin"] == -diff["zmax"]

    # uniform frequency: best-value highlighting is on for rows with values…
    await user.should_not_see(marker="compare-table-mixed-freq")
    await user.should_see(marker="compare-best-std_db")
    # …and off for the rated-power rows, which are n/a for BOTH band Variants
    assert find_one(user, "compare-cell-headroom_at_worst_seat_db-0").text == "n/a"
    assert find_one(user, "compare-cell-headroom_at_worst_seat_db-1").text == "n/a"
    await user.should_not_see(marker="compare-best-headroom_at_worst_seat_db")


# ---------------------------------------------------------------------------
# Staleness and disk behavior (judgment calls (d)/(e))
# ---------------------------------------------------------------------------


@pytest.mark.anyio
@pytest.mark.integration
async def test_project_edit_marks_compare_results_stale_until_recompare(
    page: tuple[ProjectPage, User],
) -> None:
    project_page, user = page
    await open_project_with_two_variants(user, project_page)
    user.find(marker="compare-run").click()
    await wait_for_compared(user)
    await user.should_not_see(marker="compare-stale")

    # a Run-input edit (Venue ear height — a single, uniquely findable input)
    set_value(user.find("Ear height"), 1.5)

    def stale_shown() -> bool:
        try:
            find_one(user, "compare-stale")
            return True
        except AssertionError:
            return False

    await wait_until(stale_shown)
    # pressing Compare again refreshes and clears the stale state
    user.find(marker="compare-run").click()
    await wait_until(lambda: status_text(user).startswith("Compared") and not stale_shown())


@pytest.mark.anyio
@pytest.mark.integration
async def test_compare_on_an_unsaved_project_writes_nothing_to_disk(
    page: tuple[ProjectPage, User], tmp_path: Path
) -> None:
    project_page, user = page
    await open_project_with_two_variants(user, project_page)
    assert project_page._path is None  # pylint: disable=protected-access

    user.find(marker="compare-run").click()
    await wait_for_compared(user)
    find_one(user, "compare-map-0")

    # Compare Runs are ephemeral (user ruling): no run records, no
    # results/ directory — nothing but the seed Model on disk
    assert not (tmp_path / "results").exists()
    assert snapshot_tree(tmp_path) == ["presets", "presets/TestBox.json"]
