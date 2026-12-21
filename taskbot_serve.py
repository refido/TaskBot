"""Start the operator API and the worker together: `uv run --locked taskbot_serve.py`.

Two separate processes run side by side (API Q2): `api_server.py` answers HTTP and never
opens a browser; `api_worker.py` executes queued runs. Ctrl+C, the GUI's stop file and the
end of either process all lead to one cooperative stop: the worker finishes the customer it
is selling to, then every process this launcher started must be gone (F744). In a console
the whole stop, force and check included, ends within the limit. With the GUI only the
owner's force stop cuts it short, until the GUI that started the launcher is gone: then the
same limit applies, because nobody is left to confirm a force stop (F746). A run that was
cut short becomes `needs_review` when the worker starts again; it is never resumed.

Only this launcher writes `finished` in its control folder, after it has checked that
everything it started has ended. The file says `stopped` or `forced`; the GUI shows a stop
without it as unverified.
"""

from __future__ import annotations

import argparse
import contextlib
import ctypes
import logging
import math
import os
import signal
import stat
import subprocess
import sys
import tempfile
import time
import uuid
from collections.abc import Callable
from logging.handlers import RotatingFileHandler
from pathlib import Path
from threading import Thread
from typing import Any, BinaryIO

ROOT = Path(__file__).resolve().parent
PROGRAMS = ("api_server.py", "api_worker.py")
# The outer limit of a stop, the same as the GUI's stop wait (`gui/src/backend/mod.rs`,
# STOP_TIMEOUT). The force and its check get KILL_LIMIT_SECONDS of it, the customer being
# sold to the rest. Ending a worker with its browser, nine processes, and checking that
# none is left took about 50 ms in the W15 measurement
# (docs/activities/2026-12-21-lifecycle-gui-shutdown.md).
STOP_LIMIT_SECONDS = 180.0
KILL_LIMIT_SECONDS = 10.0
_POLL_SECONDS = 0.2
_READER_JOIN_SECONDS = 2.0


class ProcessGroup:
    """The processes this launcher started, with everything they start themselves.

    On Windows they live in a private job. Windows ends them when the last handle to it
    closes, so they cannot outlive the launcher. A process joins before it runs any code.
    Nothing is ever looked up by name or process ID.
    """

    def __init__(self) -> None:
        self.processes: list[subprocess.Popen[bytes]] = []
        self._job: int | None = None
        self._kernel: Any = None
        if sys.platform == "win32":
            self._create_job()

    def _check(self, result: int, operation: str) -> None:
        if sys.platform == "win32" and not result:
            error = ctypes.get_last_error()
            raise OSError(
                None, f"{operation}: {ctypes.FormatError(error)}", None, error
            )

    def _create_job(self) -> None:
        if sys.platform != "win32":
            return
        handle = ctypes.c_void_p
        kernel = self._kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateJobObjectW.argtypes = [handle, ctypes.c_wchar_p]
        kernel.CreateJobObjectW.restype = handle
        for name, arguments in {
            "SetInformationJobObject": [handle, ctypes.c_int, handle, ctypes.c_uint],
            "QueryInformationJobObject": [
                handle,
                ctypes.c_int,
                handle,
                ctypes.c_uint,
                handle,
            ],
            "AssignProcessToJobObject": [handle, handle],
            "TerminateJobObject": [handle, ctypes.c_uint],
            "CloseHandle": [handle],
        }.items():
            getattr(kernel, name).argtypes = arguments
        self._job = kernel.CreateJobObjectW(None, None)
        self._check(self._job or 0, "CreateJobObject")
        # JOBOBJECT_EXTENDED_LIMIT_INFORMATION as 8-byte fields; LimitFlags is the third.
        limits = (ctypes.c_uint64 * 18)()
        limits[2] = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        self._check(
            kernel.SetInformationJobObject(self._job, 9, limits, ctypes.sizeof(limits)),
            "SetInformationJobObject",
        )

    def start(self, command: list[str], **options: Any) -> subprocess.Popen[bytes]:
        if sys.platform != "win32":
            process = subprocess.Popen(command, start_new_session=True, **options)
            self.processes.append(process)
            return process
        # Its own process group keeps the console's Ctrl+C away from a live sale.
        flags = options.pop("creationflags", 0) | subprocess.CREATE_NEW_PROCESS_GROUP
        suspended = 0x4  # CREATE_SUSPENDED
        process = subprocess.Popen(command, creationflags=flags | suspended, **options)
        self.processes.append(process)
        native = int(process._handle)  # type: ignore[attr-defined]  # no public handle
        try:
            self._check(
                self._kernel.AssignProcessToJobObject(self._job, native),
                "AssignProcessToJobObject",
            )
            if ctypes.WinDLL("ntdll").NtResumeProcess(ctypes.c_void_p(native)) < 0:
                raise OSError("NtResumeProcess failed")
        except BaseException:
            process.kill()  # It has not run any code yet.
            raise
        return process

    def failed(self) -> tuple[int, int] | None:
        """The index and exit code of the first process that ended, if any."""
        for index, process in enumerate(self.processes):
            code = process.poll()
            if code is not None:
                return index, code
        return None

    def launched_ended(self) -> bool:
        return all(process.poll() is not None for process in self.processes)

    def empty(self) -> bool:
        """Whether every started process and everything those started is gone."""
        if not self.launched_ended():
            return False
        if sys.platform != "win32":
            return not any(self._signal_group(process, 0) for process in self.processes)
        counts = (ctypes.c_uint32 * 12)()  # JOBOBJECT_BASIC_ACCOUNTING_INFORMATION
        self._check(
            self._kernel.QueryInformationJobObject(
                self._job, 1, counts, ctypes.sizeof(counts), None
            ),
            "QueryInformationJobObject",
        )
        return counts[10] == 0  # ActiveProcesses

    @staticmethod
    def _signal_group(process: subprocess.Popen[bytes], number: int) -> bool:
        if sys.platform == "win32":
            return False
        try:
            os.killpg(process.pid, number)
        except ProcessLookupError:
            return False
        return True

    def kill(self) -> None:
        if sys.platform == "win32":
            self._check(
                self._kernel.TerminateJobObject(self._job, 1), "TerminateJobObject"
            )
            return
        for process in self.processes:
            self._signal_group(process, signal.SIGKILL)

    def close(self) -> None:
        if sys.platform == "win32" and self._job:
            self._kernel.CloseHandle(self._job)
            self._job = None


