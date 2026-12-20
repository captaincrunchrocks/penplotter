"""Start the plotter as a local web server (developer mode, and later the Raspberry Pi).

    python -m plotter.app --sim             # simulated GRBL, no hardware needed
    python -m plotter.app --port COM5       # real Uno on the laptop (Windows)
    python -m plotter.app --port /dev/ttyACM0 --host 0.0.0.0   # on the Pi

Then open http://localhost:8080 (on the Pi: http://plotter.local:8080).
For the Windows desktop app (own window, updates) see plotter/desktop.py.
"""

from __future__ import annotations

import argparse
import logging
import webbrowser

from . import __version__, config
from .grbl.controller import Controller
from .grbl.simulator import GrblSimulator
from .grbl.transport import SerialTransport

log = logging.getLogger("plotter")


def build(simulate: bool, sim_speed: float = 1.0, update_mode: str | None = None, on_quit=None,
          install_root=None):
    """Create settings, controller and the Flask app. Returns (app, ctrl, settings).

    update_mode: None (no updates, e.g. a git checkout), 'installer' (.exe install) or
    'python' (Python install in install_root)."""
    settings = config.load()
    sim = GrblSimulator(speed=sim_speed) if simulate else None

    def factory(port: str):
        if port == "SIM":
            if sim is None:
                raise OSError("Simulator not enabled: start with --sim")
            return sim
        return SerialTransport(port, settings.baud)

    ctrl = Controller(factory, pen_up_z=lambda: settings.pen_up_z)
    ctrl.auto_reconnect = settings.auto_reconnect
    updater = None
    if update_mode:
        from .updater import Updater

        updater = Updater(__version__, lambda: settings.update_repo, mode=update_mode, root=install_root)

    from .web.routes import create_app

    app = create_app(ctrl, settings, simulated=bool(sim), updater=updater, on_quit=on_quit)
    return app, ctrl, settings


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="plotter", description="A5 pen plotter control software")
    ap.add_argument("--sim", action="store_true", help="use the simulated GRBL instead of a real Uno")
    ap.add_argument("--sim-speed", type=float, default=1.0, help="simulator speed factor (1 = real time)")
    ap.add_argument("--port", help="serial port, e.g. COM5 or /dev/ttyACM0 (also settable in the UI)")
    ap.add_argument("--host", default="127.0.0.1",
                    help="address to listen on: 127.0.0.1 = this computer only, 0.0.0.0 = whole LAN")
    ap.add_argument("--http-port", type=int, default=8080)
    ap.add_argument("--no-browser", action="store_true", help="don't open the browser")
    ap.add_argument("--debug", action="store_true", help="log every G-code line sent/received")
    args = ap.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.debug else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    app, ctrl, settings = build(args.sim, args.sim_speed)
    port = "SIM" if args.sim else (args.port or "")
    if args.port and not args.sim:
        settings.serial_port = args.port
    if port:
        try:
            ctrl.connect(port)
        except Exception as exc:  # the UI shows the state; connecting can be retried there
            log.warning("Could not connect to %s: %s", port, exc)

    url = f"http://{'localhost' if args.host in ('127.0.0.1', '0.0.0.0') else args.host}:{args.http_port}"
    log.info("Plotter software %s on %s%s", __version__, url, " (SIMULATOR)" if args.sim else "")
    if not args.no_browser:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    from waitress import serve

    from .pitouch_status import StatusWriter

    pitouch = StatusWriter(ctrl, simulated=args.sim).start()  # Pi Touch status file
    try:
        serve(app, host=args.host, port=args.http_port, threads=12, channel_timeout=3600)
    finally:
        pitouch.stop()


if __name__ == "__main__":
    main()
