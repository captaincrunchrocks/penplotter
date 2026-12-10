"""Setup wizard maths: measured travel -> $130/$131/$132, and pen-height room checks.

How the travel is measured: home, then jog each axis to (just before) its far end and record the
machine position. GRBL puts machine positions in [-max_travel, 0] after homing, with the homed
axis sitting `pull-off` ($27) inside its switch end. So the distance moved from the homed position
to the far end, plus the pull-off, is the max travel that lets GRBL reach exactly that far end.
"""

from __future__ import annotations

import math

AXES = "XYZ"
KEYS = {"X": 130, "Y": 131, "Z": 132}
# Sanity range per axis (mm). Outside it the measurement is almost certainly a mistake.
MIN_TRAVEL = {"X": 50.0, "Y": 50.0, "Z": 5.0}
MAX_TRAVEL = {"X": 600.0, "Y": 600.0, "Z": 100.0}


def compute_limits(home: list[float] | None, ends: dict[str, list[float]], pull_off: float) -> dict:
    """Return {"travel": {axis: mm moved}, "settings": {130: v, ...}, "problems": [...]}."""
    travel: dict[str, float] = {}
    values: dict[int, int] = {}
    problems: list[str] = []
    if home is None:
        return {"travel": travel, "settings": values, "problems": ["Home first."]}
    for i, axis in enumerate(AXES):
        end = ends.get(axis)
        if end is None:
            problems.append(f"{axis} end not recorded yet.")
            continue
        moved = abs(end[i] - home[i])
        travel[axis] = round(moved, 2)
        if moved < MIN_TRAVEL[axis]:
            problems.append(f"{axis} moved only {moved:.1f} mm from home: jog all the way to the far end first.")
            continue
        if moved > MAX_TRAVEL[axis]:
            problems.append(f"{axis} moved {moved:.1f} mm, more than this machine can have. Home again and re-measure.")
            continue
        values[KEYS[axis]] = int(math.floor(moved + max(pull_off, 0.0)))
    return {"travel": travel, "settings": values, "problems": problems}


def check_manual(values: dict) -> tuple[dict[int, int], list[str]]:
    """Typed travel values {"130": 205, ...} -> ({130: 205, ...}, problems)."""
    out: dict[int, int] = {}
    problems: list[str] = []
    for axis, key in KEYS.items():
        raw = values.get(str(key), values.get(key))
        try:
            v = int(float(raw))
        except (TypeError, ValueError):
            problems.append(f"{axis}: enter a number.")
            continue
        if not MIN_TRAVEL[axis] <= v <= MAX_TRAVEL[axis]:
            problems.append(f"{axis}: {v} mm is outside {MIN_TRAVEL[axis]:g}-{MAX_TRAVEL[axis]:g} mm.")
            continue
        out[key] = v
    return out, problems


def pen_room(mpos_z: float, z_travel: float, pen_up_z: float, pen_down_z: float) -> dict:
    """Room above/below the touch point; warnings if pen-up or pen-down can't be reached.

    mpos_z: machine Z with the tip touching the paper (0 = top switch, -z_travel = lowest point).
    """
    above = -mpos_z
    below = mpos_z + z_travel
    warnings = []
    if pen_up_z > above - 0.5:
        warnings.append(
            f"Pen-up ({pen_up_z:g} mm) needs more room than there is above the paper ({above:.1f} mm). "
            f"The pen sticks out too far: slide it up in the holder by about {pen_up_z - above + 1:.0f} mm "
            "and set the height again, or lower the pen-up height."
        )
    if -pen_down_z > below - 0.2:
        warnings.append(
            f"Only {below:.1f} mm of Z travel left below the paper. The pen sticks out too little: "
            "slide it down in the holder and set the height again."
        )
    return {"above": round(above, 2), "below": round(below, 2), "warnings": warnings}


# ------------------------------------------------------------------ steps/mm (distance) check
STEP_KEYS = {"X": 100, "Y": 101, "Z": 102}
# Expected steps/mm for this plotter (GT2 20T pulleys on X/Y, Z lead from arduino/grbl_settings.txt).
STEP_PRESETS = {
    16: {100: 80.0, 101: 80.0, 102: 50.93},   # 1/16 step: M0+M1 jumpers fitted
    8: {100: 40.0, 101: 40.0, 102: 25.465},   # 1/8 step: no jumpers
}
GRBL_FACTORY_STEPS = 250.0


def steps_check(settings: dict) -> list[str]:
    """Warnings when $100-$102 don't match either preset (e.g. GRBL's factory 250 after flashing)."""
    warnings: list[str] = []
    known = {v for preset in STEP_PRESETS.values() for v in preset.values()}
    for axis, key in STEP_KEYS.items():
        v = settings.get(key)
        if v is None:
            continue
        v = float(v)
        if abs(v - GRBL_FACTORY_STEPS) < 0.01:
            warnings.append(f"{axis}: ${key}={v:g} is GRBL's factory value, not this plotter's.")
        elif not any(abs(v - k) / k < 0.15 for k in known):
            warnings.append(f"{axis}: ${key}={v:g} is far from the expected value.")
    if any("factory" in w for w in warnings):
        warnings.append("GRBL counts the wrong number of mm, so every measured length comes out too small "
                        "or too big. Set the steps/mm below before measuring the limits.")
    return warnings


def calibrate(old: float, commanded: float, measured: float) -> float:
    """New steps/mm from a ruler check: GRBL moved `measured` mm when asked for `commanded` mm."""
    if commanded <= 0 or measured <= 0:
        raise ValueError("Distances must be more than 0 mm.")
    ratio = commanded / measured
    if not 0.1 <= ratio <= 10:
        raise ValueError(f"Measured {measured:g} mm for {commanded:g} mm asked: that is not a calibration "
                         "error. Check the number you typed and the microstep jumpers.")
    return round(old * ratio, 3)
