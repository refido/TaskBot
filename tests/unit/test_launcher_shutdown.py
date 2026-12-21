"""The launcher ends everything it started, and lets a live sale finish first (F744)."""

from __future__ import annotations

import os
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest

import taskbot_serve

# Waits for the stop file, then works a moment longer, like a sale that is finished first.
_OBEDIENT = """
import sys, time
from pathlib import Path
from types import SimpleNamespace
me, stop = Path(__file__), Path(sys.argv[2])
me.with_suffix('.ready').touch()
while not stop.exists():
    time.sleep(0.02)
time.sleep(0.5)
me.with_suffix('.done').touch()
"""
# Never looks at the stop file; its own child holds a port.
_STUBBORN = """
import subprocess, sys, time
from pathlib import Path
from types import SimpleNamespace
me = Path(__file__)
subprocess.Popen([sys.executable, str(me.with_name('grandchild.py'))])
while not me.with_name('grandchild.ready').exists():
    time.sleep(0.02)
me.with_suffix('.ready').touch()
time.sleep(60)
"""
_GRANDCHILD = """
import socket, time
from pathlib import Path
from types import SimpleNamespace
me = Path(__file__)
server = socket.create_server(('127.0.0.1', 0))
me.with_suffix('.port').write_text(str(server.getsockname()[1]))
me.with_suffix('.ready').touch()
time.sleep(60)
"""


class Launch:
    """A copy of the launcher's folder with synthetic programs."""

    def __init__(self, root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.root = root
        self.control = root / "control"
        self.control.mkdir()
        monkeypatch.setattr(taskbot_serve, "ROOT", root)
        monkeypatch.setattr(taskbot_serve, "_control_directory", lambda: self.control)
        self.programs(_OBEDIENT, _OBEDIENT)

    def programs(self, server: str, worker: str) -> None:
        for name, code in (
            ("api_server", server),
            ("api_worker", worker),
            ("grandchild", _GRANDCHILD),
        ):
            (self.root / f"{name}.py").write_text(code, encoding="utf-8")

    def has(self, name: str) -> bool:
        return (self.root / name).exists()

    def ready(self) -> bool:
        return self.has("api_server.ready") and self.has("api_worker.ready")

    def grandchild_alive(self) -> bool:
        port = int((self.root / "grandchild.port").read_text())
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=1):
                return True
        except OSError:
            return False


@pytest.fixture
def launch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Launch:
    return Launch(tmp_path, monkeypatch)


@pytest.fixture
def bystander() -> Iterator[subprocess.Popen[bytes]]:
    """An unrelated Python process that no cleanup may touch."""
    with subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(120)"]
    ) as process:
        yield process
        process.kill()


def _during_wait(
    monkeypatch: pytest.MonkeyPatch,
    condition: Callable[[], bool],
    act: Callable[[], None],
) -> None:
    """Run `act` once, inside the launcher's own wait, when `condition` first holds."""
    sleep = time.sleep
    waiting = [True]

    def step(seconds: float) -> None:
        sleep(min(seconds, 0.05))
        if waiting and condition():
            waiting.clear()
            act()

    monkeypatch.setattr(taskbot_serve.time, "sleep", step)


def test_failed_second_start_still_stops_the_first(
    launch: Launch, monkeypatch: pytest.MonkeyPatch
) -> None:
    start = taskbot_serve.ProcessGroup.start

    def fail_worker(group, command, **options):
        if command[1].endswith("api_worker.py"):
            deadline = time.monotonic() + 10
            while not launch.has("api_server.ready"):
                assert time.monotonic() < deadline
                time.sleep(0.02)
            raise OSError("synthetic start failure")
        return start(group, command, **options)

    monkeypatch.setattr(taskbot_serve.ProcessGroup, "start", fail_worker)
    with pytest.raises(OSError, match="synthetic start failure"):
        taskbot_serve.main()
    assert launch.has("api_server.done")
    assert (launch.control / "finished").exists()


