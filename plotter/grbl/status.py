"""Parse GRBL 1.1 status reports and settings output."""

from __future__ import annotations

from dataclasses import dataclass, field

Vec3 = tuple[float, float, float]


@dataclass
class StatusReport:
    """One parsed '<...>' status report. Fields not in the report are None."""

    state: str  # 'Idle', 'Run', 'Hold', 'Jog', 'Alarm', 'Door', 'Check', 'Home', 'Sleep'
    substate: int | None = None  # e.g. Hold:0 -> 0 (hold complete), Hold:1 -> 1 (decelerating)
    mpos: Vec3 | None = None
    wpos: Vec3 | None = None
    wco: Vec3 | None = None
    planner_free: int | None = None  # Bf: first number
    rx_free: int | None = None  # Bf: second number
    feed: float | None = None
    spindle: float | None = None
    pins: str = ""  # Pn: letters, '' when nothing is pressed
    overrides: tuple[int, int, int] | None = None
    line_number: int | None = None
    raw: str = field(default="", repr=False)


def _vec(text: str) -> Vec3:
    parts = [float(p) for p in text.split(",")]
    while len(parts) < 3:
        parts.append(0.0)
    return (parts[0], parts[1], parts[2])


def parse_status(line: str) -> StatusReport | None:
    """Parse '<Idle|MPos:0.000,0.000,0.000|Bf:15,128|FS:0,0|WCO:...>'.

    Returns None if the line is not a status report.
    """
    line = line.strip()
    if not (line.startswith("<") and line.endswith(">")):
        return None
    fields = line[1:-1].split("|")
    state_text = fields[0]
    substate = None
    if ":" in state_text:
        state_text, sub = state_text.split(":", 1)
        try:
            substate = int(sub)
        except ValueError:
            substate = None
    report = StatusReport(state=state_text, substate=substate, raw=line)
    for item in fields[1:]:
        if ":" not in item:
            continue
        key, value = item.split(":", 1)
        try:
            if key == "MPos":
                report.mpos = _vec(value)
            elif key == "WPos":
                report.wpos = _vec(value)
            elif key == "WCO":
                report.wco = _vec(value)
            elif key == "Bf":
                a, b = value.split(",")
                report.planner_free, report.rx_free = int(a), int(b)
            elif key == "FS":
                a, b = value.split(",")
                report.feed, report.spindle = float(a), float(b)
            elif key == "F":
                report.feed = float(value)
            elif key == "Pn":
                report.pins = value
            elif key == "Ov":
                a, b, c = value.split(",")
                report.overrides = (int(a), int(b), int(c))
            elif key == "Ln":
                report.line_number = int(value)
        except ValueError:
            continue  # ignore a malformed field rather than drop the whole report
    return report


def parse_setting_line(line: str) -> tuple[int, float] | None:
    """Parse a '$100=80.000' line from '$$' output."""
    line = line.strip()
    if not line.startswith("$") or "=" not in line:
        return None
    key, value = line[1:].split("=", 1)
    value = value.split(" ")[0]  # older GRBL appends '(description)'
    try:
        return int(key), float(value)
    except ValueError:
        return None


def parse_settings_file(text: str) -> list[tuple[int, str]]:
    """Read arduino/grbl_settings.txt: returns [(number, value_text)] in file order.

    '#' comment lines and blank lines are skipped.
    """
    out: list[tuple[int, str]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if not line.startswith("$") or "=" not in line:
            continue
        key, value = line[1:].split("=", 1)
        value = value.split("#")[0].strip()
        try:
            out.append((int(key), value))
        except ValueError:
            continue
    return out


def sub(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def add(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])
