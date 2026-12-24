"""Flask routes: JSON API + Server-Sent Events + the static single-page UI."""

from __future__ import annotations

import json
import logging
import os
import re
import time
from pathlib import Path

from flask import Flask, Response, jsonify, request, send_from_directory

from .. import __version__, config
from ..config import MACHINE_H, MACHINE_W, MACHINE_Z
from ..geometry.pipeline import envelope_problems
from ..grbl.controller import RT_HOLD, RT_RESET, RT_RESUME, RT_STATUS, Controller, GrblError
from ..grbl.messages import SETTING_NAMES
from ..grbl.status import parse_settings_file
from ..grbl.transport import list_serial_ports
from ..jobs import (
    ALLOWED_EXT,
    PlotOptions,
    check_envelope,
    frame_gcode,
    load_prepared,
    prepare_gcode,
    prepare_svg,
    safe_filename,
)

log = logging.getLogger(__name__)
STATIC = Path(__file__).parent / "static"

# Settings that "Apply plotter defaults" never overwrites: they are set during bring-up
# and differ per machine (direction mask) or per stage (homing / soft limits).
KEEP_MACHINE_VALUE = {3, 20, 22}
# Measured / calibrated per machine (Printer setup): kept unless they are still GRBL's factory value.
GRBL_FACTORY = {100: 250.0, 101: 250.0, 102: 250.0, 130: 200.0, 131: 200.0, 132: 200.0}


