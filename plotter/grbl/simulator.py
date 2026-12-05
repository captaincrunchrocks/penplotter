"""A simulated GRBL 1.1h, so the whole app can run and be tested with no hardware.

It behaves like the real controller in the ways the software depends on:
- banner after "power-up" (open), Alarm at boot when homing is enabled ($22=1);
- 128-byte serial RX buffer and a 15-block planner: 'ok' is sent when a line
  enters the planner, so character-counting streaming is exercised for real;
- realtime bytes ?, !, ~, Ctrl-X, jog cancel (0x85);
- reset during motion -> ALARM:3 (position lost); reset after a completed hold keeps position;
- homing with GRBL's negative machine coordinates; soft limits; jogging; G10 L20 P1;
- settings ($$, $N=, $RST), $#, $G, $I, $X, $H.
Motion is simplified: constant speed per block (no acceleration), arcs as straight lines.
Bytes that overflow the RX buffer are dropped, as on the real Uno, and counted in
`overflow_bytes` so tests can prove the streamer never overflows it.
"""

from __future__ import annotations

import math
import queue
import re
import threading
import time
from collections import deque
from dataclasses import dataclass

RX_SIZE = 128
PLANNER_SIZE = 15
LINE_MAX = 80

DEFAULT_SETTINGS: dict[int, float] = {
    0: 10, 1: 25, 2: 0, 3: 0, 4: 0, 5: 0, 6: 0, 10: 1, 11: 0.010, 12: 0.002, 13: 0,
    20: 0, 21: 0, 22: 0, 23: 0, 24: 25.0, 25: 500.0, 26: 250, 27: 1.0,
    30: 1000, 31: 0, 32: 0,
    100: 250.0, 101: 250.0, 102: 250.0, 110: 500.0, 111: 500.0, 112: 500.0,
    120: 10.0, 121: 10.0, 122: 10.0, 130: 200.0, 131: 200.0, 132: 200.0,
}
INT_SETTINGS = {0, 1, 2, 3, 4, 5, 6, 10, 13, 20, 21, 22, 23, 26, 30, 31, 32}

WORD_RE = re.compile(r"([A-Z])([-+]?(?:\d+\.?\d*|\.\d+))")


@dataclass
class _Block:
    start: tuple[float, float, float]
    end: tuple[float, float, float]
    duration: float  # seconds at 1x
    jog: bool = False
    dwell: bool = False
    feed: float = 0.0
    elapsed: float = 0.0


