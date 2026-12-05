"""Build the Python-install package: dist/A5Plotter-<ver>-source.zip (+ .sha256) and A5Plotter-setup.py.

    python packaging/make_source_zip.py
"""

import hashlib
import shutil
import sys
import zipfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from plotter import __version__  # noqa: E402

INCLUDE = ["plotter", "arduino/grbl_settings.txt", "test_files", "requirements-app.txt", "packaging/icon.ico"]


def files():
    for item in INCLUDE:
        p = root / item
        if p.is_file():
            yield p
        else:
            for f in sorted(p.rglob("*")):
                if f.is_file() and "__pycache__" not in f.parts and f.suffix != ".pyc":
                    yield f


def main(out: Path) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    zp = out / f"A5Plotter-{__version__}-source.zip"
    with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as z:
        for f in files():
            info = zipfile.ZipInfo(f.relative_to(root).as_posix(), date_time=(2020, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, f.read_bytes())
    digest = hashlib.sha256(zp.read_bytes()).hexdigest()
    zp.with_name(zp.name + ".sha256").write_text(f"{digest}  {zp.name}", encoding="ascii")
    shutil.copyfile(root / "packaging" / "A5Plotter-setup.py", out / "A5Plotter-setup.py")
    print(zp, digest)
    return zp


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else root / "dist")