def create_app(
    ctrl: Controller,
    settings: config.Settings,
    simulated: bool,
    updater=None,
    on_quit=None,
) -> Flask:
    """on_quit: called to close the app after an update installer has been started."""
    app = Flask(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = settings.upload_limit_mb * 1024 * 1024
    data = config.data_dir()
    uploads, prepared_dir = data / "uploads", data / "prepared"
    state = {"prepared": None}  # last prepared job id

    def ok(**kw):
        return jsonify({"ok": True, **kw})

    def fail(msg: str, code: int = 400, **extra):
        return jsonify({"ok": False, "error": msg, **extra}), code

    @app.errorhandler(GrblError)
    def _grbl_error(exc):
        return fail(str(exc), 409)

    @app.errorhandler(ValueError)
    def _value_error(exc):
        return fail(str(exc), 400)

    @app.errorhandler(413)
    def _too_big(_exc):
        return fail(f"File larger than {settings.upload_limit_mb} MB", 413)

    def body() -> dict:
        return request.get_json(silent=True) or {}

    # ------------------------------------------------------------------ static
    @app.get("/")
    def index():
        return send_from_directory(STATIC, "index.html")

    @app.get("/static/<path:name>")
    def static_files(name):
        return send_from_directory(STATIC, name)

    # ------------------------------------------------------------------ state
    @app.get("/api/state")
    def api_state():
        snap = ctrl.snapshot()
        snap.update(simulated=simulated, version=__version__, prepared=state["prepared"])
        return jsonify(snap)

    # open UI pages (event streams): the desktop app quits when its window has been closed
    clients = app.extensions.setdefault("plotter_clients", {"active": 0, "seen": False, "last_left": 0.0})

    @app.get("/api/events")
    def api_events():
        """Server-Sent Events: state ~5x per second plus new log lines."""
        try:
            last = int(request.args.get("log", "0"))
        except ValueError:
            last = 0

        def stream(last_seq: int):
            clients["active"] += 1
            clients["seen"] = True
            try:
                while True:
                    snap = ctrl.snapshot()
                    snap.update(simulated=simulated, version=__version__, prepared=state["prepared"])
                    new = ctrl.log_since(last_seq)
                    if new:
                        last_seq = new[-1]["seq"]
                    yield f"data: {json.dumps({'state': snap, 'log': new})}\n\n"
                    time.sleep(0.2)
            finally:
                clients["active"] -= 1
                clients["last_left"] = time.monotonic()

        return Response(stream(last), mimetype="text/event-stream",
                        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    # ------------------------------------------------------------------ connection
    @app.get("/api/ports")
    def api_ports():
        ports = [{"device": "SIM", "description": "Simulated GRBL"}] if simulated else []
        return jsonify(ports + list_serial_ports())

    @app.post("/api/connect")
    def api_connect():
        port = body().get("port") or settings.serial_port
        if not port:
            return fail("Choose a serial port")
        ctrl.auto_reconnect = settings.auto_reconnect
        ctrl.connect(port)
        if port != "SIM":
            settings.serial_port = port
            config.save(settings)
        return ok(state=ctrl.snapshot())

    @app.post("/api/disconnect")
    def api_disconnect():
        ctrl.disconnect()
        return ok()

    # ------------------------------------------------------------------ motion
    @app.post("/api/jog")
    def api_jog():
        b = body()
        dx, dy, dz = (float(b.get(k, 0) or 0) for k in ("x", "y", "z"))
        if abs(dx) > 400 or abs(dy) > 400 or abs(dz) > 32:
            return fail("Jog step too large")
        feed = float(b.get("feed") or (settings.jog_feed_z if dz and not (dx or dy) else settings.jog_feed))
        reply = ctrl.jog(dx, dy, dz, feed)
        if not reply.ok:
            return fail(reply.text)
        return ok(note=reply.text) if reply.text else ok()

    @app.post("/api/jog/cancel")
    def api_jog_cancel():
        ctrl.jog_cancel()
        return ok()

    @app.post("/api/home")
    def api_home():
        if not ctrl.homing_enabled:
            return fail("Homing is off ($22=0). Turn it on in Settings once directions and switches are verified.")
        reply = ctrl.home()
        return ok() if reply.ok else fail(reply.text)

    @app.post("/api/unlock")
    def api_unlock():
        reply = ctrl.unlock()
        return ok(warning="Unlocked without homing: positions may be wrong.") if reply.ok else fail(reply.text)

    @app.post("/api/pen/<where>")
    def api_pen(where):
        if where == "up":
            line = f"G90G21G0Z{settings.pen_up_z:.3f}"
        elif where == "down":
            line = f"G90G21G1Z{settings.pen_down_z:.3f}F{settings.pen_down_feed:.0f}"
        else:
            return fail("up or down")
        reply = ctrl.command(line)
        return ok() if reply.ok else fail(reply.text)

    @app.post("/api/origin/set")
    def api_origin_set():
        reply = ctrl.command("G10L20P1X0Y0")
        return ok(note="Page origin stored (G54, kept in EEPROM).") if reply.ok else fail(reply.text)

    @app.post("/api/penheight/set")
    def api_penheight_set():
        reply = ctrl.command("G10L20P1Z0")
        return ok(note="Pen-down height stored: Z0 = pen touching the paper.") if reply.ok else fail(reply.text)

    # ------------------------------------------------------------------ setup wizard
    wiz: dict = {"home": None, "home_count": -1, "ends": {}, "saved": False}

    def _wiz_state() -> dict:
        from ..wizard import compute_limits, steps_check

        g = ctrl.grbl_settings
        home_ok = wiz["home"] is not None and ctrl.homed and ctrl.home_count == wiz["home_count"]
        calc = compute_limits(wiz["home"] if home_ok else None, wiz["ends"], float(g.get(27, 1.0)))
        current = {k: g.get(k) for k in (3, 20, 22, 23, 27, 100, 101, 102, 130, 131, 132)}
        return {"home": wiz["home"] if home_ok else None, "ends": wiz["ends"], "saved": wiz["saved"],
                "current": current, "steps_warnings": steps_check(g), **calc}

    def _wiz_forget_home() -> None:
        # Changing steps/mm or travel changes what every machine position means: measure again.
        wiz.update(home=None, home_count=-1, ends={})
        ctrl.homed = False
        ctrl.measuring = False

    def _write_settings(values: dict) -> str | None:
        for key, value in sorted(values.items()):
            reply = ctrl.command(f"${key}={value:g}" if isinstance(value, float) else f"${key}={value}")
            if not reply.ok:
                ctrl.read_settings()
                return f"Writing ${key} failed: {reply.text}"
        ctrl.read_settings()
        return None

    @app.post("/api/wizard/steps_preset")
    def api_wizard_steps_preset():
        from ..wizard import STEP_PRESETS

        b = body()
        if not b.get("confirm"):
            return fail("Confirmation required", 428)
        preset = STEP_PRESETS.get(int(b.get("microsteps", 0) or 0))
        if preset is None:
            return fail("microsteps must be 16 or 8")
        if ctrl.state not in ("Idle", "Alarm"):
            return fail(f"GRBL must be Idle or Alarm to write settings (it is {ctrl.state}).")
        values: dict = dict(preset)
        # Homing searches only 1.5 x the travel: with tiny old travel numbers it would give up early.
        g = ctrl.grbl_settings
        for key, default in ((130, int(MACHINE_W)), (131, int(MACHINE_H)), (132, int(MACHINE_Z))):
            if float(g.get(key, 0) or 0) < default:
                values[key] = default
        err = _write_settings(values)
        if err:
            return fail(err)
        _wiz_forget_home()
        return ok(wizard=_wiz_state(), settings={f"${k}": v for k, v in values.items()})

    def _away_sign(axis: str) -> int:
        # $23 bit set = axis homes towards minus, so moving away from the switch is plus.
        bit = "XYZ".index(axis)
        return 1 if int(ctrl.grbl_settings.get(23, 0) or 0) >> bit & 1 else -1

    @app.post("/api/wizard/testmove")
    def api_wizard_testmove():
        b = body()
        axis = str(b.get("axis", "")).upper()
        if axis not in ("X", "Y", "Z"):
            return fail("axis must be X, Y or Z")
        dist = float(b.get("distance", 0) or 0)
        if not 0 < dist <= (30 if axis == "Z" else 150):
            return fail("Distance out of range.")
        ctrl.read_settings()
        if int(ctrl.grbl_settings.get(20, 0) or 0) == 1:
            return fail("Soft limits are on with the old numbers: they would stop this move early. "
                        "Turn them off for measuring first.", 409, soft_limits_on=True)
        if ctrl.state != "Idle":
            return fail(f"The machine must be Idle (it is {ctrl.state}). Home it first.")
        d = dist * _away_sign(axis)
        feed = settings.jog_feed_z if axis == "Z" else settings.jog_feed
        reply = ctrl.jog(*(d if a == axis else 0.0 for a in "XYZ"), feed=feed, clamp=False)
        if not reply.ok:
            return fail(reply.text)
        return ok(direction="+" if d > 0 else "-")

    @app.post("/api/wizard/calibrate")
    def api_wizard_calibrate():
        from ..wizard import STEP_KEYS, calibrate

        b = body()
        if not b.get("confirm"):
            return fail("Confirmation required", 428)
        axis = str(b.get("axis", "")).upper()
        if axis not in STEP_KEYS:
            return fail("axis must be X, Y or Z")
        key = STEP_KEYS[axis]
        ctrl.read_settings()
        old = ctrl.grbl_settings.get(key)
        if old is None:
            return fail("Could not read the current steps/mm.")
        try:
            new = calibrate(float(old), float(b.get("commanded", 0)), float(b.get("measured", 0)))
        except (TypeError, ValueError) as exc:
            return fail(str(exc))
        err = _write_settings({key: new})
        if err:
            return fail(err)
        _wiz_forget_home()
        return ok(wizard=_wiz_state(), old=old, new=new,
                  note=f"${key} changed from {float(old):g} to {new:g}. Home again, then measure the limits.")

    def _fresh_idle_mpos():
        if not ctrl.connected:
            raise ValueError("Connect first.")
        if not ctrl.wait_status(lambda s: True, 1.0) or ctrl.state != "Idle" or ctrl.mpos is None:
            raise ValueError("Wait until the machine has stopped (state Idle), then try again.")
        return [round(v, 3) for v in ctrl.mpos]

    @app.get("/api/wizard")
    def api_wizard():
        return ok(wizard=_wiz_state())

    @app.post("/api/wizard/reset")
    def api_wizard_reset():
        wiz.update(home=None, home_count=-1, ends={}, saved=False)
        ctrl.measuring = False
        return ok(wizard=_wiz_state())

    @app.post("/api/wizard/softlimits_off")
    def api_wizard_softlimits_off():
        if not body().get("confirm"):
            return fail("Confirmation required", 428)
        ctrl.read_settings()
        if int(ctrl.grbl_settings.get(20, 0)) == 1:
            reply = ctrl.command("$20=0")
            ctrl.read_settings()
            if not reply.ok:
                return fail(reply.text)
        return ok(wizard=_wiz_state())

    @app.post("/api/wizard/home")
    def api_wizard_home():
        if not ctrl.homing_enabled:
            return fail("Homing is off ($22=0). Turn it on first (step 1).")
        ctrl.read_settings()
        if int(ctrl.grbl_settings.get(20, 0)) == 1:
            return fail("Soft limits are on: the old limits would stop the axes before the real ends. "
                        "Turn them off for measuring first.", 409, soft_limits_on=True)
        reply = ctrl.home()
        if not reply.ok:
            return fail(reply.text)
        try:
            wiz["home"] = _fresh_idle_mpos()
        except ValueError as exc:
            return fail(str(exc))
        wiz["home_count"] = ctrl.home_count
        wiz["ends"] = {}
        ctrl.measuring = True
        return ok(wizard=_wiz_state())

    @app.post("/api/wizard/mark")
    def api_wizard_mark():
        axis = str(body().get("axis", "")).upper()
        if axis not in ("X", "Y", "Z"):
            return fail("axis must be X, Y or Z")
        if wiz["home"] is None or not ctrl.homed or ctrl.home_count != wiz["home_count"]:
            return fail("The machine was not homed by the wizard (or lost its position). Do the Home step again.")
        if int(ctrl.grbl_settings.get(20, 0)) == 1:
            return fail("Soft limits are on, so the old limits stop the axes early. Go back to the Home step.")
        try:
            wiz["ends"][axis] = _fresh_idle_mpos()
        except ValueError as exc:
            return fail(str(exc))
        return ok(wizard=_wiz_state())

    @app.post("/api/wizard/save")
    def api_wizard_save():
        if not body().get("confirm"):
            return fail("Confirmation required", 428)
        from ..wizard import check_manual

        manual = body().get("manual")
        if manual:
            values, problems = check_manual(manual)
            if problems:
                return fail(" ".join(problems))
        else:
            st = _wiz_state()
            if st["problems"]:
                return fail(" ".join(st["problems"]))
            values = st["settings"]
        for key, value in sorted(values.items()):
            reply = ctrl.command(f"${key}={value}")
            if not reply.ok:
                ctrl.read_settings()
                return fail(f"Writing ${key} failed: {reply.text}")
        reply = ctrl.command("$20=1")
        ctrl.read_settings()
        if not reply.ok:
            return fail(f"Limits saved, but turning soft limits on failed: {reply.text}")
        ctrl.homed = False  # X's machine position depends on $130: GRBL must home again
        ctrl.measuring = False
        wiz.update(saved=True, ends={}, home=None, home_count=-1)
        return ok(wizard=_wiz_state(), settings={f"${k}": v for k, v in values.items()},
                  note="Saved to the Uno. Home again so the new limits apply.")

    @app.post("/api/wizard/penheight")
    def api_wizard_penheight():
        from ..wizard import pen_room

        if not body().get("confirm"):
            return fail("Confirmation required", 428)
        try:
            mpos = _fresh_idle_mpos()
        except ValueError as exc:
            return fail(str(exc))
        reply = ctrl.command("G10L20P1Z0")
        if not reply.ok:
            return fail(reply.text)
        room = pen_room(mpos[2], float(ctrl.grbl_settings.get(132, MACHINE_Z)), settings.pen_up_z,
                        settings.pen_down_z)
        return ok(room=room, note="Pen-down height stored: Z0 = pen touching the paper.")

    # ------------------------------------------------------------------ paper setup
    def _paper_fit() -> dict:
        w, h = settings.paper_w, settings.paper_h
        travel = _travel()
        info = {"checked": False, "problems": [], "z_problems": [], "note": ""}
        if travel and (w > travel[0] + 1e-6 or h > travel[1] + 1e-6):
            info["problems"].append(
                f"The paper ({w:g} x {h:g} mm, width along X x depth along Y) is bigger than the machine "
                f"travel stored on the Uno ({travel[0]:g} x {travel[1]:g} mm, $130 x $131). If the machine "
                "really reaches further, check steps/mm with the ruler check in Printer setup, step 1, then "
                "measure the limits again.")
        if not ctrl.connected:
            info["note"] = "Not connected."
        elif not (ctrl.homing_enabled and ctrl.homed):
            info["note"] = "Home first: then the app can check the paper position against the machine travel."
        elif ctrl.wco is None or travel is None:
            info["note"] = "Machine travel not known yet."
        elif abs(ctrl.wco[0]) < 1e-6 and abs(ctrl.wco[1]) < 1e-6:
            info["note"] = "Mark the paper's front-left corner (step 2) so the app can check the paper position."
        else:
            info["checked"] = True
            found = envelope_problems((0.0, w), (0.0, h), (settings.pen_down_z, settings.pen_up_z), ctrl.wco, travel)
            xy = [p for p in found if not p.startswith("Z")]
            info["problems"] += [p if p.endswith(".") else p + "." for p in xy]
            cx, cy = ctrl.wco[0], ctrl.wco[1]
            info["corner"] = [round(cx, 1), round(cy, 1)]
            if xy and travel:
                # Front-left corner should be near X's left end (machine X near -travel) and Y's front
                # end (machine Y near -travel), wherever the switches are: +X = right, +Y = back.
                hints = []
                if cx > -travel[0] / 2:
                    hints.append(f"X {cx:.1f} is in the RIGHT half of the X travel (left end = {-travel[0]:g}, "
                                 "right end = 0)")
                if cy > -travel[1] / 2:
                    hints.append(f"Y {cy:.1f} is in the BACK half of the Y travel (front end = {-travel[1]:g}, "
                                 "back end = 0)")
                if hints:
                    info["problems"].append(
                        "The front-left corner was marked at machine " + " and ".join(hints) + ". The paper's "
                        "front-left corner should be near the X switch side and the front. If the pen really "
                        "was over the front-left corner, GRBL's direction or homing settings ($3 / $23) don't "
                        "match the machine: check that the right arrow makes machine X go up towards 0, the back "
                        "arrow makes machine Y go up towards 0, and that each axis homes towards its switch.")
            if any(p.startswith("Z") for p in found):  # pen height belongs to Printer setup
                info["z_problems"].append("The pen-up / pen-down heights don't fit the Z travel: set the pen "
                                          "height in Printer setup (step 7) first.")
        return info

    @app.get("/api/paper")
    def api_paper():
        return ok(paper={"name": settings.paper_name, "w": settings.paper_w, "h": settings.paper_h,
                         "margin": settings.margin}, fit=_paper_fit())

    @app.post("/api/paper")
    def api_paper_set():
        b = body()
        data = {k: b[k] for k in ("paper_name", "paper_w", "paper_h", "margin") if k in b}
        notes = settings.update(data)
        config.save(settings)
        return ok(paper={"name": settings.paper_name, "w": settings.paper_w, "h": settings.paper_h,
                         "margin": settings.margin}, fit=_paper_fit(), notes=notes)

    @app.post("/api/paper/frame")
    def api_paper_frame():
        fit = _paper_fit()
        if fit["problems"]:
            return fail("Can't trace the outline. " + " ".join(fit["problems"]))
        if fit["z_problems"]:
            return fail(fit["z_problems"][0])
        w, h = settings.paper_w, settings.paper_h
        job = ctrl.start_job(f"Paper outline {w:g} x {h:g} mm", frame_gcode(w, h, settings.pen_up_z))
        return ok(job=job.to_dict())

    @app.post("/api/origin/go")
    def api_origin_go():
        r1 = ctrl.command(f"G90G21G0Z{settings.pen_up_z:.3f}")
        if not r1.ok:
            return fail(r1.text)
        r2 = ctrl.command("G0X0Y0")
        return ok() if r2.ok else fail(r2.text)

    @app.post("/api/stop")
    def api_stop():
        return ok(summary=ctrl.safe_stop())

    @app.post("/api/realtime/<what>")
    def api_realtime(what):
        table = {"hold": RT_HOLD, "resume": RT_RESUME, "status": RT_STATUS, "reset": RT_RESET}
        if what not in table:
            return fail("Unknown realtime command")
        ctrl.realtime(table[what])
        return ok()

    # ------------------------------------------------------------------ console
    @app.post("/api/command")
    def api_command():
        line = str(body().get("line", "")).strip()
        if not line:
            return fail("Empty command")
        upper = line.upper().replace(" ", "")
        if upper in ("?", "!", "~"):
            ctrl.realtime(upper.encode())
            return ok(lines=[])
        confirmed = bool(body().get("confirm"))
        if upper.startswith("$SLP") or (upper.startswith("$1=") and upper != "$1=255"):
            if not confirmed:
                return fail("This lets the motors switch off: the pen slide WILL drop. Confirm first.", 428)
        elif upper.startswith("$RST"):
            if not confirmed:
                return fail("$RST erases GRBL settings or offsets. Confirm first.", 428)
        elif upper.startswith("$") and "=" in upper and not upper.startswith("$J="):
            if not confirmed:
                return fail("This writes a GRBL setting to EEPROM. Confirm first.", 428)
        reply = ctrl.command(line, timeout=30)
        if reply.ok and re.match(r"^\$\d+=", upper):
            ctrl.read_settings()  # keep the app's copy in step (soft limits, travel, homing)
        return jsonify({"ok": reply.ok, "lines": reply.lines, "error": reply.text if not reply.ok else ""})

    # ------------------------------------------------------------------ GRBL settings
    @app.get("/api/grbl/settings")
    def api_grbl_settings():
        current = ctrl.read_settings() if ctrl.connected and not (ctrl.job and ctrl.job.active) else ctrl.grbl_settings
        rows = [{"key": k, "value": v, "name": SETTING_NAMES.get(k, "")} for k, v in sorted(current.items())]
        return jsonify(rows)

    def _defaults_diff() -> list[dict]:
        wanted = parse_settings_file(config.GRBL_SETTINGS_FILE.read_text(encoding="utf-8"))
        current = ctrl.read_settings()
        diff = []
        for key, text in wanted:
            value = float(text)
            cur = current.get(key)
            if key in KEEP_MACHINE_VALUE:
                continue
            if key in GRBL_FACTORY and cur is not None and abs(cur - GRBL_FACTORY[key]) > 1e-6:
                continue  # already measured or calibrated: don't undo it
            if cur is None or abs(cur - value) > 1e-6:
                diff.append({"key": key, "from": cur, "to": text, "name": SETTING_NAMES.get(key, "")})
        return diff

    @app.get("/api/grbl/defaults")
    def api_grbl_defaults_preview():
        return ok(changes=_defaults_diff(), kept=sorted(KEEP_MACHINE_VALUE | set(GRBL_FACTORY)))

    @app.post("/api/grbl/defaults")
    def api_grbl_defaults_apply():
        if not body().get("confirm"):
            return fail("Confirmation required", 428)
        if ctrl.state not in ("Idle", "Alarm"):
            return fail(f"GRBL must be Idle or Alarm to write settings (it is {ctrl.state}).")
        results = []
        for change in _defaults_diff():
            reply = ctrl.command(f"${change['key']}={change['to']}")
            results.append({"key": change["key"], "ok": reply.ok, "error": reply.text})
        ctrl.read_settings()
        return ok(results=results)

    @app.post("/api/grbl/setting")
    def api_grbl_setting():
        b = body()
        if not b.get("confirm"):
            return fail("Confirmation required", 428)
        key = int(b["key"])
        value = float(b["value"])
        if key == 1 and value != 255:
            return fail("$1 must stay 255: otherwise the motors switch off and the pen slide drops.")
        if key not in SETTING_NAMES:
            return fail(f"${key} is not a GRBL 1.1 setting")
        reply = ctrl.command(f"${key}={value:g}")
        ctrl.read_settings()
        return ok() if reply.ok else fail(reply.text)

    @app.get("/api/grbl/backup")
    def api_grbl_backup():
        current = ctrl.read_settings()
        text = "\n".join(f"${k}={v:g}" for k, v in sorted(current.items())) + "\n"
        reply = ctrl.command("$#")
        text += "".join(f"# {line}\n" for line in reply.lines)
        name = f"grbl_backup_{time.strftime('%Y%m%d_%H%M%S')}.txt"
        return Response(text, mimetype="text/plain", headers={"Content-Disposition": f"attachment; filename={name}"})

    # ------------------------------------------------------------------ app settings
    @app.get("/api/config")
    def api_config_get():
        from dataclasses import asdict

        return jsonify(asdict(settings))

    @app.post("/api/config")
    def api_config_set():
        from dataclasses import asdict

        notes = settings.update(body())
        config.save(settings)
        return ok(config=asdict(settings), notes=notes)

    # ------------------------------------------------------------------ files
    @app.get("/api/files")
    def api_files():
        files = []
        for p in sorted(uploads.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
            if p.is_file():
                files.append({"name": p.name, "size": p.stat().st_size, "mtime": p.stat().st_mtime})
        usage = sum(f["size"] for f in files) + sum(p.stat().st_size for p in prepared_dir.iterdir() if p.is_file())
        return jsonify({"files": files, "usage_mb": round(usage / 1e6, 1)})

    @app.post("/api/upload")
    def api_upload():
        f = request.files.get("file")
        if f is None or not f.filename:
            return fail("No file")
        name = safe_filename(f.filename)
        if Path(name).suffix.lower() not in ALLOWED_EXT:
            return fail("Only .svg and G-code files (.gcode .nc .ngc .gc .txt)")
        f.save(uploads / name)
        return ok(name=name)

    trash = uploads / ".trash"  # deleted files wait here for Undo; emptied after an hour

    @app.delete("/api/files/<name>")
    def api_delete(name):
        p = uploads / safe_filename(name)
        trash.mkdir(exist_ok=True)
        now = time.time()
        for old in trash.iterdir():
            if old.is_file() and now - old.stat().st_mtime > 3600:
                old.unlink(missing_ok=True)
        if p.is_file():
            dest = trash / p.name
            dest.unlink(missing_ok=True)
            p.replace(dest)
            os.utime(dest)  # trash age counts from the delete
        return ok()

    @app.post("/api/files/<name>/restore")
    def api_restore(name):
        name = safe_filename(name)
        src, dest = trash / name, uploads / name
        if not src.is_file():
            return fail("That file can't be restored any more.", 404)
        if dest.exists():
            return fail(f"A file called {name} already exists.", 409)
        src.replace(dest)
        return ok(name=name)

    @app.get("/api/files/<name>")
    def api_download(name):
        return send_from_directory(uploads, safe_filename(name), as_attachment=True)

    # ------------------------------------------------------------------ text
    @app.get("/api/text/fonts")
    def api_text_fonts():
        from ..geometry.text import DEFAULT_FONT, FONTS

        return ok(fonts=list(FONTS), default=DEFAULT_FONT)

    @app.post("/api/text")
    def api_text():
        """Typed text -> SVG file in the uploads (then Prepare it with 'Actual size')."""
        from ..geometry.text import TextOptions
        from ..jobs import make_text_svg

        b = body()
        try:
            t = TextOptions(
                text=str(b.get("text", "")), font=str(b.get("font", "Simple")),
                size=float(b.get("size", 7)), line_spacing=float(b.get("line_spacing", 1)),
                letter_spacing=float(b.get("letter_spacing", 0)), align=str(b.get("align", "left")),
                wrap=b.get("wrap", True) in (True, "true", "1", 1, "on"),
            )
            res = make_text_svg(t, PlotOptions.from_dict(b), settings, uploads, ctrl.grbl_settings)
        except (TypeError, ValueError) as exc:
            return fail(str(exc))
        return ok(**res)

    # ------------------------------------------------------------------ prepare and run
    @app.post("/api/prepare")
    def api_prepare():
        b = body()
        src = uploads / safe_filename(str(b.get("file", "")))
        if not src.exists():
            return fail("File not found")
        if src.suffix.lower() == ".svg":
            prep = prepare_svg(src, PlotOptions.from_dict(b), settings, ctrl.grbl_settings, prepared_dir)
        else:
            prep = prepare_gcode(src, settings, prepared_dir)
        state["prepared"] = prep.id
        env = _envelope(prep)
        return ok(job={**prep.summary(), "preview": prep.preview}, envelope=env)

    def _travel():
        g = ctrl.grbl_settings
        if all(k in g for k in (130, 131, 132)):
            return (g[130], g[131], g[132])
        return None

    def _envelope(prep) -> dict:
        if not ctrl.connected:
            return {"checked": False, "problems": [],
                    "note": "Not connected: envelope checked again at Start."}
        if ctrl.homing_enabled and not ctrl.homed:
            return {"checked": False, "problems": [],
                    "note": "Home first: the envelope can only be checked after homing."}
        problems = check_envelope(prep, ctrl.wco, _travel())
        if not ctrl.homing_enabled:
            # Bring-up: without homing, machine coordinates are wherever the gantry was at power-on,
            # so the travel check can't be trusted. Advise, don't block; Frame the page first.
            note = ("Homing is off ($22=0), so the machine travel can't be checked. "
                    "Use 'Frame page' to see the outline before starting.")
            return {"checked": False, "problems": [], "advisory": problems, "note": note}
        return {"checked": True, "problems": problems, "note": ""}

    @app.get("/api/prepared/<job_id>")
    def api_prepared(job_id):
        prep = load_prepared(job_id, prepared_dir)
        return ok(job={**prep.summary(), "preview": prep.preview}, envelope=_envelope(prep))

    @app.get("/api/prepared/<job_id>/gcode")
    def api_prepared_gcode(job_id):
        prep = load_prepared(job_id, prepared_dir)
        return send_from_directory(prepared_dir, prep.gcode_file, as_attachment=True)

    @app.post("/api/job/start")
    def api_job_start():
        b = body()
        prep = load_prepared(str(b.get("id", "")), prepared_dir)
        env = _envelope(prep)
        if env["problems"]:
            return fail("Job is outside the machine travel: " + "; ".join(env["problems"]))
        if ctrl.homing_enabled and not ctrl.homed:
            return fail("Home the machine before plotting.")
        lines = (prepared_dir / prep.gcode_file).read_text(encoding="ascii").splitlines()
        if not ctrl.homing_enabled and any(ln.startswith("G53") for ln in lines):
            # Prepared while homing was on: its park move uses machine coordinates
            return fail("This job parks in machine coordinates, but homing is now off ($22=0). Prepare it again.")
        job = ctrl.start_job(prep.source, lines, prep.stats.get("seconds"))
        return ok(job=job.to_dict(), envelope=env)

    @app.post("/api/job/frame")
    def api_job_frame():
        prep = load_prepared(str(body().get("id", "")), prepared_dir)
        w, h = prep.page["width"], prep.page["height"]
        problems = check_envelope(prep, ctrl.wco, _travel()) if ctrl.homing_enabled and ctrl.homed else []
        if problems:
            return fail("Page outline is outside the machine travel: " + "; ".join(problems))
        job = ctrl.start_job(f"Frame {w:g} x {h:g} mm", frame_gcode(w, h, settings.pen_up_z))
        return ok(job=job.to_dict())

    @app.post("/api/job/pause")
    def api_job_pause():
        ctrl.pause()
        return ok()

    @app.post("/api/job/resume")
    def api_job_resume():
        ctrl.resume()
        return ok()

    # ------------------------------------------------------------------ software updates
    @app.get("/api/update")
    def api_update_status():
        if updater is None:
            return ok(enabled=False, status={"current": __version__, "state": "disabled"})
        return ok(enabled=True, status=updater.status())

    @app.post("/api/update/check")
    def api_update_check():
        if updater is None:
            return fail("Updates are only available in the installed desktop app.")
        return ok(status=updater.check())

    @app.post("/api/update/download")
    def api_update_download():
        if updater is None:
            return fail("Updates are only available in the installed desktop app.")
        from ..updater import UpdateError

        try:
            updater.start_download()
        except UpdateError as exc:
            return fail(str(exc))
        return ok(status=updater.status())

    @app.post("/api/update/reveal")
    def api_update_reveal():
        if updater is None or updater.file is None:
            return fail("Nothing downloaded yet.")
        from ..updater import UpdateError, reveal

        try:
            reveal(updater.file)
        except (UpdateError, OSError) as exc:
            return fail(str(exc))
        return ok(file=str(updater.file))

    @app.post("/api/update/install")
    def api_update_install():
        if updater is None:
            return fail("Updates are only available in the installed desktop app.")
        if not body().get("confirm"):
            return fail("Confirmation required", 428)
        if ctrl.job and ctrl.job.active:
            return fail("A job is running. Finish or stop it before updating.")
        if ctrl.connected and ctrl.state not in ("Idle", "Alarm"):
            return fail(f"The machine is {ctrl.state}. Wait until it is Idle before updating.")
        st = updater.status()
        if st["state"] != "downloaded" or updater.file is None:
            return fail("Download the update first.")
        if updater.mode == "python":
            from ..pyinstall import InstallError, activate, start_app

            try:
                activate(updater.root, updater.staged)
            except (InstallError, OSError) as exc:
                return fail(str(exc))
            if ctrl.connected:
                ctrl.disconnect()  # motors stay energised: closing the port does not reset the Uno
            if on_quit:
                import threading

                def restart():
                    start_app(updater.root)
                    on_quit()

                threading.Timer(1.0, restart).start()
            return ok(close_window=True,
                      note=f"Version {updater.staged} is installed. The app restarts in a few seconds.")
        from ..updater import InstallerBlocked, UpdateError, launch_installer

        try:
            launch_installer(updater.file)  # first, so a blocked installer leaves the connection alone
        except InstallerBlocked as exc:
            return fail(str(exc), 409, blocked=True, file=str(updater.file))
        except (UpdateError, OSError) as exc:
            return fail(str(exc))
        if ctrl.connected:
            ctrl.disconnect()  # motors stay energised: closing the port does not reset the Uno
        if on_quit:
            import threading

            threading.Timer(1.0, on_quit).start()
        return ok(note="Installer started. The app closes now and restarts when the update is done.")

    return app
