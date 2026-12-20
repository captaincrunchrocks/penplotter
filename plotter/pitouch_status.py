"""Pi Touch status file: what the plotter is doing, for the Pi Touch screen.

While the app runs, a background thread writes ~/.pitouch/status/plotter.json every
5 seconds. The Pi Touch checker on the same PC (pitouch-statusline.py) sends fresh files
(changed in the last 2 minutes) to the Pi, which shows them on its Workshop screen.
This module only writes a small local file; it sends nothing over the network, and
holds no file paths or user data beyond the job name.

Writes are atomic (temp file, then rename) and never raise, so a full disk or a
locked folder can't disturb a plot.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
import threading
import time

from . import __version__

log = logging.getLogger("plotter.pitouch")

STATUS_DIR = os.path.join(os.path.expanduser("~"), ".pitouch", "status")
NAME = "plotter"
EVERY_S = 5.0
MAX_BYTES = 16_000  # the checker ignores bigger files


def write_status(name: str, data: dict, directory: str | None = None) -> bool:
    """Write <directory>/<name>.json atomically. Returns False (never raises) on failure."""
    directory = directory or STATUS_DIR
    try:
        text = json.dumps(data, separators=(",", ":"), default=str)
        if len(text.encode()) > MAX_BYTES:
            return False
        os.makedirs(directory, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=f".{name}.", suffix=".tmp", dir=directory)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(text)
            os.replace(tmp, os.path.join(directory, name + ".json"))
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        return True
    except Exception:
        return False


def status_from(snap: dict, simulated: bool = False, closed: bool = False) -> dict:
    """Turn Controller.snapshot() into the Pi Touch status file (schema 1)."""
    connected = bool(snap.get("connected")) and not closed
    grbl = str(snap.get("state") or "")
    job = snap.get("job") or None
    job_state = job.get("state") if job else None
    alarm = snap.get("alarm")
    if closed:
        state = "closed"
    elif snap.get("connecting") and not connected:
        state = "connecting"
    elif not connected:
        state = "offline"
    elif job_state == "paused" or grbl.startswith("Hold"):
        state = "paused"
    elif job_state == "running":
        state = "plotting"
    elif alarm or grbl == "Alarm" or snap.get("needs_reset"):
        state = "alarm"
    elif grbl == "Home":
        state = "homing"
    elif grbl in ("Run", "Jog"):
        state = "busy"
    else:
        state = "idle"

    out_job = None
    if job and job_state in ("running", "paused"):
        progress = float(job.get("progress") or 0)
        elapsed = job.get("elapsed_s")
        est = job.get("estimate_s")
        remaining = None
        if est:
            remaining = max(0, round(est * (1 - progress)))
        elif elapsed and progress > 0.02:
            remaining = max(0, round(elapsed / progress - elapsed))
        out_job = {"name": str(job.get("name") or "")[:80], "progress": round(progress * 100, 1),
                   "elapsed_s": round(elapsed) if elapsed is not None else None,
                   "estimate_s": round(est) if est else None, "remaining_s": remaining}

    message = ""
    if job and job_state in ("done", "failed", "stopped"):
        message = str(job.get("message") or f"Last plot {job_state}.")[:200]
    error = ""
    if alarm:
        error = f"ALARM {alarm.get('code')}: {alarm.get('text') or ''}".strip()[:200]
    elif snap.get("last_error"):
        error = str(snap["last_error"])[:200]

    return {
        "schema": 1,
        "app": "A5 Plotter",
        "version": __version__,
        "kind": "plotter",
        "updated": round(time.time()),
        "state": state,
        "connected": connected,
        "device": "A5 pen plotter" + (" (simulator)" if simulated else ""),
        "port": snap.get("port") if connected else None,
        "activity": "",
        "job": out_job if connected else None,
        "homed": bool(snap.get("homed")) if connected else None,
        "temps": [],
        "message": message,
        "last_error": error,
    }


class StatusWriter:
    """Background thread that writes the status file every EVERY_S seconds."""

    def __init__(self, ctrl, simulated: bool = False, directory: str | None = None, every: float = EVERY_S):
        self.ctrl = ctrl
        self.simulated = simulated
        self.directory = directory
        self.every = every
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def write(self, closed: bool = False) -> bool:
        try:
            return write_status(NAME, status_from(self.ctrl.snapshot(), self.simulated, closed), self.directory)
        except Exception as exc:  # never let the status file disturb the plotter
            log.debug("Pi Touch status not written: %s", exc)
            return False

    def _run(self) -> None:
        while not self._stop.is_set():
            self.write()
            self._stop.wait(self.every)

    def start(self) -> "StatusWriter":
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="pitouch-status", daemon=True)
            self._thread.start()
        return self

    def stop(self) -> None:
        """Stop the thread and leave a final 'closed' status."""
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2)
        self.write(closed=True)
