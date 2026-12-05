"""SVG -> polylines in millimetres (SVG orientation: y grows downwards).

Uses svgelements: transforms, viewBox and units (mm, in, px at 96 dpi) are applied.
Curves are flattened adaptively to a chord tolerance.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger(__name__)

PX_TO_MM = 25.4 / 96.0

Point = tuple[float, float]
Polyline = list[Point]


@dataclass
class Art:
    polylines: list[Polyline]
    width: float  # document size, mm
    height: float
    warnings: list[str] = field(default_factory=list)


def _flatten_segment(seg, tol_px: float, out: list[Point]) -> None:
    """Append points of a curved segment (excluding its start point) to out."""
    p0 = seg.point(0.0)
    p1 = seg.point(1.0)

    def rec(t0: float, a, t1: float, b, depth: int) -> None:
        tm = (t0 + t1) / 2
        m = seg.point(tm)
        # distance from the curve midpoint to the chord a-b
        dx, dy = b.x - a.x, b.y - a.y
        chord = math.hypot(dx, dy)
        if chord < 1e-12:
            dev = math.hypot(m.x - a.x, m.y - a.y)
        else:
            dev = abs(dx * (a.y - m.y) - dy * (a.x - m.x)) / chord
        if depth < 12 and (depth < 2 or dev > tol_px):
            rec(t0, a, tm, m, depth + 1)
            rec(tm, m, t1, b, depth + 1)
        else:
            out.append((b.x, b.y))

    rec(0.0, p0, 1.0, p1, 0)


def _path_to_polylines(path, tol_px: float) -> list[Polyline]:
    from svgelements import Arc, Close, CubicBezier, Line, Move, QuadraticBezier

    polys: list[Polyline] = []
    current: Polyline = []
    for seg in path:
        if isinstance(seg, Move):
            if len(current) > 1:
                polys.append(current)
            current = [(seg.end.x, seg.end.y)]
        elif isinstance(seg, (Line, Close)):
            if seg.start is None or seg.end is None:
                continue
            if not current:
                current = [(seg.start.x, seg.start.y)]
            current.append((seg.end.x, seg.end.y))
        elif isinstance(seg, (CubicBezier, QuadraticBezier, Arc)):
            if not current:
                current = [(seg.start.x, seg.start.y)]
            _flatten_segment(seg, tol_px, current)
    if len(current) > 1:
        polys.append(current)
    return polys


def load_svg(source: str | Path, tolerance_mm: float = 0.05) -> Art:
    from svgelements import SVG, Image, Shape, Text
    from svgelements import Path as SvgPath

    svg = SVG.parse(str(source), reify=True, ppi=96.0)
    tol_px = tolerance_mm / PX_TO_MM
    polylines: list[Polyline] = []
    texts = images = hidden = 0
    for element in svg.elements():
        values = getattr(element, "values", {}) or {}
        if values.get("visibility") in ("hidden", "collapse") or values.get("display") == "none":
            hidden += 1
            continue
        if isinstance(element, Text):
            texts += 1
            continue
        if isinstance(element, Image):
            images += 1
            continue
        if isinstance(element, Shape):
            path = element if isinstance(element, SvgPath) else SvgPath(element)
            for poly in _path_to_polylines(path, tol_px):
                polylines.append([(x * PX_TO_MM, y * PX_TO_MM) for x, y in poly])

    warnings: list[str] = []
    if texts:
        warnings.append(
            f"{texts} text element(s) were NOT drawn. In Inkscape select all, then Path > Object to Path, "
            "and save again."
        )
    if images:
        warnings.append(f"{images} bitmap image(s) ignored: a pen plotter can only draw vector paths.")
    if hidden:
        log.info("%d hidden element(s) skipped", hidden)
    if not polylines:
        warnings.append("No drawable paths found in the SVG.")

    width = float(svg.width) * PX_TO_MM if svg.width else 0.0
    height = float(svg.height) * PX_TO_MM if svg.height else 0.0
    return Art(polylines=polylines, width=width, height=height, warnings=warnings)
