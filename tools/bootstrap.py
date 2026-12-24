"""Build small, offline-installable wheels from the approved upstream Git objects."""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
LOCK = ROOT / "sources.lock.json"
BUILD = ROOT / ".build"
SOURCES = ROOT / ".sources"
VENV = ROOT / ".venv"
PYTHON = VENV / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
UV = ["uv", "--no-config", "--offline", "--cache-dir", BUILD / "uv-cache"]
BUILD_SYSTEM = """[build-system]
requires = ["uv_build>=0.9,<0.13"]
build-backend = "uv_build"
"""


def run(*args, **kwargs):
    subprocess.run(args, cwd=ROOT, check=True, **kwargs)


def has_commit(repo, sha):
    if not repo.is_dir():
        return False
    result = subprocess.run(
        ["git", "-C", repo, "cat-file", "-e", sha + "^{commit}"],
        check=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return result.returncode == 0


def get_source(package, spec, fetch):
    sha = spec["commit"]
    if not re.fullmatch("[0-9a-f]{40}", sha):
        raise ValueError(f"{package}: expected a full commit id")
    cache = SOURCES / (package + ".git")
    for repo in (ROOT.parent / spec["sibling"], cache):
        if has_commit(repo, sha):
            return repo
    if not fetch:
        raise SystemExit(f"{package}: missing {sha}. Run tools/bootstrap.py --fetch to download it.")
    if not cache.exists():
        run("git", "init", "--bare", cache)
    run("git", "-C", cache, "fetch", "--depth=1", "--no-tags", spec["repository"], sha)
    if not has_commit(cache, sha):
        raise SystemExit(f"{package}: expected commit missing after fetch")
    return cache


def materialize(package, spec, repo, work):
    sha = spec["commit"]
    project = work / package
    module = project / "src" / package
    module.mkdir(parents=True)
    (module / "__init__.py").write_text(f'UPSTREAM_COMMIT = "{sha}"\n', encoding="utf-8")
    name = package.replace("_", "-")
    metadata = f'\n[project]\nname = "{name}"\nversion = "0.1.0+{sha[:12]}"\nrequires-python = ">=3.10"\n'
    (project / "pyproject.toml").write_text(BUILD_SYSTEM + metadata, encoding="utf-8")
    for path in spec["files"]:
        data = subprocess.check_output(["git", "-C", repo, "show", f"{sha}:{path}"])
        if package == "ddc_drink_core" and path.endswith(".py"):
            # The desktop app uses top-level imports. Keep its names inside our package.
            data = re.sub(
                rb"(?m)^([ \t]*)from (catalog|notebook|discovery) import ", rb"\1from .\2 import ", data
            )
        (module / Path(path).name).write_bytes(data)
    return project


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true", help="fetch absent commits into .sources/")
    parser.add_argument("--try-scan", action="store_true", help="try installing local photo recognition")
    native = parser.add_mutually_exclusive_group()
    native.add_argument("--rust", action="store_true", help="build and require the Rust engine")
    native.add_argument("--try-rust", action="store_true", help="build Rust if the toolchain is installed")
    args = parser.parse_args()
    if not shutil.which("uv") or not shutil.which("git"):
        parser.error("Install Git and uv (0.12.x) first.")
    if sys.version_info < (3, 10):  # noqa: UP036 - launched before the project is installed
        parser.error("Python 3.10+ required")
    specs = json.loads(LOCK.read_text(encoding="utf-8"))
    BUILD.mkdir(exist_ok=True)
    os.environ.update(TMP=str(BUILD), TEMP=str(BUILD), TMPDIR=str(BUILD), UV_LINK_MODE="copy")
    with TemporaryDirectory(dir=BUILD) as temp:
        work = Path(temp)
        projects = []
        for package, spec in specs.items():
            repo = get_source(package, spec, args.fetch)
            projects.append(materialize(package, spec, repo, work))
        out = work / "wheels"
        # Keep the app wheel isolated from caches, temporary upstream files and private input.
        app = work / "app"
        app.mkdir()
        for name in ("README.md", "pyproject.toml"):
            shutil.copyfile(ROOT / name, app / name)
        shutil.copytree(ROOT / "src", app / "src", ignore=shutil.ignore_patterns("__pycache__"))
        for project in [*projects, app]:
            run(*UV, "build", "--wheel", "--python", sys.executable, "--out-dir", out, project)
        if not PYTHON.exists():
            run(*UV, "venv", "--python", sys.executable, VENV)
        run(
            *UV, "pip", "install", "--no-index", "--reinstall", "--python", PYTHON, *sorted(out.glob("*.whl"))
        )
        run(*UV, "pip", "check", "--python", PYTHON)
    if args.try_scan:
        try:
            run(
                "uv",
                "--no-config",
                "--cache-dir",
                BUILD / "uv-cache",
                "pip",
                "install",
                "--only-binary",
                ":all:",
                "--python",
                PYTHON,
                "zxing-cpp>=3,<4",
                "Pillow>=11,<14",
            )
        except subprocess.CalledProcessError:
            print("Photo recognition unavailable. Barcode number lookup is still available.", file=sys.stderr)
    if args.rust or (args.try_rust and shutil.which("cargo") and shutil.which("maturin")):
        try:
            run(sys.executable, "-X", "utf8", ROOT / "native" / "build.py")
        except (OSError, subprocess.CalledProcessError):
            if args.rust:
                raise
            print("Rust build unavailable. Starting with the available engine.", file=sys.stderr)
    print(f"Run: {PYTHON} -m dig_drink_commerce")


if __name__ == "__main__":
    main()
