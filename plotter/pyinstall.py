"""The Python install: the app as plain .py files run by the official, signed python.org Python.

Why: Windows Smart App Control blocks unsigned programs, and our PyInstaller .exe and its
installer are unsigned. Here no new program is ever started: python.exe/pythonw.exe are
signed by the Python Software Foundation, the app is .py text, and the window is
Microsoft Edge in app mode (signed by Microsoft). Updates just add a new folder of .py files.

Layout (root = %LOCALAPPDATA%\\A5 Plotter (Python)):

    venv\\                    Python virtual environment with the libraries
    versions\\0.5.0\\          the app files of each installed version (plotter\\, arduino\\, ...)
    current.txt              which version starts
    A5Plotter.pyw            fixed launcher: reads current.txt and starts that version
    icon.ico                 shortcut icon

An update unpacks into versions\\<new>.partial, installs the libraries, renames it to
versions\\<new>, then switches current.txt. Folders in use are never renamed or deleted,
so a failed update leaves the working version untouched.
"""

from __future__ import annotations

import os
import shutil
import struct
import subprocess
import sys
import zipfile
from pathlib import Path

APP_NAME = "A5 Plotter"
ROOT_ENV = "A5PLOTTER_HOME"
CREATE_NO_WINDOW = 0x08000000
DETACHED_PROCESS = 0x00000008

LAUNCHER = '''\
# A5 Plotter launcher (written by the installer; do not edit). Starts the version in current.txt.
import os
import sys
from pathlib import Path

root = Path(__file__).resolve().parent
versions = root / "versions"
try:
    app = versions / (root / "current.txt").read_text(encoding="utf-8").strip()
    if not (app / "plotter").is_dir():
        raise FileNotFoundError(app)
except OSError:
    found = sorted((p for p in versions.iterdir() if (p / "plotter").is_dir() and "." in p.name
                    and not p.name.endswith(".partial")), key=lambda p: [int(x) for x in p.name.split(".")])
    app = found[-1]
sys.path.insert(0, str(app))
os.environ["{env}"] = str(root)
os.chdir(root)
try:
    from plotter.desktop import main
except Exception as exc:
    import ctypes
    ctypes.windll.user32.MessageBoxW(None, f"A5 Plotter could not start:\\n{{exc}}", "A5 Plotter", 0x10)
    raise
main(sys.argv[1:])
'''.format(env=ROOT_ENV)


class InstallError(Exception):
    pass


# ------------------------------------------------------------------ paths
def default_root() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / f"{APP_NAME} (Python)"


def current_root() -> Path | None:
    """The install folder when running from the Python install, else None."""
    r = os.environ.get(ROOT_ENV)
    return Path(r) if r else None


def venv_python(root: Path, windowed: bool = False) -> Path:
    if sys.platform == "win32":
        return root / "venv" / "Scripts" / ("pythonw.exe" if windowed else "python.exe")
    return root / "venv" / "bin" / "python"


def read_version(app_dir: Path) -> str:
    for line in (app_dir / "plotter" / "__init__.py").read_text(encoding="utf-8").splitlines():
        if line.startswith("__version__"):
            return line.split("=", 1)[1].strip().strip("\"'")
    raise InstallError(f"No version found in {app_dir}")


def _vkey(name: str):
    try:
        return [int(x) for x in name.split(".")]
    except ValueError:
        return [-1]


# ------------------------------------------------------------------ install steps
def ensure_venv(root: Path, run=subprocess.run) -> None:
    if venv_python(root).exists():
        return
    root.mkdir(parents=True, exist_ok=True)
    base = Path(sys.executable)
    if base.name.lower() == "pythonw.exe":
        base = base.with_name("python.exe")
    _run(run, [str(base), "-m", "venv", str(root / "venv")], "Creating the Python environment")


def _run(run, cmd: list[str], what: str) -> None:
    kw = {"creationflags": CREATE_NO_WINDOW} if sys.platform == "win32" else {}
    r = run(cmd, capture_output=True, text=True, **kw)
    if r.returncode != 0:
        tail = "\n".join(((r.stdout or "") + (r.stderr or "")).strip().splitlines()[-12:])
        raise InstallError(f"{what} failed:\n{tail}")


