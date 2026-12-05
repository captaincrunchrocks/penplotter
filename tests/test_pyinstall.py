"""The Python install: package build, unpack, version switch, launcher, shortcuts, python-mode updates.

Nothing touches the real user folders: everything runs in tmp_path, pip is faked.
"""

import hashlib
import json
import struct
import subprocess
import sys
import time
import zipfile
from pathlib import Path

import pytest

from plotter import __version__, pyinstall, updater

REPO = Path(__file__).resolve().parents[1]


def fake_run(calls):
    def run(cmd, **kw):
        calls.append(cmd)
        if "venv" in cmd:  # python -m venv <dir>
            py = pyinstall.venv_python(Path(cmd[-1]).parent)
            py.parent.mkdir(parents=True, exist_ok=True)
            py.write_text("")
        return subprocess.CompletedProcess(cmd, 0, "", "")
    return run


def make_zip(tmp_path, version=None):
    sys.path.insert(0, str(REPO / "packaging"))
    try:
        import make_source_zip
    finally:
        sys.path.pop(0)
    zp = make_source_zip.main(tmp_path / f"dist{version or ''}")
    if version and version != __version__:  # same package, different version number
        out = zp.with_name(f"A5Plotter-{version}-source.zip")
        with zipfile.ZipFile(zp) as src, zipfile.ZipFile(out, "w") as dst:
            for item in src.infolist():
                data = src.read(item)
                if item.filename == "plotter/__init__.py":
                    data = data.replace(f'"{__version__}"'.encode(), f'"{version}"'.encode())
                dst.writestr(item, data)
        zp = out
    return zp


def test_source_zip_contents(tmp_path):
    zp = make_zip(tmp_path)
    names = zipfile.ZipFile(zp).namelist()
    assert "plotter/__init__.py" in names and "plotter/web/static/app.js" in names
    assert "arduino/grbl_settings.txt" in names and "requirements-app.txt" in names
    assert "packaging/icon.ico" in names and not any("__pycache__" in n for n in names)
    sha = zp.with_name(zp.name + ".sha256").read_text().split()[0]
    assert sha == hashlib.sha256(zp.read_bytes()).hexdigest()
    assert (zp.parent / "A5Plotter-setup.py").exists()
    req = (REPO / "requirements-app.txt").read_text()
    assert "pywebview" not in req  # the Python install never loads unsigned window DLLs


def test_install_switch_and_prune(tmp_path):
    root, calls = tmp_path / "inst", []
    v1 = pyinstall.install_version(make_zip(tmp_path, "0.5.0"), root, run=fake_run(calls))
    assert v1 == "0.5.0" and (root / "versions" / "0.5.0" / "plotter").is_dir()
    assert any("pip" in c for c in calls) and any("venv" in c for c in calls)
    pyinstall.activate(root, v1)
    assert (root / "current.txt").read_text() == "0.5.0"

    for v in ("0.5.1", "0.6.0"):
        assert pyinstall.install_version(make_zip(tmp_path, v), root, run=fake_run(calls)) == v
        pyinstall.activate(root, v)
    kept = sorted(p.name for p in (root / "versions").iterdir())
    assert kept == ["0.5.1", "0.6.0"]  # current + previous, older removed


def test_failed_pip_keeps_running_version(tmp_path):
    root = tmp_path / "inst"
    pyinstall.install_version(make_zip(tmp_path, "0.5.0"), root, run=fake_run([]))
    pyinstall.activate(root, "0.5.0")

    def failing(cmd, **kw):
        return subprocess.CompletedProcess(cmd, 1, "", "ERROR: No matching distribution")
    with pytest.raises(pyinstall.InstallError, match="No matching distribution"):
        pyinstall.install_version(make_zip(tmp_path, "0.5.1"), root, run=failing)
    assert (root / "current.txt").read_text() == "0.5.0"
    assert not (root / "versions" / "0.5.1").exists()


def test_unsafe_zip_refused(tmp_path):
    bad = tmp_path / "bad.zip"
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr("../evil.py", "x")
    with pytest.raises(pyinstall.InstallError, match="Unsafe"):
        pyinstall.unpack(bad, tmp_path / "inst")


