"""Place artwork on the page, simplify, order strokes, check the machine envelope.

Coordinate systems
- art:  millimetres, SVG orientation (y down, origin top-left of the document).
- work: G54 millimetres, X0 Y0 = FRONT-LEFT corner of the paper, +Y away from the operator.
  The top of the artwork must end up at the BACK of the paper: work_y = page_h - art_y (brief 5).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from ..config import MACHINE_H, MACHINE_W, MACHINE_Z

Point = tuple[float, float]
Polyline = list[Point]

# name: (width along X, height along Y, extra artwork rotation)
# The bed is deeper (Y) than it is wide (X), so A5 portrait is the natural fit.
# "A5 artwork rotated" = portrait artwork turned 90 degrees on a landscape-placed sheet.
PAGES: dict[str, tuple[float, float, int]] = {
    "a4_portrait": (210.0, 297.0, 0),
    "a4_rotated": (210.0, 297.0, 90),  # landscape artwork turned 90 degrees on a portrait sheet
    "a5_portrait": (148.0, 210.0, 0),
    "a5_landscape": (210.0, 148.0, 0),
    "a5_rotated": (210.0, 148.0, 90),
    "a6_landscape": (148.0, 105.0, 0),
    "full": (MACHINE_W, MACHINE_H, 0),
}


@dataclass
class PageSpec:
    width: float
    height: float
    extra_rotation: int = 0


def machine_size(grbl: dict[int, float] | None) -> tuple[float, float]:
    """Drawing area (X, Y) from GRBL's $130/$131 when known, else the defaults."""
    g = grbl or {}
    return (float(g.get(130, MACHINE_W)), float(g.get(131, MACHINE_H)))


def page_spec(name: str, custom_w: float = 0.0, custom_h: float = 0.0,
              machine: tuple[float, float] | None = None) -> PageSpec:
    mw, mh = machine or (MACHINE_W, MACHINE_H)
    if name == "custom":
        if custom_w <= 0 or custom_h <= 0:
            raise ValueError("Custom page needs a width and height in mm")
        w, h, r = custom_w, custom_h, 0
    elif name == "full":
        w, h, r = mw, mh, 0
    elif name in PAGES:
        w, h, r = PAGES[name]
    else:
        raise ValueError(f"Unknown page {name!r}")
    if w > mw + 1e-9 or h > mh + 1e-9:
        raise ValueError(
            f"Page {w:g} x {h:g} mm (width along X x depth along Y) is larger than the drawing area "
            f"{mw:g} x {mh:g} mm. The drawing area is the travel stored on the Uno ($130 x $131): "
            "if that looks too small, measure it again in the Setup tab."
        )
    return PageSpec(w, h, r)


def bbox(polys: list[Polyline]) -> tuple[float, float, float, float]:
    xs = [p[0] for poly in polys for p in poly]
    ys = [p[1] for poly in polys for p in poly]
    if not xs:
        return (0.0, 0.0, 0.0, 0.0)
    return (min(xs), min(ys), max(xs), max(ys))


def _rotate_cw(polys: list[Polyline], doc_w: float, doc_h: float, quarter_turns: int):
    """Rotate clockwise as seen on screen (y down) about the document; returns (polys, w, h)."""
    for _ in range(quarter_turns % 4):
        polys = [[(doc_h - y, x) for x, y in poly] for poly in polys]
        doc_w, doc_h = doc_h, doc_w
    return polys, doc_w, doc_h


