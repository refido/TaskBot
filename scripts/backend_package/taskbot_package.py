"""Check, choose and run one TaskBot backend package on this PC.

This file ships inside the package and runs with the package's own Python, through
`taskbot.cmd`. A package lies in `<home>\\versions\\<id>` and never changes. What must
survive an update lies beside the versions in `<home>`: `config`, `reports`, `profile` and
`logs`. `selection.txt` names the active version, then the one before it.

Two lock files keep commands apart. `command.lock` belongs to one command while it reads or
changes the home, so what it has read is still true when it acts. `run.lock` belongs to a
running backend and to nothing else.

This is a pilot. It starts only against a disposable test database on this PC, and the
backend gets a Windows profile folder of its own, so the installed TaskBot stays untouched.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from datetime import datetime
from http.client import HTTPConnection, HTTPException
from pathlib import Path
from typing import Any

if sys.platform == "win32":
    import _winapi

MANIFEST = "package.json"
REPORTS_LINK = "app/reports"
# Playwright writes this empty file once it has checked the browser's DLLs, every 30 days.
CHECKED_BROWSER = re.compile(r"browsers/[^/]+/DEPENDENCIES_VALIDATED")
PACKAGE_ID = re.compile(r"[0-9]+(?:\.[0-9]+)*-[0-9a-f]{12}")
LOOPBACK = "127.0.0.1"
TEST_DATABASE = re.compile(r"taskbot_quota_test_[a-z0-9_]{8,48}")
# The PC's own PostgreSQL and the installed TaskBot. This tool never connects to them.
RESERVED_PORTS = frozenset({5432, 8765})
# The folder of one start in `logs`: when it was, and the process that started it.
CONTROL = re.compile(r"[0-9]{8}-[0-9]{6}-[0-9]{1,10}")
SETTING = re.compile(r"(?:DB|TASKBOT|LOG)_[A-Z_]+")
SYSTEM_VARIABLES = (
    "SYSTEMROOT",
    "WINDIR",
    "SYSTEMDRIVE",
    "COMSPEC",
    "PATHEXT",
    "PROGRAMFILES",
    "PROGRAMFILES(X86)",
    "PROGRAMDATA",
    "NUMBER_OF_PROCESSORS",
    "PROCESSOR_ARCHITECTURE",
)
START_SECONDS = 60.0
# As long as taskbot_serve.py gives a customer that is being sold to.
STOP_SECONDS = 180.0
# Another command may look at a lock for a moment, or a virus scanner.
PATIENCE_SECONDS = 1.0
SHARING_VIOLATION = 32
OPEN_ALWAYS = 4  # Creates the file when it is missing, in one step.
LONGEST_PATH = 259


class Refused(Exception):
    """Nothing was started or changed, and the message says why."""


@dataclass(frozen=True)
class Run:
    """One start of the backend: its folder in `logs`, its version and its port."""

    control: str
    version: str
    port: int


@dataclass(frozen=True)
class Home:
    """The folder that holds every version and everything that outlives one."""

    path: Path

    @property
    def versions(self) -> Path:
        return self.path / "versions"

    @property
    def config(self) -> Path:
        return self.path / "config"

    @property
    def reports(self) -> Path:
        return self.path / "reports"

    @property
    def profile(self) -> Path:
        return self.path / "profile"

    @property
    def logs(self) -> Path:
        return self.path / "logs"

    def last_run(self) -> Run:
        """The last start. Whether it still runs is only known from `run.lock`."""
        path = self.path / "last-run.txt"
        try:
            control, version, written = _read(path)
        except (OSError, ValueError) as error:
            raise Refused(f"{path} is missing or damaged.") from error
        # `stop` writes into this folder and `status` asks this port, so trust neither.
        port, folder = usable_port(written), self.logs / control
        if (
            port is None
            or not CONTROL.fullmatch(control)
            or not PACKAGE_ID.fullmatch(version)
            or not folder.is_dir()
            or folder.resolve() != self.logs.resolve() / control
        ):
            raise Refused(f"{path} is missing or damaged.")
        return Run(control, version, port)

    def record(self, run: Run) -> None:
        text = f"{run.control}\n{run.version}\n{run.port}\n"
        _replace(self.path / "last-run.txt", text)

    def selection(self) -> list[str]:
        """The active version and the one before it, as far as they are chosen."""
        try:
            chosen = _read(self.path / "selection.txt")
        except FileNotFoundError:
            return []
        if len(chosen) > 2 or not all(map(PACKAGE_ID.fullmatch, chosen)):
            raise Refused(f"{self.path / 'selection.txt'} is damaged.")
        return chosen

    def select(self, chosen: Sequence[str]) -> None:
        _replace(self.path / "selection.txt", "".join(f"{name}\n" for name in chosen))


def usable_port(text: str) -> int | None:
    """The port that a setting or a record names, if this pilot may use it at all."""
    if not re.fullmatch(r"[1-9][0-9]{3,4}", text):  # One way to write it, so no 05432.
        return None
    port = int(text)
    return port if 1024 <= port <= 65535 and port not in RESERVED_PORTS else None


def _never_reserved(port: int) -> None:
    """The last check before a socket exists, whatever was checked before."""
    if port in RESERVED_PORTS:
        raise Refused(f"Port {port} is not for this pilot.")


def _patiently[T](action: Callable[[], T]) -> T:
    """Windows refuses to replace a file while another command reads it, or to read it."""
    deadline = time.monotonic() + PATIENCE_SECONDS
    while True:
        try:
            return action()
        except PermissionError:
            if time.monotonic() >= deadline:
                raise
        time.sleep(0.02)


def _replace(path: Path, text: str) -> None:
    """Write the whole file or leave the old one."""
    new = path.with_name(path.name + ".new")
    new.write_text(text, encoding="ascii", newline="\r\n")
    _patiently(lambda: new.replace(path))


def _read(path: Path) -> list[str]:
    return _patiently(lambda: path.read_text(encoding="ascii")).split()


def in_checkout(path: Path) -> bool:
    return any((folder / ".git").exists() for folder in (path, *path.parents))


def home_of(package: Path) -> Home:
    """The home of an extracted package. It is never a checkout or the installed TaskBot."""
    if package.parent.name != "versions":
        raise Refused(
            "Extract the package into a folder named versions first, for example "
            f"C:\\TaskBotPilot\\versions\\{package.name}."
        )
    path = package.parent.parent
    if in_checkout(path):
        raise Refused(f"{path} is inside a Git checkout. Choose another folder.")
    local = os.environ.get("LOCALAPPDATA", "")
    if local and path.is_relative_to(Path(local).resolve() / "TaskBot"):
        raise Refused(f"{path} belongs to the installed TaskBot. Choose another one.")
    return Home(path)


# --- The files of the package ------------------------------------------------------------


def files_of(package: Path) -> tuple[dict[str, Path], dict[str, Path]]:
    """Every file, and every link, by its name in the package. No link is followed."""
    files: dict[str, Path] = {}
    links: dict[str, Path] = {}
    folders = [""]
    while folders:
        folder = folders.pop()
        with os.scandir(package / folder) as entries:
            for entry in entries:
                name = folder + entry.name
                if entry.is_symlink() or entry.is_junction():
                    links[name] = Path(entry.path)
                elif entry.is_dir():
                    folders.append(name + "/")
                else:
                    files[name] = Path(entry.path)
    return files, links


def fingerprint(path: Path) -> list[Any]:
    """The size and the SHA-256 of one file, as the manifest lists them."""
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
        return [stream.tell(), digest]


def fingerprints(files: Mapping[str, Path]) -> dict[str, list[Any]]:
    with ThreadPoolExecutor(8) as pool:
        return dict(zip(files, pool.map(fingerprint, files.values()), strict=True))


def read_manifest(package: Path) -> dict[str, Any]:
    try:
        found = json.loads((package / MANIFEST).read_text(encoding="utf-8"))
        if found["format"] == 1 and found["id"] == package.name:
            return dict(found)
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise Refused(f"{package / MANIFEST} is missing or damaged.") from error
    raise Refused(f"{package / MANIFEST} describes another package.")


def problems(package: Path, home: Home | None = None) -> list[str]:
    """What differs from the manifest: a missing, changed or added file, or a link."""
    listed: dict[str, list[Any]] = read_manifest(package)["files"]
    files, links = files_of(package)
    del files[MANIFEST]
    for name in [name for name in files if CHECKED_BROWSER.fullmatch(name)]:
        if name not in listed and not files[name].stat().st_size:
            del files[name]
    link = links.get(REPORTS_LINK)
    if home is not None and link is not None and link.resolve() == home.reports:
        del links[REPORTS_LINK]
    present = {name: path for name, path in files.items() if name in listed}
    found = fingerprints(present)
    return sorted(
        [f"missing: {name}" for name in listed if name not in files]
        + [f"changed: {name}" for name in found if found[name] != listed[name]]
        + [f"added: {name}" for name in files if name not in listed]
        + [f"link: {name}" for name in links]
    )


def require_sound(package: Path, home: Home | None = None) -> None:
    found = problems(package, home)
    if found:
        shown = "\n  ".join(found[:10])
        raise Refused(
            f"{package.name} differs from its manifest in {len(found)} places:\n  "
            f"{shown}\nExtract the package again into an empty folder."
        )


# --- One user at a time ------------------------------------------------------------------


def _open_alone(path: Path, patience: float) -> int | None:
    """A Windows handle that shares the file with nobody, or None while it is in use."""
    if sys.platform != "win32":
        raise Refused("The package runs on Windows only.")
    path.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + patience
    while True:
        try:
            return _winapi.CreateFile(
                str(path),
                _winapi.GENERIC_READ,
                0,  # Shared with nobody.
                _winapi.NULL,
                OPEN_ALWAYS,
                0,
                _winapi.NULL,
            )
        except OSError as error:
            if error.winerror != SHARING_VIOLATION:
                raise
        if time.monotonic() >= deadline:
            return None
        time.sleep(0.02)


@contextmanager
def _alone(path: Path, otherwise: str) -> Iterator[int]:
    handle = _open_alone(path, PATIENCE_SECONDS)
    if handle is None:
        raise Refused(otherwise)
    try:
        yield handle
    finally:
        if sys.platform == "win32":
            _winapi.CloseHandle(handle)


def one_command(home: Home) -> AbstractContextManager[int]:
    """Only this command reads and changes the home. Decide nothing before it."""
    return _alone(
        home.path / "command.lock",
        "Another command is at work. Nothing was changed. Try again when it is done.",
    )


def not_running(home: Home) -> AbstractContextManager[int]:
    """No backend of this home runs. Only within `one_command`.

    `start` hands this open file to the launcher, which keeps it until everything it
    started has ended. So nobody changes the version while a sale is being finished,
    also when the program that started it is gone.
    """
    return _alone(
        home.path / "run.lock",
        "TaskBot is running. Nothing was changed. To stop it: taskbot.cmd stop",
    )


def _has_ended(home: Home, patience: float = 0) -> bool:
    handle = _open_alone(home.path / "run.lock", patience)
    if handle is not None and sys.platform == "win32":
        _winapi.CloseHandle(handle)
    return handle is not None


def running(home: Home) -> Run | None:
    """The run of the backend. Only within `one_command`: then no start is halfway."""
    return None if _has_ended(home, PATIENCE_SECONDS) else home.last_run()


# --- The backend's settings --------------------------------------------------------------


def require_test_target(settings: Mapping[str, str]) -> None:
    """Only a disposable database and a port of its own, both on this PC.

    It only reads, so it comes before anything that connects. The shop's address is no
    setting here: it is stored in that database.
    """
    database = usable_port(settings.get("DB_PORT", ""))
    api = usable_port(settings.get("TASKBOT_API_PORT", ""))
    same = database is not None and database == api
    allowed = {
        "DB_HOST": settings.get("DB_HOST") == LOOPBACK,
        "DB_PORT": database is not None and not same,
        "DB_NAME": bool(TEST_DATABASE.fullmatch(settings.get("DB_NAME", ""))),
        "TASKBOT_API_HOST": settings.get("TASKBOT_API_HOST", LOOPBACK) == LOOPBACK,
        "TASKBOT_API_PORT": api is not None and not same,
    }
    wrong = [name for name, ok in allowed.items() if not ok]
    if wrong:
        raise Refused(
            "This pilot starts only against a disposable test database on this PC. "
            f"Correct in config\\taskbot.env: {', '.join(wrong)}"
        )


def read_settings(home: Home) -> dict[str, str]:
    from dotenv import dotenv_values

    path = home.config / "taskbot.env"
    if not path.is_file():
        raise Refused(f"{path} is missing. INSTRUCTIONS.md shows an example.")
    found = dotenv_values(path, interpolate=False, encoding="utf-8")
    unknown = [name for name in found if not SETTING.fullmatch(name)]
    if unknown:
        # Operators, customer lists and the shop's address belong in the database.
        raise Refused(f"config\\taskbot.env must not contain: {', '.join(unknown)}")
    settings = {name: value for name, value in found.items() if value is not None}
    require_test_target(settings)
    return settings


def environment(
    package: Path, home: Home, settings: Mapping[str, str]
) -> dict[str, str]:
    """A closed environment. Nothing of this PC's Python, dotenv or browsers gets in."""
    windows = os.environ["SYSTEMROOT"]
    return {
        **{name: os.environ[name] for name in SYSTEM_VARIABLES if name in os.environ},
        **settings,
        "PATH": f"{windows}\\System32;{windows}",
        "USERPROFILE": str(home.profile),
        "LOCALAPPDATA": str(home.profile / "Local"),
        "APPDATA": str(home.profile / "Roaming"),
        "TEMP": str(home.profile / "Temp"),
        "TMP": str(home.profile / "Temp"),
        "PGPASSFILE": str(home.config / "pgpass.conf"),
        "PLAYWRIGHT_BROWSERS_PATH": str(package / "browsers"),
        "PYTHON_DOTENV_DISABLED": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
    }


