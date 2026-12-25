"""Install, start, update and roll back two real backend packages in private (issue #28).

    uv run --locked python tests/harness/package_rehearsal.py <new folder> <older ZIP> <newer ZIP>

Both ZIPs come from `scripts/backend_package/build.py`. Every command runs as the owner
types it, on a pretended PC without Python, uv, a checkout or a browser cache. The database
is a private PostgreSQL server that this program makes and deletes, the shop is a dummy on
this PC, and every row is synthetic. Port 55432 must be free. Nothing in the packages is
replaced or patched, and the installed TaskBot is not touched.

Nothing here connects to a port of `RESERVED_PORTS`, not even to see it refused. A command
that is given one runs under `NO_NETWORK`, which ends it before it could make a socket.

The folder keeps `summary.json` with every claim, and the backend's logs.
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, field
from hashlib import file_digest
from http.client import HTTPConnection
from pathlib import Path
from secrets import token_urlsafe
from typing import Any
from uuid import uuid4

from adoption_rehearsal import Evidence, RehearsalFailed, differences, revision
from disposable_cluster import HOST
from isolation import PROJECT, check_dotenv, system_environment
from limited_logins import Trial
from loopback import bind_loopback
from maintenance_acceptance import PORT, STANDING, prepare, served
from process_watch import (
    WINDOWS,
    Watch,
    contain,
    injected,
    members,
    wait_until_gone,
    watching,
)
from shop import DummyShop

from scripts.backend_package.taskbot_package import RESERVED_PORTS

COMMAND_PROMPT = WINDOWS / "System32/cmd.exe"
OPERATOR = "operator_01"
# Two customers that the dummy shop turns away before a sale, each for another reason.
NEEDS_DATA, OUT_OF_STOCK = "3573050101000112", "3573050101000005"
STARTS = 5  # Runs for a median.
SLOW_PAGE = 0.2  # Seconds.
REFUSED, FAILED, GUARDED = 2, 1, 97
# Runs a program of the package, and ends it at once when it asks for a socket or a program.
NO_NETWORK = f"""
import os, runpy, sys
def guard(event, _):
    if event.startswith("socket.") or event in ("subprocess.Popen", "_winapi.CreateProcess"):
        os._exit({GUARDED})
