"""Build TaskBot's backend as an offline Windows package from one commit (issue #28).

    uv run --locked python -m scripts.backend_package.build fetch <inputs>
    uv run --locked python -m scripts.backend_package.build package <inputs> <output>

`fetch` is the only step that uses the network. It downloads the archives that
`inputs.json` pins and puts the wheels of `uv.lock` into uv's cache. `package` works
offline, checks every checksum again and writes `<id>-win-amd64.zip` with its SHA-256.
The application comes from Git and not from the working folder, so nothing uncommitted and
no dotenv file can get in. The same commits and inputs give the same ZIP, byte for byte.
"""

from __future__ import annotations

import argparse
import io
import json
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import tomllib
import urllib.request
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from scripts.backend_package import taskbot_package as tool

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SOURCES = HERE.relative_to(ROOT).as_posix()
# What the API, the worker and their launcher need. The owner's other commands and the
# migrations stay in the checkout: a pilot changes no real database.
APPLICATION = (
    "src",
    "scripts/__init__.py",
    "scripts/rekap_capture.py",
    "scripts/rekap_capture_browser.py",
    "scripts/rekap_capture_privacy.py",
    "db_query/queries",
    "api_server.py",
    "api_worker.py",
    "main.py",
    "taskbot_serve.py",
    "nik_region_mapping.json",
)
SHIPPED = ("taskbot_package.py", "taskbot.cmd", "home.cmd", "INSTRUCTIONS.md")
# With this file Python ignores PYTHONPATH, PYTHONHOME, the registry and user packages.
SEARCH_PATH = "python314.zip\n.\n..\\app\n..\\site-packages\n"
PARTS = 8  # Processes that compile side by side.
# Runs with the package's Python. Prints each import of the application that the package
# cannot serve, also an import inside a function, which a start would not notice.
FIND_MISSING = """
import ast, importlib.util, pathlib, sys
wanted = set()
for path in pathlib.Path(sys.argv[1]).rglob("*.py"):
    for node in ast.walk(ast.parse(path.read_bytes())):
        if isinstance(node, ast.Import):
            wanted.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and not node.level:
            wanted.add(node.module)
def missing(name):
    try:
        return importlib.util.find_spec(name) is None
    except ModuleNotFoundError:
        return True
print(*sorted(filter(missing, wanted)))
"""
UNIX_ONLY = {"fcntl", "pwd"}  # The application imports them on other systems only.


class Refused(Exception):
    """The package was not built, and the message says why."""


def git(*arguments: str) -> bytes:
    # Without the conversion of line ends that a Windows checkout may ask for.
    command = ["git", "-C", str(ROOT), "-c", "core.autocrlf=false", *arguments]
    return subprocess.run(command, check=True, stdout=subprocess.PIPE).stdout


def commit_of(revision: str) -> str:
    return git("rev-parse", "--verify", f"{revision}^{{commit}}").decode().strip()


def pinned_inputs() -> dict[str, dict[str, str]]:
    return dict(json.loads((HERE / "inputs.json").read_text(encoding="utf-8")))


def archive_of(inputs: Path, pin: dict[str, str]) -> Path:
    return inputs / pin["url"].rpartition("/")[2]


def require_pinned(archive: Path, pin: dict[str, str]) -> None:
    if not archive.is_file():
        raise Refused(f"{archive} is missing. Run fetch first.")
    if tool.fingerprint(archive)[1] != pin["sha256"]:
        raise Refused(f"{archive} does not have the pinned SHA-256.")


def fetch(inputs: Path) -> None:
    inputs.mkdir(parents=True, exist_ok=True)
    for name, pin in pinned_inputs().items():
        archive = archive_of(inputs, pin)
        if not archive.exists():
            print(f"Downloading {name} {pin['version']}", flush=True)
            part = archive.with_suffix(".part")
            with urllib.request.urlopen(pin["url"]) as reply, part.open("wb") as file:
                shutil.copyfileobj(reply, file)
            part.replace(archive)
        require_pinned(archive, pin)
    with tempfile.TemporaryDirectory() as folder:
        install_wheels(commit_of("HEAD"), Path(folder) / "wheels", offline=False)


