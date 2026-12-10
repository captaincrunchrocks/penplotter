"""The one object that owns the serial port and talks GRBL.

- Character-counting streaming: never more than 127 bytes un-acknowledged in GRBL's
  128-byte RX buffer (brief 4.2, gotcha 7).
- Status polling ('?' every 0.2 s), WCO caching, WPos = MPos - WCO.
- Jobs: start / pause / resume / safe stop (hold -> wait Hold:0 -> reset -> pen up).
- Error/alarm lines translated to text in the log.
- Auto-reconnect when the USB cable is unplugged and plugged back in.
Nothing here is ever run against real hardware by the tests: they use the simulator.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field

from .messages import alarm_text, error_text
from .status import StatusReport, Vec3, add, parse_setting_line, parse_status, sub
from .transport import Transport

log = logging.getLogger(__name__)

RX_LIMIT = 127  # bytes allowed in flight (GRBL RX buffer is 128)
LINE_MAX = 80  # GRBL line buffer
POLL_INTERVAL = 0.2

RT_STATUS = b"?"
RT_HOLD = b"!"
RT_RESUME = b"~"
RT_RESET = b"\x18"
RT_JOG_CANCEL = b"\x85"


class GrblError(Exception):
    """A command failed or the controller is not in a state to accept it."""


@dataclass
class Reply:
    ok: bool
    lines: list[str] = field(default_factory=list)
    error: int | None = None
    text: str = ""


class _Waiter:
    def __init__(self) -> None:
        self.event = threading.Event()
        self.reply: Reply | None = None
        self.lines: list[str] = []

    def finish(self, reply: Reply) -> None:
        self.reply = reply
        self.event.set()


@dataclass
class Job:
    name: str
    lines: list[str]
    sent: int = 0
    acked: int = 0
    state: str = "running"  # running, paused, done, failed, stopped
    message: str = ""
    started: float = field(default_factory=time.time)
    finished: float | None = None
    estimate_s: float | None = None
    cancel: bool = False

    @property
    def total(self) -> int:
        return len(self.lines)

    @property
    def progress(self) -> float:
        return 0.0 if not self.lines else self.acked / len(self.lines)

    @property
    def active(self) -> bool:
        return self.state in ("running", "paused")

    def to_dict(self) -> dict:
        elapsed = (self.finished or time.time()) - self.started
        return {
            "name": self.name, "state": self.state, "message": self.message,
            "total": self.total, "sent": self.sent, "acked": self.acked,
            "progress": round(self.progress, 4), "elapsed_s": round(elapsed, 1),
            "estimate_s": self.estimate_s,
        }


def clean_line(line: str) -> str:
    """Strip comments and spaces, uppercase. GRBL ignores them anyway; this saves RX buffer."""
    line = re.sub(r"\(.*?\)", "", line)
    line = line.split(";", 1)[0]
    return "".join(line.split()).upper()


class Controller:
    def __init__(
        self,
        transport_factory: Callable[[str], Transport],
        pen_up_z: Callable[[], float] = lambda: 5.0,
    ) -> None:
        self._factory = transport_factory
        self._pen_up_z = pen_up_z
        self._t: Transport | None = None
        self.port: str | None = None

        self._write_lock = threading.Lock()
        self._cv = threading.Condition()  # guards everything below
        self._pending: deque[tuple[int, _Waiter | None, bool]] = deque()
        self._inflight = 0
        self._resets = 0
        self._status_seq = 0

        self.connected = False
        self.connecting = False
        self.status: StatusReport | None = None
        self.wco: Vec3 = (0.0, 0.0, 0.0)
        self.mpos: Vec3 | None = None
        self.homed = False
        self.alarm: tuple[int, str] | None = None
        self.needs_reset = False
        self.last_error: str = ""
        self.banner = ""
        self.grbl_settings: dict[int, float] = {}
        self.measuring = False  # setup wizard is measuring travel: never shorten jogs
        self.home_count = 0  # bumped on every successful $H (the setup wizard checks it)
        self.job: Job | None = None
        self.max_inflight_seen = 0

        self.log_lines: deque[dict] = deque(maxlen=1000)
        self._log_seq = 0

        self._stop_threads = threading.Event()
        self._user_disconnect = True
        self._reader: threading.Thread | None = None
        self._poller: threading.Thread | None = None
        self._reconnector: threading.Thread | None = None
        self.auto_reconnect = True

    # ------------------------------------------------------------------ log
    def _log(self, kind: str, text: str) -> None:
        with self._cv:
            self._log_seq += 1
            self.log_lines.append({"seq": self._log_seq, "t": time.time(), "kind": kind, "text": text})
        if kind in ("tx", "rx"):
            log.debug("%s %s", kind, text)
        elif kind == "error":
            log.warning(text)
        else:
            log.info(text)

    def log_since(self, seq: int) -> list[dict]:
        with self._cv:
            return [e for e in self.log_lines if e["seq"] > seq]

    # ------------------------------------------------------------------ connect
    def connect(self, port: str, timeout: float = 4.0) -> None:
        if self.connected:
            self.disconnect()
        self.port = port
        self._user_disconnect = False
        self._open(timeout)

    def _open(self, timeout: float) -> None:
        self.connecting = True
        try:
            t = self._factory(self.port or "")
            t.open()
        except OSError as exc:
            self.connecting = False
            raise GrblError(f"Cannot open {self.port}: {exc}") from exc
        self._t = t
        with self._cv:
            self._pending.clear()
            self._inflight = 0
            self.status = None
            self.banner = ""
            self.homed = False
            self.alarm = None
            self.needs_reset = False
        self._stop_threads.clear()
        self._reader = threading.Thread(target=self._read_loop, name="grbl-reader", daemon=True)
        self._reader.start()
        self._log("info", f"Opened {t.name}. Opening the port resets the Uno: waiting for GRBL...")

        # Wait for the banner. If the Uno did not reset (anti-reset capacitor), ask for status.
        deadline = time.monotonic() + timeout
        asked = False
        with self._cv:
            while not self.banner and self.status is None:
                left = deadline - time.monotonic()
                if left <= 0:
                    break
                if not asked and left < timeout / 2:
                    asked = True
                    self._cv.release()
                    try:
                        self._write(b"\n" + RT_STATUS)
                    except OSError:
                        pass
                    finally:
                        self._cv.acquire()
                self._cv.wait(0.05)
            ok = bool(self.banner) or self.status is not None
        if not ok:
            self._shutdown_threads()
            self.connecting = False
            raise GrblError(
                f"No reply from GRBL on {self.port}. Is GRBL flashed (not the test sketch)? "
                "Is another program (Serial Monitor, UGS) using the port?"
            )
        self.connected = True
        self.connecting = False
        self._poller = threading.Thread(target=self._poll_loop, name="grbl-poll", daemon=True)
        self._poller.start()
        self.wait_status(lambda s: True, 2.0)  # so the state is known before anything else
        self._log("info", f"Connected: {self.banner or 'GRBL (no banner, Uno did not reset)'}")
        if self.banner and not self.banner.startswith("Grbl 1.1"):
            self._log("error", f"This software needs GRBL 1.1h, but the Uno says '{self.banner}'. Flash GRBL 1.1h.")
        try:
            self.read_settings()
        except GrblError as exc:
            self._log("warn", f"Could not read $$: {exc}")

    def disconnect(self) -> None:
        self._user_disconnect = True
        if self.job and self.job.active:
            self._fail_job("Disconnected by user")
        self._shutdown_threads()
        self.connected = False
        self._log("info", "Disconnected.")

    def _shutdown_threads(self) -> None:
        self._stop_threads.set()
        t = self._t
        self._t = None
        if t is not None:
            try:
                t.close()
            except OSError:
                pass
        for th in (self._reader, self._poller):
            if th is not None and th is not threading.current_thread():
                th.join(timeout=2)
        with self._cv:
            for _, waiter, _ in self._pending:
                if waiter:
                    waiter.finish(Reply(False, text="Disconnected"))
            self._pending.clear()
            self._inflight = 0
            self._cv.notify_all()

    def _connection_lost(self, why: str) -> None:
        if self._stop_threads.is_set():
            return
        self._log("error", f"Connection lost: {why}")
        if self.job and self.job.active:
            self._fail_job("Serial link lost during the job. Position is unknown: home before plotting again.")
        self._stop_threads.set()
        t = self._t
        self._t = None
        if t is not None:
            try:
                t.close()
            except OSError:
                pass
        self.connected = False
        self.homed = False
        with self._cv:
            for _, waiter, _ in self._pending:
                if waiter:
                    waiter.finish(Reply(False, text="Connection lost"))
            self._pending.clear()
            self._inflight = 0
            self._cv.notify_all()
        if self.auto_reconnect and not self._user_disconnect:
            self._reconnector = threading.Thread(target=self._reconnect_loop, daemon=True)
            self._reconnector.start()

    def _reconnect_loop(self) -> None:
        while not self._user_disconnect and not self.connected:
            time.sleep(2.0)
            if self._user_disconnect:
                return
            try:
                self._open(timeout=4.0)
                self._log("info", "Reconnected. The Uno was reset: home before plotting.")
                return
            except GrblError:
                continue

    # ------------------------------------------------------------------ low level IO
    def _write(self, data: bytes) -> None:
        t = self._t
        if t is None:
            raise OSError("not connected")
        with self._write_lock:
            t.write(data)

    def realtime(self, byte: bytes) -> None:
        """Send a single realtime byte (?, !, ~, Ctrl-X, 0x85). Never buffered by GRBL."""
        if not self.connected:
            raise GrblError("Not connected")
        if byte != RT_STATUS:
            names = {RT_HOLD: "feed hold (!)", RT_RESUME: "resume (~)", RT_RESET: "soft reset (Ctrl-X)",
                     RT_JOG_CANCEL: "jog cancel (0x85)"}
            self._log("tx", names.get(byte, repr(byte)))
        try:
            self._write(byte)
        except OSError as exc:
            self._connection_lost(str(exc))
            raise GrblError("Connection lost") from exc

    def _send_line(self, line: str, waiter: _Waiter | None, is_job: bool, log_it: bool = True) -> None:
        data = (line + "\n").encode("ascii")
        if len(data) > RX_LIMIT:
            raise GrblError(f"Line too long ({len(data)} bytes): {line[:40]}...")
        with self._cv:
            while self._inflight + len(data) > RX_LIMIT:
                if not self.connected or self._stop_threads.is_set():
                    raise GrblError("Not connected")
                if is_job and self.job is not None and self.job.cancel:
                    raise GrblError("Job cancelled")
                self._cv.wait(0.1)
            self._pending.append((len(data), waiter, is_job))
            self._inflight += len(data)
            self.max_inflight_seen = max(self.max_inflight_seen, self._inflight)
        if log_it:
            self._log("tx", line)
        try:
            self._write(data)
        except OSError as exc:
            self._connection_lost(str(exc))
            raise GrblError("Connection lost") from exc

    def command(self, line: str, timeout: float = 10.0, allow_during_job: bool = False) -> Reply:
        """Send one line and wait for its 'ok' / 'error:N'. Collects lines GRBL prints before it."""
        if not self.connected:
            raise GrblError("Not connected")
        if self.job and self.job.active and not allow_during_job:
            raise GrblError("A job is running. Pause or stop it first.")
        line = line.strip()
        if not line:
            raise GrblError("Empty command")
        if len(line) > LINE_MAX:
            raise GrblError(f"Line longer than {LINE_MAX} characters")
        waiter = _Waiter()
        self._send_line(line, waiter, is_job=False)
        if not waiter.event.wait(timeout):
            raise GrblError(f"No reply to '{line}' within {timeout:.0f} s")
        assert waiter.reply is not None
        if waiter.reply.ok and ("G10" in line.upper() or "G92" in line.upper()):
            # GRBL reports the new work offset (WCO) in the next status report: wait for it,
            # so envelope checks right after "Set page origin" use the new origin.
            self.wait_status(lambda s: s.wco is not None, 1.5)
        return waiter.reply

    def command_ok(self, line: str, timeout: float = 10.0) -> Reply:
        reply = self.command(line, timeout)
        if not reply.ok:
            raise GrblError(reply.text or "Command failed")
        return reply

    # ------------------------------------------------------------------ reader
    def _read_loop(self) -> None:
        while not self._stop_threads.is_set():
            t = self._t
            if t is None:
                return
            try:
                line = t.readline(0.1)
            except OSError as exc:
                self._connection_lost(str(exc))
                return
            if line is None:
                continue
            line = line.strip()
            if line:
                self._handle_line(line)

    def _handle_line(self, line: str) -> None:
        if line.startswith("<"):
            report = parse_status(line)
            if report:
                self._update_status(report)
            return
        self._log("rx", line)
        if line == "ok" or line.startswith("error:"):
            self._handle_ack(line)
            return
        if line.startswith("Grbl ") or line.startswith("GrblHAL"):
            self._handle_reset(line)
            return
        if line.startswith("ALARM:"):
            try:
                code = int(line[6:])
            except ValueError:
                code = 0
            text = alarm_text(code)
            self.alarm = (code, text)
            if code in (1, 3, 6, 7, 8, 9, 10):
                self.homed = False
            self._log("error", f"ALARM {code}: {text}")
            if self.job and self.job.active and not self.job.cancel:
                self._fail_job(f"ALARM {code}: {text}")
            return
        if line == "[MSG:Reset to continue]":
            self.needs_reset = True
        # Anything else ($$ output, [MSG:...], [GC:...]) belongs to the command at the front
        with self._cv:
            if self._pending and self._pending[0][1] is not None:
                self._pending[0][1].lines.append(line)

    def _handle_ack(self, line: str) -> None:
        with self._cv:
            if not self._pending:
                self._log("warn", f"Unexpected '{line}' (nothing pending)")
                return
            size, waiter, is_job = self._pending.popleft()
            self._inflight -= size
            self._cv.notify_all()
        if line == "ok":
            if waiter:
                waiter.finish(Reply(True, waiter.lines))
            if is_job and self.job:
                self.job.acked += 1
            return
        code = int(line[6:]) if line[6:].isdigit() else -1
        # GRBL 1.1 only sends numbers; text after 'error:' means an older or different firmware
        text = error_text(code) if code >= 0 else (
            f"Controller replied '{line}' (not GRBL 1.1 format: is GRBL 1.1h flashed?)")
        self.last_error = f"error {code}: {text}"
        self._log("error", f"error {code}: {text}")
        if waiter:
            waiter.finish(Reply(False, waiter.lines, code, text))
        if is_job and self.job and self.job.active:
            self.job.acked += 1
            # A rejected line means the drawing is wrong from here on: stop safely.
            self.job.message = f"GRBL rejected line {self.job.acked}: error {code}: {text}"
            threading.Thread(target=self._stop_after_error, daemon=True).start()

    def _stop_after_error(self) -> None:
        job = self.job
        try:
            self.safe_stop()
        finally:
            if job:
                job.state = "failed"

    def _handle_reset(self, banner: str) -> None:
        with self._cv:
            self.banner = banner
            self._resets += 1
            for _, waiter, _ in self._pending:
                if waiter:
                    waiter.finish(Reply(False, text="GRBL was reset"))
            self._pending.clear()
            self._inflight = 0
            self.needs_reset = False
            self._cv.notify_all()
        if self.job and self.job.active and not self.job.cancel:
            self._fail_job("GRBL reset during the job.")
        self._log("info", "GRBL started / reset.")

    def _update_status(self, report: StatusReport) -> None:
        with self._cv:
            if report.wco is not None:
                self.wco = report.wco
            if report.mpos is not None:
                self.mpos = report.mpos
            elif report.wpos is not None:
                self.mpos = add(report.wpos, self.wco)
            if report.state != "Alarm":
                self.alarm = None
            self.status = report
            self._status_seq += 1
            self._cv.notify_all()

    def _poll_loop(self) -> None:
        while not self._stop_threads.wait(POLL_INTERVAL):
            try:
                self._write(RT_STATUS)
            except OSError as exc:
                self._connection_lost(str(exc))
                return

    # ------------------------------------------------------------------ state helpers
    @property
    def state(self) -> str:
        if not self.connected:
            return "Disconnected"
        return self.status.state if self.status else "Unknown"

    @property
    def wpos(self) -> Vec3 | None:
        return sub(self.mpos, self.wco) if self.mpos is not None else None

    def wait_status(self, pred: Callable[[StatusReport], bool], timeout: float) -> bool:
        """Wait for a *new* status report that satisfies pred."""
        deadline = time.monotonic() + timeout
        with self._cv:
            seq = self._status_seq
            while True:
                if self._status_seq != seq and self.status is not None and pred(self.status):
                    return True
                left = deadline - time.monotonic()
                if left <= 0 or not self.connected:
                    return False
                self._cv.wait(min(left, 0.1))

    def wait_idle(self, timeout: float) -> bool:
        return self.wait_status(lambda s: s.state == "Idle" and (s.planner_free in (None, 15)), timeout)

    def _wait_reset(self, resets_before: int, timeout: float) -> bool:
        deadline = time.monotonic() + timeout
        with self._cv:
            while self._resets == resets_before:
                left = deadline - time.monotonic()
                if left <= 0:
                    return False
                self._cv.wait(min(left, 0.1))
        return True

    # ------------------------------------------------------------------ machine actions
    def read_settings(self) -> dict[int, float]:
        reply = self.command_ok("$$")
        settings = {}
        for line in reply.lines:
            parsed = parse_setting_line(line)
            if parsed:
                settings[parsed[0]] = parsed[1]
        self.grbl_settings = settings
        return settings

    @property
    def homing_enabled(self) -> bool:
        return int(self.grbl_settings.get(22, 0)) == 1

    def unlock(self) -> Reply:
        if self.needs_reset:
            before = self._resets
            self.realtime(RT_RESET)
            self._wait_reset(before, 3.0)
        return self.command("$X")

    def home(self) -> Reply:
        if self.needs_reset:
            before = self._resets
            self.realtime(RT_RESET)
            self._wait_reset(before, 3.0)
        reply = self.command("$H", timeout=120.0)
        if reply.ok:
            self.homed = True
            self.home_count += 1
            self._log("info", "Homing complete.")
        return reply

    SOFT_LIMIT_MARGIN = 0.01  # mm kept inside GRBL's [-travel, 0] so a clamped jog is never refused

    def clamp_jog(self, dx: float, dy: float, dz: float) -> tuple[tuple[float, float, float], list[str]]:
        """Shorten a jog so it stops at the soft limit instead of being refused (error 15).

        GRBL refuses the WHOLE jog when its target is past the travel, so a 10 mm step that would end
        3 mm past the end does not move at all. Only applied when homed, soft limits on ($20=1),
        travel known ($130-$132) and the machine is idle (while moving, MPos is not the jog's start).
        """
        g = self.grbl_settings
        if self.measuring or not (self.homed and int(g.get(20, 0)) == 1 and all(k in g for k in (130, 131, 132))):
            return (dx, dy, dz), []
        # Use a fresh report: the cached one can be from before homing or the last jog.
        if not self.wait_status(lambda s: True, 1.0) or self.state != "Idle" or self.mpos is None:
            return (dx, dy, dz), []
        out, notes, m = [], [], self.SOFT_LIMIT_MARGIN
        for axis, d, pos, travel in zip("XYZ", (dx, dy, dz), self.mpos, (g[130], g[131], g[132]), strict=True):
            lo, hi = -abs(travel) + m, -m
            target = min(max(pos + d, lo), hi) if d else pos
            nd = round(target - pos, 3) if d else 0.0
            if d and (nd == 0 or (nd > 0) != (d > 0)):
                nd = 0.0
                notes.append(f"{axis} is already at its limit")
            elif d and abs(nd - d) > 1e-3:
                notes.append(f"{axis} stopped at its limit ({nd:+.2f} mm instead of {d:+g})")
            out.append(nd)
        return (out[0], out[1], out[2]), notes

    def jog(self, dx: float = 0.0, dy: float = 0.0, dz: float = 0.0, feed: float = 1000.0,
            clamp: bool = True) -> Reply:
        notes: list[str] = []
        if clamp:
            (dx, dy, dz), notes = self.clamp_jog(dx, dy, dz)
        words = "".join(f"{a}{v:.3f}".rstrip("0").rstrip(".") for a, v in (("X", dx), ("Y", dy), ("Z", dz)) if v)
        if not words:
            if notes:
                return Reply(False, text="; ".join(notes) + ".")
            raise GrblError("Nothing to jog")
        reply = self.command(f"$J=G91G21{words}F{feed:.0f}")
        if notes and reply.ok:
            reply.text = "; ".join(notes) + "."
        return reply

    def jog_cancel(self) -> None:
        self.realtime(RT_JOG_CANCEL)

    def safe_stop(self) -> str:
        """Hold -> wait for Hold:0 -> soft reset (position kept) -> pen up. Returns a summary."""
        if not self.connected:
            raise GrblError("Not connected")
        job = self.job
        if job and job.active:
            job.cancel = True
        state = self.state
        steps: list[str] = []
        if state == "Jog":
            self.realtime(RT_JOG_CANCEL)
            self.wait_idle(3.0)
            steps.append("jog cancelled")
        elif state == "Home":
            before = self._resets
            self.realtime(RT_RESET)  # aborting homing always ends in an alarm
            self._wait_reset(before, 3.0)
            steps.append("homing aborted")
        elif state in ("Run", "Hold", "Idle") and (self._pending or state != "Idle" or (job and job.active)):
            # Never reset while moving: hold first (also from Idle, where it completes at once),
            # wait for Hold:0, then reset to flush the buffers with the position kept.
            st = self.status
            if not (st and st.state == "Hold" and st.substate == 0):
                self.realtime(RT_HOLD)
            if self.wait_status(lambda s: s.state == "Hold" and s.substate == 0, 8.0):
                steps.append("hold complete")
                before = self._resets
                self.realtime(RT_RESET)
                if self._wait_reset(before, 3.0):
                    steps.append("buffer cleared (reset)")
                self.wait_status(lambda s: True, 1.0)
            else:
                steps.append("hold did NOT complete: not resetting (would lose position). Press STOP again")
        if job and job.active:
            job.state = "stopped"
            job.finished = time.time()
            job.message = job.message or "Stopped by user"
        if self.state == "Alarm":
            steps.append("ALARM: position lost. Home before plotting; the pen was not lifted")
        else:
            try:
                reply = self.command(f"G90G21G0Z{self._pen_up_z():.3f}", timeout=15.0)
                steps.append("pen up" if reply.ok else f"pen up failed: {reply.text}")
            except GrblError as exc:
                steps.append(f"pen up failed: {exc}")
        summary = "Stop: " + ", ".join(steps)
        self._log("info", summary)
        return summary

    # ------------------------------------------------------------------ jobs
    def start_job(self, name: str, gcode_lines: list[str], estimate_s: float | None = None) -> Job:
        if not self.connected:
            raise GrblError("Not connected")
        if self.job and self.job.active:
            raise GrblError("A job is already running")
        if self.state != "Idle":
            raise GrblError(f"GRBL must be Idle to start a job (it is {self.state}).")
        if self.homing_enabled and not self.homed:
            raise GrblError("Home the machine before plotting.")
        lines = [c for c in (clean_line(raw) for raw in gcode_lines) if c]
        too_long = [i + 1 for i, c in enumerate(lines) if len(c) > LINE_MAX]
        if too_long:
            raise GrblError(f"Lines longer than {LINE_MAX} characters: {too_long[:5]}")
        if not lines:
            raise GrblError("The job is empty")
        job = Job(name=name, lines=lines, estimate_s=estimate_s)
        self.job = job
        self._log("info", f"Job started: {name} ({len(lines)} lines)")
        threading.Thread(target=self._stream, args=(job,), name="grbl-stream", daemon=True).start()
        return job

    def _stream(self, job: Job) -> None:
        try:
            for line in job.lines:
                if job.cancel or not job.active:
                    return
                self._send_line(line, None, is_job=True, log_it=False)
                job.sent += 1
            # everything is in GRBL; wait until it is acknowledged and the machine is Idle
            while job.active and not job.cancel:
                if job.acked >= job.total and self.wait_idle(0.5):
                    job.state = "done"
                    job.finished = time.time()
                    self._log("info", f"Job finished: {job.name}")
                    return
                if not self.connected:
                    return
                time.sleep(0.05)
        except GrblError as exc:
            if job.active and not job.cancel:
                self._fail_job(str(exc))

    def _fail_job(self, why: str) -> None:
        job = self.job
        if job and job.active:
            job.state = "failed"
            job.cancel = True
            job.finished = time.time()
            job.message = why
            self._log("error", f"Job failed: {why}")

    def pause(self) -> None:
        if not (self.job and self.job.state == "running"):
            raise GrblError("No running job")
        self.realtime(RT_HOLD)
        self.job.state = "paused"

    def resume(self) -> None:
        if not (self.job and self.job.state == "paused"):
            raise GrblError("No paused job")
        self.realtime(RT_RESUME)
        self.job.state = "running"

    # ------------------------------------------------------------------ snapshot for the UI
    def snapshot(self) -> dict:
        s = self.status
        mpos, wpos = self.mpos, self.wpos
        return {
            "connected": self.connected,
            "connecting": self.connecting,
            "port": self.port,
            "state": self.state,
            "substate": s.substate if s else None,
            "mpos": [round(v, 3) for v in mpos] if mpos else None,
            "wpos": [round(v, 3) for v in wpos] if wpos else None,
            "wco": [round(v, 3) for v in self.wco],
            "pins": s.pins if s else "",
            "buffer": {"planner_free": s.planner_free, "rx_free": s.rx_free} if s else None,
            "feed": s.feed if s else None,
            "homed": self.homed,
            "homing_enabled": self.homing_enabled,
            "alarm": {"code": self.alarm[0], "text": self.alarm[1]} if self.alarm else None,
            "needs_reset": self.needs_reset,
            "last_error": self.last_error,
            "job": self.job.to_dict() if self.job else None,
            "log_seq": self._log_seq,
        }
