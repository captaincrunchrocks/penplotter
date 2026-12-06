"""Typed text -> single-line pen strokes (Hershey fonts) -> an SVG file for the normal Plot flow.

Pen plotters draw lines, not filled shapes, so normal computer fonts (outlines) would be drawn
as hollow letters. Hershey fonts are single-stroke fonts made for plotters: each letter is a
few pen lines. Font data: the Hershey-Fonts package (MIT licence; the Hershey glyphs are
public domain).

Coordinates here are art coordinates in mm, y pointing down (like SVG). The page placement
(Y flip so the top of the text is at the back of the paper) happens later in the pipeline.
"""

from __future__ import annotations

from dataclasses import dataclass, field

# Friendly name -> Hershey font. All have the full printable ASCII set.
FONTS: dict[str, str] = {
    "Simple": "futural",
    "Simple bold": "futuram",
    "Roman": "rowmans",
    "Roman bold": "rowmand",
    "Times": "timesr",
    "Times italic": "timesi",
    "Script": "scripts",
    "Script bold": "scriptc",
    "Cursive": "cursive",
    "Gothic": "gothiceng",
}
DEFAULT_FONT = "Simple"

CAP_TOP, BASELINE = -12, 9          # Hershey units: top of capitals, baseline
CAP_UNITS = BASELINE - CAP_TOP      # capital height = 21 units
LINE_PITCH = 1.75                   # line distance in capital heights (at line spacing 1.0)

_cache: dict[str, object] = {}


@dataclass
class TextOptions:
    text: str
    font: str = DEFAULT_FONT
    size: float = 7.0              # capital letter height, mm
    line_spacing: float = 1.0      # 1.0 = normal
    letter_spacing: float = 0.0    # extra mm between letters
    align: str = "left"            # left, center, right
    wrap: bool = True              # wrap long lines at the page width

    def validate(self) -> list[str]:
        problems = []
        if not self.text.strip():
            problems.append("Type some text first.")
        if self.font not in FONTS:
            problems.append(f"Unknown font {self.font!r}.")
        if not 1.0 <= self.size <= 100.0:
            problems.append("Letter height must be between 1 and 100 mm.")
        if not 0.5 <= self.line_spacing <= 5.0:
            problems.append("Line spacing must be between 0.5 and 5.")
        if not -2.0 <= self.letter_spacing <= 20.0:
            problems.append("Letter spacing must be between -2 and 20 mm.")
        if self.align not in ("left", "center", "right"):
            problems.append("Alignment must be left, center or right.")
        if len(self.text) > 20000:
            problems.append("Text is too long (20,000 characters at most).")
        return problems


@dataclass
class TextResult:
    polylines: list[list[tuple[float, float]]]
    lines: list[str]                       # the text lines after wrapping
    width: float                           # area the layout used, mm
    height: float
    warnings: list[str] = field(default_factory=list)


def _font(name: str):
    key = FONTS[name]
    if key not in _cache:
        from HersheyFonts import HersheyFonts

        f = HersheyFonts()
        f.load_default_font(key)
        _cache[key] = f
    return _cache[key]


def _glyph(font, ch: str):
    g = list(font.glyphs_for_text(ch))
    return g[0] if g else None


def _clean(text: str) -> tuple[str, list[str]]:
    """Normalise quotes/dashes to ASCII the fonts have; report characters that cannot be drawn."""
    repl = {"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-",
            "…": "...", " ": " ", "\t": "    ", "\r": ""}
    out = "".join(repl.get(c, c) for c in text)
    bad = sorted({c for c in out if c != "\n" and not (" " <= c <= "~")})
    return out, bad


def layout(opts: TextOptions, area_w: float, area_h: float | None = None) -> TextResult:
    """Lay the text out in a box area_w mm wide, starting at (0, 0) = top-left."""
    problems = opts.validate()
    if problems:
        raise ValueError(" ".join(problems))
    font = _font(opts.font)
    scale = opts.size / CAP_UNITS
    text, bad = _clean(opts.text)
    warnings = []
    if bad:
        shown = "".join(bad[:20])
        warnings.append(f"These characters are not in the plotter fonts and are left out: {shown}"
                        " (the fonts have English letters, digits and punctuation only).")

    def advance(ch: str) -> float:
        g = _glyph(font, ch)
        return (g.char_width * scale + opts.letter_spacing) if g else 0.0

    def width(s: str) -> float:
        return max(0.0, sum(advance(c) for c in s) - (opts.letter_spacing if s else 0.0))

    # wrap
    lines: list[str] = []
    for para in text.split("\n"):
        if not opts.wrap or width(para) <= area_w:
            lines.append(para)
            continue
        cur = ""
        for word in para.split(" "):
            cand = word if not cur else cur + " " + word
            if width(cand) <= area_w:
                cur = cand
                continue
            if cur:
                lines.append(cur)
                cur = ""
            while width(word) > area_w and len(word) > 1:  # a single word longer than the line
                n = len(word)
                while n > 1 and width(word[:n]) > area_w:
                    n -= 1
                lines.append(word[:n])
                word = word[n:]
            cur = word
        lines.append(cur)

    pitch = opts.size * LINE_PITCH * opts.line_spacing
    polys: list[list[tuple[float, float]]] = []
    widest = 0.0
    for i, line in enumerate(lines):
        w = width(line)
        widest = max(widest, w)
        x = {"left": 0.0, "center": (area_w - w) / 2, "right": area_w - w}[opts.align]
        base_y = opts.size + i * pitch
        for ch in line:
            g = _glyph(font, ch)
            if g is None:
                continue
            for stroke in g.strokes:
                pts = [(x + (gx - g.left_offset) * scale, base_y + (gy - BASELINE) * scale) for gx, gy in stroke]
                if len(pts) >= 2:
                    polys.append(pts)
            x += g.char_width * scale + opts.letter_spacing
    # some letters (l, d, brackets) reach above the capitals: move everything so the ink starts at y = 0
    top = min((y for p in polys for _, y in p), default=0.0)
    if top < 0:
        polys = [[(x, y - top) for x, y in p] for p in polys]
    height = max((y for p in polys for _, y in p), default=0.0)
    if not opts.wrap and widest > area_w + 1e-6:
        warnings.append(f"The longest line is {widest:.0f} mm wide but the page allows {area_w:.0f} mm: "
                        "tick 'Wrap long lines' or make the letters smaller.")
    if area_h is not None and height > area_h + 1e-6:
        warnings.append(f"The text is {height:.0f} mm tall but the page allows {area_h:.0f} mm: "
                        "the last lines run off the paper. Make the letters smaller or shorten the text.")
    return TextResult(polys, lines, area_w, height, warnings)


def to_svg(polys: list[list[tuple[float, float]]], page_w: float, page_h: float, ox: float, oy: float,
           title: str = "text") -> str:
    """An SVG of the page size (mm) with the strokes moved by (ox, oy)."""
    paths = []
    for poly in polys:
        d = "M" + " L".join(f"{x + ox:.3f},{y + oy:.3f}" for x, y in poly)
        paths.append(f'<path d="{d}"/>')
    safe_title = (title.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))[:80]
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{page_w:g}mm" height="{page_h:g}mm" '
            f'viewBox="0 0 {page_w:g} {page_h:g}">\n<title>{safe_title}</title>\n'
            f'<g fill="none" stroke="black" stroke-width="0.3" stroke-linecap="round" stroke-linejoin="round">\n'
            + "\n".join(paths) + "\n</g>\n</svg>\n")