# --- Commands ----------------------------------------------------------------------------


def make_folders(home: Home) -> None:
    profile = [home.profile / name for name in ("Local", "Roaming", "Temp")]
    for folder in (home.config, home.reports, home.logs, *profile):
        folder.mkdir(parents=True, exist_ok=True)


def require_usable(home: Home, package: Path) -> None:
    manifest = read_manifest(package)
    longest = max(map(len, manifest["files"]))
    if len(str(package)) + 1 + longest > LONGEST_PATH:
        raise Refused(f"{home.path} is too long. Choose a shorter folder.")
    require_sound(package, home)


def _choose(home: Home, package: Path) -> None:
    """Make it the active version. The one that was active becomes the previous one."""
    chosen = home.selection()
    if chosen[:1] != [package.name]:
        home.select([package.name, *chosen[:1]])
    print(f"Active: {package.name}")


def require_active(home: Home, package: Path) -> list[str]:
    """The selection, whose first version this package must be. Within `one_command`."""
    chosen = home.selection()
    if chosen[:1] != [package.name]:
        raise Refused(f"{package.name} is not the active version.")
    return chosen


def activate(package: Path) -> int:
    """Make this package the active version. The old one stays, for a rollback."""
    home = home_of(package)
    with one_command(home), not_running(home):
        require_usable(home, package)
        make_folders(home)
        shortcut = home.path / "taskbot.cmd"
        if not shortcut.exists():
            shutil.copyfile(package / "home.cmd", shortcut)
        _choose(home, package)
    return 0


