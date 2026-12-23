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
PRINT_W, PRINT_H = 80.0, 113.0        # mm, printable area, centred on the front cover
PEN = 0.5                             # mm, ink width, kept inside the printable area
TEXT = 0.99                           # target text scale (source units are mm)
ART_MAX = 0.823                       # largest scale for the drawing
WORD_GAP, WORD_GAP_LONG = 4.5, 2.6     # source mm between words; the long line is tighter
GAP_ART, GAP_LINES, GAP_FROM = 4.0, 2.0, 3.5  # mm
SLOT_TO = 11.0                        # source mm, same "To" line height on every card
MM = vp.convert_length("1mm")


def read(pdf):
    """Groups of stroked polylines in the PDF's own mm: To, drawing, greeting, From."""
    with tempfile.TemporaryDirectory() as t:
        svg = Path(t) / "a.svg"
        subprocess.run(["pdftocairo", "-svg", pdf, svg], check=True)
        text = svg.read_text()
    out = []
    for d in re.findall(r'<path fill="none"[^>]*? d="([^"]*)"', text):
        if set(re.findall("[A-Z]", d)) - set("MLZ"):
            sys.exit(f"{pdf}: curves are not supported")
        group = []
        for sub in d.split("M")[1:]:
            p = [complex(float(a), float(b)) for a, b in re.findall(r"(-?[\d.]+) (-?[\d.]+)", sub)]
            if "Z" in sub and p[0] != p[-1] and len(re.findall("L", sub)) == len(p) - 1:
                p.append(p[0])
            group.append(np.array(p))
        out.append(group)
    return out


def clusters(lines, axis, gap):
    """Split lines into groups separated by more than `gap` along x or y."""
    key = (lambda p: p.real) if axis == "x" else (lambda p: p.imag)
    out, end = [], None
    for p in sorted(lines, key=lambda p: key(p).min()):
        if end is None or key(p).min() - end > gap:
            out.append([])
            end = key(p).max()
        out[-1].append(p)
        end = max(end, key(p).max())
    return out


def box(lines):
    z = np.concatenate(lines)
    return z.real.min(), z.imag.min(), z.real.max(), z.imag.max()


def fit(lines, scale, top):
    """Scale lines, centre them on the front cover, top edge at `top` mm."""
    x0, y0, x1, _ = box(lines)
    return [(p - complex((x0 + x1) / 2, y0)) * scale + complex(FOLD * 1.5, top) for p in lines]


def tighten(lines, gap):
    """Close up the word gaps of one line of text."""
    out, x = [], 0.0
    for word in clusters(lines, "x", 1.5):
        x0, _, x1, _ = box(word)
        out += [p - x0 + x for p in word]
        x += x1 - x0 + gap
    return out


def place(groups):
    to, art, greeting, sender = groups
    max_w, max_h = PRINT_W - PEN, PRINT_H - PEN
    texts = [tighten(t, WORD_GAP_LONG if i == 2 else WORD_GAP)
             for i, t in enumerate([to, *clusters(greeting, "y", 1), sender])]
    scales = [min(TEXT, max_w / (box(t)[2] - box(t)[0])) for t in texts]
    heights = [(box(t)[3] - box(t)[1]) * s for t, s in zip(texts, scales)]
    top, bottom = (H - max_h) / 2, (H + max_h) / 2

    # Text is anchored to the top and bottom of the printable area.
    out = fit(texts[0], scales[0], top)
    y = bottom
    for i, gap in ((3, GAP_FROM), (2, GAP_LINES), (1, GAP_ART)):
        out += fit(texts[i], scales[i], y - heights[i])
        y -= heights[i] + gap
    slot0, slot1 = top + SLOT_TO * TEXT + GAP_ART, y

    # A caption under the drawing counts as text, so it is scaled like text.
    rows = clusters(art, "y", 3)
    caption = rows.pop() if len(rows) > 1 and box(rows[-1])[3] - box(rows[-1])[1] < 8 else None
    art = [p for r in rows for p in r]
    extra = (box(caption)[3] - box(caption)[1]) * TEXT + 3 if caption else 0
    x0, y0, x1, y1 = box(art)
    s = min(ART_MAX, max_w / (x1 - x0), (slot1 - slot0 - extra) / (y1 - y0))
    y = slot0 + (slot1 - slot0 - extra - (y1 - y0) * s) / 2
    out += fit(art, s, y)
    if caption:
        out += fit(caption, TEXT, y + (y1 - y0) * s + 3)
    return [p * MM for p in out]


def write(lines, path, optimise=True, size=(W, H)):
    doc = vp.Document(page_size=(size[0] * MM, size[1] * MM))
    doc.add(vp.LineCollection(lines), 1)
    if optimise:
        doc = vpype_cli.execute("linemerge -t 0.05mm linesort linesimplify -t 0.01mm", doc)
    doc.layers[1].set_property(vp.METADATA_FIELD_COLOR, vp.Color("black"))
    doc.layers[1].set_property(vp.METADATA_FIELD_PEN_WIDTH, PEN * MM)
    with open(path, "w") as f:
        vp.write_svg(f, doc, page_size=(size[0] * MM, size[1] * MM), color_mode="none", source_string="")
    return doc


def main():
    out = Path(sys.argv[1])
    small = out / "80x113"
    small.mkdir(parents=True, exist_ok=True)
    for pdf in sys.argv[2:]:
        name = re.sub(r".*christmas-card-|-v\d+$", "", Path(pdf).stem)
        lines = place(read(pdf))
        doc = write(lines, out / f"{name}-a5.svg")
        # Same art on a page the size of the printable area.
        origin = complex(FOLD * 1.5 - PRINT_W / 2, (H - PRINT_H) / 2) * MM
        write([p - origin for p in lines], small / f"{name}-80x113.svg", size=(PRINT_W, PRINT_H))
        x0, y0, x1, y1 = (v / MM for v in doc.bounds())
        assert x1 - x0 + PEN <= PRINT_W + .1 and y1 - y0 + PEN <= PRINT_H + .1 and x0 > FOLD, name
        print(f"{name}: x {x0:.1f}-{x1:.1f}, y {y0:.1f}-{y1:.1f} mm, {len(doc.layers[1])} pen-downs, "
              f"draw {doc.length()/MM/1000:.2f} m, travel {doc.pen_up_length()/MM/1000:.2f} m")
    # Alignment sheet: corner marks of the printable area.
    l, c = 8, []
    x0, y0 = FOLD * 1.5 - PRINT_W / 2, (H - PRINT_H) / 2
    for x, sx in ((x0, 1), (x0 + PRINT_W, -1)):
        for y, sy in ((y0, 1), (y0 + PRINT_H, -1)):
            c.append(np.array([complex(x + sx * l, y), complex(x, y), complex(x, y + sy * l)]) * MM)
    write(c, out / "alignment-test-a5.svg", optimise=False)


main()
