import math

import pytest

from plotter.geometry.gcode import EmitOptions, emit, scan_gcode, statistics
from plotter.geometry.pipeline import (
    PageSpec,
    bbox,
    envelope_problems,
    join_strokes,
    order_strokes,
    page_spec,
    place_on_page,
    polyline_length,
    simplify,
)
from plotter.geometry.svg import load_svg


def test_svg_units_mm(files):
    art = load_svg(files / "calibration_square.svg")
    assert art.width == pytest.approx(120) and art.height == pytest.approx(120)
    x0, y0, x1, y1 = bbox(art.polylines)
    assert (x1 - x0, y1 - y0) == (pytest.approx(100), pytest.approx(100))


def test_y_flip_puts_top_of_artwork_at_the_back(files):
    """Brief 5: the F's bar (top of the SVG) must be at the back = high work Y."""
    art = load_svg(files / "letter_F.svg")
    page = PageSpec(210, 148)
    placed = place_on_page(art.polylines, art.width, art.height, page, fit=False)
    stem = next(p for p in placed if len(p) == 3)  # M5 55 L5 5 L35 5
    bottom_of_stem, top_of_stem, end_of_bar = stem
    assert top_of_stem[1] > bottom_of_stem[1]  # top is further back
    assert top_of_stem[1] == pytest.approx(148 - 5)
    assert end_of_bar == (pytest.approx(35), pytest.approx(143))
    assert bottom_of_stem == (pytest.approx(5), pytest.approx(148 - 55))


def test_fit_and_margin(files):
    art = load_svg(files / "letter_F.svg")
    page = page_spec("a5_landscape")
    placed = place_on_page(art.polylines, art.width, art.height, page, margin=10, fit=True)
    x0, y0, x1, y1 = bbox(placed)
    assert y0 == pytest.approx(10) and y1 == pytest.approx(138)  # height-limited
    assert (x0 + x1) / 2 == pytest.approx(105)  # centred


def test_rotation_90_clockwise():
    # a horizontal line at the top of a 100x50 doc, rotated 90 cw, becomes a vertical line on the right
    polys = [[(0.0, 0.0), (100.0, 0.0)]]
    placed = place_on_page(polys, 100, 50, PageSpec(50, 100), margin=0, fit=False, rotation=90)
    (ax, ay), (bx, by) = placed[0]
    assert ax == pytest.approx(50) and bx == pytest.approx(50)
    assert ay == pytest.approx(100) and by == pytest.approx(0)


def test_a5_rotated_is_rotated_artwork_on_landscape_paper():
    p = page_spec("a5_rotated")
    assert (p.width, p.height, p.extra_rotation) == (210, 148, 90)


def test_a5_portrait_fits_and_larger_pages_are_refused():
    p = page_spec("a5_portrait")
    assert (p.width, p.height, p.extra_rotation) == (148, 210, 0)
    assert page_spec("custom", 148, 210).height == 210
    with pytest.raises(ValueError):
        page_spec("custom", 210, 297)  # A4 portrait is deeper than the Y (gantry) travel
    assert page_spec("custom", 297, 210).width == 297  # A4 landscape fits the 330 x 220 rebuild


def test_mirror():
    placed = place_on_page([[(0.0, 0.0), (10.0, 0.0)]], 100, 10, PageSpec(100, 10), margin=0, fit=False, mirror=True)
    assert placed[0][0][0] == pytest.approx(100) and placed[0][1][0] == pytest.approx(90)


def test_simplify_keeps_ends_and_length():
    poly = [(i * 0.01, math.sin(i * 0.01)) for i in range(1000)]
    s = simplify(poly, 0.1)
    assert s[0] == poly[0] and s[-1] == poly[-1]
    assert len(s) < 150
    assert polyline_length(s) == pytest.approx(polyline_length(poly), rel=2e-3)


def test_simplify_merges_collinear():
    poly = [(float(i), 0.0) for i in range(50)]
    assert simplify(poly, 0.1) == [(0.0, 0.0), (49.0, 0.0)]


def test_simplify_keeps_reversal():
    poly = [(0.0, 0.0), (10.0, 0.0), (5.0, 0.0)]
    assert simplify(poly, 0.1) == poly