def rollback(package: Path) -> int:
    """Go back from this active version to the one before it."""
    home = home_of(package)
    with one_command(home), not_running(home):
        chosen = require_active(home, package)
        if len(chosen) < 2:
            raise Refused("There is no version to go back to.")
        before = home.versions / chosen[1]
        if not before.is_dir():
            raise Refused(f"{before} is gone.")
        require_usable(home, before)
        _choose(home, before)
    return 0


def _link_reports(package: Path, home: Home) -> None:
    """TaskBot writes reports beside its code, so that folder leads out of the package."""
    link = package / REPORTS_LINK
    if sys.platform == "win32" and not link.is_junction():
        _winapi.CreateJunction(str(home.reports), str(link))


def _launch(
    package: Path, control: Path, variables: dict[str, str], lock: int
) -> subprocess.Popen[bytes]:
    """Start TaskBot's own launcher without a window. It inherits the lock file."""
    if sys.platform != "win32":
        raise Refused("The package runs on Windows only.")
    os.set_handle_inheritable(lock, True)
    with (control / "startup.log").open("wb") as log:
        return subprocess.Popen(
            [
                str(package / "runtime/python.exe"),
                str(package / "app/taskbot_serve.py"),
                "--gui-control",
                str(control),
            ],
            cwd=package / "app",
            env=variables,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            creationflags=subprocess.CREATE_NO_WINDOW,
            startupinfo=subprocess.STARTUPINFO(lpAttributeList={"handle_list": [lock]}),
        )