class GrblSimulator:
    """Implements the Transport interface (open/close/write/readline)."""

    name = "simulator"

    def __init__(self, speed: float = 1.0, boot_delay: float = 0.8) -> None:
        self.speed = speed  # 1.0 = real time, 20 = 20x faster
        self.boot_delay = boot_delay
        # "EEPROM": survives close/open like the real Uno
        self.settings: dict[int, float] = dict(DEFAULT_SETTINGS)
        self.wco = [0.0, 0.0, 0.0]
        self.pins = ""  # tests can set e.g. "X" to fake a pressed switch
        self.overflow_bytes = 0
        self.lines_received: list[str] = []
        self._lock = threading.RLock()
        self._out: queue.Queue[str] = queue.Queue()
        self._thread: threading.Thread | None = None
        self._running = False
        self._reset_runtime()

    # ------------------------------------------------------------------ transport API
    def open(self) -> None:
        self.close()
        with self._lock:
            self._reset_runtime()
            self._out = queue.Queue()
            self._boot_at = time.monotonic() + self.boot_delay
            self._booted = False
            self._running = True
        self._thread = threading.Thread(target=self._run, name="grbl-sim", daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._running = False
        if self._thread is not None:
            self._thread.join(timeout=1)
        self._thread = None

    @property
    def is_open(self) -> bool:
        return self._running

    def write(self, data: bytes) -> None:
        if not self._running:
            raise OSError("simulator not open")
        with self._lock:
            for b in data:
                if b in (0x3F, 0x21, 0x7E, 0x18, 0x85) or b >= 0x80:
                    self._realtime.append(b)
                elif len(self._rx) >= RX_SIZE:
                    self.overflow_bytes += 1  # the real Uno silently drops these
                else:
                    self._rx.append(b)

    def readline(self, timeout: float) -> str | None:
        if not self._running and self._out.empty():
            raise OSError("simulator not open")
        try:
            return self._out.get(timeout=timeout)
        except queue.Empty:
            return None

    # ------------------------------------------------------------------ runtime
    def _reset_runtime(self) -> None:
        self.mpos = [0.0, 0.0, 0.0]
        self.state = "Alarm" if int(self.settings[22]) == 1 else "Idle"
        self.substate: int | None = None
        self.critical = False  # after ALARM:1/2 GRBL ignores everything until reset
        self.homed = False
        self._rx = bytearray()
        self._realtime: deque[int] = deque()
        self._planner: deque[_Block] = deque()
        self._absolute = True
        self._inches = False
        self._feed: float | None = None
        self._motion = 0
        self._hold_timer = 0.0
        self._home_timer = 0.0
        self._home_ok_pending = False
        self._report_count = 0
        self._wco_dirty = True
        self._booted = True

    def _emit(self, line: str) -> None:
        self._out.put(line)

    def _banner(self) -> None:
        self._emit("")
        self._emit("Grbl 1.1h ['$' for help]")
        if self.state == "Alarm":
            self._emit("[MSG:'$H'|'$X' to unlock]")

    def _run(self) -> None:
        last = time.monotonic()
        while self._running:
            time.sleep(0.002)
            now = time.monotonic()
            dt = (now - last) * self.speed
            last = now
            with self._lock:
                if not self._booted:
                    if now >= self._boot_at:
                        self._booted = True
                        self._banner()
                    else:
                        self._rx.clear()  # bytes sent during the bootloader are lost
                        self._realtime.clear()
                        continue
                while self._realtime:
                    self._handle_realtime(self._realtime.popleft())
                self._step(dt)
                self._process_lines()

    # ------------------------------------------------------------------ realtime
    def _handle_realtime(self, b: int) -> None:
        if b == 0x3F:  # ?
            self._emit(self._status())
        elif b == 0x18:  # soft reset
            self._soft_reset()
        elif self.critical:
            return
        elif b == 0x21:  # ! feed hold
            if self.state == "Run":
                self.state, self.substate, self._hold_timer = "Hold", 1, 0.15
            elif self.state == "Idle":
                self.state, self.substate = "Hold", 0
            elif self.state == "Jog":
                self._cancel_jog()
        elif b == 0x7E:  # ~ cycle start / resume
            if self.state == "Hold" and self.substate == 0:
                self.state, self.substate = ("Run" if self._planner else "Idle"), None
        elif b == 0x85:  # jog cancel
            if self.state == "Jog":
                self._cancel_jog()

    def _cancel_jog(self) -> None:
        self._planner.clear()
        self._rx.clear()  # GRBL flushes jog commands still in the buffer
        self.state = "Idle"

    def _soft_reset(self) -> None:
        moving = self.state in ("Run", "Jog", "Home") or (self.state == "Hold" and self.substate == 1)
        if moving:
            self._emit("ALARM:3")
            self.state = "Alarm"
            self.homed = False
        self._planner.clear()
        self._rx.clear()
        self.critical = False
        self.substate = None
        self._home_ok_pending = False
        self._absolute, self._inches, self._feed, self._motion = True, False, None, 0
        if self.state != "Alarm":
            self.state = "Idle"  # a completed hold, Idle or Sleep: position is kept
        self._banner()

    def _alarm(self, code: int, critical: bool) -> None:
        self._planner.clear()
        self._rx.clear()
        self.state = "Alarm"
        self.substate = None
        self._emit(f"ALARM:{code}")
        if critical:
            self.critical = True
            self._emit("[MSG:Reset to continue]")

    # ------------------------------------------------------------------ motion
    def _step(self, dt: float) -> None:
        if self.state == "Home":
            self._home_timer -= dt
            if self._home_timer <= 0:
                s = self.settings
                pull = float(s[27])
                mask = int(s[23])
                for i, travel in enumerate((s[130], s[131], s[132])):
                    self.mpos[i] = (-float(travel) + pull) if mask & (1 << i) else -pull
                self.state = "Idle"
                self.homed = True
                if self._home_ok_pending:
                    self._home_ok_pending = False
                    self._emit("ok")  # real GRBL answers $H only when homing is done
            return
        if self.state == "Hold":
            if self.substate == 1:
                self._hold_timer -= dt
                if self._hold_timer <= 0:
                    self.substate = 0
                else:
                    self._advance(dt)
            return
        if self.state in ("Alarm", "Sleep"):
            return
        if self._planner:
            if self.state == "Idle":
                self.state = "Jog" if self._planner[0].jog else "Run"
            self._advance(dt)
        elif self.state in ("Run", "Jog"):
            self.state = "Idle"

    def _advance(self, dt: float) -> None:
        while dt > 0 and self._planner:
            blk = self._planner[0]
            remaining = blk.duration - blk.elapsed
            use = min(dt, remaining)
            blk.elapsed += use
            dt -= use
            if not blk.dwell:
                f = 1.0 if blk.duration <= 0 else min(1.0, blk.elapsed / blk.duration)
                for i in range(3):
                    self.mpos[i] = blk.start[i] + (blk.end[i] - blk.start[i]) * f
            if blk.elapsed >= blk.duration - 1e-12:
                if not blk.dwell:
                    self.mpos = list(blk.end)
                self._planner.popleft()

    def _planned_pos(self) -> list[float]:
        for blk in reversed(self._planner):
            if not blk.dwell:
                return list(blk.end)
        return list(self.mpos)

    # ------------------------------------------------------------------ line handling
    def _process_lines(self) -> None:
        while not self.critical and self.state != "Home" and len(self._planner) < PLANNER_SIZE:
            nl = self._rx.find(b"\n")
            if nl < 0:
                return
            raw = bytes(self._rx[:nl])
            del self._rx[: nl + 1]
            line = raw.decode("ascii", errors="replace").strip()
            self.lines_received.append(line)
            for reply in self._execute(line):
                self._emit(reply)

    def _execute(self, line: str) -> list[str]:
        if len(line) > LINE_MAX:
            return ["error:11"]
        if not line:
            return ["ok"]
        if line.startswith("$"):
            return self._dollar(line)
        if self.state == "Alarm":
            return ["error:9"]
        if self.state == "Jog":
            return ["error:9"]
        return self._gcode(line, jog=False)

    def _dollar(self, line: str) -> list[str]:
        cmd = line[1:].upper().replace(" ", "")
        idle_like = self.state in ("Idle", "Alarm")
        if cmd == "":
            return ["[HLP:$$ $# $G $I $N $x=val $Nx=line $J=line $SLP $C $X $H ~ ! ? ctrl-x]", "ok"]
        if cmd == "$":
            out = []
            for k in sorted(self.settings):
                v = self.settings[k]
                out.append(f"${k}={int(v)}" if k in INT_SETTINGS else f"${k}={v:.3f}")
            return out + ["ok"]
        if cmd == "#":
            w = self.wco
            out = [f"[G54:{w[0]:.3f},{w[1]:.3f},{w[2]:.3f}]"]
            for g in ("G55", "G56", "G57", "G58", "G59", "G28", "G30", "G92"):
                out.append(f"[{g}:0.000,0.000,0.000]")
            return out + ["[TLO:0.000]", "[PRB:0.000,0.000,0.000:0]", "ok"]
        if cmd == "G":
            mode = "G90" if self._absolute else "G91"
            units = "G20" if self._inches else "G21"
            return [f"[GC:G{self._motion} G54 G17 {units} {mode} G94 M5 M9 T0 F{self._feed or 0:g} S0]", "ok"]
        if cmd == "I":
            return ["[VER:1.1h.20190825:]", "[OPT:V,15,128]", "ok"]
        if cmd == "X":
            if self.state == "Alarm":
                self.state = "Idle"
                return ["[MSG:Caution: Unlocked]", "ok"]
            return ["ok"]
        if cmd == "H":
            if int(self.settings[22]) != 1:
                return ["error:5"]
            if not idle_like:
                return ["error:8"]
            self.state = "Home"
            self._home_timer = 3.0
            self._home_ok_pending = True
            return []
        if cmd == "SLP":
            self.state = "Sleep"
            return ["ok"]
        if cmd.startswith("RST="):
            what = cmd[4:]
            if what in ("$", "*"):
                self.settings = dict(DEFAULT_SETTINGS)
            if what in ("#", "*"):
                self.wco = [0.0, 0.0, 0.0]
                self._wco_dirty = True
            if what not in ("$", "#", "*"):
                return ["error:3"]
            return ["ok"]
        if cmd.startswith("J="):
            if self.state == "Alarm":
                return ["error:9"]
            if self.state not in ("Idle", "Jog"):
                return ["error:8"]
            return self._gcode(cmd[2:], jog=True)
        m = re.fullmatch(r"(\d+)=([-+]?\d*\.?\d+)", cmd)
        if m:
            if not idle_like:
                return ["error:8"]
            key, value = int(m.group(1)), float(m.group(2))
            if key not in self.settings:
                return ["error:3"]
            if value < 0:
                return ["error:4"]
            self.settings[key] = value
            return ["ok"]
        return ["error:3"]

    def _gcode(self, line: str, jog: bool) -> list[str]:
        text = re.sub(r"\(.*?\)", "", line.upper())
        text = text.split(";")[0].replace(" ", "")
        if not text:
            return ["ok"]
        pos = 0
        words: list[tuple[str, float]] = []
        for m in WORD_RE.finditer(text):
            if m.start() != pos:
                return ["error:1"]
            words.append((m.group(1), float(m.group(2))))
            pos = m.end()
        if pos != len(text):
            return ["error:1" if not text[pos:pos + 1].isalpha() else "error:2"]

        absolute = self._absolute
        inches = self._inches
        motion = 0 if jog else self._motion
        feed = None if jog else self._feed
        g53 = False
        g10 = False
        dwell = None
        axes: dict[str, float] = {}
        l_word = p_word = None
        for letter, value in words:
            if letter == "G":
                code = round(value * 10) / 10
                if code in (0, 1, 2, 3):
                    motion = int(code)
                elif code == 4:
                    dwell = 0.0
                elif code == 10:
                    g10 = True
                elif code == 20:
                    inches = True
                elif code == 21:
                    inches = False
                elif code == 90:
                    absolute = True
                elif code == 91:
                    absolute = False
                elif code == 53:
                    g53 = True
                elif code in (17, 40, 49, 54, 80, 94):
                    pass
                else:
                    return ["error:20"]
            elif letter == "M":
                if int(value) not in (0, 1, 2, 3, 4, 5, 7, 8, 9, 30):
                    return ["error:20"]
                if int(value) in (0, 1) and not jog:
                    self.state, self.substate = "Hold", 0
            elif letter in "XYZ":
                if letter in axes:
                    return ["error:25"]
                axes[letter] = value * (25.4 if inches else 1.0)
            elif letter == "F":
                feed = value * (25.4 if inches else 1.0)
            elif letter == "L":
                l_word = int(value)
            elif letter == "P":
                p_word = value
            elif letter in "NST":
                pass
            else:
                return ["error:20"]

        if jog:
            if feed is None:
                return ["error:22"]
            if not axes:
                return ["error:26"]
        if not jog:
            self._absolute, self._inches, self._motion = absolute, inches, motion
            if feed is not None:
                self._feed = feed

        if g10:
            if p_word not in (0, 1) or l_word not in (2, 20):
                return ["error:20"]
            planned = self._planned_pos()
            for i, ax in enumerate("XYZ"):
                if ax in axes:
                    self.wco[i] = (planned[i] - axes[ax]) if l_word == 20 else axes[ax]
            self._wco_dirty = True
            return ["ok"]

        if dwell is not None:
            seconds = float(p_word or 0.0)
            here = tuple(self._planned_pos())
            self._planner.append(_Block(here, here, seconds, dwell=True))  # type: ignore[arg-type]
            self._start_cycle(jog=False)
            return ["ok"]

        if not axes:
            return ["ok"]

        start = self._planned_pos()
        target = list(start)
        for i, ax in enumerate("XYZ"):
            if ax in axes:
                if g53:
                    target[i] = axes[ax]
                elif absolute:
                    target[i] = axes[ax] + self.wco[i]
                else:
                    target[i] = start[i] + axes[ax]

        if int(self.settings[20]) == 1:
            for i, travel in enumerate((self.settings[130], self.settings[131], self.settings[132])):
                if target[i] > 1e-6 or target[i] < -float(travel) - 1e-6:
                    if jog:
                        return ["error:15"]
                    self._alarm(2, critical=True)
                    return []

        dist = math.dist(start, target)
        if motion == 0 and not jog:
            rates = [self.settings[110 + i] for i in range(3) if abs(target[i] - start[i]) > 1e-9]
            speed = min(rates) if rates else 1.0
        else:
            if feed is None or feed <= 0:
                return ["error:22"]
            speed = feed
        duration = dist / (speed / 60.0) if dist > 0 else 0.0
        self._planner.append(
            _Block(tuple(start), tuple(target), duration, jog=jog, feed=speed)  # type: ignore[arg-type]
        )
        self._start_cycle(jog)
        return ["ok"]

    def _start_cycle(self, jog: bool) -> None:
        if self.state == "Idle":
            self.state = "Jog" if jog else "Run"

    # ------------------------------------------------------------------ status
    def _status(self) -> str:
        state = self.state
        if state in ("Hold", "Door") and self.substate is not None:
            state = f"{state}:{self.substate}"
        mask = int(self.settings[10])
        if mask & 1:
            pos = "MPos:" + ",".join(f"{v:.3f}" for v in self.mpos)
        else:
            pos = "WPos:" + ",".join(f"{self.mpos[i] - self.wco[i]:.3f}" for i in range(3))
        parts = [state, pos]
        if mask & 2:
            parts.append(f"Bf:{PLANNER_SIZE - len(self._planner)},{RX_SIZE - len(self._rx)}")
        feed = self._planner[0].feed if self._planner and state in ("Run", "Jog") else 0
        parts.append(f"FS:{feed:g},0")
        if self.pins:
            parts.append(f"Pn:{self.pins}")
        self._report_count += 1
        if self._wco_dirty or self._report_count % 10 == 0:
            parts.append("WCO:" + ",".join(f"{v:.3f}" for v in self.wco))
            self._wco_dirty = False
        elif self._report_count % 10 == 5:
            parts.append("Ov:100,100,100")
        return "<" + "|".join(parts) + ">"