def test_launcher_starts_current_version(tmp_path):
    root = tmp_path / "inst"
    for v, msg in (("0.5.0", "old"), ("0.5.1", "new")):
        d = root / "versions" / v / "plotter"
        d.mkdir(parents=True)
        (d / "__init__.py").write_text(f'__version__ = "{v}"\n')
        (d / "desktop.py").write_text(
            "import json, os, sys\n"
            "def main(argv):\n"
            f"    open(os.path.join(os.environ['{pyinstall.ROOT_ENV}'], 'ran.json'), 'w').write("
            f"json.dumps(['{msg}', argv]))\n")
    pyinstall.write_launcher(root, None)
    (root / "current.txt").write_text("0.5.0")
    subprocess.run([sys.executable, str(root / "A5Plotter.pyw"), "--sim"], check=True, cwd=tmp_path)
    assert json.loads((root / "ran.json").read_text()) == ["old", ["--sim"]]
    (root / "current.txt").unlink()  # broken pointer: newest installed version starts
    subprocess.run([sys.executable, str(root / "A5Plotter.pyw")], check=True, cwd=tmp_path)
    assert json.loads((root / "ran.json").read_text()) == ["new", []]


def test_lnk_structure():
    data = pyinstall.make_lnk(r"C:\A5\venv\Scripts\pythonw.exe", '"C:\\A5\\A5Plotter.pyw" --sim',
                              r"C:\A5", r"C:\A5\icon.ico", "A5 Plotter")
    assert struct.unpack_from("<I", data)[0] == 0x4C
    assert data[4:20] == bytes.fromhex("0114020000000000c000000000000046")
    flags = struct.unpack_from("<I", data, 20)[0]
    assert flags & 0x02 and flags & 0x80 and not flags & 0x01  # LinkInfo, Unicode, no ID list
    li_size = struct.unpack_from("<I", data, 76)[0]
    li = data[76:76 + li_size]
    path_off = struct.unpack_from("<I", li, 16)[0]
    assert li[path_off:].split(b"\0")[0] == rb"C:\A5\venv\Scripts\pythonw.exe"
    pos, strings = 76 + li_size, []
    for _ in range(4):
        n = struct.unpack_from("<H", data, pos)[0]
        strings.append(data[pos + 2:pos + 2 + 2 * n].decode("utf-16-le"))
        pos += 2 + 2 * n
    assert strings == ["A5 Plotter", r"C:\A5", '"C:\\A5\\A5Plotter.pyw" --sim', r"C:\A5\icon.ico"]
    size, sig = struct.unpack_from("<II", data, pos)
    assert (size, sig) == (0x314, 0xA0000001) and flags & 0x200
    assert data[pos + 8 + 260:pos + 8 + 780].decode("utf-16-le").rstrip("\0") == r"C:\A5\venv\Scripts\pythonw.exe"
    assert data[pos + 0x314:] == b"\0\0\0\0"


def test_updater_python_mode(tmp_path, monkeypatch):
    zp = make_zip(tmp_path, "0.9.0")
    blob = zp.read_bytes()
    sha = hashlib.sha256(blob).hexdigest()
    base = "https://github.com/o/r/releases/download/v0.9.0/"
    rel = {"tag_name": "v0.9.0", "name": "A5 Plotter 0.9.0", "body": "", "html_url": "", "assets": [
        {"name": zp.name, "size": len(blob), "browser_download_url": base + zp.name},
        {"name": zp.name + ".sha256", "size": 80, "browser_download_url": base + zp.name + ".sha256"}]}

    class Resp:
        def __init__(self, b):
            self.b, self.pos = b, 0
            self.headers = {"Content-Length": str(len(b))}

        def read(self, n=-1):
            chunk = self.b[self.pos:] if n < 0 else self.b[self.pos:self.pos + n]
            self.pos += len(chunk)
            return chunk

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

    def urlopen(req, timeout=None):
        url = req.full_url
        if "api.github.com" in url:
            return Resp(json.dumps(rel).encode())
        return Resp(f"{sha}  x".encode() if url.endswith(".sha256") else blob)

    monkeypatch.setattr(updater.urllib.request, "urlopen", urlopen)
    calls = []
    monkeypatch.setattr(pyinstall.subprocess, "run", fake_run(calls))
    root = tmp_path / "inst"
    u = updater.Updater("0.5.0", lambda: "o/r", mode="python", root=root)
    st = u.check()
    assert st["info"]["package"]["name"] == zp.name
    u.start_download()
    t = time.time()
    while u.status()["state"] in ("downloading", "preparing") and time.time() - t < 60:
        time.sleep(0.02)
    assert u.status()["state"] == "downloaded", u.status()["error"]
    assert u.staged == "0.9.0" and (root / "versions" / "0.9.0" / "plotter").is_dir()


def test_lnk_with_idlist():
    idl = bytes([0x14, 0, 0x1F, 0x50]) + bytes(16) + b"\0\0"  # one item + terminator
    data = pyinstall.make_lnk("C:\\x.exe", "", "C:\\", "", "x", idl)
    assert struct.unpack_from("<I", data, 20)[0] & 0x01
    assert struct.unpack_from("<H", data, 76)[0] == len(idl) and data[78:78 + len(idl)] == idl
