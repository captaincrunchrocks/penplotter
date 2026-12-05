"""A5 Plotter setup (Python install). Double-click this file after installing Python from python.org.

What it does:
1. downloads the newest A5 Plotter from GitHub Releases (or uses A5Plotter-<ver>-source.zip
   if it sits next to this file) and checks its SHA-256;
2. creates a private Python environment in %LOCALAPPDATA%\\A5 Plotter (Python) and installs
   the libraries the app needs (needs internet);
3. puts "A5 Plotter" on the desktop and in the Start menu.

Nothing needs admin rights, and no .exe is downloaded or started, so Windows Smart App
Control has nothing to block. Run it again at any time to repair the install.
"""

import hashlib
import json
import re
import sys
import tempfile
import traceback
import urllib.request
from pathlib import Path

REPO = "captaincrunchrocks/penplotter"
QUIET = "--yes" in sys.argv  # no questions (used by the automatic build test)
UA = {"User-Agent": "A5-Plotter-Setup"}


def say(msg=""):
    print(msg, flush=True)


def fetch(url, accept="application/octet-stream"):
    if not re.match(r"https://([a-z0-9-]+\.)*(github\.com|githubusercontent\.com)/", url):
        raise RuntimeError("Refusing to download from " + url)
    req = urllib.request.Request(url, headers={**UA, "Accept": accept})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def get_package(here: Path) -> Path:
    local = sorted(here.glob("A5Plotter-*-source.zip"))
    if local:
        zp = local[-1]
        sha = zp.with_name(zp.name + ".sha256")
        if sha.exists():
            verify(zp.read_bytes(), sha.read_text())
        say(f"Using {zp.name} from this folder.")
        return zp
    say("Asking GitHub for the newest version...")
    rel = json.loads(fetch(f"https://api.github.com/repos/{REPO}/releases/latest", "application/vnd.github+json"))
    assets = {a["name"]: a["browser_download_url"] for a in rel.get("assets", [])}
    name = next((n for n in assets if n.endswith("-source.zip")), None)
    if not name or name + ".sha256" not in assets:
        raise RuntimeError(f"Release {rel.get('tag_name')} has no Python package (…-source.zip + .sha256).")
    say(f"Downloading {name}...")
    data = fetch(assets[name])
    verify(data, fetch(assets[name + ".sha256"]).decode("ascii", "replace"))
    zp = Path(tempfile.mkdtemp(prefix="a5plotter-")) / name
    zp.write_bytes(data)
    return zp


def verify(data: bytes, sha_text: str):
    want = sha_text.strip().split()[0].lower()
    if hashlib.sha256(data).hexdigest() != want:
        raise RuntimeError("Checksum mismatch: the download is corrupt. Nothing was installed.")
    say("Checksum OK.")


def main():
    say("=== A5 Plotter setup (Python install) ===\n")
    if sys.version_info < (3, 11):
        raise RuntimeError(f"Python 3.11 or newer is needed; this is {sys.version.split()[0]}.")
    if sys.platform != "win32":
        raise RuntimeError("This setup is for Windows.")
    here = Path(__file__).resolve().parent
    zp = get_package(here)

    # Use the installer code shipped inside the package itself.
    import zipfile

    staging = Path(tempfile.mkdtemp(prefix="a5plotter-setup-"))
    with zipfile.ZipFile(zp) as z:
        z.extractall(staging)
    sys.path.insert(0, str(staging))
    from plotter import pyinstall

    root = pyinstall.default_root()
    say(f"Installing to {root}")
    say("Creating the Python environment and installing libraries (1-3 minutes, needs internet)...")
    ver = pyinstall.install_version(zp, root)
    pyinstall.write_launcher(root, staging / "packaging" / "icon.ico")
    pyinstall.activate(root, ver)
    made = pyinstall.create_shortcuts(root)
    say(f"\nA5 Plotter {ver} is installed.")
    for p in made:
        say(f"  shortcut: {p}")
    say("\nStart it from the desktop icon 'A5 Plotter'. Updates: Settings > Software inside the app.")
    if not QUIET and input("\nStart A5 Plotter now? [Y/n] ").strip().lower() in ("", "y", "yes"):
        pyinstall.start_app(root)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        say("\n*** Setup failed ***")
        say(str(exc))
        if not isinstance(exc, RuntimeError):
            traceback.print_exc()
        if not QUIET:
            input("\nPress Enter to close.")
        sys.exit(1)
    if not QUIET:
        input("\nDone. Press Enter to close.")
