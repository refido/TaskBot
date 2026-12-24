"""The private way of a searched customer number to the worker (parity P11, DEC-065).

A Rekap capture can search one customer. The number may be only in the worker's memory, and
the API that gets it is another process. So the worker listens on a Windows named pipe, and
the API sends the number once, before it commits the job:

- `SearchNumbers` is the worker's side. It keeps the number of one job, for as long as that
  job may wait and the worker listens. The first number of a job stays, and `take` gives it
  away for good.
- `SearchChannel` is the API's side. `check` asks whether a worker listens, and `send`
  returns only after the worker has the number.

Only this Windows account can open the pipe, and only on this PC. Nothing here writes a
number to a file, a log, a command line or an error. The comparison with the other ways is
in `docs/activities/2026-12-24-rekap-capture.md`.
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import re
import sys
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from ctypes import wintypes
from dataclasses import dataclass
from datetime import timedelta
from threading import Event, Lock, Thread

if sys.platform == "win32":
    import _winapi
    from multiprocessing.connection import PipeConnection

from src.database.quota_delivery.recovery_reader import (
    JournalLocation,
    _windows_user_sid,
)

_QUESTION, _YES = b"?", b"1"
_NUMBER = re.compile(rb"[0-9]{16}")
_LONGEST = 16 + 16  # The ID of the job, and the number.
# The worker waits a moment for a caller's message, and the API longer for the answer: the
# worker may still wait for another caller.
_MESSAGE_SECONDS = 1.0
_ANSWER_SECONDS = 5.0
_LOOK_MILLISECONDS = 250

_REJECT_REMOTE_CLIENTS = 0x8
_SQOS_PRESENT = 0x100000  # With no more, the worker cannot see or use who calls.
_KERNEL_OBJECT, _OWNER = 6, 1


class SearchChannelError(RuntimeError):
    """The worker did not get the number. The text never holds it."""


def channel_address(location: JournalLocation) -> str:
    """One pipe per database, as only one worker runs for it."""
    place = (location.host.casefold(), location.port, location.database)
    name = hashlib.sha256(json.dumps(place).encode()).hexdigest()[:32]
    return rf"\\.\pipe\taskbot-rekap-search-{name}"


# --- API side ----------------------------------------------------------------------------


class SearchChannel:
    def __init__(self, address: str) -> None:
        self._address = address

    def check(self) -> None:
        """Raise `SearchChannelError` unless a worker listens now."""
        self._ask(_QUESTION)

    def send(self, job_id: uuid.UUID, number: str) -> None:
        """Give the worker the number of a job. It has it when this returns."""
        self._ask(job_id.bytes + number.encode())

    def _ask(self, message: bytes) -> None:
        try:
            with self._connected() as connection:
                connection.send_bytes(message)
                if (
                    connection.poll(_ANSWER_SECONDS)
                    and connection.recv_bytes(1) == _YES
                ):
                    return
        except OSError, EOFError:
            pass
        raise SearchChannelError("The worker does not take a customer number.")

    def _connected(self) -> PipeConnection[bytes, bytes]:
        if sys.platform != "win32":
            raise OSError("Named pipes exist on Windows only.")
        _winapi.WaitNamedPipe(self._address, int(_ANSWER_SECONDS * 1000))
        handle = _winapi.CreateFile(
            self._address,
            _winapi.GENERIC_READ | _winapi.GENERIC_WRITE,
            0,
            _winapi.NULL,
            _winapi.OPEN_EXISTING,
            _winapi.FILE_FLAG_OVERLAPPED | _SQOS_PRESENT,
            _winapi.NULL,
        )
        try:
            if not _is_mine(handle):
                raise OSError("The pipe belongs to another account.")
            _winapi.SetNamedPipeHandleState(
                handle, _winapi.PIPE_READMODE_MESSAGE, None, None
            )
            return PipeConnection(handle)
        except BaseException:
            _winapi.CloseHandle(handle)
            raise


# --- Worker side -------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Kept:
    job_id: uuid.UUID
    number: str
    until: float


class SearchNumbers:
    def __init__(self, lifetime: timedelta) -> None:
        self._lifetime = lifetime.total_seconds()
        self._guard = Lock()
        # One is enough: only one job that signs in to the shop can wait.
        self._kept: _Kept | None = None

    def take(self, job_id: uuid.UUID) -> str | None:
        """The number of this job, once."""
        self._drop_old()
        with self._guard:
            if self._kept is None or self._kept.job_id != job_id:
                return None
            number, self._kept = self._kept.number, None
            return number

    @contextmanager
    def receiving(self, address: str) -> Iterator[None]:
        """Listen beside the runs. A fault ends the listening, never the worker."""
        try:
            pipe = _instance(address, first=True)
        except OSError as exc:
            _say_off(exc)
            yield
            return
        ended = Event()
        thread = Thread(
            target=self._serve,
            args=(address, pipe, ended),
            name="rekap-search",
            daemon=True,
        )
        thread.start()
        try:
            yield
        finally:
            ended.set()
            thread.join(_ANSWER_SECONDS)

    def _serve(self, address: str, pipe: int, ended: Event) -> None:
        try:
            # Also a worker that always answers somebody throws an old number away.
            while self._called(pipe, ended):
                self._drop_old()
                with PipeConnection(pipe) as connection:
                    # The next caller always finds a pipe, so the name is never free.
                    pipe = _instance(address, first=False)
                    # Whoever leaves or sends something else has no job here.
                    with suppress(OSError, EOFError):
                        self._answer(connection)
            _winapi.CloseHandle(pipe)
        except OSError as exc:
            _say_off(exc)
        finally:
            with self._guard:
                self._kept = None  # Nobody would throw it away later.

    def _called(self, pipe: int, ended: Event) -> bool:
        """Wait for a caller; False when the worker stops."""
        try:
            waiting = _winapi.ConnectNamedPipe(pipe, overlapped=True)
        except OSError:
            return not ended.is_set()  # The caller has already left.
        while _winapi.WaitForSingleObject(waiting.event, _LOOK_MILLISECONDS) != 0:
            self._drop_old()
            if ended.is_set():
                waiting.cancel()
                waiting.GetOverlappedResult(True)
                return False
        return True

    def _answer(self, connection: PipeConnection[bytes, bytes]) -> None:
        if connection.poll(_MESSAGE_SECONDS):
            message = connection.recv_bytes(_LONGEST)
            if message == _QUESTION or self._keep(message):
                connection.send_bytes(_YES)

    def _keep(self, message: bytes) -> bool:
        if not _NUMBER.fullmatch(message, 16):
            return False
        job_id = uuid.UUID(bytes=message[:16])
        with self._guard:
            if self._kept is not None and self._kept.job_id == job_id:
                return False  # Nobody changes what the owner asked for.
            until = time.monotonic() + self._lifetime
            self._kept = _Kept(job_id, message[16:].decode(), until)
        return True

    def _drop_old(self) -> None:
        with self._guard:
            if self._kept is not None and time.monotonic() >= self._kept.until:
                self._kept = None


def _instance(address: str, *, first: bool) -> int:
    if sys.platform != "win32":
        raise OSError("Named pipes exist on Windows only.")
    with _only_this_account() as security:
        return _winapi.CreateNamedPipe(
            address,
            _winapi.PIPE_ACCESS_DUPLEX
            | _winapi.FILE_FLAG_OVERLAPPED
            | (_winapi.FILE_FLAG_FIRST_PIPE_INSTANCE if first else 0),
            _winapi.PIPE_TYPE_MESSAGE
            | _winapi.PIPE_READMODE_MESSAGE
            | _REJECT_REMOTE_CLIENTS,
            2,
            1024,
            1024,
            0,
            security,
        )


def _say_off(exc: OSError) -> None:
    print(
        "This worker takes no customer search for a Rekap capture: "
        f"{type(exc).__name__}. Everything else goes on.",
        file=sys.stderr,
        flush=True,
    )


# --- Windows -----------------------------------------------------------------------------


class _SecurityAttributes(ctypes.Structure):
    _fields_ = [
        ("length", wintypes.DWORD),
        ("descriptor", ctypes.c_void_p),
        ("inherit", wintypes.BOOL),
    ]


@contextmanager
def _only_this_account() -> Iterator[int]:
    """The address of security attributes that let nobody else open a pipe."""
    security = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    text, descriptor = ctypes.c_wchar_p(), ctypes.c_void_p()
    with _windows_user_sid() as account:
        if not security.ConvertSidToStringSidW(account, ctypes.byref(text)):
            raise ctypes.WinError(ctypes.get_last_error())
    try:
        rule = f"O:{text.value}D:P(A;;GA;;;{text.value})"
    finally:
        kernel.LocalFree(text)
    if not security.ConvertStringSecurityDescriptorToSecurityDescriptorW(
        rule, 1, ctypes.byref(descriptor), None
    ):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        attributes = _SecurityAttributes(
            ctypes.sizeof(_SecurityAttributes), descriptor, False
        )
        yield ctypes.addressof(attributes)
    finally:
        kernel.LocalFree(descriptor)


def _is_mine(handle: int) -> bool:
    """Whether this account made what the handle is for. Nobody can claim another's."""
    security = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    owner, descriptor = ctypes.c_void_p(), ctypes.c_void_p()
    code = security.GetSecurityInfo(
        wintypes.HANDLE(handle),
        _KERNEL_OBJECT,
        _OWNER,
        ctypes.byref(owner),
        None,
        None,
        None,
        ctypes.byref(descriptor),
    )
    if code:
        raise ctypes.WinError(code)
    try:
        with _windows_user_sid() as account:
            return bool(owner.value and security.EqualSid(owner, account))
    finally:
        kernel.LocalFree(descriptor)
