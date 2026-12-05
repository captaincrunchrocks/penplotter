# PyInstaller spec for the Windows desktop app. Build from the repo root:
#     pyinstaller packaging/A5Plotter.spec --noconfirm
# Output: dist/A5Plotter/A5Plotter.exe (a folder build: starts fast, fewer antivirus false alarms)
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_submodules

root = Path(SPECPATH).parent

# pywebview (app window) and pythonnet, which it uses to host Edge WebView2 on Windows:
# bring all their files, DLLs included, so the window opens in the installed app.
extra_datas, extra_bins, extra_hidden = [], [], []
for pkg in ("webview", "clr_loader", "pythonnet"):
    try:
        d, b, h = collect_all(pkg)
    except Exception:
        continue
    extra_datas += d
    extra_bins += b
    extra_hidden += h

a = Analysis(
    [str(root / "packaging" / "launcher.py")],
    pathex=[str(root)],
    datas=[
        (str(root / "plotter" / "web" / "static"), "plotter/web/static"),
        (str(root / "arduino" / "grbl_settings.txt"), "arduino"),
        (str(root / "test_files"), "test_files"),
    ] + extra_datas,
    binaries=extra_bins,
    hiddenimports=collect_submodules("plotter") + ["serial.tools.list_ports", "waitress", "clr"] + extra_hidden,
    excludes=["tkinter", "pytest", "PyInstaller"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="A5Plotter",
    console=False,
    icon=str(root / "packaging" / "icon.ico"),
)
coll = COLLECT(exe, a.binaries, a.datas, name="A5Plotter")