def is_healthy(port: int) -> bool:
    """Whether the API answers and reaches its database."""
    _never_reserved(port)
    # Windows takes two seconds to say that nobody listens yet, so do not wait for it.
    connection = HTTPConnection(LOOPBACK, port, timeout=0.5)
    try:
        connection.connect()
        connection.sock.settimeout(5)
        connection.request("GET", "/v1/health")
        answer = connection.getresponse()
        return answer.status == 200 and json.loads(answer.read()) == {"status": "ok"}
    except OSError, HTTPException, ValueError:
        return False
    finally:
        connection.close()


def _port_in_use(port: int) -> bool:
    _never_reserved(port)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(1)
        return probe.connect_ex((LOOPBACK, port)) == 0


def start(package: Path) -> int:
    """Check the package, start the backend and wait until it is healthy."""
    home = home_of(package)
    with one_command(home), not_running(home) as lock:
        require_active(home, package)
        settings = read_settings(home)
        port = int(settings["TASKBOT_API_PORT"])
        if _port_in_use(port):
            raise Refused(f"Another program already listens on port {port}.")
        require_sound(package, home)
        make_folders(home)
        _link_reports(package, home)
        control = home.logs / f"{datetime.now():%Y%m%d-%H%M%S}-{os.getpid()}"
        control.mkdir()
        # Before the launch: whoever finds the backend running finds its own record.
        home.record(Run(control.name, package.name, port))
        variables = environment(package, home, settings)
        began = time.monotonic()
        launcher = _launch(package, control, variables, lock)
    while launcher.poll() is None:
        # Asked again after the answer, so that it came while this very run was alive.
        if is_healthy(port) and launcher.poll() is None:
            seconds = time.monotonic() - began
            print(f"Healthy after {seconds:.1f} s: http://{LOOPBACK}:{port}")
            return 0
        if time.monotonic() - began > START_SECONDS:
            (control / "stop").touch()
            print(f"Not healthy in time, stopping. Read {control}", file=sys.stderr)
            return 1
        time.sleep(0.1)
    how = "was stopped" if (control / "stop").exists() else "ended by itself"
    print(f"The backend {how}. Read {control}", file=sys.stderr)
    return 1


