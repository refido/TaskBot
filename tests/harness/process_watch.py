"""See what the programs of a rehearsal really use: their files and their connections.

`contain` puts this program into a Windows job, so that everything it starts ends with it.
A `Watch` then looks at the new members of that job again and again. It keeps every program
file, every loaded DLL and every TCP endpoint that it saw. It samples: something shorter
than one look can be missed.
"""

import ctypes as C
import subprocess
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from ctypes import wintypes as W
from dataclasses import dataclass, field
from pathlib import Path

from isolation import system_environment

from taskbot_serve import ProcessGroup

_kernel = C.WinDLL("kernel32", use_last_error=True)
_PROCESS_IDS = 3  # JobObjectBasicProcessIdList
_QUERY_AND_READ = 0x0410
_ALL_MODULES = 3
_kernel.GetCurrentProcess.restype = W.HANDLE
_kernel.QueryInformationJobObject.argtypes = [
    W.HANDLE,
    C.c_int,
    C.c_void_p,
    W.DWORD,
    C.c_void_p,
]
_kernel.OpenProcess.argtypes = [W.DWORD, W.BOOL, W.DWORD]
_kernel.OpenProcess.restype = W.HANDLE
_kernel.CloseHandle.argtypes = [W.HANDLE]
_kernel.K32EnumProcessModulesEx.argtypes = [
    W.HANDLE,
    C.POINTER(W.HMODULE),
    W.DWORD,
    C.POINTER(W.DWORD),
    W.DWORD,
]
_kernel.K32GetModuleFileNameExW.argtypes = [W.HANDLE, W.HMODULE, W.LPWSTR, W.DWORD]


class _Members(C.Structure):
    _fields_ = [
        ("assigned", W.DWORD),
        ("listed", W.DWORD),
        ("ids", C.c_size_t * 1024),
    ]


def contain() -> int:
    """This program and everything it will start, in one job that ends with it."""
    group = ProcessGroup()
    job = group._job
    if not job or not _kernel.AssignProcessToJobObject(
        W.HANDLE(job), _kernel.GetCurrentProcess()
    ):
        raise C.WinError(C.get_last_error())
    return job


def members(job: int) -> set[int]:
    found = _Members()
    if not _kernel.QueryInformationJobObject(
        job, _PROCESS_IDS, C.byref(found), C.sizeof(found), None
    ):
        raise C.WinError(C.get_last_error())
    return set(found.ids[: found.listed])


def loaded_files(process: int) -> list[Path]:
    """The program file first, then every DLL. Empty once the process has ended."""
    handle = _kernel.OpenProcess(_QUERY_AND_READ, False, process)
    if not handle:
        return []
    try:
        modules = (W.HMODULE * 1024)()
        needed = W.DWORD()
        if not _kernel.K32EnumProcessModulesEx(
            handle, modules, C.sizeof(modules), C.byref(needed), _ALL_MODULES
        ):
            return []
        found = []
        name = C.create_unicode_buffer(32768)
        for module in modules[: needed.value // C.sizeof(W.HMODULE)]:
            if _kernel.K32GetModuleFileNameExW(handle, module, name, len(name)):
                found.append(Path(name.value))
        return found
    finally:
        _kernel.CloseHandle(handle)


def endpoints() -> list[tuple[int, str, str]]:
    """Each TCP connection or listener of this PC: process, local and remote address."""
    found = []
    for protocol in ("tcp", "tcpv6"):
        listed = subprocess.run(
            ["netstat.exe", "-ano", "-p", protocol],
            env=system_environment(),
            capture_output=True,
            encoding="ascii",
            errors="replace",
            check=True,
        ).stdout
        for line in listed.splitlines():
            parts = line.split()
            if len(parts) == 5 and parts[0] == "TCP":
                found.append((int(parts[4]), parts[1], parts[2]))
    return found


@dataclass
class Watch:
    """What the job's new members used while this was watching."""

    job: int
    known: set[int]
    files: dict[Path, str] = field(default_factory=dict)
    programs: dict[str, int] = field(default_factory=dict)
    connections: set[tuple[str, str, str]] = field(default_factory=set)
    unreadable: set[int] = field(default_factory=set)
    looks: int = 0
    _names: dict[int, str] = field(default_factory=dict)
    _errors: list[BaseException] = field(default_factory=list)

    def look(self) -> None:
        now = members(self.job) - self.known
        for process in now:
            files = loaded_files(process)
            if not files:
                self.unreadable.add(process)
                continue
            self.unreadable.discard(process)
            if process not in self._names:
                self._names[process] = files[0].name
                self.programs[files[0].name] = self.programs.get(files[0].name, 0) + 1
            for file in files:
                self.files.setdefault(file, files[0].name)
        for process, local, remote in endpoints():
            if process in self._names and process in now:
                self.connections.add((self._names[process], local, remote))
        self.looks += 1

    def _repeat(self, stop: threading.Event) -> None:
        try:
            while not stop.wait(0.05):
                self.look()
        except BaseException as error:  # noqa: BLE001 - raised again by `watching`.
            self._errors.append(error)


@contextmanager
def watching(job: int) -> Iterator[Watch]:
    watch = Watch(job, members(job))
    stop = threading.Event()
    thread = threading.Thread(target=watch._repeat, args=(stop,))
    thread.start()
    try:
        yield watch
    finally:
        stop.set()
        thread.join()
    if watch._errors:
        raise watch._errors[0]


def wait_until_gone(job: int, known: set[int], seconds: float) -> set[int]:
    """The new members that are still there after waiting for them to end."""
    deadline = time.monotonic() + seconds
    while (left := members(job) - known) and time.monotonic() < deadline:
        time.sleep(0.05)
    return left