def test_repeated_ctrl_c_lets_the_worker_finish(
    launch: Launch, monkeypatch: pytest.MonkeyPatch
) -> None:
    def interrupt_twice() -> None:
        signal.raise_signal(signal.SIGINT)
        signal.raise_signal(signal.SIGINT)

    before = signal.getsignal(signal.SIGINT)
    _during_wait(monkeypatch, launch.ready, interrupt_twice)
    assert taskbot_serve.main() == 0
    assert launch.has("api_server.done")
    assert launch.has("api_worker.done")
    assert signal.getsignal(signal.SIGINT) is before


def test_server_failure_lets_the_worker_finish_and_keeps_its_code(
    launch: Launch, capfd: pytest.CaptureFixture[str]
) -> None:
    waits_then_fails = """
import sys, time
from pathlib import Path
from types import SimpleNamespace
while not Path(__file__).with_name('api_worker.ready').exists():
    time.sleep(0.02)
sys.exit(3)
"""
    launch.programs(waits_then_fails, _OBEDIENT)
    assert taskbot_serve.main() == 3
    assert launch.has("api_worker.done")
    assert "api_server.py stopped with exit code 3" in capfd.readouterr().out


def test_executor_left_by_a_dead_supervisor_is_asked_to_stop_too(
    launch: Launch,
) -> None:
    # The worker dies while its own child still sells. The child sees the stop file.
    dies = """
import subprocess, sys, time
from pathlib import Path
from types import SimpleNamespace
executor = Path(__file__).with_name('executor.py')
subprocess.Popen([sys.executable, str(executor), *sys.argv[1:]])
while not executor.with_suffix('.ready').exists():
    time.sleep(0.02)
sys.exit(4)
"""
    launch.programs(_OBEDIENT, dies)
    (launch.root / "executor.py").write_text(_OBEDIENT, encoding="utf-8")
    assert taskbot_serve.main() == 4
    assert launch.has("executor.done")


def test_limit_ends_the_whole_tree_and_nothing_else(
    launch: Launch,
    monkeypatch: pytest.MonkeyPatch,
    bystander: subprocess.Popen[bytes],
) -> None:
    launch.programs(_OBEDIENT, _STUBBORN)
    # The force and its check now fit inside the limit: 1.5 s are left to the programs.
    monkeypatch.setattr(taskbot_serve, "STOP_LIMIT_SECONDS", 2.5)
    monkeypatch.setattr(taskbot_serve, "KILL_LIMIT_SECONDS", 1.0)
    _during_wait(monkeypatch, launch.ready, lambda: signal.raise_signal(signal.SIGINT))
    assert taskbot_serve.main() == 1
    assert launch.has("api_server.done")
    assert not launch.grandchild_alive()
    assert bystander.poll() is None
    assert (launch.control / "finished").exists()


