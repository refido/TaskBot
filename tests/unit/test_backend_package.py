"""The tool inside a backend package, and the program that builds the package (issue #28).

`tests/harness/package_rehearsal.py` runs real packages. Here a package is a few small
files, so that each refusal can be tried on its own.
"""

import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import tomllib
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from functools import partial
from pathlib import Path
from threading import Thread, Timer
from typing import NoReturn
from urllib.parse import urlsplit
from zipfile import ZipFile

import playwright
import pytest

from scripts.backend_package import build
from scripts.backend_package import taskbot_package as tool

ROOT = Path(__file__).resolve().parents[2]
OLDER, NEWER, THIRD = (f"1.0.0-{digit * 12}" for digit in "abc")
EARLIER, NOW, NEXT = (f"20261225-09000{second}-4321" for second in range(3))
GOOD = {
    "DB_HOST": "127.0.0.1",
    "DB_PORT": "55432",
    "DB_NAME": "taskbot_quota_test_cafe0000",
    "TASKBOT_API_PORT": "10901",
}
# The ports that this PC really uses, also as TaskBot itself would still read them.
RESERVED = ("5432", "05432", "005432", "8765", "08765", "008765")
in_checkout, port_in_use = tool.in_checkout, tool._port_in_use


@pytest.fixture(autouse=True)
def _a_folder_of_its_own(monkeypatch: pytest.MonkeyPatch) -> None:
    """pytest may be told to keep its folders inside the checkout."""
    monkeypatch.setattr(tool, "in_checkout", lambda _: False)
    monkeypatch.setattr(tool, "PATIENCE_SECONDS", 0.2)


@pytest.fixture
def make(tmp_path: Path) -> Callable[[str], Path]:
    def package(name: str) -> Path:
        folder = tmp_path / "home/versions" / name
        for file in ("app/api_server.py", "runtime/python.exe", "home.cmd"):
            (folder / file).parent.mkdir(parents=True, exist_ok=True)
            (folder / file).write_text(f"{file} of {name}", encoding="utf-8")
        build.write_manifest(folder, {"commit": name})
        return folder

    return package


@pytest.fixture
def package(make: Callable[[str], Path]) -> Path:
    return make(OLDER)


@pytest.fixture
def home(package: Path) -> tool.Home:
    return tool.home_of(package)


