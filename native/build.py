"""Build and install the optional native wheel into this checkout's virtualenv."""

import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
PYTHON = ROOT / ".venv" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")


def main():
    if not PYTHON.exists():
        raise SystemExit("Run tools/bootstrap.py first.")
    (ROOT / ".build").mkdir(exist_ok=True)
    with TemporaryDirectory(dir=ROOT / ".build") as dest:
        subprocess.run(
            [
                "maturin",
                "build",
                "--release",
                "--locked",
                "--manifest-path",
                "native/Cargo.toml",
                "--interpreter",
                PYTHON,
                "--out",
                dest,
            ],
            cwd=ROOT,
            check=True,
        )
        (wheel,) = Path(dest).glob("*.whl")
        subprocess.run(
            [
                "uv",
                "--offline",
                "--no-config",
                "--cache-dir",
                ".build/uv-cache",
                "pip",
                "install",
                "--python",
                PYTHON,
                "--no-index",
                "--reinstall",
                wheel,
            ],
            cwd=ROOT,
            check=True,
        )
        subprocess.run(
            [PYTHON, "-c", "import ddc_native; print('Rust',ddc_native.__version__)"], cwd=ROOT, check=True
        )


if __name__ == "__main__":
    main()
