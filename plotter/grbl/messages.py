"""Human text for GRBL 1.1 error and alarm codes (from the GRBL 1.1 wiki)."""

from __future__ import annotations

ERRORS: dict[int, str] = {
    1: "Expected command letter: a G-code word has no letter.",
    2: "Bad number format: a value is missing or malformed.",
    3: "'$' command not recognised.",
    4: "Negative value where a positive one is required.",
    5: "Homing is not enabled ($22=0).",
    6: "Step pulse must be at least 3 microseconds.",
    7: "EEPROM read failed: settings restored to defaults.",
    8: "'$' command only works when GRBL is Idle.",
    9: "G-code locked out during Alarm or Jog. Home ($H) or unlock ($X) first.",
    10: "Soft limits need homing enabled ($22=1).",
    11: "Line too long (max 80 characters): line ignored.",
    12: "Step rate above 30 kHz: lower the max rate.",
    13: "Safety door open.",
    14: "Build info or startup line too long.",
    15: "Jog refused: it goes past the soft limits ($20=1 with the travel in $130-$132). "
        "If the machine can really go further, turn soft limits off ($20=0) and measure the travel in Printer setup.",
    16: "Invalid jog command.",
    17: "Laser mode needs PWM output.",
    20: "Unsupported or invalid G-code command.",
    21: "More than one command from the same modal group on one line.",
    22: "Feed rate not set (add F to the G1 move).",
    23: "Command value must be an integer.",
    24: "Two commands on one line both need axis words.",
    25: "A G-code word is repeated on the line.",
    26: "Command needs axis words but none were given.",
    27: "Line number out of range.",
    28: "Command is missing a required value word.",
    29: "G59.x work coordinate systems are not supported.",
    30: "G53 only works with G0 or G1.",
    31: "Axis words given that the command does not use.",
    32: "Arc has no axis words in the selected plane.",
    33: "Motion target is invalid.",
    34: "Arc radius error: the arc cannot be computed.",
    35: "Arc has no offsets in the selected plane.",
    36: "Unused value words on the line.",
    37: "Tool length offset not assigned to the configured axis.",
    38: "Tool number too large.",
}

ALARMS: dict[int, str] = {
    1: "Hard limit triggered. Position is lost: home again.",
    2: "Soft limit: the move goes outside the machine travel. Position kept; unlock with $X.",
    3: "Reset while moving. Position is lost: home again.",
    4: "Probe fail (not used on this machine).",
    5: "Probe fail (not used on this machine).",
    6: "Homing failed: reset during homing.",
    7: "Homing failed: safety door opened.",
    8: "Homing failed: pull-off did not clear the switch. Increase $27.",
    9: "Homing failed: switch not found. Check the switch wiring and $23 / $3.",
    10: "Homing failed: second switch not found (dual-axis homing, not used here).",
}


def error_text(code: int) -> str:
    return ERRORS.get(code, f"Unknown error {code}.")


def alarm_text(code: int) -> str:
    return ALARMS.get(code, f"Unknown alarm {code}.")


def describe(line: str) -> str | None:
    """Translate 'error:N' or 'ALARM:N' into text; None for other lines."""
    line = line.strip()
    for prefix, func in (("error:", error_text), ("ALARM:", alarm_text)):
        if line.startswith(prefix):
            try:
                return func(int(line[len(prefix):]))
            except ValueError:
                return None
    return None


# Short descriptions for the Settings page.
SETTING_NAMES: dict[int, str] = {
    0: "Step pulse time, us", 1: "Step idle delay, ms (255 = motors always on)",
    2: "Step pulse invert mask", 3: "Direction invert mask (X=1, Y=2, Z=4)",
    4: "Invert stepper enable", 5: "Invert limit pins", 6: "Invert probe pin",
    10: "Status report options", 11: "Junction deviation, mm", 12: "Arc tolerance, mm",
    13: "Report in inches", 20: "Soft limits", 21: "Hard limits", 22: "Homing cycle",
    23: "Homing direction invert mask", 24: "Homing locate feed, mm/min",
    25: "Homing seek rate, mm/min", 26: "Homing debounce, ms", 27: "Homing pull-off, mm",
    30: "Max spindle speed", 31: "Min spindle speed", 32: "Laser mode",
    100: "X steps/mm", 101: "Y steps/mm", 102: "Z steps/mm",
    110: "X max rate, mm/min", 111: "Y max rate, mm/min", 112: "Z max rate, mm/min",
    120: "X acceleration, mm/s^2", 121: "Y acceleration, mm/s^2", 122: "Z acceleration, mm/s^2",
    130: "X max travel, mm", 131: "Y max travel, mm", 132: "Z max travel, mm",
}
