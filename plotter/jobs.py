"""Prepare jobs: SVG or G-code file -> checked G-code + preview + statistics.

A prepared job is saved under ~/plotter-data/prepared/ so it survives a browser refresh.
Nothing here talks to the machine; starting a job is a separate, explicit action.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .config import Settings
from .geometry.gcode import EmitOptions, emit, park_machine_xyz, scan_gcode, statistics
from .geometry.pipeline import (
    PageSpec,
    envelope_problems,
    join_strokes,
    machine_size,
    order_strokes,
    out_of_page,
    page_spec,
    place_on_page,
    simplify,
)
from .geometry.svg import load_svg

ALLOWED_EXT = {".svg", ".gcode", ".nc", ".ngc", ".gc", ".txt"}


def safe_filename(name: str) -> str:
    name = Path(name).name  # strip any directory parts
    stem, ext = Path(name).stem, Path(name).suffix.lower()
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._") or "file"
    return f"{stem[:80]}{ext}"


@dataclass
class PlotOptions:
    page: str = "a5_portrait"
    custom_w: float = 0.0
    custom_h: float = 0.0
    margin: float | None = None  # None -> settings.margin
    fit: bool = True
    rotation: int = 0
    mirror: bool = False
    draw_feed: float | None = None  # None -> settings
    travel_feed: float | None = None

    @classmethod
    def from_dict(cls, d: dict) -> PlotOptions:
        o = cls()
        for k in ("page",):
            if k in d:
                setattr(o, k, str(d[k]))
        for k in ("custom_w", "custom_h"):
            if d.get(k) not in (None, ""):
                setattr(o, k, float(d[k]))
        for k in ("margin", "draw_feed", "travel_feed"):
            if d.get(k) not in (None, ""):
                setattr(o, k, float(d[k]))
        if "rotation" in d:
            o.rotation = int(d["rotation"]) % 360
        for k in ("fit", "mirror"):
            if k in d:
                setattr(o, k, d[k] in (True, "true", "1", 1, "on"))
        return o


@dataclass
class Prepared:
    id: str
    source: str
    kind: str  # svg | gcode
    gcode_file: str
    page: dict
    stats: dict
    warnings: list[str]
    ranges: list[list[float]]  # work-coordinate [min,max] for X, Y, Z
    preview: dict = field(default_factory=dict)
    created: float = field(default_factory=time.time)

    def summary(self) -> dict:
        d = asdict(self)
        d.pop("preview")
        return d


def _round_polys(polys, digits: int = 2, max_points: int = 150_000) -> list[list[list[float]]]:
    total = sum(len(p) for p in polys)
    step = max(1, total // max_points)
    out = []
    for poly in polys:
        pts = poly[::step] if step > 1 else poly
        if step > 1 and pts[-1] != poly[-1]:
            pts = list(pts) + [poly[-1]]
        out.append([[round(x, digits), round(y, digits)] for x, y in pts])
    return out


def make_text_svg(text_opts, opts: PlotOptions, s: Settings, out_dir: Path,
                  grbl: dict[int, float] | None = None) -> dict:
    """Typed text -> an SVG file the size of the page, ready for prepare_svg with 'Actual size'.

    The text is laid out inside the margins; long lines wrap at the margin.
    """
    from .geometry.text import layout, to_svg

    page = page_spec(opts.page, opts.custom_w, opts.custom_h, machine_size(grbl))
    turned = (opts.rotation + page.extra_rotation) % 180 == 90  # art is laid out before turning
    art_w, art_h = (page.height, page.width) if turned else (page.width, page.height)
    margin = s.margin if opts.margin is None else opts.margin
    area_w, area_h = art_w - 2 * margin, art_h - 2 * margin
    if area_w <= 0 or area_h <= 0:
        raise ValueError("The margin is too large for the page.")
    res = layout(text_opts, area_w, area_h)
    first = " ".join(res.lines[0].split()[:4]) if res.lines else "text"
    name = safe_filename(f"text_{first}_{int(time.time()) % 100000}.svg")
    (out_dir / name).write_text(to_svg(res.polylines, art_w, art_h, margin, margin, title=text_opts.text[:80]),
                                encoding="utf-8")
    return {"name": name, "lines": len(res.lines), "warnings": res.warnings,
            "size_mm": [round(res.width, 1), round(res.height, 1)]}


def prepare_svg(path: Path, opts: PlotOptions, s: Settings, grbl: dict[int, float], out_dir: Path) -> Prepared:
    page: PageSpec = page_spec(opts.page, opts.custom_w, opts.custom_h, machine_size(grbl))
    art = load_svg(path, s.tolerance)
    warnings = list(art.warnings)
    margin = s.margin if opts.margin is None else opts.margin
    placed = place_on_page(art.polylines, art.width, art.height, page, margin, opts.fit, opts.rotation, opts.mirror)
    problems = out_of_page(placed, page)
    if problems:
        warnings.append("Artwork is outside the paper: " + "; ".join(problems) + ". Use 'Fit to page'.")
    before = sum(len(p) for p in placed)
    simplified = [simplify(p, s.min_segment) for p in placed]
    simplified = [p for p in simplified if len(p) > 1]
    after = sum(len(p) for p in simplified)
    ordered = order_strokes(simplified, (0.0, 0.0))
    strokes = join_strokes(ordered, s.join_distance)

    draw_feed = opts.draw_feed or s.draw_feed
    eo = EmitOptions(
        pen_up_z=s.pen_up_z, pen_down_z=s.pen_down_z, pen_down_feed=s.pen_down_feed,
        draw_feed=draw_feed, park=s.park, page_h=page.height, title=path.name,
        park_machine=park_machine_xyz(grbl),
    )
    lines = emit(strokes, eo)
    travel_rate = opts.travel_feed or min(grbl.get(110, s.travel_feed), grbl.get(111, s.travel_feed))
    z_rate = grbl.get(112, 1000.0)
    accel_xy = min(grbl.get(120, s.accel_xy), grbl.get(121, s.accel_xy))
    accel_z = grbl.get(122, s.accel_z)
    st = statistics(strokes, eo, travel_rate, z_rate, accel_xy, accel_z, grbl.get(11, 0.010))
    st.lines = len(lines)
    if before:
        st.notes.append(f"Simplified {before} points to {after}.")
    if draw_feed > grbl.get(110, 1e9) or draw_feed > grbl.get(111, 1e9):
        warnings.append(f"Draw speed {draw_feed:g} mm/min is above GRBL's max rate: GRBL will cap it.")

    x0, y0, x1, y1 = st.bounds
    park_y = page.height if s.park == "back_left" and eo.park_machine is None else 0.0
    ranges = [[min(x0, 0.0), max(x1, 0.0)], [min(y0, 0.0), max(y1, park_y)],
              [s.pen_down_z, s.pen_up_z]]
    travel = []
    cur = (0.0, 0.0)
    for poly in strokes:
        travel.append([cur, poly[0]])
        cur = poly[-1]
    job_id = f"{int(time.time())}_{path.stem}"
    gfile = out_dir / f"{job_id}.gcode"
    gfile.write_text("\n".join(lines) + "\n", encoding="ascii")
    prepared = Prepared(
        id=job_id, source=path.name, kind="svg", gcode_file=gfile.name,
        page={"name": opts.page, "width": page.width, "height": page.height},
        stats=st.to_dict(), warnings=warnings, ranges=ranges,
        preview={"draw": _round_polys(strokes), "travel": _round_polys(travel)},
    )
    _save_meta(prepared, out_dir)
    return prepared


def prepare_gcode(path: Path, s: Settings, out_dir: Path) -> Prepared:
    text = path.read_text(encoding="ascii", errors="replace")
    lines = text.splitlines()
    scan = scan_gcode(lines)
    warnings = list(scan["warnings"])
    if scan["pen_down_moves"] == 0:
        warnings.append("No pen-down moves found (Z <= 0). Is this file made for Z pen lift?")
    job_id = f"{int(time.time())}_{path.stem}"
    gfile = out_dir / f"{job_id}.gcode"
    gfile.write_text("\n".join(lines) + "\n", encoding="ascii")
    draw_len = sum(
        sum(((p[i + 1][0] - p[i][0]) ** 2 + (p[i + 1][1] - p[i][1]) ** 2) ** 0.5 for i in range(len(p) - 1))
        for p in scan["draw"]
    )
    travel_len = sum(((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5 for a, b in scan["travel"])
    est = draw_len / (s.draw_feed / 60) + travel_len / (s.travel_feed / 60)
    (rx, ry, rz) = scan["ranges"]
    prepared = Prepared(
        id=job_id, source=path.name, kind="gcode", gcode_file=gfile.name,
        page={"name": "gcode", "width": max(rx[1], 1.0), "height": max(ry[1], 1.0)},
        stats={"strokes": len(scan["draw"]), "draw_mm": round(draw_len, 1), "travel_mm": round(travel_len, 1),
               "pen_lifts": len(scan["draw"]), "lines": len(lines), "seconds": round(est, 1),
               "bounds": [rx[0], ry[0], rx[1], ry[1]], "notes": ["Time is a rough estimate for G-code files."]},
        warnings=warnings, ranges=[list(rx), list(ry), list(rz)],
        preview={"draw": _round_polys(scan["draw"]), "travel": _round_polys(scan["travel"])},
    )
    _save_meta(prepared, out_dir)
    return prepared


def _save_meta(p: Prepared, out_dir: Path) -> None:
    (out_dir / f"{p.id}.json").write_text(json.dumps(asdict(p)), encoding="utf-8")


def load_prepared(job_id: str, out_dir: Path) -> Prepared:
    if not re.fullmatch(r"[A-Za-z0-9._-]+", job_id):
        raise ValueError("Bad job id")
    data = json.loads((out_dir / f"{job_id}.json").read_text(encoding="utf-8"))
    return Prepared(**data)


def check_envelope(p: Prepared, wco, travel=None) -> list[str]:
    kwargs = {"travel": travel} if travel else {}
    return envelope_problems(tuple(p.ranges[0]), tuple(p.ranges[1]), tuple(p.ranges[2]), wco, **kwargs)


def frame_gcode(width: float, height: float, pen_up_z: float) -> list[str]:
    """Trace the page outline with the pen UP, so the owner can check the paper position."""
    w, h = f"{width:.3f}", f"{height:.3f}"
    return ["G21", "G90", "G54", f"G0Z{pen_up_z:.3f}", "G0X0Y0", f"G0X{w}Y0", f"G0X{w}Y{h}",
            f"G0X0Y{h}", "G0X0Y0"]
