"""Unit tests for the Compare tab's pure logic (ticket 12, spec 13).

Covers the shared color scale computation, the best-value highlighting
directions (including None exclusion and tie-breaking), the A−B difference
map math with its grid-mismatch refusal, the 0-centered diverging scale, the
figure builders (shared scale passthrough, exact 0-centering) and the shared
band-selection fallback. The UI workflows live in test_compare_ui.py.
"""

import numpy as np
import pytest
from helpers import make_stub_result

from coverage_app.compare import (
    COMPARE_METRICS,
    active_band_freq,
    best_value_index,
    difference_figure,
    difference_map,
    diverging_half_range,
    shared_color_range,
    small_multiple_figure,
)
from coverage_app.main import ProjectPage
from coverage_app.project import default_variant_settings
from coverage_app.run import band_index_for_freqs

# ---------------------------------------------------------------------------
# Catalog drift guard: the compare table's rows are the editor's 8 Metrics
# ---------------------------------------------------------------------------


def test_compare_metrics_are_the_editors_eight_audience_metrics() -> None:
    """Drift guard (same pattern as test_records_ui.py): the comparison
    table's rows must stay exactly the 8 Audience Metrics of spec ticket 08,
    in catalog order, with the same keys as the Run card's catalog."""
    assert len(COMPARE_METRICS) == 8
    assert [m.key for m in COMPARE_METRICS] == [key for _, key, _ in ProjectPage.AUDIENCE_METRICS]
    assert [m.label for m in COMPARE_METRICS] == [
        label for label, _, _ in ProjectPage.AUDIENCE_METRICS
    ]


# ---------------------------------------------------------------------------
# Shared color scale (judgment call (a): union of configured color ranges)
# ---------------------------------------------------------------------------


def test_shared_color_range_single_variant_is_its_own_range() -> None:
    settings = default_variant_settings()  # 65..100 dB
    assert shared_color_range([settings]) == (65.0, 100.0)


def test_shared_color_range_is_the_union_of_the_variants_ranges() -> None:
    a = default_variant_settings()
    b = default_variant_settings()
    b.color_range_min_db = 70.0
    b.color_range_max_db = 95.0
    c = default_variant_settings()
    c.color_range_min_db = 60.0
    c.color_range_max_db = 105.0
    # min of the minima, max of the maxima — every configured window visible
    assert shared_color_range([a, b, c]) == (60.0, 105.0)
    assert shared_color_range([a, b]) == (65.0, 100.0)


def test_shared_color_range_rejects_an_empty_selection() -> None:
    with pytest.raises(ValueError, match="no Variants"):
        shared_color_range([])


# ---------------------------------------------------------------------------
# Best-value directions (judgment call (c): spec 13 pins rows, not directions)
# ---------------------------------------------------------------------------


def test_best_value_index_low_and_high_directions() -> None:
    values = [3.0, 1.0, 2.0]
    assert best_value_index(values, "low") == 1
    assert best_value_index(values, "high") == 0


def test_best_value_index_target_direction_uses_each_variants_own_target() -> None:
    # average SPL: closest to the Variant's OWN target SPL wins, not the
    # loudest — variant 1 (82 dB vs target 85) beats variant 0 (90 dB vs 85)
    values = [90.0, 82.0]
    targets = [85.0, 80.0]
    assert best_value_index(values, "target", targets) == 1  # |82-80| < |90-85|
    assert best_value_index(values, "target", [85.0, 85.0]) == 1  # |82-85| < |90-85|


def test_best_value_index_excludes_none_values() -> None:
    # band-mode rated-power Metrics are None and never win
    assert best_value_index([None, 5.0, None], "high") == 1
    assert best_value_index([None, None], "low") is None
    assert best_value_index([], "high") is None


def test_best_value_index_ties_go_to_the_first_variant() -> None:
    assert best_value_index([2.0, 2.0], "low") == 0
    assert best_value_index([2.0, 2.0], "high") == 0


def test_every_compare_metric_direction_is_exercised() -> None:
    """Pin the proposed direction per Metric (judgment call (c), flagged in
    compare.py's module docstring) so a review change is a deliberate edit."""
    directions = {m.key: m.direction for m in COMPARE_METRICS}
    assert directions == {
        "power_for_worst_seat_target_w": "low",
        "coverage_at_rated_power_pct": "high",
        "min_db_at_rated_power": "high",
        "headroom_at_worst_seat_db": "high",
        "std_db": "low",
        "within_pm3db_pct": "high",
        "within_pm6db_pct": "high",
        "avg_db": "target",
    }


# ---------------------------------------------------------------------------
# Difference map math and the 0-centered diverging scale
# ---------------------------------------------------------------------------


