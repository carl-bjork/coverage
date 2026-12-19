"""Pure plan-view geometry and SVG building for the hybrid floor-plan editor.

Ticket 03 (hybrid editor; validated design: spec ticket 10, variant D). No
NiceGUI imports here — everything is a pure function of the Project
dataclasses, so the coordinate math and the generated SVG can be unit-tested
without a browser. The NiceGUI component lives in editor.py.

Coordinate systems: world coordinates are meters in plan view (+x right,
+y up); image coordinates are canvas pixels (+x right, +y down). The
CanvasTransform maps between them; the canvas is drawn 1 image pixel = 1 CSS
pixel so mouse event coordinates (image_x/image_y) are image pixels.

Vocabulary per GLOSSARY.md: Venue, Audience, Source, Aim, Project, Variant.
"""

from __future__ import annotations

import base64
import math
from collections.abc import Sequence
from dataclasses import dataclass
from xml.sax.saxutils import escape

from .project import Audience, Point, Source, Venue

PREFERRED_PX_PER_M = 30.0  # canvas resolution when the Project fits comfortably
MAX_CANVAS_PX = 1200  # longest canvas side in pixels (larger Projects zoom out)
MIN_EXTENT_M = 10.0  # smallest world window per axis (keeps tiny Projects usable)
MARGIN_M = 2.0  # world margin around the content in Select/Add modes
DRAW_MARGIN_M = 10.0  # extra margin while drawing polygons (room to draw in)
AIM_TIP_PX = 45.0  # length of the Aim line drawn from a Source marker
AIM_HIT_TOLERANCE_PX = 14.0  # grab radius around the aim tip
SELECT_TOLERANCE_PX = 15.0  # grab radius around a Source marker

COLOR_BACKGROUND = "#1e1e1e"
COLOR_GRID = "#333333"
COLOR_GRID_LABEL = "#666666"
COLOR_VENUE = "#4fc3f7"
COLOR_AUDIENCE = "#aed581"
COLOR_DRAW = "#ffee58"
COLOR_SOURCE = "#ffb74d"
COLOR_SOURCE_SELECTED = "#ff5252"


@dataclass(frozen=True)
class CanvasTransform:
    """World (meters, +y up) <-> image pixel (+y down) mapping of the canvas."""

    x0: float
    y0: float
    x1: float
    y1: float
    px_per_m: float

    @property
    def width_px(self) -> int:
        return max(1, round((self.x1 - self.x0) * self.px_per_m))

    @property
    def height_px(self) -> int:
        return max(1, round((self.y1 - self.y0) * self.px_per_m))

    def to_px(self, x: float, y: float) -> tuple[float, float]:
        """World meters -> image pixels."""
        return (x - self.x0) * self.px_per_m, (self.y1 - y) * self.px_per_m

    def to_world(self, px: float, py: float) -> tuple[float, float]:
        """Image pixels -> world meters."""
        return self.x0 + px / self.px_per_m, self.y1 - py / self.px_per_m

    def aim_tip_px(self, source: Source) -> tuple[float, float]:
        """Image-pixel position of a Source's aim tip (end of its Aim line)."""
        cx, cy = self.to_px(source.position.x, source.position.y)
        rad = math.radians(source.aim.yaw_deg)
        return cx + AIM_TIP_PX * math.cos(rad), cy - AIM_TIP_PX * math.sin(rad)