def test_order_keeps_every_stroke_and_length():
    import random

    rnd = random.Random(1)
    def pt():
        return (rnd.uniform(0, 200), rnd.uniform(0, 140))

    polys = [[pt(), pt()] for _ in range(500)]
    out = order_strokes(polys)
    assert len(out) == len(polys)
    assert sum(map(polyline_length, out)) == pytest.approx(sum(map(polyline_length, polys)))
    as_sets = sorted(tuple(sorted(p)) for p in polys)
    assert sorted(tuple(sorted(p)) for p in out) == as_sets

    def travel(seq):
        cur, t = (0, 0), 0.0
        for p in seq:
            t += math.dist(cur, p[0])
            cur = p[-1]
        return t
    assert travel(out) < travel(polys) / 3


def test_order_reverses_strokes():
    out = order_strokes([[(100.0, 0.0), (0.0, 0.0)]])
    assert out[0][0] == (0.0, 0.0)


def test_join_touching_strokes():
    out = join_strokes([[(0, 0), (1, 0)], [(1, 0), (2, 0)], [(5, 5), (6, 6)]])
    assert out == [[(0, 0), (1, 0), (2, 0)], [(5, 5), (6, 6)]]


def test_envelope_ok_and_out():
    wco = (-230.0, -170.0, -20.0)  # front-left of paper near the front-left of the machine
    travel = (249.0, 198.0, 32.0)
    assert envelope_problems((0, 210), (0, 148), (-0.5, 5), wco, travel) == []
    problems = envelope_problems((0, 210), (0, 148), (-0.5, 5), (-200.0, -170.0, -20.0), travel)
    assert any("X right" in p and "10.0" in p for p in problems)
    problems = envelope_problems((0, 10), (0, 10), (-0.5, 5), (-245.0, -197.0, -2.0), travel)
    assert any("Z top" in p for p in problems)


def test_emitter_golden():
    lines = emit([[(0, 0), (10, 0), (10, 10)], [(20, 20), (30.0004, 20)]],
                 EmitOptions(pen_up_z=5, pen_down_z=-0.5, pen_down_feed=500, draw_feed=1200, park="origin"))
    assert lines == [
        "G21", "G90", "G54", "G0 Z5",
        "G0 X0 Y0", "G1 Z-0.5 F500", "G1 X10 F1200", "G1 Y10", "G0 Z5",
        "G0 X20 Y20", "G1 Z-0.5 F500", "G1 X30 F1200", "G0 Z5",
        "G0 X0 Y0",
    ]
    assert all(len(line) <= 80 for line in lines)
    assert not any(line.startswith(("M3", "M4", "M5")) for line in lines)  # no servo pen lift


def test_statistics():
    o = EmitOptions(draw_feed=600)
    st = statistics([[(0, 0), (100, 0)]], o, travel_rate=3000, z_rate=1000, accel_xy=500, accel_z=300)
    assert st.draw_mm == pytest.approx(100)
    assert st.travel_mm == pytest.approx(100)  # back to origin
    assert 10 < st.seconds < 20  # 100 mm at 10 mm/s plus lifts and travel


def test_scan_gcode():
    res = scan_gcode(["G21 G90", "G0 Z5", "G0 X10 Y10", "G1 Z-0.5 F300", "G1 X20 F1000", "G0 Z5", "M3 S90"])
    assert res["ranges"][0] == (10, 20)
    assert res["draw"] == [[(10.0, 10.0), (20.0, 10.0)]]
    assert any("M3" in w for w in res["warnings"])


def test_a4_portrait_needs_the_machine_travel():
    assert page_spec("a4_portrait", machine=(220, 330)).height == 297
    assert page_spec("a4_rotated", machine=(220, 330)).extra_rotation == 90
    with pytest.raises(ValueError, match="larger than the drawing area"):
        page_spec("a4_portrait", machine=(220, 280))


def test_park_back_left_raises_pen_to_top_first():
    from plotter.geometry.gcode import park_machine_xyz
    grbl = {22: 1, 27: 2.0, 130: 330.0, 131: 220.0, 132: 32.0}
    pm = park_machine_xyz(grbl)
    assert pm == (-327.0, -3.0, -3.0)  # left end, back end, top: pull-off + 1 mm inside each
    lines = emit([[(0, 0), (10, 0)]], EmitOptions(park="back_left", page_h=210, park_machine=pm))
    assert lines[-2:] == ["G53 G0 Z-3", "G53 G0 X-327 Y-3"]  # Z up before any XY move
    # Homing off: no machine coordinates, so park at the paper's back-left at pen-up height
    assert park_machine_xyz({**grbl, 22: 0}) is None
    lines = emit([[(0, 0), (10, 0)]], EmitOptions(park="back_left", page_h=210))
    assert lines[-1] == "G0 X0 Y210"
