"""Windows desktop app: the plotter UI in its own window, with updates from GitHub Releases.

    A5Plotter.exe              # installed app (built by GitHub Actions)
    python -m plotter.desktop  # same thing from source
    python -m plotter.desktop --sim
    A5Plotter.pyw              # the Python install (see plotter/pyinstall.py)

The UI is the same local web page as `python -m plotter.app`, served on 127.0.0.1 only
(not reachable from the network) and shown in a native window (Microsoft Edge WebView2,
already part of Windows 10/11). If the window can't open, it falls back to the browser.
The app does NOT connect to the Uno by itself: connecting resets the Uno, so you click Connect.
"""

from __future__ import annotations

import argparse
import logging
import logging.handlers
import os
import shutil
import socket
import subprocess
import sys
import threading
import webbrowser

from . import __version__, config

log = logging.getLogger("plotter")


def _setup_logging(debug: bool) -> None:
    logdir = config.data_dir() / "logs"
    logdir.mkdir(parents=True, exist_ok=True)
    handlers: list[logging.Handler] = [
        logging.handlers.RotatingFileHandler(logdir / "plotter.log", maxBytes=2_000_000, backupCount=3,
                                             encoding="utf-8")
    ]
    if sys.stderr is not None:  # windowed .exe has no console
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.DEBUG if debug else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s", handlers=handlers)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="A5Plotter", description="A5 pen plotter desktop app")
    ap.add_argument("--sim", action="store_true", help="simulated GRBL, no hardware")
    ap.add_argument("--sim-speed", type=float, default=1.0)
    ap.add_argument("--browser", action="store_true", help="use the web browser instead of an app window")
    ap.add_argument("--debug", action="store_true", help="log every G-code line")
    args = ap.parse_args(argv)
    _setup_logging(args.debug)

    window_ref: dict = {}

    def quit_app() -> None:
        w = window_ref.get("window")
        if w is not None:
            try:
                w.destroy()
                return
            except Exception:
                pass
        os._exit(0)

    from . import pyinstall
    from .app import build

    py_root = pyinstall.current_root()
    if getattr(sys, "frozen", False):
        mode = "installer"
    elif py_root is not None:
        mode = "python"
    else:
        mode = None  # running from a git checkout: update with git pull
    app, ctrl, settings = build(args.sim, args.sim_speed, update_mode=mode, on_quit=quit_app,
                                install_root=py_root)
    clients = app.extensions["plotter_clients"]
    from .pitouch_status import StatusWriter

    pitouch = StatusWriter(ctrl, simulated=args.sim).start()  # Pi Touch status file
    if args.sim:
        try:
            ctrl.connect("SIM")
        except Exception as exc:
            log.warning("Simulator did not start: %s", exc)

    from waitress import create_server

    port = _free_port()
    server = create_server(app, host="127.0.0.1", port=port, threads=12, channel_timeout=3600)
    threading.Thread(target=server.run, name="http", daemon=True).start()
    url = f"http://127.0.0.1:{port}/"
    log.info("A5 Plotter %s%s at %s", __version__, " (SIMULATOR)" if args.sim else "", url)

    try:
        shown = False
        if not args.browser:
            # Python install: always the Edge app window (Microsoft-signed, nothing for
            # Smart App Control to block). Otherwise pywebview first, Edge as fallback.
            if mode != "python":
                shown = _run_window(url, ctrl, window_ref)
            if not shown:
                shown = _run_edge_app(url, clients)
        if not shown:
            webbrowser.open(url)
            log.info("Running in the browser. Close this window / press Ctrl+C to quit.")
            threading.Event().wait()
    except KeyboardInterrupt:
        pass
    finally:
        job = ctrl.job
        if job is not None and job.active:
            try:
                ctrl.safe_stop()
            except Exception as exc:
                log.warning("Stop on close: %s", exc)
        if ctrl.connected:
            ctrl.disconnect()  # closing the port leaves the motors energised ($1=255)
        pitouch.stop()
        server.close()
        log.info("A5 Plotter closed.")


def _run_window(url: str, ctrl, window_ref: dict) -> bool:
    try:
        import webview
    except Exception as exc:
        log.warning("App window not available (%s): using the browser.", exc)
        return False

    webview.settings["ALLOW_DOWNLOADS"] = True
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
    window = webview.create_window(
        f"A5 Plotter {__version__}", url, width=1200, height=880, min_size=(420, 600),
        text_select=True, background_color="#15171a",
    )
    window_ref["window"] = window

    def on_closing():
        job = ctrl.job
        if job is not None and job.active:
            try:
                sure = window.create_confirmation_dialog(
                    "A plot is running",
                    "Closing stops the plot safely (hold, reset, pen up). Close anyway?",
                )
            except Exception:
                sure = True
            if not sure:
                return False
            try:
                ctrl.safe_stop()
            except Exception as exc:
                log.warning("Stop on close: %s", exc)
        return True

    window.events.closing += on_closing

    def started():
        log.info("App window open.")

    try:
        webview.start(started)
    except Exception as exc:
        log.warning("App window failed (%s): using the browser.", exc)
        window_ref.pop("window", None)
        return False
    return True


def _find_edge() -> str | None:
    found = shutil.which("msedge")
    if found:
        return found
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"),
                 os.environ.get("LOCALAPPDATA")):
        if base:
            exe = os.path.join(base, "Microsoft", "Edge", "Application", "msedge.exe")
            if os.path.isfile(exe):
                return exe
    return None


def _run_edge_app(url: str, clients: dict) -> bool:
    """Microsoft Edge in app mode (own window, no address bar or tabs).

    The app keeps running while its page is open: Edge may hand the window to an Edge process
    that is already running, so we watch the page's event stream instead of the Edge process.
    """
    if sys.platform != "win32":
        return False
    edge = _find_edge()
    if edge is None:
        log.warning("Microsoft Edge not found: using the browser.")
        return False
    profile = config.data_dir() / "app-window"
    try:
        proc = subprocess.Popen([edge, f"--app={url}", f"--user-data-dir={profile}",
                                 "--no-first-run", "--no-default-browser-check",
                                 "--window-size=1200,880"])
    except OSError as exc:
        log.warning("Edge app window failed (%s): using the browser.", exc)
        return False
    log.info("App window open (Edge app mode).")
    _wait_for_page_closed(clients, proc)
    return True


def _wait_for_page_closed(clients: dict, proc=None, grace: float = 4.0, first_timeout: float = 120.0) -> None:
    """Return once the UI page has been closed (no open event stream for `grace` seconds)."""
    import time

    start = time.monotonic()
    while True:
        time.sleep(0.5)
        now = time.monotonic()
        if clients["active"] > 0:
            continue
        if clients["seen"]:
            if now - clients["last_left"] > grace:
                return
        elif now - start > first_timeout and (proc is None or proc.poll() is not None):
            log.warning("The app window never connected: quitting.")
            return


if __name__ == "__main__":
    main()
