"""G-code emitter, statistics, time estimate, and a reader for uploaded G-code."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from .pipeline import Polyline

Point = tuple[float, float]


def fmt(v: float) -> str:
    s = f"{v:.3f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


@dataclass
class EmitOptions:
    pen_up_z: float = 5.0
    pen_down_z: float = -0.5
    pen_down_feed: float = 500.0
    draw_feed: float = 1000.0
    park: str = "origin"  # origin | back_left | none
    page_h: float = 148.0
    title: str = ""
    # Machine coordinates (G53) of the back-left park spot with the pen at the top: (x, y, z).
    # Set only when GRBL homes ($22=1), because G53 means nothing without homing. None = work coords.
    park_machine: tuple[float, float, float] | None = None


def emit(strokes: list[Polyline], o: EmitOptions) -> list[str]:
    lines = []
    if o.title:
        safe = re.sub(r"[()\r\n;]", "", o.title)[:60]
        lines.append(f"({safe})")
    lines += ["G21", "G90", "G54", f"G0 Z{fmt(o.pen_up_z)}"]
    feed_set = False
    for poly in strokes:
        x, y = poly[0]
        lines.append(f"G0 X{fmt(x)} Y{fmt(y)}")
        lines.append(f"G1 Z{fmt(o.pen_down_z)} F{fmt(o.pen_down_feed)}")
        feed_set = False
        last = poly[0]
        for p in poly[1:]:
            words = []
            if fmt(p[0]) != fmt(last[0]):
                words.append(f"X{fmt(p[0])}")
            if fmt(p[1]) != fmt(last[1]):
                words.append(f"Y{fmt(p[1])}")
            if not words:
                continue
            if not feed_set:
                words.append(f"F{fmt(o.draw_feed)}")
                feed_set = True
            lines.append("G1 " + " ".join(words))
            last = p
        lines.append(f"G0 Z{fmt(o.pen_up_z)}")
    if o.park == "origin":
        lines.append("G0 X0 Y0")
    elif o.park == "back_left":
        if o.park_machine is not None:
            mx, my, mz = o.park_machine
            # Pen as high as it goes first, then the back-left corner of the machine
            lines += [f"G53 G0 Z{fmt(mz)}", f"G53 G0 X{fmt(mx)} Y{fmt(my)}"]
        else:
            lines.append(f"G0 X0 Y{fmt(o.page_h)}")
    return lines


def park_machine_xyz(grbl: dict[int, float]) -> tuple[float, float, float] | None:
    """Back-left corner with the pen at the top, in GRBL machine coordinates.

    After homing, stock GRBL keeps machine coordinates in [-$13x, 0] whichever way each axis homes,
    and + is right / back / up (the app's axis convention). So left is -$130, back is 0, top is 0.
    Stay pull-off + 1 mm inside each end, clear of the switches and of soft limits.
    """
    if int(grbl.get(22, 0)) != 1 or not all(k in grbl for k in (130, 131)):
        return None
    m = float(grbl.get(27, 1.0)) + 1.0
    if grbl[130] <= 2 * m or grbl[131] <= 2 * m:
        return None
    return (-float(grbl[130]) + m, -m, -m)


# ---------------------------------------------------------------------------- statistics

@dataclass
class Stats:
    strokes: int = 0
    draw_mm: float = 0.0
    travel_mm: float = 0.0
    pen_lifts: int = 0
    lines: int = 0
    seconds: float = 0.0
    bounds: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "strokes": self.strokes, "draw_mm": round(self.draw_mm, 1),
            "travel_mm": round(self.travel_mm, 1), "pen_lifts": self.pen_lifts,
            "lines": self.lines, "seconds": round(self.seconds, 1),
            "bounds": [round(v, 2) for v in self.bounds], "notes": self.notes,
        }


def _trapezoid_time(length: float, v0: float, v1: float, v: float, a: float) -> float:
    if length <= 0:
        return 0.0
    da = max(0.0, (v * v - v0 * v0) / (2 * a))
    dd = max(0.0, (v * v - v1 * v1) / (2 * a))
    if da + dd <= length:
        return (v - v0) / a + (v - v1) / a + (length - da - dd) / v
    vp = math.sqrt(max((2 * a * length + v0 * v0 + v1 * v1) / 2, max(v0, v1) ** 2))
    return max((vp - v0) / a + (vp - v1) / a, length / max(vp, 1e-6))


def _polyline_time(poly: Polyline, v: float, a: float, junction_dev: float) -> float:
    """GRBL-like model: junction speed from the turn angle, forward/backward accel passes."""
    n = len(poly) - 1
    if n <= 0:
        return 0.0
    seg = [math.dist(poly[i], poly[i + 1]) for i in range(n)]
    vj = [0.0] * (n + 1)  # speed at each vertex; 0 at the ends (pen up/down)
    for i in range(1, n):
        ax, ay = poly[i][0] - poly[i - 1][0], poly[i][1] - poly[i - 1][1]
        bx, by = poly[i + 1][0] - poly[i][0], poly[i + 1][1] - poly[i][1]
        la, lb = math.hypot(ax, ay), math.hypot(bx, by)
        if la < 1e-9 or lb < 1e-9:
            continue
        cos_theta = -(ax * bx + ay * by) / (la * lb)
        if cos_theta < -0.999999:
            vj[i] = v  # straight on
            continue
        sin_half = math.sqrt(max(0.0, 0.5 * (1.0 - cos_theta)))
        if sin_half >= 0.999999:
            vj[i] = 0.0
            continue
        vj[i] = min(v, math.sqrt(a * junction_dev * sin_half / (1.0 - sin_half)))
    for i in range(1, n + 1):  # forward pass: can't exceed what acceleration allows
        vj[i] = min(vj[i], math.sqrt(vj[i - 1] ** 2 + 2 * a * seg[i - 1]))
    for i in range(n - 1, -1, -1):  # backward pass
        vj[i] = min(vj[i], math.sqrt(vj[i + 1] ** 2 + 2 * a * seg[i]))
    return sum(_trapezoid_time(seg[i], vj[i], vj[i + 1], v, a) for i in range(n))


def statistics(
    strokes: list[Polyline],
    o: EmitOptions,
    travel_rate: float,
    z_rate: float,
    accel_xy: float,
    accel_z: float,
    junction_dev: float = 0.010,
    start: Point = (0.0, 0.0),
) -> Stats:
    st = Stats(strokes=len(strokes), pen_lifts=len(strokes))
    v_draw = o.draw_feed / 60.0
    v_travel = travel_rate / 60.0
    v_zup = z_rate / 60.0
    v_zdown = min(o.pen_down_feed, z_rate) / 60.0
    dz = abs(o.pen_up_z - o.pen_down_z)
    t = _trapezoid_time(abs(o.pen_up_z), 0, 0, v_zup, accel_z)
    cur = start
    xs: list[float] = []
    ys: list[float] = []
    for poly in strokes:
        d = math.dist(cur, poly[0])
        st.travel_mm += d
        t += _trapezoid_time(d, 0, 0, v_travel, accel_xy)
        t += _trapezoid_time(dz, 0, 0, v_zdown, accel_z) + _trapezoid_time(dz, 0, 0, v_zup, accel_z)
        st.draw_mm += sum(math.dist(poly[i], poly[i + 1]) for i in range(len(poly) - 1))
        t += _polyline_time(poly, v_draw, accel_xy, junction_dev)
        cur = poly[-1]
        xs += [p[0] for p in poly]
        ys += [p[1] for p in poly]
    park = {"origin": (0.0, 0.0), "back_left": (0.0, o.page_h)}.get(o.park)
    if o.park == "back_left" and o.park_machine is not None:
        # The rise to the top; the corner's work position isn't known here, so (0, page_h) stands in
        t += _trapezoid_time(abs(o.park_machine[2]), 0, 0, v_zup, accel_z)
    if park is not None:
        d = math.dist(cur, park)
        st.travel_mm += d
        t += _trapezoid_time(d, 0, 0, v_travel, accel_xy)
    st.seconds = t
    if xs:
        st.bounds = (min(xs), min(ys), max(xs), max(ys))
    return st


# ---------------------------------------------------------------------------- uploaded G-code

WORD = re.compile(r"([A-Z])([-+]?(?:\d+\.?\d*|\.\d+))")


def scan_gcode(lines: list[str]) -> dict:
    """Work-coordinate extents of an uploaded G-code file, plus warnings.

    Tracks G90/G91 and G0-G3 end points (arcs by end point only). Lines that use machine
    coordinates (G53) or change offsets (G10/G92) are reported, not interpreted.
    """
    absolute = True
    pos = [0.0, 0.0, 0.0]
    lo = [math.inf] * 3
    hi = [-math.inf] * 3
    warnings: set[str] = set()
    pen_down_moves = 0
    draw: list[list[tuple[float, float]]] = []
    travel: list[list[tuple[float, float]]] = []
    drawing = False
    known = [False, False, False]
    for raw in lines:
        text = re.sub(r"\(.*?\)", "", raw.upper()).split(";")[0].replace(" ", "")
        if not text:
            continue
        words = WORD.findall(text)
        gs = [float(v) for k, v in words if k == "G"]
        ms = [int(float(v)) for k, v in words if k == "M"]
        if 90 in gs:
            absolute = True
        if 91 in gs:
            absolute = False
        if 20 in gs:
            warnings.add("File uses inches (G20). This plotter expects millimetres; check the size.")
        if 53 in gs:
            warnings.add("File uses machine coordinates (G53): the envelope check can't verify those lines.")
        if 10 in gs or 92 in gs:
            warnings.add("File changes work offsets (G10/G92): the envelope check may be wrong.")
        if 28 in gs or 30 in gs:
            warnings.add("File uses G28/G30 predefined positions.")
        if any(m in (3, 4) for m in ms) or any(k == "S" for k, _ in words):
            warnings.add("File has M3/M4/S spindle or servo commands: this plotter lifts the pen with Z, "
                         "they do nothing.")
        moved = False
        prev = list(pos)
        for k, v in words:
            if k in "XYZ" and 10 not in gs and 92 not in gs and 53 not in gs:
                i = "XYZ".index(k)
                pos[i] = float(v) if absolute else pos[i] + float(v)
                known[i] = known[i] or absolute
                moved = True
        if moved:
            for i in range(3):
                if known[i]:
                    lo[i] = min(lo[i], pos[i])
                    hi[i] = max(hi[i], pos[i])
            if not (known[0] and known[1]):
                drawing = False
                continue
            down = pos[2] <= 0 and prev[2] <= 0
            if (pos[0], pos[1]) != (prev[0], prev[1]):
                a, b = (prev[0], prev[1]), (pos[0], pos[1])
                if down:
                    if drawing and draw and draw[-1][-1] == a:
                        draw[-1].append(b)
                    else:
                        draw.append([a, b])
                    pen_down_moves += 1
                else:
                    travel.append([a, b])
            drawing = down
    ranges = [(lo[i], hi[i]) if lo[i] <= hi[i] else (0.0, 0.0) for i in range(3)]
    return {"ranges": ranges, "warnings": sorted(warnings), "pen_down_moves": pen_down_moves,
            "draw": draw, "travel": travel}