def test_difference_map_is_a_minus_b() -> None:
    a = make_stub_result("A", spl_db=[[80.0, 81.0], [82.0, 83.0]])
    b = make_stub_result("B", spl_db=[[79.0, 83.0], [82.0, 80.0]])
    diff = difference_map(a, b)
    assert diff.tolist() == [[1.0, -2.0], [0.0, 3.0]]


def test_difference_map_refuses_different_grids() -> None:
    a = make_stub_result("A", xs=[0.0, 1.0])
    b = make_stub_result("B", xs=[0.0, 2.0])  # different grid step
    with pytest.raises(ValueError, match="same Run grid"):
        difference_map(a, b)
    c = make_stub_result("C", ys=[0.0, 1.0, 2.0])  # different grid shape
    with pytest.raises(ValueError, match="same Run grid"):
        difference_map(a, c)


def test_difference_map_refuses_mismatched_frequencies() -> None:
    """Review fix (cross-frequency guard): a broadband map minus a per-band
    map, or two different Bands, is a meaningless A−B — refused even on the
    same grid."""
    broadband = make_stub_result("A")
    band_63 = make_stub_result("B", freq_hz=63.0)
    band_125 = make_stub_result("C", freq_hz=125.0)
    with pytest.raises(ValueError, match="different frequencies"):
        difference_map(broadband, band_63)  # broadband vs per-band
    with pytest.raises(ValueError, match="different frequencies"):
        difference_map(band_63, band_125)  # two different Bands
    # same frequency on the same grid is allowed, in both modes
    assert difference_map(band_63, make_stub_result("D", freq_hz=63.0)) is not None
    assert difference_map(broadband, make_stub_result("E")) is not None


def test_diverging_half_range_ceils_to_whole_db_with_a_floor() -> None:
    assert diverging_half_range(np.array([[0.0, 3.2], [-1.0, 0.5]])) == 4.0
    assert diverging_half_range(np.array([[-7.0]])) == 7.0  # abs peak
    assert diverging_half_range(np.zeros((2, 2))) == 1.0  # floor: identical maps
    assert diverging_half_range(np.array([])) == 1.0


def test_difference_figure_is_exactly_zero_centered() -> None:
    a = make_stub_result("A")
    b = make_stub_result("B")
    diff = difference_map(a, b)
    half = diverging_half_range(diff)
    figure = difference_figure(a, b, diff, half=half)
    cell = figure["data"][0]
    assert cell["zmid"] == 0.0
    assert cell["zmin"] == -half
    assert cell["zmax"] == half
    assert cell["zmin"] == -cell["zmax"]  # symmetric around 0
    assert cell["z"] == diff.tolist()
    assert cell["colorscale"] == "RdBu"


def test_small_multiple_figure_uses_the_shared_scale() -> None:
    result = make_stub_result("A", freq_hz=63.0)
    figure = small_multiple_figure(result, vmin=60.0, vmax=105.0)
    cell = figure["data"][0]
    assert cell["zmin"] == 60.0
    assert cell["zmax"] == 105.0
    assert cell["z"] == result.spl_db.tolist()
    assert "63 Hz" in figure["layout"]["title"]["text"]
    assert "A" in figure["layout"]["title"]["text"]


# ---------------------------------------------------------------------------
# Shared band selection (judgment call (b))
# ---------------------------------------------------------------------------


def test_active_band_freq_exact_none_and_fallback() -> None:
    freqs = [63.0, 125.0, 250.0]
    assert active_band_freq(freqs, 125.0) == 125.0  # exact match
    assert active_band_freq(freqs, None) == 63.0  # no selection: first (lowest)
    assert active_band_freq(freqs, 100.0) == 125.0  # nearest: |100-125| < |100-63|
    assert active_band_freq(freqs, 94.0) == 63.0  # tie 63/125 -> lower frequency
    assert active_band_freq([], 63.0) is None  # no band Variant selected


def test_band_index_for_freqs_owns_the_shared_selection_semantic() -> None:
    """Review fix: run.band_index_for_freqs is the single owner of the
    by-frequency Band selection (the editor's band_index_for_frequency and the
    Compare tab's active_band_freq both delegate to it)."""
    freqs = [63.0, 125.0, 250.0]
    assert band_index_for_freqs(freqs, 125.0) == 1  # exact match
    assert band_index_for_freqs(freqs, None) == 0  # no selection: first Band
    assert band_index_for_freqs(freqs, 100.0) == 1  # nearest
    assert band_index_for_freqs(freqs, 94.0) == 0  # tie -> lower frequency
    with pytest.raises(ValueError, match="no Bands"):
        band_index_for_freqs([], 63.0)