def pip_install(root: Path, app_dir: Path, run=subprocess.run) -> None:
    req = app_dir / "requirements-app.txt"
    _run(run, [str(venv_python(root)), "-m", "pip", "install", "--disable-pip-version-check",
               "--no-input", "-q", "-r", str(req)], "Installing the libraries (pip)")


def unpack(zip_path: Path, root: Path) -> tuple[str, Path]:
    """Unpack a source zip to versions/<ver>.partial. Returns (version, partial dir)."""
    versions = root / "versions"
    versions.mkdir(parents=True, exist_ok=True)
    tmp = versions / "_unpack.partial"
    shutil.rmtree(tmp, ignore_errors=True)
    with zipfile.ZipFile(zip_path) as z:
        for name in z.namelist():
            p = Path(name)
            if p.is_absolute() or ".." in p.parts:
                raise InstallError(f"Unsafe path in the update: {name}")
        z.extractall(tmp)
    if not (tmp / "plotter" / "__init__.py").exists():
        raise InstallError("The update does not contain the app (plotter/__init__.py missing).")
    ver = read_version(tmp)
    partial = versions / f"{ver}.partial"
    shutil.rmtree(partial, ignore_errors=True)
    tmp.rename(partial)
    return ver, partial


def install_version(zip_path: Path, root: Path, run=subprocess.run) -> str:
    """Unpack a verified source zip and install its libraries. Does not switch to it yet."""
    ensure_venv(root, run)
    ver, partial = unpack(zip_path, root)
    pip_install(root, partial, run)
    final = root / "versions" / ver
    if final.exists():
        if final == _active_dir(root):
            shutil.rmtree(partial, ignore_errors=True)  # same version already installed and running
            return ver
        shutil.rmtree(final)
    partial.rename(final)
    return ver


def _active_dir(root: Path) -> Path | None:
    try:
        return root / "versions" / (root / "current.txt").read_text(encoding="utf-8").strip()
    except OSError:
        return None


def activate(root: Path, ver: str) -> None:
    """Make `ver` the version that starts, keep the previous one, delete older ones."""
    if not (root / "versions" / ver / "plotter").is_dir():
        raise InstallError(f"Version {ver} is not installed.")
    prev = _active_dir(root)
    tmp = root / "current.txt.new"
    tmp.write_text(ver, encoding="utf-8")
    os.replace(tmp, root / "current.txt")
    keep = {ver, prev.name if prev else ""}
    for d in (root / "versions").iterdir():
        if d.is_dir() and d.name not in keep and not d.name.endswith(".partial"):
            shutil.rmtree(d, ignore_errors=True)


def write_launcher(root: Path, icon_src: Path | None) -> None:
    (root / "A5Plotter.pyw").write_text(LAUNCHER, encoding="utf-8")
    if icon_src and icon_src.exists():
        shutil.copyfile(icon_src, root / "icon.ico")


def start_app(root: Path, args: list[str] | None = None) -> None:
    """Start the app (detached, no console)."""
    kw = {"creationflags": DETACHED_PROCESS | CREATE_NO_WINDOW} if sys.platform == "win32" else {}
    subprocess.Popen([str(venv_python(root, windowed=True)), str(root / "A5Plotter.pyw"), *(args or [])],
                     cwd=str(root), close_fds=True, **kw)


