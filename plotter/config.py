"""App settings: one JSON file with defaults and validation.

Location: ~/.config/plotter/settings.json (on Windows: C:\\Users\\<you>\\.config\\plotter\\settings.json).
Data (uploads, prepared G-code): ~/plotter-data/
"""

from __future__ import annotations

import json
import logging
import sys
from dataclasses import asdict, dataclass, fields
from pathlib import Path

log = logging.getLogger(__name__)


def resource_root() -> Path:
    """Folder holding bundled files: the repo when run from source, the app folder when installed."""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parents[1]


REPO_ROOT = resource_root()
GRBL_SETTINGS_FILE = REPO_ROOT / "arduino" / "grbl_settings.txt"

# Machine envelope: $130/$131/$132.
# Rebuild (11 Dec 2026): X = left-right (head along the gantry), Y = front-back (gantry, two motors:
# Y socket + A clone). Only a fallback: the real travel comes from GRBL's $130/$131 (Printer setup).
# TODO(owner): about 330 x 220 from the old frame labels, not measured travel.
MACHINE_W = 330.0
MACHINE_H = 220.0
MACHINE_Z = 32.0


@dataclass
class Settings:
    serial_port: str = ""
    baud: int = 115200
    auto_reconnect: bool = True

    # Pen (work coordinates, Z0 = pen tip touching the paper)
    pen_up_z: float = 5.0  # 2..15 mm
    pen_down_z: float = -0.5  # -1.5..-0.1 mm
    pen_down_feed: float = 500.0  # mm/min, Z plunge
    # TODO(owner): raise draw/travel speeds after testing, in 500 mm/min steps (brief 10).
    draw_feed: float = 1000.0  # mm/min
    # Pen-up moves are G0, which GRBL runs at $110/$111: keep this equal to them (time estimate only)
    travel_feed: float = 3000.0  # mm/min
    jog_feed: float = 1500.0  # mm/min
    jog_feed_z: float = 500.0  # mm/min

    # Paper (set in the Paper setup tab). Width along X (left-right), height along Y (front-back).
    paper_name: str = "A5 portrait"
    paper_w: float = 148.0  # mm
    paper_h: float = 210.0  # mm

    # SVG pipeline
    margin: float = 10.0  # mm
    tolerance: float = 0.05  # mm chord tolerance when flattening curves
    min_segment: float = 0.1  # mm, shorter segments are merged (Uno planner starves on tiny ones)
    join_distance: float = 0.1  # mm, strokes closer than this are joined without lifting
    # Where the pen goes after a job: back_left (pen to the top, then the machine's back-left corner,
    # when homing is on; otherwise the paper's back-left corner at pen-up height) | origin | none
    park: str = "back_left"
    settings_rev: int = 1  # bumped when a default changes; see load()

    # Motion model for time estimates; take from arduino/grbl_settings.txt ($120-$122)
    accel_xy: float = 500.0  # mm/s^2 TODO(owner): confirm after tuning
    accel_z: float = 300.0  # mm/s^2 TODO(owner): confirm after tuning

    upload_limit_mb: int = 20

    # Software updates from GitHub Releases (needs the repo's releases to be public)
    check_updates: bool = True
    update_repo: str = "captaincrunchrocks/penplotter"

    def validate(self) -> list[str]:
        """Clamp values to safe ranges. Returns a list of what was changed."""
        notes: list[str] = []

        def clamp(name: str, lo: float, hi: float) -> None:
            v = getattr(self, name)
            nv = min(max(float(v), lo), hi)
            if nv != v:
                notes.append(f"{name} {v} -> {nv} (allowed {lo}..{hi})")
                setattr(self, name, nv)

        clamp("pen_up_z", 2.0, 15.0)
        clamp("pen_down_z", -1.5, -0.1)
        clamp("pen_down_feed", 50.0, 1000.0)
        clamp("draw_feed", 50.0, 6000.0)
        clamp("travel_feed", 100.0, 6000.0)
        clamp("jog_feed", 50.0, 6000.0)
        clamp("jog_feed_z", 50.0, 1000.0)
        clamp("margin", 0.0, 50.0)
        clamp("paper_w", 20.0, 600.0)
        clamp("paper_h", 20.0, 600.0)
        clamp("tolerance", 0.01, 1.0)
        clamp("min_segment", 0.0, 1.0)
        clamp("join_distance", 0.0, 1.0)
        clamp("accel_xy", 10.0, 1000.0)
        clamp("accel_z", 10.0, 500.0)
        if self.park not in ("origin", "back_left", "none"):
            notes.append(f"park {self.park!r} -> 'origin'")
            self.park = "origin"
        return notes

    def update(self, data: dict) -> list[str]:
        names = {f.name: f.type for f in fields(self)}
        for key, value in data.items():
            if key not in names:
                continue
            current = getattr(self, key)
            if isinstance(current, bool):
                value = value in (True, "true", "1", 1, "on")
            elif isinstance(current, int):
                value = int(float(value))
            elif isinstance(current, float):
                value = float(value)
            else:
                value = str(value)
            setattr(self, key, value)
        return self.validate()


def config_path() -> Path:
    return Path.home() / ".config" / "plotter" / "settings.json"


def data_dir() -> Path:
    d = Path.home() / "plotter-data"
    (d / "uploads").mkdir(parents=True, exist_ok=True)
    (d / "prepared").mkdir(parents=True, exist_ok=True)
    return d


def load(path: Path | None = None) -> Settings:
    path = path or config_path()
    s = Settings()
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if int(data.get("settings_rev", 0)) < 1:
                # v0.8.9: park back-left with the pen at the top became the default after a job
                if data.get("park") == "origin":
                    data["park"] = "back_left"
                data["settings_rev"] = 1
            s.update(data)
        except (OSError, ValueError) as exc:
            log.warning("Could not read %s (%s): using defaults", path, exc)
    s.validate()
    return s


def save(s: Settings, path: Path | None = None) -> None:
    path = path or config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(asdict(s), indent=2), encoding="utf-8")
    tmp.replace(path)