def stop(package: Path, *, force: bool = False) -> int:
    """Ask the backend to stop. A customer that is being sold to is finished first.

    Any version of the home may ask, also when the running one is damaged by now.
    """
    home = home_of(package)
    with one_command(home):
        run = running(home)
        if run is None:
            print("TaskBot is not running.")
            return 0
        control = home.logs / run.control
        if force:
            (control / "force").touch()
        (control / "stop").touch()
    # Without the command lock, so that somebody can still ask for a stop by force. A
    # later run changes the record, so this never waits for it or speaks about it.
    deadline = time.monotonic() + STOP_SECONDS
    while not _has_ended(home) and home.last_run() == run:
        if time.monotonic() > deadline:
            if (control / "finished").exists():
                break
            print(
                "TaskBot is still finishing a customer. Run stop again to keep waiting. "
                "stop --force cuts it short, and that sale then needs your review.",
                file=sys.stderr,
            )
            return 1
        time.sleep(0.2)
    try:
        ending = (control / "finished").read_text(encoding="ascii").strip()
    except FileNotFoundError:
        print(f"TaskBot ended without confirming it. Read {control}", file=sys.stderr)
        return 1
    print("Stopped." if ending == "stopped" else "Stopped by force.")
    return 0


def status(package: Path) -> int:
    """Show the chosen versions, and whether the backend runs and is healthy."""
    home = home_of(package)
    with one_command(home):
        names = [*home.selection(), None, None]
        for label, name in zip(("Active", "Previous"), names, strict=False):
            commit = ""
            if name is not None and (home.versions / name).is_dir():
                commit = f" (commit {read_manifest(home.versions / name)['commit']})"
            print(f"{label}: {name or 'none'}{commit}")
        run = running(home)
        if run is None:
            print("Running: no.")
            return 0
        healthy = is_healthy(run.port) and not _has_ended(home)
        print(f"Running: {run.version}. Healthy: {'yes' if healthy else 'no'}.")
        return 0 if healthy else 1


def verify(package: Path) -> int:
    home = home_of(package) if package.parent.name == "versions" else None
    require_sound(package, home)
    print(f"{package.name} is complete and unchanged.")
    return 0


def main(arguments: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="taskbot.cmd", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    simple = {
        "verify": verify,
        "activate": activate,
        "rollback": rollback,
        "start": start,
        "status": status,
    }
    for name, command in simple.items():
        commands.add_parser(name, help=(command.__doc__ or "").partition("\n")[0])
    stopping = commands.add_parser("stop", help=(stop.__doc__ or "").partition("\n")[0])
    stopping.add_argument("--force", action="store_true")
    chosen = parser.parse_args(arguments)
    package = Path(__file__).resolve().parent
    try:
        if chosen.command == "stop":
            return stop(package, force=chosen.force)
        return simple[chosen.command](package)
    except Refused as refusal:
        print(refusal, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