def compute_transform(
    venue: Venue,
    audience: Audience,
    sources: Sequence[Source],
    draw_points: Sequence[Point] = (),
    *,
    drawing: bool = False,
) -> CanvasTransform:
    """World window and resolution for the canvas, fitted around all visible geometry.

    The window covers the Venue polygon (indoor only), the Audience polygon,
    all Source positions and any in-progress draw points, plus a margin. While
    drawing (drawing=True) the margin is larger so there is room to click new
    vertices. The resolution prefers PREFERRED_PX_PER_M but zooms out so the
    canvas never exceeds MAX_CANVAS_PX per side.
    """
    xs: list[float] = []
    ys: list[float] = []
    if not venue.outdoor:
        xs.extend(p.x for p in venue.polygon)
        ys.extend(p.y for p in venue.polygon)
    xs.extend(p.x for p in audience.polygon)
    ys.extend(p.y for p in audience.polygon)
    xs.extend(s.position.x for s in sources)
    ys.extend(s.position.y for s in sources)
    xs.extend(p.x for p in draw_points)
    ys.extend(p.y for p in draw_points)

    margin = MARGIN_M + (DRAW_MARGIN_M if drawing else 0.0)
    if xs:
        x0, x1 = min(xs), max(xs)
        y0, y1 = min(ys), max(ys)
        cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
        half_w = max(x1 - x0, MIN_EXTENT_M) / 2.0
        half_h = max(y1 - y0, MIN_EXTENT_M) / 2.0
        x0, x1 = cx - half_w - margin, cx + half_w + margin
        y0, y1 = cy - half_h - margin, cy + half_h + margin
    else:
        # no geometry at all yet: a default window around the origin
        x0, x1 = -MIN_EXTENT_M / 2.0 - margin, MIN_EXTENT_M / 2.0 + margin
        y0, y1 = -MIN_EXTENT_M / 2.0 - margin, MIN_EXTENT_M / 2.0 + margin

    width_m = x1 - x0
    height_m = y1 - y0
    px_per_m = min(PREFERRED_PX_PER_M, MAX_CANVAS_PX / width_m, MAX_CANVAS_PX / height_m)
    return CanvasTransform(x0=x0, y0=y0, x1=x1, y1=y1, px_per_m=px_per_m)


def grid_step_m(px_per_m: float) -> float:
    """Grid line spacing in meters, chosen so lines are ~24-100 px apart."""
    for step in (0.5, 1.0, 2.0, 5.0, 10.0, 20.0, 50.0, 100.0):
        if step * px_per_m >= 24.0:
            return step
    return 100.0


def build_background_svg(transform: CanvasTransform) -> str:
    """The canvas background image: dark ground plane with a meter grid and labels."""
    width, height = transform.width_px, transform.height_px
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}">',
        f'<rect x="0" y="0" width="{width}" height="{height}" fill="{COLOR_BACKGROUND}"/>',
    ]
    step = grid_step_m(transform.px_per_m)
    x = math.ceil(transform.x0 / step) * step
    while x <= transform.x1 + 1e-9:
        px, _ = transform.to_px(x, transform.y0)
        parts.append(
            f'<line x1="{px:.1f}" y1="0" x2="{px:.1f}" y2="{height}" '
            f'stroke="{COLOR_GRID}" stroke-width="1"/>'
        )
        parts.append(
            f'<text x="{px + 3:.1f}" y="{height - 4}" fill="{COLOR_GRID_LABEL}" '
            f'font-size="10">{x:g}</text>'
        )
        x += step
    y = math.ceil(transform.y0 / step) * step
    while y <= transform.y1 + 1e-9:
        _, py = transform.to_px(transform.x0, y)
        parts.append(
            f'<line x1="0" y1="{py:.1f}" x2="{width}" y2="{py:.1f}" '
            f'stroke="{COLOR_GRID}" stroke-width="1"/>'
        )
        parts.append(
            f'<text x="3" y="{py - 3:.1f}" fill="{COLOR_GRID_LABEL}" font-size="10">{y:g}</text>'
        )
        y += step
    parts.append("</svg>")
    return "".join(parts)


def background_data_uri(transform: CanvasTransform) -> str:
    """The background SVG as a data URI, usable as ui.interactive_image source."""
    svg = build_background_svg(transform)
    encoded = base64.b64encode(svg.encode("utf-8")).decode("ascii")
    return f"data:image/svg+xml;base64,{encoded}"