def test_unwritable_stop_file_cannot_skip_the_cleanup(
    launch: Launch,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(taskbot_serve, "STOP_LIMIT_SECONDS", 1.0)
    touch = taskbot_serve._touch
    monkeypatch.setattr(
        taskbot_serve, "_touch", lambda path: path.name != "stop" and touch(path)
    )
    _during_wait(monkeypatch, launch.ready, lambda: signal.raise_signal(signal.SIGINT))
    assert taskbot_serve.main() == 1
    assert capfd.readouterr().err.count("Could not write the stop file") == 1
    assert (launch.control / "finished").exists()


def test_failed_kill_is_reported_and_never_called_finished(
    launch: Launch, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(_group) -> None:
        raise OSError("synthetic refusal")

    monkeypatch.setattr(taskbot_serve, "STOP_LIMIT_SECONDS", 0.0)
    monkeypatch.setattr(taskbot_serve.ProcessGroup, "kill", refuse)
    _during_wait(monkeypatch, launch.ready, lambda: signal.raise_signal(signal.SIGINT))
    with pytest.raises(RuntimeError, match="still running"):
        taskbot_serve.main()
    assert (launch.control / "force-failed").exists()
    assert not (launch.control / "finished").exists()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Job Object")
def test_nothing_starts_without_a_private_job(
    launch: Launch, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(_group) -> None:
        raise OSError("synthetic job failure")

    monkeypatch.setattr(taskbot_serve.ProcessGroup, "_create_job", refuse)
    with pytest.raises(OSError, match="synthetic job failure"):
        taskbot_serve.main()
    assert (launch.control / "job-unavailable").exists()
    assert not (launch.control / "job-ready").exists()
    assert not launch.has("api_server.ready")


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Job Object")
def test_killed_launcher_takes_its_processes_along(
    launch: Launch, bystander: subprocess.Popen[bytes]
) -> None:
    launch.programs(_OBEDIENT, _STUBBORN)
    shutil.copyfile(Path(taskbot_serve.__file__), launch.root / "taskbot_serve.py")
    with subprocess.Popen(
        [
            sys.executable,
            str(launch.root / "taskbot_serve.py"),
            "--gui-control",
            str(launch.control),
        ],
        cwd=launch.root,
        env={**os.environ, "PYTHON_DOTENV_DISABLED": "1"},
    ) as launcher:
        deadline = time.monotonic() + 15
        while not launch.ready():
            assert launcher.poll() is None and time.monotonic() < deadline
            time.sleep(0.05)
        assert launch.grandchild_alive()
        launcher.kill()
        launcher.wait(timeout=10)
    deadline = time.monotonic() + 10
    while launch.grandchild_alive():
        assert time.monotonic() < deadline, (
            "The started processes outlived the launcher"
        )
        time.sleep(0.05)
    assert bystander.poll() is None
    assert not (launch.control / "finished").exists()


def test_ctrl_c_during_the_first_start_never_starts_the_worker(
    launch: Launch, monkeypatch: pytest.MonkeyPatch
) -> None:
    start = taskbot_serve.ProcessGroup.start

    def interrupted_start(group, command, **options):
        process = start(group, command, **options)
        signal.raise_signal(signal.SIGINT)
        return process

    monkeypatch.setattr(taskbot_serve.ProcessGroup, "start", interrupted_start)
    assert taskbot_serve.main() == 0
    assert launch.has("api_server.done")
    assert not launch.has("api_worker.ready")


# Stops for good between creating the suspended child and giving it its own job.
_HANGS_BEFORE_JOB = """
import subprocess, sys, time
import taskbot_serve
taskbot_serve._contain_launcher()
def hang(*_):
    print(group.processes[-1].pid, flush=True)
    time.sleep(120)
group = taskbot_serve.ProcessGroup()
group._kernel = type("Kernel", (), {"AssignProcessToJobObject": staticmethod(hang)})()
group.start([sys.executable, "-c", "import time; time.sleep(120)"])
"""


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Job Object")
def test_launcher_killed_while_creating_a_child_leaves_no_orphan() -> None:
    import ctypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = ctypes.c_void_p
    kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint]
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    with subprocess.Popen(
        [sys.executable, "-c", _HANGS_BEFORE_JOB],
        cwd=Path(taskbot_serve.__file__).parent,
        stdout=subprocess.PIPE,
        text=True,
    ) as launcher:
        assert launcher.stdout is not None
        child = kernel.OpenProcess(0x100000, False, int(launcher.stdout.readline()))
        assert child
        try:
            assert kernel.WaitForSingleObject(child, 300) == 0x102  # Still there.
            launcher.kill()
            assert kernel.WaitForSingleObject(child, 10_000) == 0
        finally:
            launcher.kill()
            kernel.CloseHandle(child)


# --- W15: the GUI's departure, the outer limit and the end proof (F746) -----------


def _short_limits(monkeypatch: pytest.MonkeyPatch) -> float:
    """2.5 s outer limit, 1 s of it for the force: 1.5 s left to the programs."""
    monkeypatch.setattr(taskbot_serve, "STOP_LIMIT_SECONDS", 2.5)
    monkeypatch.setattr(taskbot_serve, "KILL_LIMIT_SECONDS", 1.0)
    return 1.5


_REAL_SLEEP = time.sleep  # `_during_wait` shortens `time.sleep` for the whole module.
# What a real clock adds to an exact deadline: Windows returning from a sleep, a thread
# noticing a closed pipe. The deadlines themselves are proven exactly on a fake clock
# (`_Clock`, below); the 2.5 s tests only show the real program keeps them.
_OS_SLACK = 0.25


def _slowest_force(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make every force and its check take all the time they may use, up to `until`."""
    kill = taskbot_serve._kill_verified

    def slow(group: taskbot_serve.ProcessGroup, until: float) -> bool:
        ended = kill(group, until)
        _REAL_SLEEP(max(0.0, until - time.monotonic()))
        return ended

    monkeypatch.setattr(taskbot_serve, "_kill_verified", slow)


def _finished(launch: Launch) -> str | None:
    path = launch.control / "finished"
    return path.read_text(encoding="ascii") if path.exists() else None


def _wait_for(condition: Callable[[], bool], seconds: float = 15) -> None:
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline
        time.sleep(0.02)


@pytest.mark.parametrize("worker", ["obedient", "stubborn"])
def test_finished_says_whether_the_stop_was_forced(
    launch: Launch, monkeypatch: pytest.MonkeyPatch, worker: str
) -> None:
    if worker == "stubborn":
        launch.programs(_OBEDIENT, _STUBBORN)
        _short_limits(monkeypatch)
    _during_wait(monkeypatch, launch.ready, lambda: signal.raise_signal(signal.SIGINT))
    assert taskbot_serve.main() == (0 if worker == "obedient" else 1)
    assert _finished(launch) == ("stopped\n" if worker == "obedient" else "forced\n")


def test_console_stop_with_force_and_check_ends_within_the_outer_limit(
    launch: Launch, monkeypatch: pytest.MonkeyPatch
) -> None:
    launch.programs(_OBEDIENT, _STUBBORN)
    budget = _short_limits(monkeypatch)
    _slowest_force(monkeypatch)
    asked: list[float] = []

    def interrupt() -> None:
        asked.append(time.monotonic())
        signal.raise_signal(signal.SIGINT)

    _during_wait(monkeypatch, launch.ready, interrupt)
    assert taskbot_serve.main() == 1
    took = time.monotonic() - asked[0]
    # The programs get their share; the slowest force and check end within the rest.
    assert budget - 0.1 <= took <= taskbot_serve.STOP_LIMIT_SECONDS + _OS_SLACK, took
    assert not launch.grandchild_alive()


class _Gui:
    """The pipe a GUI holds open while it runs; closing it is the GUI's end."""

    def __init__(self) -> None:
        self.read, self.write = os.pipe()

    def leave(self) -> None:
        if self.write != -1:
            os.close(self.write)
            self.write = -1

    def close(self) -> None:
        self.leave()
        os.close(self.read)


@pytest.fixture
def gui() -> Iterator[_Gui]:
    pipe = _Gui()
    yield pipe
    pipe.close()


def _in_background(launch: Launch, action: Callable[[], None]) -> Callable[[], None]:
    """Run the owner's side; the returned call waits for it and re-raises its failure.

    If the owner's side fails, or the launcher has not finished 20 s after it, the
    helper forces the launcher, so that a broken launcher fails the test instead of
    hanging it.
    """
    errors: list[BaseException] = []

    def run() -> None:
        try:
            action()
            _wait_for(lambda: (launch.control / "finished").exists(), 20)
        except BaseException as exc:  # noqa: BLE001 - reported by the test thread.
            errors.append(exc)
            launch.control.mkdir(parents=True, exist_ok=True)
            (launch.control / "stop").touch()
            (launch.control / "force").touch()

    thread = threading.Thread(target=run, daemon=True)
    thread.start()

    def join() -> None:
        thread.join(40)
        assert not thread.is_alive()
        if errors:
            raise errors[0]

    return join


@pytest.mark.parametrize("link", ["gui_present", "no_pipe"])
def test_gui_launcher_waits_for_the_owner_while_nobody_left(
    launch: Launch,
    monkeypatch: pytest.MonkeyPatch,
    gui: _Gui,
    tmp_path: Path,
    link: str,
) -> None:
    launch.programs(_OBEDIENT, _STUBBORN)
    budget = _short_limits(monkeypatch)
    alive_after_budget: list[bool] = []

    def owner() -> None:
        _wait_for(launch.ready)
        (launch.control / "stop").touch()
        time.sleep(budget + 1.5)
        alive_after_budget.append(
            launch.grandchild_alive() and not (launch.control / "finished").exists()
        )
        (launch.control / "force").touch()

    if link == "gui_present":
        descriptor = gui.read
    else:  # An older GUI or a manual start: stdin is no pipe, nothing is watched.
        plain = (tmp_path / "plain").open("wb+")
        monkeypatch.setattr(taskbot_serve, "_stdin_descriptor", plain.fileno)
        descriptor = None
    helper = _in_background(launch, owner)
    try:
        assert taskbot_serve.gui_main(launch.control, descriptor) == 1
    finally:
        helper()
        if link == "no_pipe":
            plain.close()
    assert alive_after_budget == [True]
    assert _finished(launch) == "forced\n"
    assert not launch.grandchild_alive()


@pytest.mark.parametrize("gui_leaves", ["during_the_stop", "before_the_stop"])
def test_gui_launcher_applies_the_limit_once_its_gui_is_gone(
    launch: Launch,
    monkeypatch: pytest.MonkeyPatch,
    gui: _Gui,
    bystander: subprocess.Popen[bytes],
    gui_leaves: str,
) -> None:
    launch.programs(_OBEDIENT, _STUBBORN)
    budget = _short_limits(monkeypatch)
    _slowest_force(monkeypatch)
    moments: dict[str, float] = {}

    def owner() -> None:
        _wait_for(launch.ready)
        if gui_leaves == "before_the_stop":
            # Closing the GUI on purpose leaves the backend running.
            gui.leave()
            time.sleep(budget + 1.0)
            moments["alive_without_gui"] = float(launch.grandchild_alive())
        moments["stop"] = time.monotonic()
        (launch.control / "stop").touch()
        if gui_leaves == "during_the_stop":
            time.sleep(0.5)
            moments["gone"] = time.monotonic()
            gui.leave()

    helper = _in_background(launch, owner)
    try:
        assert taskbot_serve.gui_main(launch.control, gui.read) == 1
    finally:
        helper()
    took = time.monotonic() - moments.get("gone", moments["stop"])
    # A stop file is seen at the next look, up to one poll after it was written.
    seen = 0.0 if "gone" in moments else taskbot_serve._POLL_SECONDS
    bound = taskbot_serve.STOP_LIMIT_SECONDS + seen + _OS_SLACK
    assert budget - 0.1 <= took <= bound, took
    assert moments.get("alive_without_gui", 1.0) == 1.0
    assert not (launch.control / "force").exists()
    assert _finished(launch) == "forced\n"
    assert launch.has("api_server.done")
    assert not launch.grandchild_alive()
    assert bystander.poll() is None


_CHATTY = """
import sys, time
from pathlib import Path
from types import SimpleNamespace
me, stop = Path(__file__), Path(sys.argv[2])
for _ in range(300):
    print('fixture stdout ' + 'x' * 4096, flush=True)
me.with_suffix('.ready').touch()
while not stop.exists():
    time.sleep(0.02)
me.with_suffix('.done').touch()
"""


def test_failing_log_handler_never_blocks_the_backend(
    launch: Launch, monkeypatch: pytest.MonkeyPatch, gui: _Gui
) -> None:
    launch.programs(_CHATTY, _CHATTY)

    def refuse(self: object, record: object) -> None:
        raise RuntimeError("synthetic log failure")

    monkeypatch.setattr(taskbot_serve.RotatingFileHandler, "emit", refuse)

    def owner() -> None:
        # More output than a pipe holds: only a reader that keeps going lets this pass.
        _wait_for(launch.ready, 20)
        (launch.control / "stop").touch()

    helper = _in_background(launch, owner)
    try:
        assert taskbot_serve.gui_main(launch.control, gui.read) == 0
    finally:
        helper()
    assert launch.has("api_server.done") and launch.has("api_worker.done")
    assert _finished(launch) == "stopped\n"
    # The log handler was closed: Windows would refuse to remove an open file.
    (launch.control / "backend.log").unlink()


def test_removed_control_folder_still_gets_the_stop(
    launch: Launch, monkeypatch: pytest.MonkeyPatch
) -> None:
    _short_limits(monkeypatch)

    def remove_then_interrupt() -> None:
        shutil.rmtree(launch.control)
        signal.raise_signal(signal.SIGINT)

    _during_wait(monkeypatch, launch.ready, remove_then_interrupt)
    assert taskbot_serve.main() == 0
    assert launch.has("api_server.done") and launch.has("api_worker.done")
    assert _finished(launch) == "stopped\n"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Job Object")
def test_without_a_job_finished_says_nothing_was_left(
    launch: Launch, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(_group: taskbot_serve.ProcessGroup) -> None:
        raise OSError("synthetic job failure")

    monkeypatch.setattr(taskbot_serve.ProcessGroup, "_create_job", refuse)
    with pytest.raises(OSError, match="synthetic job failure"):
        taskbot_serve.gui_main(launch.control, None)
    # Nothing was started, so nothing can be left: the GUI may show a verified end.
    assert _finished(launch) == "stopped\n"
    assert not launch.has("api_server.ready")


def test_failing_log_close_still_ends_with_the_result(
    launch: Launch,
    monkeypatch: pytest.MonkeyPatch,
    gui: _Gui,
    capfd: pytest.CaptureFixture[str],
) -> None:
    close = taskbot_serve.RotatingFileHandler.close

    def refuse(self: taskbot_serve.RotatingFileHandler) -> None:
        close(self)
        raise OSError("synthetic close failure")

    monkeypatch.setattr(taskbot_serve.RotatingFileHandler, "close", refuse)

    def owner() -> None:
        _wait_for(launch.ready)
        (launch.control / "stop").touch()

    helper = _in_background(launch, owner)
    try:
        assert taskbot_serve.gui_main(launch.control, gui.read) == 0
    finally:
        helper()
    assert "Could not close the backend log: synthetic close failure" in (
        capfd.readouterr().err
    )
    assert _finished(launch) == "stopped\n"


@pytest.mark.parametrize("reader", ["finishes", "stuck"])
def test_output_readers_end_or_are_reported_within_their_bound(
    launch: Launch,
    monkeypatch: pytest.MonkeyPatch,
    gui: _Gui,
    capfd: pytest.CaptureFixture[str],
    reader: str,
) -> None:
    release = threading.Event()
    copy = taskbot_serve._copy_backend_output

    def stuck(stream: object, logger: object) -> None:
        copy(stream, logger)  # type: ignore[arg-type]
        release.wait(30)  # As if something outside the job still held the pipe.

    if reader == "stuck":
        monkeypatch.setattr(taskbot_serve, "_copy_backend_output", stuck)
    finish = taskbot_serve._finish
    proven: list[float] = []

    def timed_finish(control: Path, *, forced: bool) -> None:
        finish(control, forced=forced)
        proven.append(time.monotonic())

    monkeypatch.setattr(taskbot_serve, "_finish", timed_finish)

    def owner() -> None:
        _wait_for(launch.ready)
        (launch.control / "stop").touch()

    helper = _in_background(launch, owner)
    try:
        assert taskbot_serve.gui_main(launch.control, gui.read) == 0
        took = time.monotonic() - proven[0]
        alive = [t.name for t in threading.enumerate() if t.name.startswith("backend-")]
    finally:
        helper()
        release.set()
    err = capfd.readouterr().err
    assert _finished(launch) == "stopped\n"
    # The handler was closed either way: Windows would refuse to remove an open file.
    (launch.control / "backend.log").unlink()
    if reader == "stuck":
        bound = taskbot_serve._READER_JOIN_SECONDS
        assert bound - 0.1 <= took <= bound + _OS_SLACK, took
        assert "2 backend output reader(s) did not finish." in err
        assert len(alive) == 2
    else:
        assert took < 1.0, took
        assert "did not finish" not in err
        assert alive == []


# --- W15 revision: every limit is a moment, proven on a fake clock -------------------


class _Clock:
    """The launcher's `time`, with sleeps that take exactly what they ask for.

    Nothing the operating system adds exists here: a deadline is kept or missed by the
    launcher's own arithmetic alone. `at` runs something at a moment inside a sleep.
    """

    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[tuple[float, float]] = []
        self._plans: list[tuple[float, Callable[[], None]]] = []

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        assert seconds >= 0, seconds
        assert len(self.sleeps) < 100_000, "The launcher never stops waiting."
        self.sleeps.append((self.now, seconds))
        end = self.now + seconds
        while self._plans and self._plans[0][0] <= end:
            moment, action = self._plans.pop(0)
            self.now = max(self.now, moment)
            action()
        self.now = end

    def at(self, moment: float, action: Callable[[], None]) -> None:
        self._plans.append((moment, action))
        self._plans.sort(key=lambda plan: plan[0])


class _Group:
    """Processes that ignore the stop. Only a force could end them, after `ends_after`.

    `kill_takes` is the time Windows needs to come back from ending the job; nothing
    can cut that call short.
    """

    def __init__(
        self,
        clock: _Clock,
        *,
        kill_takes: float = 0.0,
        ends_after: float | None = None,
        launched_ended: bool = False,
    ) -> None:
        self.clock = clock
        self.kill_takes = kill_takes
        self.ends_after = ends_after
        self.orphaned = launched_ended
        self.kills: list[float] = []
        self.ended_at: float | None = None

    def kill(self) -> None:
        self.kills.append(self.clock.now)
        self.clock.now += self.kill_takes
        if self.ends_after is not None:
            self.ended_at = self.clock.now + self.ends_after

    def empty(self) -> bool:
        return self.ended_at is not None and self.clock.now >= self.ended_at

    def launched_ended(self) -> bool:
        return self.orphaned

    def failed(self) -> None:
        return None

    def close(self) -> None:
        return None


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> _Clock:
    fake = _Clock()
    monkeypatch.setattr(
        taskbot_serve,
        "time",
        SimpleNamespace(monotonic=fake.monotonic, sleep=fake.sleep),
    )
    return fake


def _exact(moment: float) -> object:
    return pytest.approx(moment, abs=1e-9)


def _fails_at(
    clock: _Clock,
    group: _Group,
    control: Path,
    limit: float | None,
    gui_gone: Callable[[], float | None] = lambda: None,
) -> float:
    """Run the stop until the force fails; the moment of the failure."""
    with pytest.raises(RuntimeError, match="still running"):
        taskbot_serve._shut_down(group, control, limit, gui_gone)  # type: ignore[arg-type]
    assert (control / "force-failed").exists()
    assert not (control / "finished").exists()
    return clock.now


@pytest.mark.parametrize("kill_takes", [0.0, 4.03])  # 4.03: no multiple of 50 ms.
def test_console_force_starts_and_fails_on_the_exact_moments(
    clock: _Clock, tmp_path: Path, kill_takes: float
) -> None:
    group = _Group(clock, kill_takes=kill_takes)
    failed_at = _fails_at(clock, group, tmp_path, 180.0)
    # Ten seconds before the limit, not at the first poll after it; the time Windows
    # spends ending the job comes out of those ten seconds.
    assert group.kills == [_exact(170.0)]
    assert failed_at == _exact(180.0)


def test_a_force_that_outlasts_the_limit_fails_as_soon_as_it_returns(
    clock: _Clock, tmp_path: Path
) -> None:
    group = _Group(clock, kill_takes=12.0)
    failed_at = _fails_at(clock, group, tmp_path, 180.0)
    assert group.kills == [_exact(170.0)]
    # Windows held the launcher 2 s past the limit. The launcher adds nothing: no wait
    # after the force, no new budget, one last look.
    assert failed_at == _exact(182.0)
    assert all(moment < 170.0 for moment, _ in clock.sleeps)


@pytest.mark.parametrize("limit", [None, 180.0])
def test_owner_force_gets_its_short_bound_including_the_kill(
    clock: _Clock, tmp_path: Path, limit: float | None
) -> None:
    group = _Group(clock, kill_takes=4.0)
    clock.at(5.0, (tmp_path / "force").touch)
    failed_at = _fails_at(clock, group, tmp_path, limit)
    (forced,) = group.kills
    assert 5.0 <= forced <= 5.0 + taskbot_serve._POLL_SECONDS
    assert failed_at == _exact(forced + taskbot_serve.KILL_LIMIT_SECONDS)


@pytest.mark.parametrize("left", ["gui_gone", "both_programs_ended"])
def test_standard_limit_after_nobody_is_left_is_exact(
    clock: _Clock, tmp_path: Path, left: str
) -> None:
    gone: list[float] = []
    clock.at(100.0, lambda: gone.append(clock.now))
    group = _Group(clock, kill_takes=4.0, launched_ended=left == "both_programs_ended")
    since = 100.0 if left == "gui_gone" else 0.0
    failed_at = _fails_at(
        clock, group, tmp_path, None, lambda: gone[0] if gone else None
    )
    assert group.kills == [_exact(since + 170.0)]
    assert failed_at == _exact(since + 180.0)


@pytest.mark.parametrize("ends", ["after_the_force", "never"])
def test_console_limit_counts_from_the_ctrl_c_itself(
    clock: _Clock, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ends: str
) -> None:
    group = _Group(clock, kill_takes=4.0, ends_after=1.0 if ends != "never" else None)
    monkeypatch.setattr(taskbot_serve, "ProcessGroup", lambda: group)

    def ctrl_c() -> None:
        handler = signal.getsignal(signal.SIGINT)
        assert callable(handler)
        handler(signal.SIGINT, None)

    # Ctrl+C halfway through a poll: the launcher sees it 0.1 s later.
    clock.at(50.1, ctrl_c)

    def run() -> int:
        return taskbot_serve._run(tmp_path, lambda *_: None, limit=180.0)

    if ends == "never":
        with pytest.raises(RuntimeError, match="still running"):
            run()
        assert (tmp_path / "force-failed").exists()
        assert not (tmp_path / "finished").exists()
        assert clock.now == _exact(50.1 + 180.0)
    else:
        assert run() == 1
        assert (tmp_path / "finished").read_text(encoding="ascii") == "forced\n"
        assert clock.now == pytest.approx(50.1 + 170.0 + 4.0 + 1.0, abs=1e-6)
    assert group.kills == [_exact(50.1 + 170.0)]