def install_wheels(commit: str, target: Path, *, offline: bool) -> str:
    """The locked production wheels, checked against the hashes in that commit's lock."""
    with tempfile.TemporaryDirectory() as name:
        project = Path(name)
        for file in ("pyproject.toml", "uv.lock"):
            (project / file).write_bytes(git("show", f"{commit}:{file}"))
        shared = ["--no-config", *(["--offline"] if offline else [])]
        listed = project / "requirements.txt"
        exported = ["uv", "export", *shared, "--quiet", "--locked", "--no-dev"]
        exported += ["--no-emit-project", "--no-header", "--project", name]
        subprocess.run([*exported, "--output-file", str(listed)], check=True)
        version = pinned_inputs()["python"]["version"].rpartition(".")[0]
        installed = ["uv", "pip", "install", *shared, "--quiet", "--require-hashes"]
        installed += ["--no-deps", "--only-binary", ":all:", "--link-mode", "copy"]
        installed += ["--python-platform", "x86_64-pc-windows-msvc"]
        installed += ["--python-version", version, "--python", sys.executable]
        installed += ["--target", str(target), "--requirement", str(listed)]
        subprocess.run(installed, check=True)
        lock = tool.fingerprint(project / "uv.lock")[1]
    # Command starters hold the path of the Python that made them, and nothing uses them.
    shutil.rmtree(target / "bin", ignore_errors=True)
    return str(lock)


def require_matching_browsers(package: Path) -> None:
    """Playwright starts only the browser revisions that its own list names."""
    driver = package / "site-packages/playwright/driver/package/browsers.json"
    listed = {
        entry["name"]: entry["revision"]
        for entry in json.loads(driver.read_text(encoding="utf-8"))["browsers"]
    }
    for name, pin in pinned_inputs().items():
        if name != "python" and listed[name] != pin["version"]:
            raise Refused(
                f"Playwright needs {name} {listed[name]}, but inputs.json pins "
                f"{pin['version']}."
            )


def unpack_commit(commit: str, paths: Sequence[str], target: Path) -> None:
    packed = git("archive", "--format=tar", commit, "--", *paths)
    with tarfile.open(fileobj=io.BytesIO(packed)) as archive:
        archive.extractall(target, filter="data")


def add_tool(builder: str, package: Path) -> None:
    for name in SHIPPED:
        content = git("show", f"{builder}:{SOURCES}/{name}")
        if name.endswith(".cmd"):
            content = content.replace(b"\n", b"\r\n")
        (package / name).write_bytes(content)


def require_complete(package: Path) -> None:
    """Everything that the application imports is in the package."""
    python = str(package / "runtime/python.exe")
    found = subprocess.run(
        [python, "-B", "-c", FIND_MISSING, str(package / "app")],
        check=True,
        stdout=subprocess.PIPE,
        encoding="utf-8",
    ).stdout.split()
    if missing := sorted(set(found) - UNIX_ONLY):
        raise Refused(
            f"The application imports what the package lacks: {', '.join(missing)}"
        )


def compile_all(package: Path) -> None:
    """Byte code for every module, so that a start writes nothing into the package.

    What Python compiled before can change a byte of what it compiles next. So each part
    is a fixed list for one process, and the result is the same on every build.
    """
    command = [str(package / "runtime/python.exe"), "-m", "compileall", "-q"]
    command += ["--invalidation-mode", "unchecked-hash", "-s", str(package), "-p", "."]
    folders = (package / "app", package / "site-packages")
    modules = sorted(str(path) for name in folders for path in name.rglob("*.py"))

    def compile_part(part: list[str]) -> None:
        listed = "\n".join(part)
        subprocess.run(
            [*command, "-i", "-"], input=listed, encoding="utf-8", check=True
        )

    with ThreadPoolExecutor(PARTS) as pool:
        list(pool.map(compile_part, (modules[start::PARTS] for start in range(PARTS))))