def place_on_page(
    polys: list[Polyline],
    doc_w: float,
    doc_h: float,
    page: PageSpec,
    margin: float = 10.0,
    fit: bool = True,
    rotation: int = 0,
    mirror: bool = False,
) -> list[Polyline]:
    """Art coordinates -> work coordinates (Y flipped so the artwork's top is at the back)."""
    if rotation % 90:
        raise ValueError("Rotation must be 0, 90, 180 or 270")
    polys, doc_w, doc_h = _rotate_cw(polys, doc_w, doc_h, (rotation + page.extra_rotation) // 90)
    if mirror:
        polys = [[(doc_w - x, y) for x, y in poly] for poly in polys]

    if fit:
        x0, y0, x1, y1 = bbox(polys)
        bw, bh = x1 - x0, y1 - y0
        aw, ah = page.width - 2 * margin, page.height - 2 * margin
        if aw <= 0 or ah <= 0:
            raise ValueError("Margin is too large for the page")
        if bw <= 1e-9 and bh <= 1e-9:
            scale = 1.0
        elif bw <= 1e-9:
            scale = ah / bh
        elif bh <= 1e-9:
            scale = aw / bw
        else:
            scale = min(aw / bw, ah / bh)
        ox = margin + (aw - bw * scale) / 2 - x0 * scale
        oy = margin + (ah - bh * scale) / 2 - y0 * scale
        placed = [[(x * scale + ox, y * scale + oy) for x, y in poly] for poly in polys]
    else:
        placed = polys  # actual size: document top-left on the paper's top-left (back-left) corner

    # Y flip: art y=0 (top) -> work y = page height (back of the paper)
    return [[(x, page.height - y) for x, y in poly] for poly in placed]


def out_of_page(polys: list[Polyline], page: PageSpec, eps: float = 1e-6) -> list[str]:
    x0, y0, x1, y1 = bbox(polys)
    problems = []
    if x0 < -eps:
        problems.append(f"left edge: {-x0:.1f} mm past the paper")
    if x1 > page.width + eps:
        problems.append(f"right edge: {x1 - page.width:.1f} mm past the paper")
    if y0 < -eps:
        problems.append(f"front edge: {-y0:.1f} mm past the paper")
    if y1 > page.height + eps:
        problems.append(f"back edge: {y1 - page.height:.1f} mm past the paper")
    return problems


# ---------------------------------------------------------------------------- simplify

def _point_line_distance(p: Point, a: Point, b: Point) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = math.hypot(dx, dy)
    if length < 1e-12:
        return math.hypot(p[0] - a[0], p[1] - a[1])
    return abs(dx * (a[1] - p[1]) - dy * (a[0] - p[0])) / length


def simplify(poly: Polyline, min_segment: float = 0.1, collinear_tol: float = 0.01) -> Polyline:
    """Drop points closer than min_segment to the last kept point, and merge near-collinear runs.

    The first and last points are always kept, so strokes never get shorter at the ends.
    """
    if len(poly) < 3:
        return list(poly)
    kept: Polyline = [poly[0]]
    for p in poly[1:-1]:
        if math.hypot(p[0] - kept[-1][0], p[1] - kept[-1][1]) >= min_segment:
            kept.append(p)
    last = poly[-1]
    if len(kept) > 1 and math.hypot(last[0] - kept[-1][0], last[1] - kept[-1][1]) < min_segment:
        kept[-1] = last  # replace the too-close point instead of adding a micro-segment
    else:
        kept.append(last)
    if len(kept) < 3:
        return kept
    out: Polyline = [kept[0]]
    for i in range(1, len(kept) - 1):
        a, p, b = out[-1], kept[i], kept[i + 1]
        # merge only if p lies between a and b (no reversal) and close to the line
        ab = (b[0] - a[0], b[1] - a[1])
        ap = (p[0] - a[0], p[1] - a[1])
        between = 0 < ap[0] * ab[0] + ap[1] * ab[1] < ab[0] ** 2 + ab[1] ** 2
        if not (between and _point_line_distance(p, a, b) < collinear_tol):
            out.append(p)
    out.append(kept[-1])
    return out


def polyline_length(poly: Polyline) -> float:
    return sum(math.dist(poly[i], poly[i + 1]) for i in range(len(poly) - 1))


# ---------------------------------------------------------------------------- ordering

def order_strokes(polys: list[Polyline], start: Point = (0.0, 0.0), cell: float = 10.0) -> list[Polyline]:
    """Greedy nearest-neighbour with stroke reversal, using a grid so 50k strokes stay fast."""
    n = len(polys)
    if n == 0:
        return []
    grid: dict[tuple[int, int], list[tuple[int, int]]] = {}

    def key(p: Point) -> tuple[int, int]:
        return (int(math.floor(p[0] / cell)), int(math.floor(p[1] / cell)))

    for i, poly in enumerate(polys):
        grid.setdefault(key(poly[0]), []).append((i, 0))
        grid.setdefault(key(poly[-1]), []).append((i, 1))
    keys = list(grid)
    kx0 = min(k[0] for k in keys)
    kx1 = max(k[0] for k in keys)
    ky0 = min(k[1] for k in keys)
    ky1 = max(k[1] for k in keys)
    used = [False] * n
    out: list[Polyline] = []
    cur = start
    for _ in range(n):
        cx, cy = key(cur)
        max_r = max(abs(cx - kx0), abs(cx - kx1), abs(cy - ky0), abs(cy - ky1)) + 1
        best: tuple[float, int, int] | None = None
        r = 0
        while r <= max_r:
            for gx in range(cx - r, cx + r + 1):
                for gy in (range(cy - r, cy + r + 1) if gx in (cx - r, cx + r) else (cy - r, cy + r)):
                    bucket = grid.get((gx, gy))
                    if not bucket:
                        continue
                    alive = [(i, end) for i, end in bucket if not used[i]]
                    grid[(gx, gy)] = alive
                    for i, end in alive:
                        p = polys[i][-1] if end else polys[i][0]
                        d = (p[0] - cur[0]) ** 2 + (p[1] - cur[1]) ** 2
                        if best is None or d < best[0]:
                            best = (d, i, end)
            # any point in ring r+1 or beyond is at least r*cell away
            if best is not None and math.sqrt(best[0]) <= r * cell:
                break
            r += 1
        assert best is not None
        _, i, end = best
        used[i] = True
        poly = polys[i][::-1] if end else polys[i]
        out.append(poly)
        cur = poly[-1]
    return out


def join_strokes(polys: list[Polyline], join_distance: float = 0.1) -> list[Polyline]:
    """Join consecutive strokes whose ends touch, so the pen stays down."""
    out: list[Polyline] = []
    for poly in polys:
        if out and math.dist(out[-1][-1], poly[0]) <= join_distance:
            out[-1] = out[-1] + poly[1:] if math.dist(out[-1][-1], poly[0]) < 1e-9 else out[-1] + poly
        else:
            out.append(list(poly))
    return out


# ---------------------------------------------------------------------------- envelope

def envelope_problems(
    x_range: tuple[float, float],
    y_range: tuple[float, float],
    z_range: tuple[float, float],
    wco: tuple[float, float, float],
    travel: tuple[float, float, float] = (MACHINE_W, MACHINE_H, MACHINE_Z),
) -> list[str]:
    """Check work-coordinate extents against GRBL's machine space [-travel, 0] (brief 4.2, 5).

    Machine = work + WCO. Returns human-readable problems; empty list = fits.
    """
    problems = []
    names = (("X", "left", "right"), ("Y", "front", "back"), ("Z", "bottom", "top"))
    for i, (lo, hi) in enumerate((x_range, y_range, z_range)):
        axis, low_name, high_name = names[i]
        m_lo, m_hi = lo + wco[i], hi + wco[i]
        if m_hi > 1e-6:
            problems.append(f"{axis} {high_name}: {m_hi:.1f} mm beyond the machine travel")
        if m_lo < -travel[i] - 1e-6:
            problems.append(f"{axis} {low_name}: {-travel[i] - m_lo:.1f} mm beyond the machine travel")
    return problems
