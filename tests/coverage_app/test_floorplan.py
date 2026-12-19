"""Unit tests for the pure floor-plan geometry/SVG logic (coverage_app/floorplan.py)."""

import base64

import pytest

from coverage_app.floorplan import (
    AIM_TIP_PX,
    COLOR_AUDIENCE,
    COLOR_SOURCE,
    COLOR_SOURCE_SELECTED,
    COLOR_VENUE,
    MAX_CANVAS_PX,
    CanvasTransform,
    background_data_uri,
    build_background_svg,
    build_overlay_svg,
    compute_transform,
    grid_step_m,
    hit_aim_tip,
    nearest_source,
    yaw_toward,
)
from coverage_app.project import Aim, Audience, Point, Position, Source, Venue


def make_venue(*, outdoor: bool = False, polygon: list[Point] | None = None) -> Venue:
    return Venue(
        outdoor=outdoor,
        polygon=polygon
        if polygon is not None
        else [Point(0, 0), Point(20, 0), Point(20, 15), Point(0, 15)],
        ear_height_m=1.2,
        height_m=None if outdoor else 6.0,
    )


def make_audience() -> Audience:
    return Audience(polygon=[Point(2, 2), Point(18, 2), Point(18, 13), Point(2, 13)])


def make_source(name: str = "S1", x: float = 5.0, y: float = 5.0, yaw: float = 0.0) -> Source:
    return Source(
        name=name,
        model="TestBox",
        position=Position(x, y, 6.0),
        aim=Aim(yaw_deg=yaw, pitch_deg=0.0),
    )


# ---------------------------------------------------------------------------
# CanvasTransform
# ---------------------------------------------------------------------------


def test_transform_round_trip() -> None:
    t = CanvasTransform(x0=-2.0, y0=-2.0, x1=22.0, y1=17.0, px_per_m=30.0)
    for x, y in [(0.0, 0.0), (5.5, 7.25), (22.0, 17.0), (-2.0, -2.0)]:
        px, py = t.to_px(x, y)
        wx, wy = t.to_world(px, py)
        assert wx == pytest.approx(x)
        assert wy == pytest.approx(y)


def test_transform_y_axis_is_flipped() -> None:
    t = CanvasTransform(x0=0.0, y0=0.0, x1=10.0, y1=10.0, px_per_m=10.0)
    assert t.to_px(0.0, 10.0) == (0.0, 0.0)  # world top = image top
    assert t.to_px(0.0, 0.0) == (0.0, 100.0)  # world bottom = image bottom


def test_canvas_pixel_size() -> None:
    t = CanvasTransform(x0=0.0, y0=0.0, x1=24.0, y1=19.0, px_per_m=30.0)
    assert t.width_px == 720
    assert t.height_px == 570


def test_aim_tip_px_follows_yaw() -> None:
    t = CanvasTransform(x0=0.0, y0=0.0, x1=10.0, y1=10.0, px_per_m=10.0)
    source = make_source(x=5.0, y=5.0, yaw=0.0)
    cx, cy = t.to_px(5.0, 5.0)
    tip_x, tip_y = t.aim_tip_px(source)
    assert tip_x == pytest.approx(cx + AIM_TIP_PX)
    assert tip_y == pytest.approx(cy)
    source.aim.yaw_deg = 90.0  # +y in world = up = negative image y
    tip_x, tip_y = t.aim_tip_px(source)
    assert tip_x == pytest.approx(cx)
    assert tip_y == pytest.approx(cy - AIM_TIP_PX)


# ---------------------------------------------------------------------------
# compute_transform
# ---------------------------------------------------------------------------


def test_compute_transform_covers_all_geometry_with_margin() -> None:
    t = compute_transform(make_venue(), make_audience(), [make_source(x=25.0, y=-5.0)])
    assert t.x0 <= -2.0 and t.x1 >= 27.0  # venue 0..20, source at 25, plus margin
    assert t.y0 <= -7.0 and t.y1 >= 17.0  # source at -5, venue up to 15, plus margin