sys.addaudithook(guard)
del sys.argv[0]
runpy.run_path(sys.argv[0], run_name="__main__")
"""


def free_port() -> int:
    """Windows can hand out any port from 1024 on, so also one that this PC really uses."""
    while True:
        with bind_loopback(0) as listener:
            port = int(listener.getsockname()[1])
        if port not in RESERVED_PORTS:
            return port


@dataclass(frozen=True)
class Answer:
    code: int
    text: str
    seconds: float


@dataclass
class Pilot:
    """One home with two versions, and the owner who types commands into it."""

    folder: Path
    older: str
    newer: str
    seen: Evidence
    job: int
    trial: Trial
    shop: DummyShop
    port: int
    postgres: Path
    others: set[Path]  # Software that loads its DLLs into every program of this PC.
    token: str = field(default_factory=lambda: token_urlsafe(32))

    @property
    def home(self) -> Path:
        return self.folder / "home"

    @property
    def trap(self) -> Path:
        return self.folder / "trap"

    def version(self, name: str) -> Path:
        return self.home / "versions" / name

    def stranger(self) -> dict[str, str]:
        """A PC without TaskBot's tools, whose user has set everything that could mislead."""
        nothing = str(self.folder / "stranger")
        trap = str(self.trap)
        return {
            **system_environment(),
            "PATH": f"{WINDOWS / 'System32'};{WINDOWS}",
            "USERPROFILE": nothing,
            "LOCALAPPDATA": nothing,
            "APPDATA": nothing,
            "TEMP": nothing,
            "TMP": nothing,
            "PYTHONPATH": trap,
            "PYTHONHOME": trap,
            "PLAYWRIGHT_BROWSERS_PATH": trap,
            "DB_HOST": "192.0.2.1",  # Reserved for documentation: nobody answers there.
            "DB_NAME": "taskbot",
            "TASKBOT_API_PORT": "1",
        }

    def type(self, *arguments: str, version: str = "") -> Answer:
        """Run `taskbot.cmd` of the home, or of one version, from Command Prompt."""
        program = (self.version(version) if version else self.home) / "taskbot.cmd"
        return self._run(str(COMMAND_PROMPT), "/d", "/c", str(program), *arguments)

    def type_guarded(self, *arguments: str) -> Answer:
        """The same command of the active version, but it cannot connect or start anything."""
        package = self.version(self.selected()[0])
        python, tool = package / "runtime/python.exe", package / "taskbot_package.py"
        return self._run(str(python), "-c", NO_NETWORK, str(tool), *arguments)

    def _run(self, *command: str) -> Answer:
        began = time.monotonic()
        done = subprocess.run(
            command,
            cwd=self.folder,
            env=self.stranger(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            encoding="utf-8",
            errors="replace",
            timeout=300,
            check=False,
        )
        return Answer(
            done.returncode, done.stdout.strip(), round(time.monotonic() - began, 1)
        )

    def expect(self, claim: str, answer: Answer, code: int, words: str = "") -> None:
        self.seen.check(
            claim,
            answer.code == code and words in answer.text,
            exit=answer.code,
            said=answer.text[:300],
            seconds=answer.seconds,
        )

    def selected(self) -> list[str]:
        text = (self.home / "selection.txt").read_text(encoding="ascii")
        return text.split()

    def write_settings(self, **changed: str) -> None:
        trial = self.trial
        settings = {
            "DB_HOST": HOST,
            "DB_PORT": str(trial.bench.cluster.port),
            "DB_NAME": trial.database,
            "DB_USER": trial.login("owner").name,
            "DB_PASSWORD": trial.login("owner").password,
            "DB_API_USER": trial.login("api").name,
            "DB_PREVIEW_USER": trial.login("preview").name,
            "TASKBOT_API_PORT": str(self.port),
            "TASKBOT_API_TOKEN": self.token,
            "TASKBOT_SECRET_KEY": trial.bench.secret_key,
            "TASKBOT_WORKER_POLL_SECONDS": "0.2",
            **changed,
        }
        config = self.home / "config"
        (config / "taskbot.env").write_text(
            "".join(f"{name}={value}\n" for name, value in settings.items()),
            encoding="utf-8",
        )
        (config / "pgpass.conf").write_text(
            "".join(
                f"{HOST}:{PORT}:{trial.database}:{login.name}:{login.password}\n"
                for login in (trial.login("api"), trial.login("preview"))
            ),
            encoding="ascii",
        )

    def ask(
        self, method: str, path: str, body: object = None, **headers: str
    ) -> tuple[int, Any]:
        connection = HTTPConnection(HOST, self.port, timeout=10)
        try:
            connection.request(
                method,
                "/v1" + path,
                None if body is None else json.dumps(body),
                {
                    "Authorization": f"Bearer {self.token}",
                    "Content-Type": "application/json",
                    **{
                        name.replace("_", "-"): value for name, value in headers.items()
                    },
                },
            )
            reply = connection.getresponse()
            text = reply.read()
            return reply.status, json.loads(text) if text else None
        finally:
            connection.close()

    def get(self, path: str) -> Any:
        status, found = self.ask("GET", path)
        if status != 200:
            raise RehearsalFailed(f"GET {path} answered {status}")
        return found

    def last_log(self) -> Path:
        name, _, _ = (self.home / "last-run.txt").read_text(encoding="ascii").split()
        return self.home / "logs" / name

    def kept(self) -> dict[str, str]:
        """The reports and the quota journals, by content."""
        found = {}
        for folder in (self.home / "reports", self.home / "profile/Local/TaskBot"):
            for path in sorted(folder.rglob("*")):
                if path.is_file():
                    with path.open("rb") as stream:
                        digest = file_digest(stream, "sha256").hexdigest()
                    found[path.relative_to(self.home).as_posix()] = digest
        return found


def wait_for[T](look: Callable[[], T | None], what: str, seconds: float = 90) -> T:
    deadline = time.monotonic() + seconds
    while (found := look()) is None:
        if time.monotonic() > deadline:
            raise RehearsalFailed(f"Timed out waiting for {what}")
        time.sleep(0.1)
    return found


# --- Installing ----------------------------------------------------------------------------


def unpack(pilot: Pilot, archive: Path) -> None:
    named, _, name = (
        archive.with_name(archive.name + ".sha256").read_text().partition(" *")
    )
    with archive.open("rb") as stream:
        digest = file_digest(stream, "sha256").hexdigest()
    pilot.seen.check(
        f"{archive.name} has the checksum of its own .sha256 file",
        (digest, archive.name) == (named, name.strip()),
        sha256=digest,
        mebibytes=round(archive.stat().st_size / 1024**2, 1),
    )
    with pilot.seen.timed("extract_with_windows_tar"):
        subprocess.run(
            [
                str(WINDOWS / "System32/tar.exe"),
                "-xf",
                str(archive),
                "-C",
                str(pilot.home / "versions"),
            ],
            env=pilot.stranger(),
            check=True,
        )


def sizes(package: Path) -> dict[str, object]:
    listed = json.loads((package / "package.json").read_text(encoding="utf-8"))["files"]
    folders: dict[str, int] = {}
    for name, (size, _) in listed.items():
        top = name.partition("/")[0] if "/" in name else "tool and instructions"
        folders[top] = folders.get(top, 0) + size
    return {
        "files": len(listed),
        "mebibytes": round(sum(folders.values()) / 1024**2, 1),
        "mebibytes_by_folder": {
            name: round(size / 1024**2, 1) for name, size in sorted(folders.items())
        },
        "longest_path": max(map(len, listed)),
    }


def set_trap(pilot: Pilot) -> None:
    """Modules that tell on themselves when some Python imports them from outside."""
    pilot.trap.mkdir()
    (pilot.folder / "stranger").mkdir()
    for name in ("json", "uvicorn", "sitecustomize", "usercustomize", "taskbot_serve"):
        (pilot.trap / f"{name}.py").write_text(
            f"open(r'{pilot.trap / 'sprung'}', 'a').write('{name} ')\n",
            encoding="utf-8",
        )


def refused_targets(pilot: Pilot) -> None:
    """A wrong target stops the start before it connects to anything or runs anything."""
    reserved = [
        (f"port {written} for the {user}", {name: written})
        for port in sorted(RESERVED_PORTS)
        for written in (str(port), f"0{port}")
        for user, name in (("database", "DB_PORT"), ("API", "TASKBOT_API_PORT"))
    ]
    targets: list[tuple[str, dict[str, str]]] = [
        ("another computer", {"DB_HOST": "192.0.2.1"}),
        ("a name instead of the loopback address", {"DB_HOST": "localhost"}),
        ("a database that is no disposable one", {"DB_NAME": "taskbot"}),
        ("an operator's login", {"EMAIL_1": "operator1@example.invalid"}),
        ("one port for both", {"DB_PORT": str(pilot.port)}),
        *reserved,
    ]
    before = members(pilot.job)
    for target, setting in targets:
        pilot.write_settings(**setting)
        answer = pilot.type_guarded("start")
        pilot.expect(f"start refuses {target}", answer, REFUSED, next(iter(setting)))
    pilot.write_settings()
    pilot.expect(
        "and none asked for a socket: with good settings the guard ends the same start",
        pilot.type_guarded("start"),
        GUARDED,
    )
    pilot.seen.check(
        "no refused start began anything",
        members(pilot.job) == before and not any((pilot.home / "logs").iterdir()),
    )


def refused_records(pilot: Pilot) -> None:
    """While the backend runs, `status` and `stop` do not follow a damaged record of it."""
    record, outside = pilot.home / "last-run.txt", pilot.folder / "outside"
    outside.mkdir()
    good = record.read_text(encoding="ascii")
    control, version, port = good.split()
    answers = {}
    try:
        for damage, lines in {
            **{str(port): (control, version, port) for port in sorted(RESERVED_PORTS)},
            "a folder outside": (str(outside), version, port),
            "a way outside": ("..\\..\\outside", version, port),
        }.items():
            text = "".join(f"{line}\n" for line in lines)
            record.write_text(text, encoding="ascii")
            for command in (("status",), ("stop",), ("stop", "--force")):
                answers[f"{' '.join(command)}: {damage}"] = pilot.type_guarded(*command)
    finally:
        record.write_text(good, encoding="ascii")
    left = [path.name for path in outside.iterdir()]
    asked = {"stop", "force"} & {path.name for path in pilot.last_log().iterdir()}
    pilot.seen.check(
        "status and stop refuse a record with a reserved port or a folder outside",
        all(
            answer.code == REFUSED and "damaged" in answer.text
            for answer in answers.values()
        )
        and not left
        and not asked,
        said=sorted({answer.text for answer in answers.values()}),
        tried=list(answers),
    )
    pilot.expect(
        "and none asked for a socket: the guard ends a status with the good record",
        pilot.type_guarded("status"),
        GUARDED,
    )


# --- The running backend --------------------------------------------------------------------


def seconds_to_health(answer: Answer) -> float:
    found = re.search(r"Healthy after ([0-9.]+) s", answer.text)
    if found is None:
        raise RehearsalFailed(answer.text)
    return float(found[1])


def start(pilot: Pilot, claim: str) -> Answer:
    answer = pilot.type("start")
    pilot.expect(claim, answer, 0, "Healthy after")
    return answer


def stop(pilot: Pilot, known: set[int], claim: str = "") -> None:
    answer = pilot.type("stop")
    left = wait_until_gone(pilot.job, known, 10)
    ending = (pilot.last_log() / "finished").read_text(encoding="ascii").strip()
    pilot.seen.check(
        claim or "stop ends every process of the backend, without force",
        (answer.code, answer.text, left, ending) == (0, "Stopped.", set(), "stopped"),
        said=answer.text,
        processes_left=len(left),
        seconds=answer.seconds,
    )


def check_what_ran(
    pilot: Pilot, watch: Watch, version: str, firefox: bool, typed: str = ""
) -> None:
    """Every program and DLL is the package's or Windows' own. Every address is this PC.

    `typed` is another version whose command was typed meanwhile. Only its Python may run.
    """
    package = pilot.version(version)
    command = pilot.version(typed) / "runtime/python.exe" if typed else None

    def is_in(file: Path, *folders: Path) -> bool:
        return any(
            file.resolve().is_relative_to(folder.resolve()) for folder in folders
        )

    def is_strange(program: Path, file: Path) -> bool:
        own = pilot.version(typed) if program == command else package
        return not is_in(file, WINDOWS, *([own] if is_in(program, own) else []))

    strangers = sorted(
        str(program)
        for program in watch.programs
        if program != command and not is_in(program, WINDOWS, package)
    )
    loaded = {file for program, file in watch.files if is_strange(program, file)}
    foreign = sorted(str(file) for file in loaded if not is_in(file, *pilot.others))
    own = {file for _, file in watch.files if is_in(file, package)}
    names = {program.name for program in watch.programs if is_in(program, package)}
    outside = sorted(
        connection
        for connection in watch.connections
        if connection[1] not in {HOST, "0.0.0.0", "::1", "::"}
    )
    # Windows also gives such numbers to the near end of a connection. That is rare, and
    # then this stops for nothing, which is better than to miss a real one.
    reserved = sorted(end for end in watch.connections if end[2] in RESERVED_PORTS)
    # The control: this watch does see the database, and a page that takes a moment.
    expected = {("python.exe", HOST, PORT)}
    if firefox:
        expected.add(("firefox.exe", HOST, pilot.shop.server_port))
    pilot.seen.check(
        f"only programs of {version} and of Windows ran",
        not strangers and "python.exe" in names and ("firefox.exe" in names) == firefox,
        programs={
            f"{program.name}{' (typed command)' if program == command else ''}": count
            for program, count in watch.programs.items()
        },
        foreign=strangers,
    )
    pilot.seen.check(
        "and each loaded only DLLs of its own version, of Windows and of what loads"
        " itself into every program here",
        not foreign and bool(own),
        package_files=len(own),
        all_files=len({file for _, file in watch.files}),
        foreign=foreign,
        loaded_into_every_program=sorted(map(str, loaded)),
        ended_before_a_look=sorted(watch.unreadable.values()),
    )
    pilot.seen.check(
        f"{version} connected to this PC only, and to no port that it really uses",
        not outside and not reserved and expected <= watch.connections,
        outside=outside,
        reserved=reserved,
        not_seen=sorted(expected - watch.connections),
        programs=sorted({name for name, _, _ in watch.connections}),
        different_remote_ends=len(watch.connections),
        looks=watch.looks,
    )
    pilot.seen.check(
        "nothing that the PC's user had set was used",
        not (pilot.trap / "sprung").exists()
        and not any((pilot.folder / "stranger").iterdir()),
    )


def set_up_shop(pilot: Pilot) -> None:
    """The owner's settings, through the packaged API: the dummy shop and one login."""
    version = pilot.get("/settings")["version"]
    changed, _ = pilot.ask(
        "PATCH",
        "/settings",
        {"url_application": pilot.shop.origin, "headless": True},
        If_Match=f'"{version}"',
    )
    stored, _ = pilot.ask(
        "PUT",
        f"/operators/{OPERATOR}/credentials",
        {"email": "operator1@example.invalid", "pin": "fixture-1"},
    )
    pilot.seen.check(
        "the packaged API stores settings and an encrypted login",
        (changed, stored) == (200, 204),
        statuses=[changed, stored],
    )


def queue(pilot: Pilot, customer: str) -> str:
    """One customer in a new batch, and a run for it."""
    status, batch = pilot.ask(
        "POST",
        f"/operators/{OPERATOR}/batches",
        {"customer_numbers": customer},
        Idempotency_Key=str(uuid4()),
    )
    if status != 201 or batch["counts"]["pending"] != 1:
        raise RehearsalFailed(f"The batch was not taken: {status}")
    status, run = pilot.ask(
        "POST",
        f"/operators/{OPERATOR}/runs",
        {"batch_id": batch["batch_id"]},
        Idempotency_Key=str(uuid4()),
    )
    if status != 202:
        raise RehearsalFailed(f"The run was not queued: {status}")
    return str(run["run_id"])


def finished(pilot: Pilot, run: str) -> dict[str, Any]:
    def look() -> dict[str, Any] | None:
        found: dict[str, Any] = pilot.get(f"/runs/{run}")
        return None if found["status"] in {"queued", "running"} else found

    return wait_for(look, "the run")


def reported(pilot: Pilot, run: dict[str, Any]) -> list[str]:
    (items,) = (pilot.home / "reports").rglob(
        f"{run['report_run_id']}/operators/{OPERATOR}/items.jsonl"
    )
    lines = items.read_text(encoding="utf-8").splitlines()
    return [json.loads(line)["status"] for line in lines]


def unchanged(pilot: Pilot, version: str, when: str) -> None:
    answer = pilot.type("verify", version=version)
    pilot.expect(f"no file of the package changed {when}", answer, 0, "is complete and")


# --- The story -------------------------------------------------------------------------------


def first_version(pilot: Pilot) -> dict[str, Any]:
    older, known = pilot.older, members(pilot.job)
    pilot.expect(
        "the older package is complete", pilot.type("verify", version=older), 0
    )
    pilot.expect(
        "activate makes it the active version", pilot.type("activate", version=older), 0
    )
    pilot.expect("start needs settings", pilot.type("start"), REFUSED, "is missing")
    refused_targets(pilot)

    pilot.write_settings(DB_PORT=str(free_port()))
    answer = pilot.type("start")
    pilot.expect("without its database the backend is not healthy", answer, FAILED)
    left = wait_until_gone(pilot.job, known, 30)
    pilot.seen.check("and a failed start leaves no process behind", not left)

    pilot.write_settings()
    with watching(pilot.job, pilot.postgres) as watch:
        first = start(pilot, "the older version starts and passes the health check")
        pilot.seen.facts["first_start_seconds_to_health"] = seconds_to_health(first)
        denied = HTTPConnection(HOST, pilot.port, timeout=10)
        denied.request("GET", "/v1/settings")
        pilot.seen.check(
            "the API asks for its token", denied.getresponse().status == 401
        )
        denied.close()
        again = pilot.type("start")
        pilot.expect("a second start is refused", again, REFUSED, "is running")
        refused_records(pilot)
        set_up_shop(pilot)
        # The shop answers in a millisecond or two, too fast for the watch to be sure.
        pilot.shop.on_lookup = lambda _: time.sleep(SLOW_PAGE)
        run = finished(pilot, queue(pilot, NEEDS_DATA))
        pilot.shop.on_lookup = None
        pilot.seen.check(
            "the packaged worker and Firefox finish a run at the dummy shop",
            reported(pilot, run) == ["skipped_need updated customer data"]
            and [event[1] for event in pilot.shop.events]
            == ["login", "lookup", "close"],
            status=run["status"],
            shop=[event[1] for event in pilot.shop.events],
        )
    check_what_ran(pilot, watch, older, firefox=True)
    stop(pilot, known)
    unchanged(pilot, older, "by a start, a run and a stop")
    return run


@contextmanager
def damaged(package: Path, how: str) -> Iterator[None]:
    code, library = package / "app/api_server.py", package / "site-packages/cv2/cv2.pyd"
    planted, aside = package / "app/json.py", package.with_name("aside")
    original = code.read_bytes()
    try:
        if how == "one changed byte":
            code.write_bytes(original[:-1] + b" ")
        elif how == "a missing file":
            library.rename(aside)
        else:
            planted.write_text("raise SystemExit", encoding="utf-8")
        yield
    finally:
        code.write_bytes(original)
        planted.unlink(missing_ok=True)
        if aside.exists():
            aside.rename(library)


def is_locked(path: Path) -> bool:
    try:
        path.open("rb").close()
    except PermissionError:
        return True
    return False


def activate_among_others(pilot: Pilot) -> None:
    """Type every other command while the update is being checked and chosen.

    An earlier run is on record, stopped. Nobody may take the busy `activate` for it.
    """
    older, newer = pilot.older, pilot.newer
    lock, control = pilot.home / "command.lock", pilot.last_log()

    def traces() -> dict[str, int]:
        return {path.name: path.stat().st_mtime_ns for path in control.iterdir()}

    before, logs = traces(), len(list((pilot.home / "logs").iterdir()))
    with ThreadPoolExecutor(5) as typing:
        updating = typing.submit(pilot.type, "activate", version=newer)
        wait_for(lambda: is_locked(lock) or None, "activate")
        others = {
            command: typing.submit(pilot.type, command, version=older)
            for command in ("stop", "status", "rollback")
        }
        starts = []
        while not updating.done():
            starts.append(pilot.type("start", version=older))
        refused = {command: answer.result() for command, answer in others.items()}
    pilot.expect("the update is activated", updating.result(), 0, newer)
    pilot.seen.check(
        "stop, status and rollback are refused while a version is being activated",
        all(
            answer.code == REFUSED and "Another command is at work" in answer.text
            for answer in refused.values()
        ),
        said={command: answer.text for command, answer in refused.items()},
    )
    pilot.seen.check(
        "and they left the record of the run before alone", traces() == before
    )
    starts.append(pilot.type("start", version=older))
    pilot.seen.check(
        "the older version never starts, before or after it is replaced",
        all(answer.code == REFUSED for answer in starts)
        and f"{older} is not the active version" in starts[-1].text
        and len(list((pilot.home / "logs").iterdir())) == logs,
        attempts=len(starts),
        said=sorted({answer.text for answer in starts}),
    )


def update(pilot: Pilot, earlier: dict[str, Any]) -> dict[str, Any]:
    older, newer, known = pilot.older, pilot.newer, members(pilot.job)
    for how in ("one changed byte", "a missing file", "an added file"):
        with damaged(pilot.version(newer), how):
            answer = pilot.type("activate", version=newer)
        pilot.expect(f"activate refuses a package with {how}", answer, REFUSED)
    pilot.seen.check("and the older version stays", pilot.selected() == [older])
    activate_among_others(pilot)
    pilot.seen.check(
        "the older version is kept as the previous one",
        pilot.selected() == [newer, older],
    )
    answer = pilot.type("status")
    pilot.expect("status does not call the old run running", answer, 0, "Running: no.")

    arrived, leave = threading.Event(), threading.Event()

    def hold(_: str) -> None:
        arrived.set()
        leave.wait(120)

    with watching(pilot.job, pilot.postgres) as watch:
        start(pilot, "the newer version starts and passes the health check")
        answer, words = pilot.type("status"), f"Running: {newer}. Healthy: yes."
        pilot.expect("status names the version that runs", answer, 0, words)
        pilot.seen.check(
            "it shows the run of the older version",
            pilot.get(f"/runs/{earlier['run_id']}") == earlier,
        )
        pilot.shop.on_lookup = hold
        run_id = queue(pilot, OUT_OF_STOCK)
        if not arrived.wait(60):
            raise RehearsalFailed("The run never reached the shop")
        for command, version in (("activate", older), ("rollback", "")):
            answer = pilot.type(command, version=version)
            pilot.expect(
                f"{command} is refused during a run", answer, REFUSED, "is running"
            )
        answers: list[Answer] = []
        asked = threading.Thread(target=lambda: answers.append(pilot.type("stop")))
        asked.start()
        wait_for(
            lambda: (pilot.last_log() / "stop").exists() or None, "the stop request"
        )
        waiting = pilot.type("rollback")
        pilot.expect(
            "and also while the stop waits for the customer",
            waiting,
            REFUSED,
            "is running",
        )
        leave.set()
        asked.join(120)
        pilot.shop.on_lookup = None
    pilot.seen.check(
        "stop lets the customer finish and leaves no process behind",
        [(answer.code, answer.text) for answer in answers] == [(0, "Stopped.")]
        and not wait_until_gone(pilot.job, known, 10),
    )
    check_what_ran(pilot, watch, newer, firefox=True, typed=older)
    unchanged(pilot, newer, "by a run that was stopped")
    ((status, report),) = pilot.trial.sql(
        "SELECT status, report_run_id FROM taskbot_app.run WHERE run_id = %s", run_id
    )
    run = {"run_id": run_id, "status": status, "report_run_id": report}
    pilot.seen.check(
        "the stopped run is finished, not left for review",
        status not in {"queued", "running", "needs_review"}
        and reported(pilot, run) == ["skipped_out_of_stock"],
        status=status,
    )
    return run


def go_back(pilot: Pilot, runs: list[dict[str, Any]]) -> None:
    older, newer, known = pilot.older, pilot.newer, members(pilot.job)
    rows, files = pilot.trial.contents(), pilot.kept()
    pilot.expect("rollback works in one command", pilot.type("rollback"), 0, older)
    pilot.seen.check("both versions are kept", pilot.selected() == [older, newer])
    with watching(pilot.job, pilot.postgres) as watch:
        start(pilot, "the older version is healthy again")
        shown = [pilot.get(f"/runs/{run['run_id']}")["status"] for run in runs]
    check_what_ran(pilot, watch, older, firefox=False)
    pilot.seen.check(
        "it shows the runs of both versions", shown == [run["status"] for run in runs]
    )
    stop(pilot, known)
    pilot.seen.check(
        "going back changed no row, no report and no quota journal",
        (changed := differences(rows, pilot.trial.contents())) == {}
        and pilot.kept() == files,
        changed_rows=changed,
        tables=len(rows),
        files=len(files),
    )
    unchanged(pilot, older, "by going back")


def broken_version(pilot: Pilot) -> None:
    """The active version cannot even run a command, and the older one still can."""
    older, newer, known = pilot.older, pilot.newer, members(pilot.job)
    with ThreadPoolExecutor(2) as typing:
        both = list(typing.map(pilot.type, ("rollback", "rollback")))
    pilot.seen.check(
        "two rollbacks at the same moment change the version once",
        sorted(answer.code for answer in both) == [0, REFUSED]
        and pilot.selected() == [newer, older],
        said=[answer.text for answer in both],
    )
    library = pilot.version(newer) / "runtime/python314.dll"
    library.rename(library.with_suffix(".gone"))
    try:
        answer = pilot.type("rollback")
        pilot.seen.check(
            "a version without its Python cannot run a command",
            answer.code != 0 and pilot.selected() == [newer, older],
            exit=answer.code,
        )
        answer = pilot.type("activate", version=older)
        pilot.expect("the older version makes itself active", answer, 0, older)
        start(pilot, "and it is healthy")
        stop(pilot, known)
    finally:
        library.with_suffix(".gone").rename(library)


def measure(pilot: Pilot) -> None:
    """Warm starts of the newer version. The first start on a new PC is slower."""
    known = members(pilot.job)
    pilot.expect("the newer version is active", pilot.type("rollback"), 0, pilot.newer)
    for _ in range(STARTS):
        answer = pilot.type("start")
        seconds = pilot.seen.seconds
        seconds.setdefault("start_command", []).append(answer.seconds)
        seconds.setdefault("start_to_health", []).append(seconds_to_health(answer))
        ended = pilot.type("stop")
        seconds.setdefault("stop_command", []).append(ended.seconds)
        seconds.setdefault("verify_command", []).append(pilot.type("verify").seconds)
    pilot.seen.check("the timed starts left nothing", members(pilot.job) == known)


def remove_older(pilot: Pilot) -> None:
    """Delete a version as INSTRUCTIONS.md says. Its link to the reports must not matter."""
    kept, folder = pilot.kept(), pilot.version(pilot.older)
    linked = (folder / "app/reports").is_junction()
    subprocess.run(
        [str(COMMAND_PROMPT), "/d", "/c", "rmdir", "/s", "/q", str(folder)], check=True
    )
    pilot.seen.check(
        "deleting an old version keeps every report",
        linked and not folder.exists() and pilot.kept() == kept and bool(kept),
        files=len(kept),
    )


def compare_native(pilot: Pilot) -> None:
    """The same probe with the package's Python and with the checkout's."""
    probe = Path(__file__).with_name("package_probe.py")
    package = pilot.version(pilot.newer)
    outside = {
        **pilot.stranger(),
        "PLAYWRIGHT_BROWSERS_PATH": str(package / "browsers"),
    }
    inside = {**outside, "PYTHONPATH": str(PROJECT)}
    del inside["PYTHONHOME"]
    answers = []
    for python, variables in (
        (package / "runtime/python.exe", outside),
        (Path(sys.executable), inside),
    ):
        done = subprocess.run(
            [str(python), "-B", str(probe), str(STARTS)],
            cwd=pilot.folder,
            env=variables,
            capture_output=True,
            encoding="utf-8",
            timeout=300,
            check=False,
        )
        if done.returncode:
            raise RehearsalFailed(done.stderr[-1500:])
        answers.append(json.loads(done.stdout))
    packaged, checkout = answers
    roots = [Path(entry).is_relative_to(package) for entry in packaged["path"]]
    pilot.seen.check(
        "the packaged Python imports from the package only",
        all(roots)
        and all(Path(file).is_relative_to(package) for file in packaged["sources"]),
        python=packaged["python"],
    )
    same = ("python", "versions", "opencv", "libpq", "secret", "puzzles")
    pilot.seen.check(
        "native libraries and puzzle answers equal the checkout's",
        all(packaged[name] == checkout[name] for name in same)
        and len(set(packaged["puzzles"])) == len(packaged["puzzles"]),
        puzzles=len(packaged["puzzles"]),
        versions=packaged["versions"],
    )
    browser = packaged["firefox"]
    pilot.seen.check(
        "Playwright starts the packaged Firefox",
        Path(browser["path"]).is_relative_to(package / "browsers"),
        version=browser["version"],
    )
    pilot.seen.facts["first_firefox_seconds"] = browser["seconds"][0]
    pilot.seen.seconds["firefox_ready"] = browser["seconds"]
    pilot.seen.seconds["firefox_ready_from_checkout"] = checkout["firefox"]["seconds"]


def rehearse(pilot: Pilot, older: Path, newer: Path) -> None:
    (pilot.home / "versions").mkdir(parents=True)
    set_trap(pilot)
    for archive in (older, newer):
        unpack(pilot, archive)
    pilot.seen.facts["package"] = sizes(pilot.version(pilot.newer))
    first = first_version(pilot)
    second = update(pilot, first)
    go_back(pilot, [first, second])
    broken_version(pilot)
    measure(pilot)
    remove_older(pilot)
    compare_native(pilot)


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("folder", type=Path, help="a new folder for the evidence")
    parser.add_argument("older", type=Path, help="the ZIP of the version before")
    parser.add_argument("newer", type=Path, help="the ZIP of the version to test")
    parser.add_argument(
        "--postgres",
        type=Path,
        default=Path(os.environ.get("PROGRAMFILES", "C:/Program Files"))
        / "PostgreSQL/18/bin",
    )
    chosen = parser.parse_args()
    check_dotenv(PROJECT)
    folder = chosen.folder.resolve()
    folder.mkdir(parents=True)
    names = [
        path.name.removesuffix("-win-amd64.zip")
        for path in (chosen.older, chosen.newer)
    ]
    job, seen = contain(), Evidence()
    seen.facts.update(older=names[0], newer=names[1], **revision())
    passed = False
    try:
        (folder / "bench").mkdir()
        with (
            DummyShop(
                free_port(), customers={"close": NEEDS_DATA, "stock": OUT_OF_STOCK}
            ) as shop,
            served(folder / "bench", chosen.postgres) as bench,
        ):
            serving = threading.Thread(target=shop.serve_forever, daemon=True)
            serving.start()
            _, template = prepare(bench)
            rights = {name: STANDING for name in ("api", "preview")}
            with bench.trial(template, rights) as trial:
                pilot = Pilot(
                    folder,
                    names[0],
                    names[1],
                    seen,
                    job,
                    trial,
                    shop,
                    free_port(),
                    chosen.postgres.resolve(),
                    injected(),
                )
                try:
                    rehearse(pilot, chosen.older.resolve(), chosen.newer.resolve())
                finally:
                    shop.shutdown()
        passed = True
    finally:
        summary = {**seen.summary(), "finished": passed}
        (folder / "summary.json").write_text(
            json.dumps(summary, indent=2, default=str), encoding="utf-8"
        )
        for name in ("trap", "stranger", "bench"):
            shutil.rmtree(folder / name, ignore_errors=True)
    print(f"{len(seen.claims)} claims hold. Evidence: {folder / 'summary.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
