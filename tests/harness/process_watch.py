"""See what the programs of a rehearsal really use: their files and their connections.

`contain` puts this program into a Windows job, so that everything it starts ends with it.
A `Watch` then looks at the new members of that job again and again. It keeps every program
file, every loaded DLL and every TCP endpoint that it saw. It samples: something shorter
than one look can be missed. `injected` tells which other software of this PC loads its own
DLLs into every program, so that nobody blames the watched one.
"""

import ctypes as C
import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from ctypes import wintypes as W
from dataclasses import dataclass, field
from ipaddress import ip_address
from pathlib import Path
from socket import AF_INET, AF_INET6, ntohs

from isolation import system_environment

from taskbot_serve import ProcessGroup

_kernel = C.WinDLL("kernel32", use_last_error=True)
_PROCESS_IDS = 3  # JobObjectBasicProcessIdList
_QUERY_AND_READ = 0x0410
_QUERY_LIMITED = 0x1000  # Windows allows this one even for a sandboxed process.
_ALL_MODULES = 3
_kernel.GetCurrentProcess.restype = W.HANDLE
_kernel.AssignProcessToJobObject.argtypes = [W.HANDLE, W.HANDLE]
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
_kernel.QueryFullProcessImageNameW.argtypes = [
    W.HANDLE,
    W.DWORD,
    W.LPWSTR,
    C.POINTER(W.DWORD),
]
_tcp_table = C.WinDLL("iphlpapi").GetExtendedTcpTable
_tcp_table.argtypes = [
    C.c_void_p,
    C.POINTER(W.DWORD),
    W.BOOL,
    W.ULONG,
    C.c_int,
    W.ULONG,
]
_ALL_WITH_PROCESS = 5  # TCP_TABLE_OWNER_PID_ALL
_TOO_SMALL = 122
WINDOWS = Path(system_environment()["SYSTEMROOT"])


class _Row(C.Structure):
    _fields_ = [
        ("state", W.DWORD),
        ("local", C.c_ubyte * 4),
        ("local_port", W.DWORD),
        ("remote", C.c_ubyte * 4),
        ("port", W.DWORD),
        ("process", W.DWORD),
    ]


class _RowV6(C.Structure):
    _fields_ = [
        ("local", C.c_ubyte * 16),
        ("local_scope", W.DWORD),
        ("local_port", W.DWORD),
        ("remote", C.c_ubyte * 16),
        ("scope", W.DWORD),
        ("port", W.DWORD),
        ("state", W.DWORD),
        ("process", W.DWORD),
    ]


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
        job, _kernel.GetCurrentProcess()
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


def program_of(process: int) -> Path | None:
    """The program file. None once the process has ended."""
    handle = _kernel.OpenProcess(_QUERY_LIMITED, False, process)
    if not handle:
        return None
    try:
        name = C.create_unicode_buffer(32768)
        size = W.DWORD(len(name))
        if not _kernel.QueryFullProcessImageNameW(handle, 0, name, C.byref(size)):
            return None
        return Path(name.value)
    finally:
        _kernel.CloseHandle(handle)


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


def _software(file: Path) -> Path:
    """The folder of one installed program, such as `C:\\Program Files\\Name`."""
    return Path(*file.parts[:3])


def injected() -> set[Path]:
    """Software of this PC that has put a DLL into this Python and a plain Command Prompt."""
    with subprocess.Popen(
        [str(WINDOWS / "System32/cmd.exe"), "/d", "/k"],
        env=system_environment(),
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    ) as prompt:
        time.sleep(1)
        files = [*loaded_files(prompt.pid), *loaded_files(os.getpid())]
        prompt.kill()
    usual = (WINDOWS, Path(sys.prefix), Path(sys.base_prefix))
    return {
        _software(file)
        for file in files
        if not any(file.is_relative_to(root) for root in usual)
    }


def endpoints() -> set[tuple[int, str, int]]:
    """Each TCP connection or listener of this PC: process, remote address and port."""
    found = set()
    for family, row in ((AF_INET, _Row), (AF_INET6, _RowV6)):
        size = W.DWORD(1 << 16)
        while True:
            table = C.create_string_buffer(size.value)
            problem = _tcp_table(
                table, C.byref(size), False, family, _ALL_WITH_PROCESS, 0
            )
            if problem != _TOO_SMALL:
                break
        if problem:
            raise C.WinError(problem)
        count = W.DWORD.from_buffer(table).value
        for entry in (row * count).from_buffer(table, C.sizeof(W.DWORD)):
            address = str(ip_address(bytes(entry.remote)))
            found.add((entry.process, address, ntohs(entry.port)))
    return found


@dataclass
class Watch:
    """What the job's new members used while this was watching."""

    job: int
    known: set[int]
    apart: Path  # Programs in this folder are not looked at.
    files: set[tuple[Path, Path]] = field(default_factory=set)  # Program, loaded file.
    programs: dict[Path, int] = field(default_factory=dict)
    unreadable: dict[int, str] = field(default_factory=dict)
    looks: dict[str, int] = field(default_factory=dict)
    _names: dict[int, str] = field(default_factory=dict)
    _apart: set[int] = field(default_factory=set)
    _connected: set[tuple[int, str, int]] = field(default_factory=set)
    _errors: list[BaseException] = field(default_factory=list)

    @property
    def connections(self) -> set[tuple[str, str, int]]:
        """Program, remote address and port. A listener has the address 0.0.0.0 or ::."""
        return {
            (self._names.get(process, "unknown"), address, port)
            for process, address, port in self._connected
            if process not in self._apart
        }

    def look_at_files(self) -> None:
        for process in members(self.job) - self.known - self._apart:
            program = program_of(process)
            if program is None:
                continue
            if program.is_relative_to(self.apart):
                self._apart.add(process)
                continue
            if process not in self._names:
                self._names[process] = self.unreadable[process] = program.name
                self.programs[program] = self.programs.get(program, 0) + 1
            files = loaded_files(process)
            if files:
                self.unreadable.pop(process, None)
            self.files.update((program, file) for file in files)

    def look_at_connections(self) -> None:
        now = members(self.job) - self.known
        self._connected.update(entry for entry in endpoints() if entry[0] in now)

    def repeat(
        self, look: Callable[[], None], pause: float, stop: threading.Event
    ) -> None:
        try:
            while not stop.wait(pause):
                look()
                self.looks[look.__name__] = self.looks.get(look.__name__, 0) + 1
        except BaseException as error:  # noqa: BLE001 - raised again by `watching`.
            self._errors.append(error)


@contextmanager
def watching(job: int, apart: Path) -> Iterator[Watch]:
    watch = Watch(job, members(job), apart)
    stop = threading.Event()
    threads = [
        threading.Thread(target=watch.repeat, args=(look, pause, stop))
        for look, pause in (
            (watch.look_at_files, 0.05),
            (watch.look_at_connections, 0.01),
        )
    ]
    for thread in threads:
        thread.start()
    try:
        yield watch
    finally:
        stop.set()
        for thread in threads:
            thread.join()
    if watch._errors:
        raise watch._errors[0]


def wait_until_gone(job: int, known: set[int], seconds: float) -> set[int]:
    """The new members that are still there after waiting for them to end."""
    deadline = time.monotonic() + seconds
    while (left := members(job) - known) and time.monotonic() < deadline:
        time.sleep(0.05)
    return left
