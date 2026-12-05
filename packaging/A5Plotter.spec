# PyInstaller spec for the Windows desktop app. Build from the repo root:
#     pyinstaller packaging/A5Plotter.spec --noconfirm
# Output: dist/A5Plotter/A5Plotter.exe (a folder build: starts fast, fewer antivirus false alarms)
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

root = Path(SPECPATH).parent

a = Analysis(
    [str(root / "packaging" / "launcher.py")],
    pathex=[str(root)],
    datas=[
        (str(root / "plotter" / "web" / "static"), "plotter/web/static"),
        (str(root / "arduino" / "grbl_settings.txt"), "arduino"),
        (str(root / "test_files"), "test_files"),
    ],
    hiddenimports=collect_submodules("plotter") + ["serial.tools.list_ports", "waitress"],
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