def test_compute_transform_outdoor_venue_excludes_polygon() -> None:
    venue = make_venue(outdoor=True, polygon=[])
    indoor = compute_transform(make_venue(), make_audience(), [])
    outdoor = compute_transform(venue, make_audience(), [])
    # without the venue polygon (0..20 x 0..15) only the audience (2..18 x 2..13) counts
    assert outdoor.x1 < indoor.x1
    assert outdoor.y1 < indoor.y1


def test_compute_transform_enforces_minimum_extent() -> None:
    venue = make_venue(polygon=[Point(3, 3), Point(4, 3), Point(4, 4)])
    audience = Audience(polygon=[Point(3.5, 3.5), Point(3.6, 3.5), Point(3.6, 3.6)])
    t = compute_transform(venue, audience, [])
    assert t.x1 - t.x0 >= 10.0
    assert t.y1 - t.y0 >= 10.0


def test_compute_transform_caps_canvas_size() -> None:
    venue = make_venue(polygon=[Point(0, 0), Point(500, 0), Point(500, 400), Point(0, 400)])
    t = compute_transform(venue, make_audience(), [])
    assert t.width_px <= MAX_CANVAS_PX
    assert t.height_px <= MAX_CANVAS_PX
    assert t.px_per_m < 30.0  # zoomed out


def test_compute_transform_drawing_margin_is_larger() -> None:
    venue, audience = make_venue(), make_audience()
    normal = compute_transform(venue, audience, [])
    drawing = compute_transform(venue, audience, [], drawing=True)
    assert drawing.x0 < normal.x0
    assert drawing.x1 > normal.x1
    assert drawing.y0 < normal.y0
    assert drawing.y1 > normal.y1


def test_compute_transform_without_any_geometry() -> None:
    venue = make_venue(outdoor=True, polygon=[])
    audience = Audience(polygon=[])
    t = compute_transform(venue, audience, [])
    assert t.width_px > 0 and t.height_px > 0
    assert t.x0 < 0.0 < t.x1


def test_compute_transform_includes_draw_points() -> None:
    venue, audience = make_venue(), make_audience()
    base = compute_transform(venue, audience, [])
    extended = compute_transform(venue, audience, [], [Point(100.0, 100.0)])
    assert extended.x1 > base.x1
    assert extended.y1 > base.y1


# ---------------------------------------------------------------------------
# grid + background
# ---------------------------------------------------------------------------


def test_grid_step_scales_with_resolution() -> None:
    assert grid_step_m(30.0) == 1.0  # 30 px per line
    assert grid_step_m(2.0) == 20.0  # zoomed out: coarser grid
    assert grid_step_m(100.0) == 0.5  # zoomed in: finer grid


def test_background_svg_has_canvas_size_and_grid() -> None:
    t = CanvasTransform(x0=0.0, y0=0.0, x1=10.0, y1=10.0, px_per_m=10.0)
    svg = build_background_svg(t)
    assert 'width="100"' in svg
    assert 'height="100"' in svg
    assert "<line" in svg  # grid lines


def test_background_data_uri_round_trip() -> None:
    t = CanvasTransform(x0=0.0, y0=0.0, x1=10.0, y1=10.0, px_per_m=10.0)
    uri = background_data_uri(t)
    assert uri.startswith("data:image/svg+xml;base64,")
    decoded = base64.b64decode(uri.split(",", 1)[1]).decode("utf-8")
    assert decoded == build_background_svg(t)


# ---------------------------------------------------------------------------
# overlay SVG
# ---------------------------------------------------------------------------


def overlay(
    t: CanvasTransform,
    *,
    venue: Venue | None = None,
    audience: Audience | None = None,
    sources: list[Source] | None = None,
    selected: Source | None = None,
    draw_points: list[Point] | None = None,
) -> str:
    return build_overlay_svg(
        t,
        venue=venue if venue is not None else make_venue(),
        audience=audience if audience is not None else make_audience(),
        sources=sources if sources is not None else [],
        selected=selected,
        draw_points=draw_points if draw_points is not None else [],
    )