def _polygon_svg(transform: CanvasTransform, points: Sequence[Point], color: str) -> str:
    px_points = " ".join(
        f"{px:.1f},{py:.1f}" for px, py in (transform.to_px(p.x, p.y) for p in points)
    )
    return (
        f'<polygon points="{px_points}" fill="{color}" fill-opacity="0.12" '
        f'stroke="{color}" stroke-width="2.5"/>'
    )


def build_overlay_svg(
    transform: CanvasTransform,
    *,
    venue: Venue,
    audience: Audience,
    sources: Sequence[Source],
    selected: Source | None,
    draw_points: Sequence[Point],
) -> str:
    """The interactive overlay (ui.interactive_image content) in image pixels.

    Bare shapes only — the interactive_image component places this inside its
    own <svg> whose viewBox matches the background image dimensions.
    """
    parts: list[str] = []
    if not venue.outdoor and venue.polygon:
        parts.append(_polygon_svg(transform, venue.polygon, COLOR_VENUE))
    if audience.polygon:
        parts.append(_polygon_svg(transform, audience.polygon, COLOR_AUDIENCE))
    if draw_points:
        px_points = " ".join(
            f"{px:.1f},{py:.1f}" for px, py in (transform.to_px(p.x, p.y) for p in draw_points)
        )
        parts.append(
            f'<polyline points="{px_points}" fill="none" stroke="{COLOR_DRAW}" '
            f'stroke-width="2" stroke-dasharray="6 4"/>'
        )
        for point in draw_points:
            px, py = transform.to_px(point.x, point.y)
            parts.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="4" fill="{COLOR_DRAW}"/>')
    for source in sources:
        cx, cy = transform.to_px(source.position.x, source.position.y)
        tip_x, tip_y = transform.aim_tip_px(source)
        is_selected = source is selected
        color = COLOR_SOURCE_SELECTED if is_selected else COLOR_SOURCE
        parts.append(
            f'<line x1="{cx:.1f}" y1="{cy:.1f}" x2="{tip_x:.1f}" y2="{tip_y:.1f}" '
            f'stroke="{color}" stroke-width="2.5"/>'
        )
        parts.append(f'<circle cx="{tip_x:.1f}" cy="{tip_y:.1f}" r="5" fill="{color}"/>')
        parts.append(
            f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="9" fill="{color}" stroke="white" '
            f'stroke-width="{2.5 if is_selected else 1}"/>'
        )
        parts.append(
            f'<text x="{cx + 12:.1f}" y="{cy - 12:.1f}" fill="white" '
            f'font-size="13">{escape(source.name)}</text>'
        )
    return "".join(parts)


def nearest_source(
    sources: Sequence[Source],
    transform: CanvasTransform,
    px: float,
    py: float,
    tolerance_px: float = SELECT_TOLERANCE_PX,
) -> Source | None:
    """The Source whose marker is closest to the image point, within tolerance."""
    best: Source | None = None
    best_distance = tolerance_px
    for source in sources:
        cx, cy = transform.to_px(source.position.x, source.position.y)
        distance = math.hypot(px - cx, py - cy)
        if distance < best_distance:
            best, best_distance = source, distance
    return best


def hit_aim_tip(
    source: Source,
    transform: CanvasTransform,
    px: float,
    py: float,
    tolerance_px: float = AIM_HIT_TOLERANCE_PX,
) -> bool:
    """Whether the image point grabs the Source's aim tip (rotate) rather than its body."""
    tip_x, tip_y = transform.aim_tip_px(source)
    return math.hypot(px - tip_x, py - tip_y) < tolerance_px


def yaw_toward(from_x: float, from_y: float, to_x: float, to_y: float) -> float:
    """Aim yaw in degrees (0 = +x, counter-clockwise, in (-180, 180]) pointing from one plan point toward another."""
    return math.degrees(math.atan2(to_y - from_y, to_x - from_x))