@pytest.fixture
def ready(package: Path, home: tool.Home, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An active package with settings, whose launcher must not run."""

    def launch(*_: object) -> NoReturn:
        raise AssertionError("The backend was started")

    monkeypatch.setattr(tool, "_launch", launch)
    monkeypatch.setattr(tool, "_port_in_use", lambda _: False)
    tool.activate(package)
    write_settings(home)
    return package


@pytest.fixture
def untouched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Callable[[], AbstractContextManager[None]]:
    """Within it nobody may make a socket or start a program, nor leave or change a file."""

    def files() -> dict[Path, tuple[int, bytes]]:
        return {
            path: (path.stat().st_mtime_ns, path.read_bytes())
            for path in tmp_path.rglob("*")
            if path.is_file() and path.suffix != ".lock"
        } | {path: (0, b"") for path in tmp_path.rglob("*") if path.is_dir()}

    @contextmanager
    def watch() -> Iterator[None]:
        tried: list[str] = []

        def never(what: str) -> Callable[..., NoReturn]:
            def refuse(*_: object, **__: object) -> NoReturn:
                tried.append(what)
                raise AssertionError(f"This needed a {what}")

            return refuse

        before = files()
        with monkeypatch.context() as patch:
            patch.setattr(socket, "socket", never("socket"))
            patch.setattr(subprocess, "Popen", never("program"))
            patch.setattr(tool, "_port_in_use", port_in_use)
            yield
        assert not tried
        assert files() == before

    return watch


def free_port() -> int:
    """Windows can hand out any port from 1024 on, so also one that this PC really uses."""
    while True:
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = int(listener.getsockname()[1])
        if port not in tool.RESERVED_PORTS:
            return port


def write_settings(home: tool.Home, **changed: str) -> None:
    text = "".join(f"{name}={value}\n" for name, value in {**GOOD, **changed}.items())
    (home.config / "taskbot.env").write_text(text, encoding="utf-8")


# --- The files of a package ----------------------------------------------------------------


def test_a_package_as_it_was_built_has_no_problems(package: Path) -> None:
    assert tool.problems(package) == []


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        (lambda file: file.write_bytes(b"x" * file.stat().st_size), "changed"),
        (lambda file: file.write_bytes(file.read_bytes() + b" "), "changed"),
        (lambda file: file.unlink(), "missing"),
        (lambda file: file.with_name("json.py").touch(), "added"),
    ],
)
def test_verify_names_every_difference(
    package: Path, change: Callable[[Path], object], problem: str
) -> None:
    change(package / "app/api_server.py")

    name = "json.py" if problem == "added" else "api_server.py"
    assert tool.problems(package) == [f"{problem}: app/{name}"]


@pytest.mark.parametrize(
    ("name", "content", "problems"),
    [
        ("browsers/firefox-1/DEPENDENCIES_VALIDATED", "", 0),
        ("browsers/firefox-1/DEPENDENCIES_VALIDATED", "x", 1),
        ("browsers/firefox-1/deeper/DEPENDENCIES_VALIDATED", "", 1),
        ("app/DEPENDENCIES_VALIDATED", "", 1),
    ],
)
def test_only_playwrights_empty_marker_may_be_added(
    package: Path, name: str, content: str, problems: int
) -> None:
    (package / name).parent.mkdir(parents=True, exist_ok=True)
    (package / name).write_text(content, encoding="utf-8")

    assert len(tool.problems(package)) == problems


def test_only_the_link_to_this_homes_reports_is_allowed(
    package: Path, home: tool.Home, tmp_path: Path
) -> None:
    tool.make_folders(home)
    tool._link_reports(package, home)
    assert tool.problems(package, home) == []
    assert tool.problems(package) == ["link: app/reports"]

    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (package / "app/reports").rmdir()
    subprocess.run(
        ["cmd.exe", "/d", "/c", "mklink", "/J", package / "app/reports", elsewhere],
        check=True,
        stdout=subprocess.DEVNULL,
    )
    assert tool.problems(package, home) == ["link: app/reports"]


@pytest.mark.parametrize(
    "text", ["", "[]", '{"format": 1}', '{"format": 2, "id": "x"}']
)
def test_a_damaged_manifest_is_refused(package: Path, text: str) -> None:
    (package / "package.json").write_text(text, encoding="utf-8")

    with pytest.raises(tool.Refused, match="damaged|another package"):
        tool.problems(package)


def test_a_package_under_another_name_is_refused(package: Path) -> None:
    renamed = package.rename(package.with_name(NEWER))

    with pytest.raises(tool.Refused, match="another package"):
        tool.problems(renamed)


# --- The home ------------------------------------------------------------------------------


def test_the_home_is_no_loose_folder_checkout_or_installed_taskbot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(tool.Refused, match="named versions"):
        tool.home_of(tmp_path / OLDER)

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    with pytest.raises(tool.Refused, match="installed TaskBot"):
        tool.home_of(tmp_path / "TaskBot/versions" / OLDER)

    monkeypatch.setattr(tool, "in_checkout", in_checkout)
    with pytest.raises(tool.Refused, match="Git checkout"):
        tool.home_of(ROOT / "output/versions" / OLDER)


def test_activate_chooses_the_package_and_keeps_the_one_before(
    package: Path, home: tool.Home, make: Callable[[str], Path]
) -> None:
    tool.activate(package)
    assert home.selection() == [OLDER]
    assert (
        (home.path / "taskbot.cmd").read_text(encoding="utf-8").startswith("home.cmd")
    )
    assert all(path.is_dir() for path in (home.config, home.reports, home.logs))

    tool.activate(make(NEWER))
    tool.activate(home.versions / NEWER)
    assert home.selection() == [NEWER, OLDER]

    tool.activate(make(THIRD))
    assert home.selection() == [THIRD, NEWER]


def test_activate_refuses_a_damaged_package_and_keeps_the_choice(
    package: Path, home: tool.Home, make: Callable[[str], Path]
) -> None:
    tool.activate(package)
    newer = make(NEWER)
    (newer / "app/api_server.py").unlink()

    with pytest.raises(tool.Refused, match="missing: app/api_server.py"):
        tool.activate(newer)

    assert home.selection() == [OLDER]


def test_a_refused_package_leaves_nothing_in_a_new_home(
    package: Path, home: tool.Home
) -> None:
    (package / "app/json.py").touch()

    with pytest.raises(tool.Refused, match="added"):
        tool.activate(package)

    names = {path.name for path in home.path.iterdir()}
    assert names == {"versions", "command.lock", "run.lock"}


def test_activate_refuses_a_folder_that_windows_programs_cannot_reach(
    package: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tool, "LONGEST_PATH", len(str(package)) + 10)

    with pytest.raises(tool.Refused, match="too long"):
        tool.activate(package)


@pytest.mark.parametrize("text", [f"{OLDER}\n{NEWER}\n{THIRD}", "..\\..\\other"])
def test_a_damaged_selection_is_refused(home: tool.Home, text: str) -> None:
    (home.path / "selection.txt").write_text(text, encoding="ascii")

    with pytest.raises(tool.Refused, match="damaged"):
        home.selection()


def test_rollback_goes_back_from_the_active_version_only(
    package: Path, home: tool.Home, make: Callable[[str], Path]
) -> None:
    tool.activate(package)
    with pytest.raises(tool.Refused, match="no version to go back to"):
        tool.rollback(package)
    newer = make(NEWER)
    tool.activate(newer)
    with pytest.raises(tool.Refused, match=f"{OLDER} is not the active version"):
        tool.rollback(package)

    assert tool.rollback(newer) == 0
    assert home.selection() == [OLDER, NEWER]
    assert tool.rollback(package) == 0
    assert home.selection() == [NEWER, OLDER]


def test_rollback_refuses_a_damaged_or_missing_older_version(
    package: Path, home: tool.Home, make: Callable[[str], Path]
) -> None:
    tool.activate(package)
    newer = make(NEWER)
    tool.activate(newer)
    (package / "app/json.py").touch()
    with pytest.raises(tool.Refused, match="added: app/json.py"):
        tool.rollback(newer)
    shutil.rmtree(package)
    with pytest.raises(tool.Refused, match="is gone"):
        tool.rollback(newer)

    assert home.selection() == [NEWER, OLDER]


# --- Commands that meet each other -----------------------------------------------------------


@pytest.fixture
def just_before(
    home: tool.Home, monkeypatch: pytest.MonkeyPatch
) -> Callable[[Callable[[], None]], None]:
    """Let another command finish in the last moment before the next one gets its lock."""
    open_alone = tool._open_alone

    def arrange(change: Callable[[], None]) -> None:
        def late(path: Path, patience: float) -> int | None:
            monkeypatch.setattr(tool, "_open_alone", open_alone)
            change()
            return open_alone(path, patience)

        monkeypatch.setattr(tool, "_open_alone", late)

    return arrange


@pytest.fixture
def held(home: tool.Home) -> Iterator[Callable[[tool.Run], Callable[[], None]]]:
    """A backend that runs: its record and its lock. Call the answer to end it."""
    import _winapi

    handles: list[int] = []

    def hold(run: tool.Run) -> Callable[[], None]:
        (home.logs / run.control).mkdir(parents=True)
        home.record(run)
        handle = tool._open_alone(home.path / "run.lock", 0)
        assert handle is not None
        handles.append(handle)
        return lambda: _winapi.CloseHandle(handles.pop())

    yield hold
    for handle in handles:
        _winapi.CloseHandle(handle)


def earlier_run(home: tool.Home) -> Path:
    """What a run that was stopped long ago has left."""
    control = home.logs / EARLIER
    control.mkdir(parents=True)
    (control / "finished").write_text("stopped", encoding="ascii")
    home.record(tool.Run(EARLIER, OLDER, 10901))
    return control


def test_start_refuses_a_version_that_was_replaced_in_the_last_moment(
    ready: Path, home: tool.Home, just_before: Callable[[Callable[[], None]], None]
) -> None:
    just_before(lambda: home.select([NEWER, OLDER]))

    with pytest.raises(tool.Refused, match=f"{OLDER} is not the active version"):
        tool.start(ready)


def test_rollback_uses_the_pair_that_is_true_once_it_has_the_lock(
    package: Path,
    home: tool.Home,
    make: Callable[[str], Path],
    just_before: Callable[[Callable[[], None]], None],
) -> None:
    newer = make(NEWER)
    make(THIRD)
    home.select([NEWER, OLDER])
    just_before(lambda: home.select([THIRD, NEWER]))
    with pytest.raises(tool.Refused, match=f"{NEWER} is not the active version"):
        tool.rollback(newer)
    assert home.selection() == [THIRD, NEWER]

    home.select([NEWER, OLDER])
    just_before(lambda: home.select([NEWER, THIRD]))
    assert tool.rollback(newer) == 0
    assert home.selection() == [THIRD, NEWER]


def test_every_command_is_refused_while_another_one_is_at_work(
    ready: Path, home: tool.Home, make: Callable[[str], Path]
) -> None:
    """Also `stop` and `status`: they must not take that command for a running backend."""
    newer, control = make(NEWER), earlier_run(home)

    with tool.one_command(home):
        for command, version in (
            (tool.activate, newer),
            (tool.rollback, ready),
            (tool.start, ready),
            (tool.stop, ready),
            (tool.status, ready),
        ):
            with pytest.raises(tool.Refused, match="Another command is at work"):
                command(version)

    assert home.selection() == [OLDER]
    assert [path.name for path in control.iterdir()] == ["finished"]


def test_an_earlier_run_is_not_called_running(
    ready: Path, home: tool.Home, capsys: pytest.CaptureFixture[str]
) -> None:
    control = earlier_run(home)

    assert tool.stop(ready) == 0
    assert tool.status(ready) == 0

    said = capsys.readouterr().out
    assert "TaskBot is not running." in said and said.endswith("Running: no.\n")
    assert "Stopped" not in said
    assert [path.name for path in control.iterdir()] == ["finished"]


def test_nothing_changes_the_version_while_the_backend_runs(
    ready: Path,
    home: tool.Home,
    make: Callable[[str], Path],
    held: Callable[[tool.Run], Callable[[], None]],
) -> None:
    newer = make(NEWER)
    end = held(tool.Run(NOW, OLDER, 10901))
    for command, version in (
        (tool.activate, newer),
        (tool.rollback, ready),
        (tool.start, ready),
    ):
        with pytest.raises(tool.Refused, match="TaskBot is running"):
            command(version)
    assert home.selection() == [OLDER]

    end()
    assert tool.activate(newer) == 0


def test_stop_speaks_only_about_the_run_that_it_asked(
    ready: Path,
    home: tool.Home,
    held: Callable[[tool.Run], Callable[[], None]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """That run ends, and somebody starts the next one before `stop` looks again."""
    end = held(tool.Run(NOW, OLDER, 10901))

    def go_on() -> None:
        # A start needs the command lock, so it can only come after the request.
        while not (home.logs / NOW / "stop").exists():
            time.sleep(0.01)
        with tool.one_command(home):
            (home.logs / NOW / "finished").write_text("stopped", encoding="ascii")
            end()
            held(tool.Run(NEXT, OLDER, 10901))

    following = Thread(target=go_on)
    following.start()
    assert tool.stop(ready) == 0
    following.join()

    assert capsys.readouterr().out.endswith("Stopped.\n")
    assert (home.logs / NOW / "stop").exists()
    assert not any((home.logs / NEXT).iterdir())
    assert not tool._has_ended(home)


def test_every_version_can_stop_the_one_that_runs(
    ready: Path,
    home: tool.Home,
    make: Callable[[str], Path],
    held: Callable[[tool.Run], Callable[[], None]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The way out when the running version is damaged and cannot run a command."""
    held(tool.Run(NOW, OLDER, 10901))
    monkeypatch.setattr(tool, "STOP_SECONDS", 0)

    tool.stop(make(NEWER), force=True)

    assert {path.name for path in (home.logs / NOW).iterdir()} == {"stop", "force"}


def test_an_answer_that_came_as_the_run_ended_is_not_healthy(
    ready: Path,
    home: tool.Home,
    held: Callable[[tool.Run], Callable[[], None]],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    end = held(tool.Run(NOW, OLDER, 10901))
    asked: list[int] = []

    def answer(port: int) -> bool:
        asked.append(port)
        return True

    monkeypatch.setattr(tool, "is_healthy", answer)
    assert tool.status(ready) == 0
    assert capsys.readouterr().out.endswith(f"Running: {OLDER}. Healthy: yes.\n")
    assert asked == [10901]

    def answer_and_end(_: int) -> bool:
        end()
        return True

    monkeypatch.setattr(tool, "is_healthy", answer_and_end)
    assert tool.status(ready) == 1
    assert capsys.readouterr().out.endswith("Healthy: no.\n")


def test_a_running_backend_without_its_record_is_a_refusal(
    ready: Path, home: tool.Home, held: Callable[[tool.Run], Callable[[], None]]
) -> None:
    held(tool.Run(NOW, OLDER, 10901))
    (home.path / "last-run.txt").write_text("damaged", encoding="ascii")

    for command in (tool.stop, tool.status):
        with pytest.raises(tool.Refused, match="missing or damaged"):
            command(ready)


@pytest.mark.parametrize(
    ("control", "version", "port"),
    [
        *((NOW, OLDER, port) for port in (*RESERVED, "80", "70000", "x", "10_901")),
        *(
            (control, OLDER, "10901")
            for control in (
                "../../../elsewhere",
                "..\\..\\..\\elsewhere",
                "{elsewhere}",
                "..",
                ".",
                "earlier",
                f"{NOW}/../../../../elsewhere",
                f"{NOW}:stream",
                NEXT,  # A good name, but there is no such folder.
            )
        ),
        (NOW, "../elsewhere", "10901"),
        (NOW, "", "10901"),
    ],
)
def test_a_damaged_record_is_never_followed(
    ready: Path,
    home: tool.Home,
    held: Callable[[tool.Run], Callable[[], None]],
    untouched: Callable[[], AbstractContextManager[None]],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    control: str,
    version: str,
    port: str,
) -> None:
    """`stop` would write into that folder, and `status` would ask that port."""
    monkeypatch.setattr(tool, "STOP_SECONDS", 0)  # A `stop` that follows it ends too.
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (home.logs / "earlier").mkdir()
    held(tool.Run(NOW, OLDER, 10901))
    text = f"{control.format(elsewhere=elsewhere)}\n{version}\n{port}\n"
    (home.path / "last-run.txt").write_text(text, encoding="ascii")

    for command in (tool.stop, partial(tool.stop, force=True), tool.status):
        with untouched(), pytest.raises(tool.Refused, match="missing or damaged"):
            command(ready)


def test_a_record_is_not_followed_through_a_link(
    ready: Path,
    home: tool.Home,
    held: Callable[[tool.Run], Callable[[], None]],
    untouched: Callable[[], AbstractContextManager[None]],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    import _winapi

    monkeypatch.setattr(tool, "STOP_SECONDS", 0)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    held(tool.Run(NOW, OLDER, 10901))
    (home.logs / NOW).rmdir()
    _winapi.CreateJunction(str(elsewhere), str(home.logs / NOW))

    for command in (tool.stop, tool.status):
        with untouched(), pytest.raises(tool.Refused, match="missing or damaged"):
            command(ready)
    assert not any(elsewhere.iterdir())


def test_a_file_that_somebody_reads_right_now_is_replaced_a_moment_later(
    home: tool.Home, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tool, "PATIENCE_SECONDS", 5)
    for control in (NOW, NEXT):
        (home.logs / control).mkdir(parents=True)
    home.record(tool.Run(NOW, OLDER, 10901))
    reader = (home.path / "last-run.txt").open(encoding="ascii")
    Timer(0.2, reader.close).start()

    home.record(tool.Run(NEXT, NEWER, 10902))

    assert home.last_run() == tool.Run(NEXT, NEWER, 10902)


# --- Settings ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("DB_HOST", ""),
        ("DB_HOST", "localhost"),
        ("DB_HOST", "127.0.0.1,192.0.2.1"),
        ("DB_HOST", "192.0.2.1"),
        ("DB_PORT", ""),
        ("DB_PORT", "55432,5432"),
        ("DB_PORT", "80000"),
        ("DB_PORT", "055432"),
        ("DB_NAME", "taskbot"),
        ("DB_NAME", "taskbot_quota_test_"),
        ("DB_NAME", "taskbot_quota_test_cafe0000 host=192.0.2.1"),
        ("TASKBOT_API_HOST", "0.0.0.0"),
        ("TASKBOT_API_PORT", ""),
        ("TASKBOT_API_PORT", "80"),
        ("TASKBOT_API_PORT", "010901"),
    ],
)
def test_only_a_disposable_target_on_this_pc_is_accepted(name: str, value: str) -> None:
    tool.require_test_target(GOOD)

    with pytest.raises(tool.Refused, match=f": {name}$"):
        tool.require_test_target({**GOOD, name: value})


@pytest.mark.parametrize("name", ["DB_PORT", "TASKBOT_API_PORT"])
@pytest.mark.parametrize(
    "value",
    [*RESERVED, "+5432", "5_432", " 8765", "8765\n", "\uff18\uff17\uff16\uff15"],
)
def test_neither_port_may_be_one_that_this_pc_really_uses(
    untouched: Callable[[], AbstractContextManager[None]], name: str, value: str
) -> None:
    """Each of the two is refused for the database and for the API, however it is written."""
    with untouched(), pytest.raises(tool.Refused, match=f": {name}$"):
        tool.require_test_target({**GOOD, name: value})


@pytest.mark.parametrize(
    ("database", "api"),
    [("55432", "55432"), ("10901", "10901"), ("5432", "8765"), ("8765", "5432")]
    + [("5432", "5432"), ("8765", "8765"), ("055432", "55432"), ("10901", "010901")],
)
def test_the_two_ports_are_never_the_same(
    untouched: Callable[[], AbstractContextManager[None]], database: str, api: str
) -> None:
    with untouched(), pytest.raises(tool.Refused, match="PORT"):
        tool.require_test_target({**GOOD, "DB_PORT": database, "TASKBOT_API_PORT": api})


@pytest.mark.parametrize(
    "wrong",
    [
        {"DB_HOST": "192.0.2.1"},
        {"DB_NAME": "taskbot"},
        {"DB_PORT": "10901"},
        {"TASKBOT_API_PORT": "55432"},
        *({"DB_PORT": port} for port in RESERVED),
        *({"TASKBOT_API_PORT": port} for port in RESERVED),
    ],
    ids=str,
)
def test_start_refuses_a_wrong_target_before_it_connects_or_changes_anything(
    ready: Path,
    home: tool.Home,
    untouched: Callable[[], AbstractContextManager[None]],
    wrong: dict[str, str],
) -> None:
    write_settings(home, **wrong)

    with untouched(), pytest.raises(tool.Refused, match="disposable test database"):
        tool.start(ready)


@pytest.mark.parametrize("port", sorted(tool.RESERVED_PORTS))
def test_whatever_was_checked_before_no_socket_is_made_for_a_reserved_port(
    untouched: Callable[[], AbstractContextManager[None]], port: int
) -> None:
    for ask in (tool.is_healthy, port_in_use):
        with untouched(), pytest.raises(tool.Refused, match=f"Port {port} is not"):
            ask(port)


def test_the_guard_of_these_tests_sees_a_socket(
    ready: Path, untouched: Callable[[], AbstractContextManager[None]]
) -> None:
    """With good settings the same start does reach its first socket."""
    with pytest.raises(AssertionError, match="needed a socket"), untouched():
        tool.start(ready)


@pytest.mark.parametrize(
    "name", ["EMAIL_1", "PGHOST", "PGSERVICE", "PYTHONPATH", "PATH", "db_host"]
)
def test_settings_take_no_other_names(ready: Path, home: tool.Home, name: str) -> None:
    write_settings(home, **{name: "x"})

    with pytest.raises(tool.Refused, match=f"must not contain: {name}$"):
        tool.start(ready)


def test_settings_are_taken_literally(ready: Path, home: tool.Home) -> None:
    write_settings(home, DB_PASSWORD="'${SYSTEMROOT}#$x'")

    assert tool.read_settings(home)["DB_PASSWORD"] == "${SYSTEMROOT}#$x"


def test_the_backend_gets_nothing_that_this_pcs_user_has_set(
    package: Path, home: tool.Home, monkeypatch: pytest.MonkeyPatch
) -> None:
    hostile = (
        "PYTHONPATH",
        "PYTHONHOME",
        "PGHOST",
        "DB_HOST",
        "PLAYWRIGHT_BROWSERS_PATH",
    )
    for name in (*hostile, "LOCALAPPDATA", "USERPROFILE", "PATH", "HTTPS_PROXY"):
        monkeypatch.setenv(name, "D:\\elsewhere")

    found = tool.environment(package, home, GOOD)

    assert "D:\\elsewhere" not in "".join(found.values())
    assert found["DB_HOST"] == "127.0.0.1"
    assert (
        found["PATH"].lower().endswith("\\system32;" + os.environ["SYSTEMROOT"].lower())
    )
    for name in ("USERPROFILE", "LOCALAPPDATA", "APPDATA", "TEMP", "TMP", "PGPASSFILE"):
        assert Path(found[name]).is_relative_to(home.path)
    assert Path(found["PLAYWRIGHT_BROWSERS_PATH"]).is_relative_to(package)


# --- Start and stop ------------------------------------------------------------------------


def test_start_refuses_before_anything_runs(
    ready: Path,
    home: tool.Home,
    make: Callable[[str], Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pytest.raises(tool.Refused, match="not the active version"):
        tool.start(make(NEWER))
    (home.config / "taskbot.env").unlink()
    with pytest.raises(tool.Refused, match="is missing"):
        tool.start(ready)
    write_settings(home)
    (ready / "app/json.py").touch()
    with pytest.raises(tool.Refused, match="added: app/json.py"):
        tool.start(ready)
    monkeypatch.setattr(tool, "_port_in_use", lambda _: True)
    with pytest.raises(tool.Refused, match="already listens on port 10901"):
        tool.start(ready)

    assert not any(home.logs.iterdir())


def pretend(program: str) -> Callable[..., subprocess.Popen[bytes]]:
    """A launcher that runs this program instead of TaskBot. It holds the lock file."""

    def launch(
        _: Path, control: Path, variables: dict[str, str], lock: int
    ) -> subprocess.Popen[bytes]:
        os.set_handle_inheritable(lock, True)
        return subprocess.Popen(
            [sys.executable, "-I", "-c", program, str(control)],
            env=variables,
            startupinfo=subprocess.STARTUPINFO(lpAttributeList={"handle_list": [lock]}),
        )

    return launch


UNTIL_STOPPED = """
import pathlib, sys, time
control = pathlib.Path(sys.argv[1])
while not (control / "stop").exists():
    time.sleep(0.01)
(control / "finished").write_text("forced" if (control / "force").exists() else "stopped")
"""


@pytest.mark.parametrize(
    ("force", "said"), [(False, "Stopped."), (True, "Stopped by force.")]
)
def test_stop_waits_for_the_backend_that_start_left_running(
    ready: Path,
    home: tool.Home,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    force: bool,
    said: str,
) -> None:
    monkeypatch.setattr(tool, "_launch", pretend(UNTIL_STOPPED))
    monkeypatch.setattr(tool, "is_healthy", lambda _: True)
    assert tool.start(ready) == 0
    try:
        assert not tool._has_ended(home)
        assert home.last_run().version == OLDER
        with pytest.raises(tool.Refused, match="is running"):
            tool.start(ready)
    finally:
        assert tool.stop(ready, force=force) == 0

    assert capsys.readouterr().out.endswith(f"{said}\n")
    assert tool._has_ended(home)
    assert tool.stop(ready) == 0
    assert capsys.readouterr().out == "TaskBot is not running.\n"


def test_start_reports_a_backend_that_ends_by_itself(
    ready: Path, home: tool.Home, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tool, "is_healthy", lambda _: False)
    monkeypatch.setattr(tool, "_launch", pretend("raise SystemExit(3)"))

    assert tool.start(ready) == 1
    assert tool._has_ended(home)


def test_the_record_names_the_run_before_its_backend_exists(
    ready: Path, home: tool.Home, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Else a `start` that is killed right after the launch leaves an earlier run's record."""
    earlier_run(home)

    def launch(package: Path, control: Path, *_: object) -> None:
        run = home.last_run()
        assert (run.control, run.version) == (control.name, package.name)
        raise KeyboardInterrupt

    monkeypatch.setattr(tool, "_launch", launch)
    with pytest.raises(KeyboardInterrupt):
        tool.start(ready)


def test_start_does_not_take_an_answer_for_its_run_that_has_just_ended(
    ready: Path, home: tool.Home, monkeypatch: pytest.MonkeyPatch
) -> None:
    def answer_and_end(_: int) -> bool:
        (home.logs / home.last_run().control / "stop").touch()
        while not tool._has_ended(home):
            time.sleep(0.02)
        time.sleep(0.2)
        return True

    monkeypatch.setattr(tool, "is_healthy", answer_and_end)
    monkeypatch.setattr(tool, "_launch", pretend(UNTIL_STOPPED))

    assert tool.start(ready) == 1


def test_start_stops_a_backend_that_never_gets_healthy(
    ready: Path, home: tool.Home, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tool, "is_healthy", lambda _: False)
    monkeypatch.setattr(tool, "START_SECONDS", 0.2)
    monkeypatch.setattr(tool, "_launch", pretend(UNTIL_STOPPED))
    assert tool.start(ready) == 1

    deadline = time.monotonic() + 10
    while not tool._has_ended(home) and time.monotonic() < deadline:
        time.sleep(0.05)
    left_running = not tool._has_ended(home)
    tool.stop(ready)  # Only in case it was.
    assert not left_running


def test_stop_does_not_claim_an_end_that_it_did_not_see(
    ready: Path,
    home: tool.Home,
    held: Callable[[tool.Run], Callable[[], None]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    end = held(tool.Run(NOW, OLDER, 10901))
    control = home.logs / NOW
    monkeypatch.setattr(tool, "STOP_SECONDS", 0.3)
    assert tool.stop(ready) == 1
    assert (control / "stop").exists() and not (control / "force").exists()

    (control / "finished").write_text("stopped", encoding="ascii")
    assert tool.stop(ready) == 0  # Only the launcher itself has not gone yet.
    (control / "finished").unlink()

    monkeypatch.setattr(tool, "STOP_SECONDS", 30)
    Timer(0.4, end).start()
    assert tool.stop(ready) == 1  # It ended, but did not write `finished`.


def test_a_refusal_is_one_message_and_exit_code_2(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert tool.main(["activate"]) == 2  # This file lies in the checkout.
    out, err = capsys.readouterr()
    assert (out, "named versions" in err, "Traceback" in err) == ("", True, False)


@pytest.mark.parametrize(
    ("status", "body", "healthy"),
    [
        (200, b'{"status": "ok"}', True),
        (200, b'{"status": "ok", "more": 1}', False),
        (200, b"<html>", False),
        (503, b'{"status": "ok"}', False),
    ],
)
def test_healthy_is_only_taskbots_own_answer(
    status: int, body: bytes, healthy: bool
) -> None:
    from http.server import BaseHTTPRequestHandler, HTTPServer

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(status)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_: object) -> None: ...

    with HTTPServer(("127.0.0.1", free_port()), Handler) as server:
        answering = Thread(target=server.handle_request)
        answering.start()
        assert tool.is_healthy(server.server_port) is healthy
        answering.join()


def test_a_port_without_a_listener_is_not_healthy_and_costs_no_time() -> None:
    with socket.socket() as unused:  # Bound, so nobody else gets it, but not listening.
        unused.bind(("127.0.0.1", free_port()))
        began = time.monotonic()
        assert not tool.is_healthy(unused.getsockname()[1])
    assert time.monotonic() - began < 1.5


# --- Building ------------------------------------------------------------------------------


@pytest.fixture
def pins() -> Iterator[dict[str, dict[str, str]]]:
    yield build.pinned_inputs()


def test_every_input_is_pinned_to_its_makers_server(
    pins: dict[str, dict[str, str]],
) -> None:
    hosts = {urlsplit(pin["url"]).hostname for pin in pins.values()}
    assert hosts == {"www.python.org", "cdn.playwright.dev"}
    assert all(pin["url"].startswith("https://") for pin in pins.values())
    assert all(re.fullmatch(r"[0-9a-f]{64}", pin["sha256"]) for pin in pins.values())


def test_the_pinned_browser_is_the_one_that_the_locked_playwright_starts(
    pins: dict[str, dict[str, str]],
) -> None:
    """A new Playwright in uv.lock needs new pins in inputs.json."""
    driver = Path(playwright.__file__).parent / "driver/package/browsers.json"
    listed = json.loads(driver.read_text(encoding="utf-8"))["browsers"]
    revisions = {entry["name"]: entry["revision"] for entry in listed}

    for name in ("firefox", "ffmpeg", "winldd"):
        assert pins[name]["version"] == revisions[name]
        assert pins[name]["folder"] == f"browsers/{name}-{revisions[name]}"


def test_the_pinned_python_is_the_projects(pins: dict[str, dict[str, str]]) -> None:
    project = (ROOT / ".python-version").read_text(encoding="utf-8").strip()
    assert pins["python"]["version"].rpartition(".")[0] == project
    digits = project.replace(".", "")
    assert build.SEARCH_PATH.startswith(f"python{digits}.zip\n")
    assert "import site" not in build.SEARCH_PATH


def test_a_missing_or_other_archive_is_refused(
    tmp_path: Path, pins: dict[str, dict[str, str]]
) -> None:
    pin = pins["winldd"]
    archive = build.archive_of(tmp_path, pin)
    with pytest.raises(build.Refused, match="Run fetch first"):
        build.require_pinned(archive, pin)

    archive.write_bytes(b"another archive")
    with pytest.raises(build.Refused, match="pinned SHA-256"):
        build.require_pinned(archive, pin)


def test_a_package_never_holds_uncommitted_work(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        build, "git", lambda *_: b" M scripts/backend_package/build.py\n"
    )

    with pytest.raises(build.Refused, match="uncommitted"):
        build.package(tmp_path, tmp_path / "output", "HEAD")

    assert not (tmp_path / "output").exists()


def test_the_application_is_files_of_git_without_dotenv_or_migrations(
    tmp_path: Path,
) -> None:
    build.unpack_commit(build.commit_of("HEAD"), build.APPLICATION, tmp_path)

    names = {path.relative_to(tmp_path).as_posix() for path in tmp_path.rglob("*")}
    assert {"api_server.py", "api_worker.py", "taskbot_serve.py", "main.py"} <= names
    assert not [name for name in names if ".env" in name or "migrations" in name]


def test_the_package_has_every_module_that_the_application_imports(
    tmp_path: Path,
) -> None:
    """A new import from another folder needs a line in APPLICATION."""
    build.unpack_commit(build.commit_of("HEAD"), build.APPLICATION, tmp_path)

    missing = subprocess.run(
        [sys.executable, "-B", "-c", build.FIND_MISSING, "."],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()

    assert set(missing) == build.UNIX_ONLY


def test_a_package_that_lacks_an_import_is_not_built(
    package: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def answer(printed: str) -> Callable[..., object]:
        return lambda *_, **__: subprocess.CompletedProcess([], 0, stdout=printed)

    monkeypatch.setattr(subprocess, "run", answer("fcntl pwd\n"))
    build.require_complete(package)

    monkeypatch.setattr(subprocess, "run", answer("absent.part fcntl pwd\n"))
    with pytest.raises(build.Refused, match=r"lacks: absent\.part$"):
        build.require_complete(package)


def test_an_import_that_the_package_cannot_serve_is_found(tmp_path: Path) -> None:
    """Also inside a function: a start would not notice it."""
    app = tmp_path / "app"
    app.mkdir()
    (app / "here.py").write_text(
        "import json\ndef later():\n    from absent.part import x\n    import fcntl\n",
        encoding="utf-8",
    )

    found = subprocess.run(
        [sys.executable, "-B", "-c", build.FIND_MISSING, str(app)],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()

    assert found == ["absent.part", "fcntl"]


def test_the_same_files_give_the_same_zip(package: Path, tmp_path: Path) -> None:
    moment = (2026, 12, 25, 1, 2, 4, 0, 0, 0)
    first, second = tmp_path / "first.zip", tmp_path / "second.zip"
    build.pack(package, first, time.struct_time(moment))
    for path in package.rglob("*"):
        os.utime(path, (1_000_000_000, 1_000_000_000))
    build.pack(package, second, time.struct_time(moment))

    assert first.read_bytes() == second.read_bytes()
    with ZipFile(first) as archive:
        assert archive.namelist() == [
            f"{OLDER}/{name}"
            for name in (
                "app/api_server.py",
                "home.cmd",
                "package.json",
                "runtime/python.exe",
            )
        ]


def test_the_manifest_lists_every_forward_migration() -> None:
    listed = build.migrations_of(build.commit_of("HEAD"))

    present = {path.name for path in (ROOT / "db_query/migrations").glob("*.sql")}
    assert set(listed) == {name for name in present if not name.endswith(".undo.sql")}


def test_the_tool_runs_without_anything_but_dotenv() -> None:
    """It must still work when the packages of the application do not load."""
    code = "import sys, runpy; runpy.run_path(sys.argv[1], run_name='tool')"
    done = subprocess.run(
        [sys.executable, "-I", "-S", "-c", code, str(Path(tool.__file__))],
        capture_output=True,
        text=True,
        check=False,
    )
    assert (done.returncode, done.stderr) == (0, "")


def test_instructions_name_only_commands_and_settings_that_exist() -> None:
    text = (build.HERE / "INSTRUCTIONS.md").read_text(encoding="utf-8")
    commands = set(re.findall(r"taskbot\.cmd ([a-z]+)", text))
    assert commands <= {"verify", "activate", "rollback", "start", "status", "stop"}
    assert {"activate", "rollback", "start", "stop"} <= commands
    names = re.findall(r"^ +([A-Z_0-9]+)=", text, re.MULTILINE)
    assert set(GOOD) <= set(names)
    assert all(tool.SETTING.fullmatch(name) for name in names)


def test_the_project_version_makes_a_valid_package_name() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    name = f"{project['project']['version']}-{build.commit_of('HEAD')[:12]}"
    assert tool.PACKAGE_ID.fullmatch(name)