def migrations_of(commit: str) -> list[str]:
    """The database steps that this commit knows, to compare two versions."""
    listed = git("ls-tree", "--name-only", commit, "db_query/migrations/").decode()
    names = [line.rpartition("/")[2] for line in listed.splitlines()]
    return [name for name in names if not name.endswith(".undo.sql")]


def packages_in(package: Path) -> dict[str, str]:
    found = (package / "site-packages").glob("*.dist-info")
    parts = (path.name.removesuffix(".dist-info").partition("-") for path in found)
    return dict(sorted((name, version) for name, _, version in parts))


def write_manifest(package: Path, identity: dict[str, Any]) -> None:
    files, links = tool.files_of(package)
    if links:
        raise Refused(f"The package has links: {sorted(links)}")
    listed = dict(sorted(tool.fingerprints(files).items()))
    described = {"format": 1, "id": package.name, **identity, "files": listed}
    text = json.dumps(described, indent=1, ensure_ascii=False)
    (package / tool.MANIFEST).write_text(text + "\n", encoding="utf-8", newline="\n")


def pack(package: Path, target: Path, moment: time.struct_time) -> None:
    """Sorted names and the commit's time, so the ZIP depends only on its content."""
    files, _ = tool.files_of(package)
    with ZipFile(target, "x") as archive:
        for name, path in sorted(files.items()):
            entry = ZipInfo(f"{package.name}/{name}", moment[:6])
            entry.compress_type = ZIP_DEFLATED
            archive.writestr(entry, path.read_bytes())


def package(inputs: Path, output: Path, revision: str) -> Path:
    """Build the ZIP for one commit and return its path."""
    if git("status", "--porcelain", "--", SOURCES).strip():
        raise Refused(f"{SOURCES} has uncommitted changes.")
    builder, commit = commit_of("HEAD"), commit_of(revision)
    project = tomllib.loads(git("show", f"{commit}:pyproject.toml").decode())
    name = f"{project['project']['version']}-{commit[:12]}"
    output.mkdir(parents=True, exist_ok=True)
    target = output / f"{name}-win-amd64.zip"
    if target.exists():
        raise Refused(f"{target} exists already.")
    folder = output / name
    folder.mkdir()  # Fails when it exists: it is somebody else's.
    try:
        pins = pinned_inputs()
        for pin in pins.values():
            archive = archive_of(inputs, pin)
            require_pinned(archive, pin)
            with ZipFile(archive) as packed:
                packed.extractall(folder / pin["folder"])
        (folder / "runtime/python314._pth").write_text(SEARCH_PATH, newline="\n")
        lock = install_wheels(commit, folder / "site-packages", offline=True)
        require_matching_browsers(folder)
        unpack_commit(commit, APPLICATION, folder / "app")
        add_tool(builder, folder)
        require_complete(folder)
        compile_all(folder)
        write_manifest(
            folder,
            {
                "pilot": True,
                "platform": "win-amd64",
                "commit": commit,
                "builder_commit": builder,
                "uv_lock_sha256": lock,
                "inputs": pins,
                "packages": packages_in(folder),
                "migrations": migrations_of(commit),
            },
        )
        seconds = int(git("show", "--no-patch", "--format=%ct", commit))
        pack(folder, target, time.gmtime(seconds))
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    finally:
        shutil.rmtree(folder)
    size, digest = tool.fingerprint(target)
    checksum = target.with_name(target.name + ".sha256")
    checksum.write_text(f"{digest} *{target.name}\n", encoding="ascii", newline="\n")
    print(f"{target}\n{size / 1024**2:.1f} MiB\nSHA-256 {digest}")
    return target


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    fetching = commands.add_parser("fetch", help="download the pinned inputs")
    fetching.add_argument("inputs", type=Path)
    building = commands.add_parser("package", help="build the ZIP offline")
    building.add_argument("inputs", type=Path)
    building.add_argument("output", type=Path)
    building.add_argument("--commit", default="HEAD", help="the application's commit")
    chosen = parser.parse_args()
    try:
        if chosen.command == "fetch":
            fetch(chosen.inputs.resolve())
        else:
            package(chosen.inputs.resolve(), chosen.output.resolve(), chosen.commit)
    except Refused as refusal:
        print(refusal, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