# ------------------------------------------------------------------ shortcuts
def make_lnk(target: str, arguments: str, workdir: str, icon: str, description: str,
             idlist: bytes | None = None) -> bytes:
    """A Windows shortcut (.lnk, MS-SHLLINK) built without COM or PowerShell.

    Uses LinkInfo, string data and an environment-variable target block (no ID list).
    """
    # LinkInfo, Name, WorkingDir, Arguments, IconLocation, Unicode, ExpString (target as an
    # environment-variable string, which Windows resolves even without an ID list)
    flags = 0x02 | 0x04 | 0x10 | 0x20 | 0x40 | 0x80 | 0x200 | (0x01 if idlist else 0)
    header = struct.pack(
        "<I16sIIQQQIiIHHII", 0x4C,
        bytes.fromhex("0114020000000000c000000000000046"),  # CLSID 00021401-0000-0000-C000-000000000046
        flags, 0x20, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0,
    )
    try:
        base_path = target.encode("mbcs" if sys.platform == "win32" else "ascii") + b"\0"
    except UnicodeEncodeError as exc:
        raise InstallError("The install path has characters a shortcut cannot hold.") from exc
    volume = struct.pack("<IIII", 0x11, 3, 0, 0x10) + b"\0"  # fixed drive, empty label
    hdr_size = 0x1C
    vol_off = hdr_size
    path_off = vol_off + len(volume)
    suffix_off = path_off + len(base_path)
    body = volume + base_path + b"\0"
    link_info = struct.pack("<IIIIIII", hdr_size + len(body), hdr_size, 1, vol_off, path_off, 0, suffix_off) + body

    def s(text: str) -> bytes:
        return struct.pack("<H", len(text)) + text.encode("utf-16-le")

    strings = s(description) + s(workdir) + s(arguments) + s(icon)
    exp = _env_path(target)
    env_block = (struct.pack("<II", 0x314, 0xA0000001)
                 + exp.encode("ascii", "replace")[:259].ljust(260, b"\0")
                 + exp.encode("utf-16-le")[:518].ljust(520, b"\0"))
    id_part = struct.pack("<H", len(idlist)) + idlist if idlist else b""
    return header + id_part + link_info + strings + env_block + b"\0\0\0\0"


def shell_idlist(path: str) -> bytes | None:
    """The shell item ID list of an existing file, made by Windows itself (shell32, no COM)."""
    if sys.platform != "win32":
        return None
    import ctypes

    shell32 = ctypes.windll.shell32
    shell32.ILCreateFromPathW.restype = ctypes.c_void_p
    shell32.ILCreateFromPathW.argtypes = [ctypes.c_wchar_p]
    shell32.ILGetSize.restype = ctypes.c_uint
    shell32.ILGetSize.argtypes = [ctypes.c_void_p]
    shell32.ILFree.argtypes = [ctypes.c_void_p]
    pidl = shell32.ILCreateFromPathW(path)
    if not pidl:
        return None
    try:
        return ctypes.string_at(pidl, shell32.ILGetSize(pidl))  # includes the 2-byte terminator
    finally:
        shell32.ILFree(pidl)


def _env_path(path: str) -> str:
    """C:\\Users\\me\\AppData\\Local\\x -> %LOCALAPPDATA%\\x (also keeps non-ASCII user names out)."""
    base = os.environ.get("LOCALAPPDATA")
    if base and path.lower().startswith(base.lower().rstrip("\\") + "\\"):
        return "%LOCALAPPDATA%" + path[len(base.rstrip("\\")):]
    return path


def shortcut_dirs() -> list[Path]:
    home = Path.home()
    appdata = Path(os.environ.get("APPDATA") or home / "AppData" / "Roaming")
    dirs = [appdata / "Microsoft" / "Windows" / "Start Menu" / "Programs"]
    try:
        import ctypes
        from ctypes import wintypes

        buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
        ctypes.windll.shell32.SHGetFolderPathW(None, 0x10, None, 0, buf)  # CSIDL_DESKTOPDIRECTORY (OneDrive-aware)
        dirs.append(Path(buf.value))
    except Exception:
        dirs.append(home / "Desktop")
    return dirs


def create_shortcuts(root: Path) -> list[Path]:
    """'A5 Plotter' on the desktop and in the Start menu, 'A5 Plotter (simulator)' in the Start menu."""
    target = str(venv_python(root, windowed=True))
    idlist = shell_idlist(target)
    launcher = f'"{root / "A5Plotter.pyw"}"'
    icon = str(root / "icon.ico")
    made = []
    for i, d in enumerate(shortcut_dirs()):
        d.mkdir(parents=True, exist_ok=True)
        items = [(APP_NAME, launcher)]
        if i == 0:
            items.append((f"{APP_NAME} (simulator)", launcher + " --sim"))
        for name, args in items:
            p = d / f"{name}.lnk"
            p.write_bytes(make_lnk(target, args, str(root), icon, name, idlist))
            made.append(p)
    return made


def remove_shortcuts() -> None:
    for d in shortcut_dirs():
        for name in (APP_NAME, f"{APP_NAME} (simulator)"):
            (d / f"{name}.lnk").unlink(missing_ok=True)
