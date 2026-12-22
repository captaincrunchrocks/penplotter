#!/usr/bin/env python3
"""Lay the card PDFs out on A5 for a pen plotter.

Sheet: A5 landscape, 210 x 148 mm, folded at x = 105 mm into an A6 card.
Art goes on the right half, which is the front cover once folded.

Usage: make_cards.py OUT_DIR card.pdf [card.pdf ...]
Needs: pdftocairo (poppler), vpype
"""
import re, subprocess, sys, tempfile
from pathlib import Path
import numpy as np
import vpype as vp
import vpype_cli

W, H, FOLD = 210.0, 148.0, 105.0      # mm
MARGIN = 10.0                         # mm, clear border around the art
SRC = (16.1, 110.5, 13.0, 168.5)      # mm, art bounds shared by the six designs
SCALE = min((FOLD - 2 * MARGIN) / (SRC[1] - SRC[0]), (H - 2 * MARGIN) / (SRC[3] - SRC[2]))
MM = vp.convert_length("1mm")


def read(pdf):
    """Stroked polylines in the PDF's own mm coordinates."""
    with tempfile.TemporaryDirectory() as t:
        svg = Path(t) / "a.svg"
        subprocess.run(["pdftocairo", "-svg", pdf, svg], check=True)
        text = svg.read_text()
    out = []
    for d in re.findall(r'<path fill="none"[^>]*? d="([^"]*)"', text):
        if set(re.findall("[A-Z]", d)) - set("MLZ"):
            sys.exit(f"{pdf}: curves are not supported")
        for sub in d.split("M")[1:]:
            p = [complex(float(a), float(b)) for a, b in re.findall(r"(-?[\d.]+) (-?[\d.]+)", sub)]
            if "Z" in sub and p[0] != p[-1] and len(re.findall("L", sub)) == len(p) - 1:
                p.append(p[0])
            out.append(np.array(p))
    return out


def place(lines):
    src_mid = complex((SRC[0] + SRC[1]) / 2, (SRC[2] + SRC[3]) / 2)
    return [((p - src_mid) * SCALE + complex(FOLD * 1.5, H / 2)) * MM for p in lines]


def write(lines, path, optimise=True):
    doc = vp.Document(page_size=(W * MM, H * MM))
    doc.add(vp.LineCollection(lines), 1)
    if optimise:
        doc = vpype_cli.execute("linemerge -t 0.05mm linesort linesimplify -t 0.01mm", doc)
    doc.layers[1].set_property(vp.METADATA_FIELD_COLOR, vp.Color("black"))
    doc.layers[1].set_property(vp.METADATA_FIELD_PEN_WIDTH, 0.5 * MM)
    with open(path, "w") as f:
        vp.write_svg(f, doc, page_size=(W * MM, H * MM), color_mode="none", source_string="")
    return doc


def main():
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    for pdf in sys.argv[2:]:
        name = re.sub(r".*christmas-card-|-v\d+$", "", Path(pdf).stem)
        doc = write(place(read(pdf)), out / f"{name}-a5.svg")
        x0, y0, x1, y1 = (v / MM for v in doc.bounds())
        assert x0 >= FOLD + MARGIN - .5 and x1 <= W - MARGIN + .5 and y0 >= MARGIN - .5 and y1 <= H - MARGIN + .5, name
        print(f"{name}: x {x0:.1f}-{x1:.1f}, y {y0:.1f}-{y1:.1f} mm, {len(doc.layers[1])} pen-downs, "
              f"draw {doc.length()/MM/1000:.2f} m, travel {doc.pen_up_length()/MM/1000:.2f} m")
    # Alignment sheet: corner marks 5 mm in from each paper edge, plus fold ticks.
    m, l, c = 5, 8, []
    for x, sx in ((m, 1), (W - m, -1)):
        for y, sy in ((m, 1), (H - m, -1)):
            c.append(np.array([complex(x + sx * l, y), complex(x, y), complex(x, y + sy * l)]) * MM)
    for y in (m, H - m - l):
        c.append(np.array([complex(FOLD, y), complex(FOLD, y + l)]) * MM)
    write(c, out / "alignment-test-a5.svg", optimise=False)


main()