def _contain_launcher() -> None:
    """Put this process in a job that ends it and its children when it dies.

    Children are born in this job, so even one that has not joined the group's own job yet
    cannot be left behind. The handle is kept on purpose: Windows closes it at the end.
    """
    if sys.platform != "win32":
        return
    launcher = ProcessGroup()
    launcher._kernel.GetCurrentProcess.restype = ctypes.c_void_p
    launcher._check(
        launcher._kernel.AssignProcessToJobObject(
            launcher._job, launcher._kernel.GetCurrentProcess()
        ),
        "AssignProcessToJobObject",
    )


def _touch(path: Path) -> bool:
    """Create an empty marker file; False when Windows refuses it."""
    try:
        path.touch()
    except OSError:
        return False
    return True


def _ask_to_stop(control: Path) -> bool:
    """Write the stop file that every started process watches.

    A control folder that was removed, by a cleanup for example, is made again: the
    processes watch this path, so the request still reaches them.
    """
    stop = control / "stop"
    if stop.exists():
        return True
    with contextlib.suppress(OSError):
        control.mkdir(parents=True, exist_ok=True)
    return _touch(stop)


def _finish(control: Path, *, forced: bool) -> None:
    """Record that everything started has ended, and whether it had to be forced."""
    with contextlib.suppress(OSError):
        (control / "finished").write_text(
            "forced\n" if forced else "stopped\n", encoding="ascii"
        )


def _kill_verified(group: ProcessGroup, until: float) -> bool:
    """End the whole group and prove by `until` (a `time.monotonic` moment) it is empty.

    The time Windows takes to end the job counts against `until`. The last look comes at
    `until`, never later than a sleep needs to return; an end not proven by then failed.
    """
    try:
        group.kill()
        while not group.empty():
            left = until - time.monotonic()
            if left <= 0:
                return False
            time.sleep(min(0.05, left))
    except OSError as exc:
        print(f"Could not end the started processes: {exc}", file=sys.stderr)
        return False
    return True


def _wait_budget(limit: float) -> float:
    """The part of an outer stop limit left to the processes, before the force."""
    return max(0.0, limit - KILL_LIMIT_SECONDS)