def test_overlay_draws_venue_and_audience_polygons() -> None:
    t = compute_transform(make_venue(), make_audience(), [])
    svg = overlay(t)
    assert svg.count("<polygon") == 2
    assert COLOR_VENUE in svg
    assert COLOR_AUDIENCE in svg


def test_overlay_skips_venue_polygon_when_outdoor() -> None:
    t = compute_transform(make_venue(outdoor=True, polygon=[]), make_audience(), [])
    svg = overlay(t, venue=make_venue(outdoor=True, polygon=[]))
    assert COLOR_VENUE not in svg
    assert COLOR_AUDIENCE in svg


def test_overlay_draws_in_progress_points() -> None:
    t = compute_transform(make_venue(), make_audience(), [])
    svg = overlay(t, draw_points=[Point(1, 1), Point(2, 2), Point(3, 1)])
    assert "<polyline" in svg
    assert svg.count("<circle") == 3


def test_overlay_draws_sources_with_aim_and_name() -> None:
    t = compute_transform(make_venue(), make_audience(), [make_source()])
    source = make_source(name="Main <Left> & Right", x=5.0, y=5.0, yaw=90.0)
    svg = overlay(t, sources=[source])
    assert "<line" in svg  # aim line
    assert "Main &lt;Left&gt; &amp; Right" in svg  # XML-escaped name
    assert COLOR_SOURCE in svg


def test_overlay_highlights_selected_source() -> None:
    t = compute_transform(make_venue(), make_audience(), [])
    selected, other = make_source(name="A", x=5.0), make_source(name="B", x=10.0)
    svg = overlay(t, sources=[selected, other], selected=selected)
    assert COLOR_SOURCE_SELECTED in svg
    assert svg.count(COLOR_SOURCE_SELECTED) >= 3  # aim line + tip + body of the selected one


def test_overlay_marks_selection_by_identity_not_equality() -> None:
    """Two equal-but-distinct Sources: only the identical instance is highlighted."""
    t = compute_transform(make_venue(), make_audience(), [])
    first, second = make_source(name="A", x=5.0), make_source(name="A", x=5.0)
    svg = overlay(t, sources=[first, second], selected=second)
    # exactly one source (3 shapes) uses the selected color
    assert svg.count(COLOR_SOURCE_SELECTED) == 3


# ---------------------------------------------------------------------------
# hit testing and aim math
# ---------------------------------------------------------------------------


def test_nearest_source_within_tolerance() -> None:
    t = CanvasTransform(x0=0.0, y0=0.0, x1=10.0, y1=10.0, px_per_m=10.0)
    near, far = make_source(name="near", x=5.0, y=5.0), make_source(name="far", x=9.0, y=9.0)
    cx, cy = t.to_px(5.0, 5.0)
    assert nearest_source([near, far], t, cx + 5, cy + 5) is near
    assert nearest_source([near, far], t, cx + 100, cy + 100) is None  # beyond tolerance


def test_hit_aim_tip_distinguishes_tip_from_body() -> None:
    t = CanvasTransform(x0=0.0, y0=0.0, x1=10.0, y1=10.0, px_per_m=10.0)
    source = make_source(x=5.0, y=5.0, yaw=0.0)
    cx, cy = t.to_px(5.0, 5.0)
    tip_x, tip_y = t.aim_tip_px(source)
    assert hit_aim_tip(source, t, tip_x, tip_y)
    assert not hit_aim_tip(source, t, cx, cy)  # body center is AIM_TIP_PX away


def test_yaw_toward_cardinal_directions() -> None:
    assert yaw_toward(0, 0, 1, 0) == pytest.approx(0.0)
    assert yaw_toward(0, 0, 0, 1) == pytest.approx(90.0)
    assert yaw_toward(0, 0, -1, 0) == pytest.approx(180.0)
    assert yaw_toward(0, 0, 0, -1) == pytest.approx(-90.0)
    assert yaw_toward(2, 3, 2, 3) == 0.0  # degenerate point: atan2(0, 0) = 0
