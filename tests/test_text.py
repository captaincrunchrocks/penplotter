"""Typed text -> Hershey strokes -> SVG -> prepared job."""

import pytest

from plotter import config
from plotter.geometry.svg import load_svg
from plotter.geometry.text import FONTS, TextOptions, layout, to_svg


def test_every_font_draws_ascii():
    for name in FONTS:
        res = layout(TextOptions("Hello, World! 0123 ?@#", font=name), 300)
        assert len(res.polylines) > 10, name
        assert not res.warnings


def test_size_and_position():
    res = layout(TextOptions("H", size=10), 100)
    ys = [y for p in res.polylines for _, y in p]
    assert min(ys) == pytest.approx(0, abs=1e-6) and max(ys) == pytest.approx(10)  # capital = 10 mm
    xs = [x for p in res.polylines for x, _ in p]
    assert min(xs) >= 0


def test_wrapping_and_alignment():
    text = "the quick brown fox jumps over the lazy dog " * 4
    res = layout(TextOptions(text, size=5), 100)
    assert len(res.lines) > 2
    assert max(x for p in res.polylines for x, _ in p) <= 100 + 1e-6
    right = layout(TextOptions("hi", size=5, align="right"), 100)
    assert max(x for p in right.polylines for x, _ in p) == pytest.approx(100, abs=1.5)
    nowrap = layout(TextOptions(text, size=5, wrap=False), 100)
    assert len(nowrap.lines) == 1 and any("Wrap" in w for w in nowrap.warnings)


def test_long_word_is_split_and_newlines_kept():
    res = layout(TextOptions("x" * 200 + "\nsecond line", size=5), 50)
    assert len(res.lines) >= 4 and res.lines[-1] == "second line"


def test_unsupported_characters_reported():
    res = layout(TextOptions("Hello مرحبا “ok”"), 200)
    assert any("not in the plotter fonts" in w for w in res.warnings)
    assert res.lines[0].startswith("Hello")


def test_too_tall_warns():
    res = layout(TextOptions("a\n" * 30, size=10), 100, area_h=120)
    assert any("run off the paper" in w for w in res.warnings)


def test_validation():
    with pytest.raises(ValueError, match="Type some text"):
        layout(TextOptions("   "), 100)
    with pytest.raises(ValueError, match="Letter height"):
        layout(TextOptions("x", size=500), 100)


def test_svg_round_trip(tmp_path):
    res = layout(TextOptions("AB", size=10), 100)
    f = tmp_path / "t.svg"
    f.write_text(to_svg(res.polylines, 210, 148, 10, 10, title="<AB>"))
    art = load_svg(f, 0.05)
    assert art.width == pytest.approx(210) and art.height == pytest.approx(148)
    ys = [y for p in art.polylines for _, y in p]
    assert min(ys) == pytest.approx(10, abs=0.01)


def test_text_api_to_prepared_job(tmp_path, monkeypatch, sim):
    from plotter.grbl.controller import Controller
    from plotter.web.routes import create_app

    monkeypatch.setattr(config.Path, "home", lambda: tmp_path)
    app = create_app(Controller(lambda port: sim), config.Settings(), simulated=True)
    c = app.test_client()
    assert "Simple" in c.get("/api/text/fonts").json["fonts"]
    r = c.post("/api/text", json={"text": "Top line\nBottom", "size": 8, "page": "a5_landscape", "margin": 10})
    assert r.status_code == 200, r.json
    name = r.json["name"]
    assert name.startswith("text_Top_line") and name.endswith(".svg")
    p = c.post("/api/prepare", json={"file": name, "page": "a5_landscape", "fit": "false", "margin": 10})
    assert p.status_code == 200, p.json
    job = p.json["job"]
    assert not [w for w in job["warnings"] if "outside the paper" in w]
    # first line at the back of the paper: work Y near page height - margin
    ys = [pt[1] for stroke in job["preview"]["draw"] for pt in stroke]
    assert max(ys) == pytest.approx(148 - 10, abs=0.2)
    assert c.post("/api/text", json={"text": ""}).status_code == 400