def _shut_down(
    group: ProcessGroup,
    control: Path,
    limit: float | None,
    gui_gone: Callable[[], float | None] = lambda: None,
    asked_at: float | None = None,
) -> bool:
    """Stop everything that was started; True when it all ended without force.

    Ask first, and keep asking if the stop file cannot be written. Force only when the
    owner confirmed it, or when the limit is over. `None` waits for the owner while the
    GUI that started this launcher is there. Once it is gone (`gui_gone` gives the time),
    or once both programs ended and left processes behind, the standard limit counts from
    then, at the earliest from the stop. The stop counts from `asked_at`, the moment of
    the Ctrl+C, or from now.

    A limit is a moment, not a duration: asking, waiting, forcing and checking all count
    against it, and every wait is cut to the time left. The force starts when only
    KILL_LIMIT_SECONDS are left and must be proven by the limit itself. Only Windows can
    add to that: by the time a sleep takes to return, or ending the job takes to return.
    An owner's force gets KILL_LIMIT_SECONDS, never more than the limit leaves.
    """
    started = time.monotonic() if asked_at is None else asked_at
    orphaned_at: float | None = None
    warned = False
    while not group.empty():
        asked = _ask_to_stop(control)
        if not asked and not warned:
            print("Could not write the stop file; trying again.", file=sys.stderr)
            warned = True
        now = time.monotonic()
        if orphaned_at is None and group.launched_ended():
            orphaned_at = now
        ends = [
            max(started, since) + STOP_LIMIT_SECONDS
            for since in (orphaned_at, gui_gone())
            if since is not None
        ]
        if limit is not None:
            ends.append(started + limit)
        end = min(ends, default=math.inf)
        force_at = end - KILL_LIMIT_SECONDS
        if now >= force_at or (asked and (control / "force").exists()):
            if not _kill_verified(group, min(end, now + KILL_LIMIT_SECONDS)):
                _touch(control / "force-failed")
                raise RuntimeError("Some started processes are still running.")
            return False
        time.sleep(min(_POLL_SECONDS, force_at - now))
    _ask_to_stop(control)
    return True


def _run(
    control: Path,
    start: Callable[[ProcessGroup, str], None],
    *,
    limit: float | None,
    gui_gone: Callable[[], float | None] = lambda: None,
) -> int:
    """Run both programs until one ends or a stop is requested, then stop them all."""
    # When the first Ctrl+C came: the console limit counts from that moment.
    interrupted: list[float] = []

    def interrupt(*_: object) -> None:
        if not interrupted:
            interrupted.append(time.monotonic())

    # A handler instead of KeyboardInterrupt: repeated Ctrl+C cannot break the cleanup.
    previous = signal.signal(signal.SIGINT, interrupt)
    try:
        group = ProcessGroup()
    except OSError:
        # Without the job nothing guarantees an end to what would be started, so
        # nothing was started and nothing is left.
        _touch(control / "job-unavailable")
        _finish(control, forced=False)
        signal.signal(signal.SIGINT, previous)
        raise
    result = 0
    unforced = False
    try:
        _touch(control / "job-ready")
        try:

            def stopping() -> bool:
                return bool(interrupted) or (control / "stop").exists()

            for name in PROGRAMS:
                if not stopping():
                    start(group, name)
            while not stopping():
                ended = group.failed()
                if ended is not None and not (control / "stop").exists():
                    index, code = ended
                    print(
                        f"{PROGRAMS[index]} stopped with exit code {code}; "
                        "stopping the other.",
                        flush=True,
                    )
                    result = code or 1
                    break
                time.sleep(_POLL_SECONDS)
            if limit is not None and not group.empty():
                print(
                    "Stopping. A customer being sold to is finished first, for at most "
                    f"{_wait_budget(limit):.0f} seconds.",
                    flush=True,
                )
        finally:
            asked_at = interrupted[0] if interrupted else None
            unforced = _shut_down(group, control, limit, gui_gone, asked_at)
            _finish(control, forced=not unforced)
    finally:
        group.close()
        signal.signal(signal.SIGINT, previous)
    return result if unforced else result or 1


def _control_directory() -> Path:
    """A new private folder for this launch's stop file."""
    local = os.environ.get("LOCALAPPDATA")
    if not local or not Path(local).is_absolute():
        return Path(tempfile.mkdtemp(prefix="taskbot-serve-"))
    folder = Path(local) / "TaskBot" / "gui" / "backend-logs" / str(uuid.uuid4())
    folder.mkdir(parents=True)
    return folder


