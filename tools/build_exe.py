"""Build the double-click app: dist/AzerothGPS Collector/AzerothGPS Collector.exe.

PyInstaller, one folder (not one file: fewer antivirus false alarms), no console, no UPX, the app's icon, its window
files (collector/ui) beside it. A SHA-256 of the .exe is written next to it. Run with a Python that has requirements-build.txt:

    python tools/build_exe.py
    python tools/build_exe.py --dist dist-next   (beside the one in use: the running app and helper keep theirs)

dist/ and build/ stay out of the repo. The release workflow (.github/workflows/release.yml) runs this on a tag.
"""

from __future__ import annotations

import hashlib
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAME = "AzerothGPS Collector"
DIST = ROOT / "dist"
OUT = DIST / NAME


def main() -> int:
    global DIST, OUT
    if "--dist" in sys.argv:
        DIST = ROOT / sys.argv[sys.argv.index("--dist") + 1]
        OUT = DIST / NAME
    if OUT.exists():
        shutil.rmtree(OUT)
    subprocess.run([
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed", "--noupx",
        "--name", NAME, "--icon", str(ROOT / "collector" / "ui" / "app.ico"),
        "--add-data", f"{ROOT / 'collector' / 'ui'};collector/ui",
        # Only for building C code (cffi's compile path) or other processes: never used, and their start-up hooks
        # would load them into every start, the "When WoW starts" helper's too (40 MB of memory instead of about 20).
        "--exclude-module", "setuptools", "--exclude-module", "_distutils_hack",
        "--exclude-module", "multiprocessing",
        "--distpath", str(DIST), "--workpath", str(ROOT / "build"), "--specpath", str(ROOT / "build"),
        str(ROOT / f"{NAME}.pyw"),
    ], check=True, cwd=ROOT)
    exe = OUT / f"{NAME}.exe"
    digest = hashlib.sha256(exe.read_bytes()).hexdigest()
    (OUT / "SHA256.txt").write_text(f"{digest}  {exe.name}\n", encoding="ascii")
    size = sum(p.stat().st_size for p in OUT.rglob("*") if p.is_file())
    print(f"{exe}\n{digest}\n{size // (1024 * 1024)} MB in all")
    return 0


if __name__ == "__main__":
    sys.exit(main())
