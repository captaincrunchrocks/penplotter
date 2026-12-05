"""Software updates from GitHub Releases.

How it works
1. GitHub Actions builds `A5Plotter-<version>-setup.exe` (the .exe install) and
   `A5Plotter-<version>-source.zip` (the Python install), each with a `.sha256` file,
   whenever a tag like v0.5.0 is pushed, and attaches them to a GitHub Release.
2. The app asks api.github.com for the latest release of the configured repo.
   (No token: the repo's releases must be public.)
3. If it is newer, the owner clicks Install: the installer is downloaded, its SHA-256 is
   checked against the published .sha256 file, the machine connection is closed, the
   installer runs silently and restarts the app.

Updates are never installed automatically and never while a job is running.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

log = logging.getLogger(__name__)

API_LATEST = "https://api.github.com/repos/{repo}/releases/latest"
USER_AGENT = "A5-Plotter-Updater"
ALLOWED_HOSTS = ("github.com", "api.github.com", "objects.githubusercontent.com",
                 "release-assets.githubusercontent.com", "github-releases.githubusercontent.com")


class UpdateError(Exception):
    pass


def parse_version(text: str) -> tuple[int, ...]:
    """'v0.4.1' -> (0, 4, 1). Anything after the numbers (e.g. '-beta') is ignored."""
    m = re.match(r"^\s*v?(\d+(?:\.\d+)*)", text or "")
    if not m:
        raise UpdateError(f"Not a version: {text!r}")
    parts = [int(p) for p in m.group(1).split(".")]
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts)


def is_newer(latest: str, current: str) -> bool:
    return parse_version(latest) > parse_version(current)


def _check_url(url: str) -> None:
    host = urllib.parse.urlparse(url).hostname or ""
    if not url.startswith("https://") or not any(host == h or host.endswith("." + h) for h in ALLOWED_HOSTS):
        raise UpdateError(f"Refusing to download from {host or url}")


def _get(url: str, timeout: float, accept: str = "application/octet-stream"):
    _check_url(url)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": accept})
    return urllib.request.urlopen(req, timeout=timeout)  # noqa: S310 - https only, host checked


def check(repo: str, current: str, timeout: float = 8.0) -> dict:
    """Ask GitHub for the latest release. Returns a dict for the UI."""
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo or ""):
        raise UpdateError(f"Bad repository name {repo!r}")
    try:
        with _get(API_LATEST.format(repo=repo), timeout, "application/vnd.github+json") as r:
            data = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise UpdateError(
                f"No public release found for {repo}. Either nothing is released yet, or the repository "
                "is private (updates need public releases)."
            ) from exc
        if exc.code == 403:
            raise UpdateError("GitHub refused the request (rate limit). Try again in an hour.") from exc
        raise UpdateError(f"GitHub answered HTTP {exc.code}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise UpdateError(f"Could not reach GitHub: {exc}") from exc

    tag = data.get("tag_name", "")
    assets = data.get("assets", []) or []
    def pick(suffix):
        a = next((a for a in assets if a.get("name", "").lower().endswith(suffix)), None)
        c = next((c for c in assets if a and c.get("name") == a["name"] + ".sha256"), None)
        info = {"name": a["name"], "url": a["browser_download_url"], "size": a.get("size", 0)} if a else None
        return info, (c["browser_download_url"] if c else None)

    installer, checksum = pick("-setup.exe")
    source, source_checksum = pick("-source.zip")
    newer = bool(tag) and is_newer(tag, current)
    return {
        "current": current,
        "latest": tag.lstrip("v"),
        "available": newer,
        "name": data.get("name") or tag,
        "notes": (data.get("body") or "")[:4000],
        "page": data.get("html_url", ""),
        "published": data.get("published_at", ""),
        "installer": installer,
        "checksum_url": checksum,
        "source": source,
        "source_checksum_url": source_checksum,
    }


def download(info: dict, dest_dir: Path | None = None, progress=None, timeout: float = 30.0,
             kind: str = "installer") -> Path:
    """Download the installer (kind='installer') or the Python package (kind='source') and verify
    it against the published SHA-256. Returns the file path."""
    inst = info.get(kind)
    sum_url = info.get("checksum_url" if kind == "installer" else "source_checksum_url")
    if not inst:
        raise UpdateError("This release has no " + ("Windows installer" if kind == "installer"
                                                    else "Python package (-source.zip)") + " attached.")
    if not sum_url:
        raise UpdateError("This release has no .sha256 file: refusing to install an unverified download.")
    with _get(sum_url, timeout) as r:
        expected = r.read().decode("ascii", errors="replace").split()[0].strip().lower()
    if not re.fullmatch(r"[0-9a-f]{64}", expected):
        raise UpdateError("The .sha256 file is not a valid SHA-256 checksum.")

    dest_dir = dest_dir or default_download_dir()
    dest_dir.mkdir(parents=True, exist_ok=True)
    name = re.sub(r"[^A-Za-z0-9._-]", "_", inst["name"])
    target = dest_dir / name
    tmp = target.with_suffix(".part")
    h = hashlib.sha256()
    done = 0
    total = int(inst.get("size") or 0)
    with _get(inst["url"], timeout) as r, open(tmp, "wb") as fh:
        while True:
            chunk = r.read(256 * 1024)
            if not chunk:
                break
            fh.write(chunk)
            h.update(chunk)
            done += len(chunk)
            if progress:
                progress(done, total)
    if total and done != total:
        tmp.unlink(missing_ok=True)
        raise UpdateError(f"Download incomplete ({done} of {total} bytes).")
    if h.hexdigest() != expected:
        tmp.unlink(missing_ok=True)
        raise UpdateError("Checksum mismatch: the download is corrupt or not the published file. Not installed.")
    tmp.replace(target)
    return target


def default_download_dir() -> Path:
    """Downloads\\A5 Plotter updates: easy to find by hand, and not %TEMP%, where some
    Windows application-control policies refuse to run programs."""
    downloads = Path.home() / "Downloads"
    base = downloads if downloads.is_dir() else Path(tempfile.gettempdir())
    return base / "A5 Plotter updates"


class InstallerBlocked(UpdateError):
    """Windows refused to start the installer (Smart App Control / App Control policy)."""


# Windows error codes for "this program was blocked by policy"
_BLOCKED_WINERRORS = {4551, 4553, 1260, 225}


def launch_installer(path: Path) -> None:
    """Start the Inno Setup installer silently; it closes this app, updates and restarts it."""
    if sys.platform != "win32":
        raise UpdateError("Installing updates is only supported on Windows.")
    flags = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    try:
        subprocess.Popen([str(path), "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART"],
                         creationflags=flags, close_fds=True)
    except OSError as exc:
        if getattr(exc, "winerror", None) in _BLOCKED_WINERRORS:
            raise InstallerBlocked(
                "Windows blocked the installer (Smart App Control / App Control policy), because the "
                "app is not code-signed. Nothing was changed. Click 'Open download folder' and "
                "double-click the installer yourself, or download it from the Releases page.") from exc
        raise


def reveal(path: Path) -> None:
    """Open Explorer with the file selected."""
    if sys.platform != "win32":
        raise UpdateError("Only supported on Windows.")
    subprocess.Popen(["explorer", "/select,", str(path)])


class Updater:
    """State for the UI: check, download in the background, then install on request."""

    def __init__(self, current: str, repo_getter, mode: str = "installer", root: Path | None = None) -> None:
        """mode 'installer': the .exe install (runs the downloaded setup.exe).
        mode 'python': the Python install in `root` (unpacks .py files, no program is started)."""
        self.current = current
        self._repo = repo_getter
        self.mode = mode
        self.root = root
        self.staged: str | None = None  # python mode: version unpacked and ready to switch to
        self._lock = threading.Lock()
        self.state = "idle"  # idle, checking, ready, downloading, preparing, downloaded, error
        self.info: dict | None = None
        self.error = ""
        self.progress = 0.0
        self.file: Path | None = None

    def status(self) -> dict:
        with self._lock:
            info = dict(self.info) if self.info else None
            if info is not None:
                info["package"] = info.get("source" if self.mode == "python" else "installer")
            return {"state": self.state, "info": info, "error": self.error, "mode": self.mode,
                    "progress": round(self.progress, 3), "current": self.current}

    def check(self) -> dict:
        with self._lock:
            self.state, self.error = "checking", ""
        try:
            info = check(self._repo(), self.current)
            with self._lock:
                self.info, self.state = info, "ready"
        except UpdateError as exc:
            with self._lock:
                self.state, self.error = "error", str(exc)
        return self.status()

    def start_download(self) -> None:
        with self._lock:
            if not (self.info and self.info.get("available")):
                raise UpdateError("No newer version to download. Check for updates first.")
            if self.state in ("downloading", "preparing"):
                return
            self.state, self.progress, self.error = "downloading", 0.0, ""
            info = self.info

        def work():
            def prog(done, total):
                with self._lock:
                    self.progress = done / total if total else 0.0
            try:
                if self.mode == "python":
                    from . import pyinstall

                    path = download(info, dest_dir=self.root / "downloads", progress=prog, kind="source")
                    with self._lock:
                        self.state = "preparing"
                    ver = pyinstall.install_version(path, self.root)
                    with self._lock:
                        self.file, self.staged, self.state, self.progress = path, ver, "downloaded", 1.0
                else:
                    path = download(info, progress=prog)
                    with self._lock:
                        self.file, self.state, self.progress = path, "downloaded", 1.0
            except Exception as exc:  # UpdateError, OSError, InstallError: shown in the UI
                log.warning("Update failed: %s", exc)
                with self._lock:
                    self.state, self.error = "error", str(exc)

        threading.Thread(target=work, name="update-download", daemon=True).start()