def _command(name: str, control: Path) -> list[str]:
    return [sys.executable, str(ROOT / name), "--stop-file", str(control / "stop")]


def main() -> int:
    control = _control_directory()

    def start(group: ProcessGroup, name: str) -> None:
        group.start(_command(name, control), cwd=ROOT)

    return _run(control, start, limit=STOP_LIMIT_SECONDS)


def _copy_backend_output(stream: BinaryIO, logger: logging.Logger) -> None:
    """Copy one program's output into the log until the program and its children end.

    Keeps reading when a line cannot be logged: a full pipe would block the program.
    """
    with stream:
        while chunk := stream.readline(65536):
            with contextlib.suppress(Exception):
                logger.info(chunk.decode("utf-8", errors="replace").rstrip("\r\n"))


def _watch_gui(descriptor: int | None) -> Callable[[], float | None]:
    """When the GUI that started this launcher went away, or None while it is there.

    The GUI holds the only writing end of this launcher's stdin pipe and never writes;
    Windows closes it when the GUI ends, however it ends. Without a pipe (an older GUI,
    or a manual start) the GUI cannot be watched and nothing changes. The raw descriptor
    is read, not `sys.stdin`: a daemon thread blocked in a buffered read can abort the
    interpreter's exit.
    """
    try:
        piped = descriptor is not None and stat.S_ISFIFO(os.fstat(descriptor).st_mode)
    except OSError:
        piped = False
    if not piped or descriptor is None:
        return lambda: None
    gone: list[float] = []

    def wait(pipe: int) -> None:
        with contextlib.suppress(OSError):
            while os.read(pipe, 4096):
                pass
        gone.append(time.monotonic())

    Thread(target=wait, args=(descriptor,), name="gui-watch", daemon=True).start()
    return lambda: gone[0] if gone else None


def _stdin_descriptor() -> int | None:
    try:
        return sys.stdin.fileno() if sys.stdin is not None else None
    except OSError, ValueError:
        return None


def gui_main(control: Path, gui: int | None = None) -> int:
    """File-based stop request works when Windows gives the launcher no console.

    `gui` is the descriptor of the pipe the GUI holds open, stdin by default.
    """
    if gui is None:
        gui = _stdin_descriptor()
    handler = RotatingFileHandler(
        control / "backend.log", maxBytes=1_048_576, backupCount=2, encoding="utf-8"
    )
    logger = logging.getLogger("taskbot.launcher.output")
    logger.propagate = False
    logger.setLevel(logging.INFO)
    logger.addHandler(handler)
    readers: list[Thread] = []

    def start(group: ProcessGroup, name: str) -> None:
        process = group.start(
            _command(name, control),
            cwd=ROOT,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            env={
                **os.environ,
                "PYTHONUNBUFFERED": "1",
                "PYTHONIOENCODING": "utf-8",
            },
        )
        assert process.stdout is not None
        reader = Thread(
            target=_copy_backend_output,
            args=(process.stdout, logger),
            name=f"backend-output-{name}",
            daemon=True,
        )
        readers.append(reader)
        reader.start()

    try:
        return _run(control, start, limit=None, gui_gone=_watch_gui(gui))
    finally:
        # Each step runs even when one before it fails. Once every started process
        # has ended, nothing holds a pipe open, so the readers reach the end soon.
        deadline = time.monotonic() + _READER_JOIN_SECONDS
        for reader in readers:
            with contextlib.suppress(RuntimeError):  # A reader that never started.
                reader.join(timeout=max(0.0, deadline - time.monotonic()))
        unread = sum(reader.is_alive() for reader in readers)
        # Lines a late reader still sends go nowhere instead of reopening the file.
        logger.removeHandler(handler)
        try:
            handler.close()
        except Exception as exc:  # noqa: BLE001 - must not hide why the launcher ended.
            print(f"Could not close the backend log: {exc}", file=sys.stderr)
        if unread:
            print(f"{unread} backend output reader(s) did not finish.", file=sys.stderr)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--gui-control", type=Path)
    arguments = parser.parse_args()
    _contain_launcher()
    sys.exit(
        main() if arguments.gui_control is None else gui_main(arguments.gui_control)
    )
