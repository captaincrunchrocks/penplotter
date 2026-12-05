"""Transports: real USB serial, and the interface the simulator also implements.

Both give the controller the same four calls: open(), close(), write(bytes),
readline(timeout) -> str | None.
"""

from __future__ import annotations

import logging
import time
from typing import Protocol

log = logging.getLogger(__name__)


class Transport(Protocol):
    name: str

    def open(self) -> None: ...

    def close(self) -> None: ...

    @property
    def is_open(self) -> bool: ...

    def write(self, data: bytes) -> None: ...

    def readline(self, timeout: float) -> str | None:
        """Return one line without the line ending, or None if nothing arrived in time.

        Raises OSError if the connection is lost.
        """
        ...


class SerialTransport:
    """USB serial to the Uno. Opening the port resets the Uno (DTR) unless auto-reset is disabled."""

    def __init__(self, port: str, baud: int = 115200) -> None:
        self.name = port
        self.port = port
        self.baud = baud
        self._ser = None
        self._buf = bytearray()

    def open(self) -> None:
        import serial  # pyserial; imported here so the simulator works without it

        self._ser = serial.Serial(self.port, self.baud, timeout=0.05, write_timeout=2)
        self._buf.clear()

    def close(self) -> None:
        if self._ser is not None:
            try:
                self._ser.close()
            except OSError:
                pass
        self._ser = None

    @property
    def is_open(self) -> bool:
        return self._ser is not None and self._ser.is_open

    def write(self, data: bytes) -> None:
        if self._ser is None:
            raise OSError("serial port not open")
        try:
            self._ser.write(data)
        except Exception as exc:  # serial.SerialException is an OSError subclass on most versions
            raise OSError(str(exc)) from exc

    def readline(self, timeout: float) -> str | None:
        if self._ser is None:
            raise OSError("serial port not open")
        deadline = time.monotonic() + timeout
        while True:
            nl = self._buf.find(b"\n")
            if nl >= 0:
                raw = bytes(self._buf[:nl])
                del self._buf[: nl + 1]
                return raw.decode("ascii", errors="replace").rstrip("\r")
            try:
                chunk = self._ser.read(self._ser.in_waiting or 1)
            except Exception as exc:
                raise OSError(str(exc)) from exc
            if chunk:
                self._buf.extend(chunk)
            elif time.monotonic() >= deadline:
                return None


def list_serial_ports() -> list[dict[str, str]]:
    """Serial ports for the connect menu. Arduino ports first."""
    try:
        from serial.tools import list_ports
    except ImportError:
        return []
    ports = []
    for p in list_ports.comports():
        desc = p.description or ""
        ports.append({"device": p.device, "description": desc})
    ports.sort(key=lambda p: (0 if "arduino" in p["description"].lower() else 1, p["device"]))
    return ports
