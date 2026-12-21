"""Launch a Windows harness child inside a private, kill-on-close job."""

import ctypes as C
import msvcrt
import os
import subprocess
import time
from contextlib import ExitStack
from ctypes import wintypes as W
from pathlib import Path
from types import TracebackType
from typing import BinaryIO, Self

_kernel = C.WinDLL("kernel32", use_last_error=True)
_JOB_LIST = 0x0002000D
_HANDLE_LIST = 0x00020002
_EXTENDED_STARTUPINFO_PRESENT = 0x00080000
_CREATE_UNICODE_ENVIRONMENT = 0x00000400
_STARTF_USESTDHANDLES = 0x00000100
_KILL_ON_JOB_CLOSE = 0x00002000
_INHERITABLE = 1


class _BasicLimits(C.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", C.c_longlong),
        ("PerJobUserTimeLimit", C.c_longlong),
        ("LimitFlags", W.DWORD),
        ("MinimumWorkingSetSize", C.c_size_t),
        ("MaximumWorkingSetSize", C.c_size_t),
        ("ActiveProcessLimit", W.DWORD),
        ("Affinity", C.c_size_t),
        ("PriorityClass", W.DWORD),
        ("SchedulingClass", W.DWORD),
    ]


class _ExtendedLimits(C.Structure):
    _fields_ = [
        ("BasicLimitInformation", _BasicLimits),
        ("IoInfo", C.c_ulonglong * 6),
        ("ProcessMemoryLimit", C.c_size_t),
        ("JobMemoryLimit", C.c_size_t),
        ("PeakProcessMemoryUsed", C.c_size_t),
        ("PeakJobMemoryUsed", C.c_size_t),
    ]


class _Accounting(C.Structure):
    _fields_ = [
        ("Times", C.c_longlong * 4),
        ("TotalPageFaultCount", W.DWORD),
        ("TotalProcesses", W.DWORD),
        ("ActiveProcesses", W.DWORD),
        ("TotalTerminatedProcesses", W.DWORD),
    ]


class _StartupInfo(C.Structure):
    _fields_ = [
        ("cb", W.DWORD),
        ("lpReserved", W.LPWSTR),
        ("lpDesktop", W.LPWSTR),
        ("lpTitle", W.LPWSTR),
        ("dwX", W.DWORD),
        ("dwY", W.DWORD),
        ("dwXSize", W.DWORD),
        ("dwYSize", W.DWORD),
        ("dwXCountChars", W.DWORD),
        ("dwYCountChars", W.DWORD),
        ("dwFillAttribute", W.DWORD),
        ("dwFlags", W.DWORD),
        ("wShowWindow", W.WORD),
        ("cbReserved2", W.WORD),
        ("lpReserved2", C.c_void_p),
        ("hStdInput", W.HANDLE),
        ("hStdOutput", W.HANDLE),
        ("hStdError", W.HANDLE),
    ]


class _StartupInfoEx(C.Structure):
    _fields_ = [("StartupInfo", _StartupInfo), ("lpAttributeList", C.c_void_p)]


class _ProcessInfo(C.Structure):
    _fields_ = [
        ("hProcess", W.HANDLE),
        ("hThread", W.HANDLE),
        ("dwProcessId", W.DWORD),
        ("dwThreadId", W.DWORD),
    ]


_kernel.CreateJobObjectW.argtypes = [C.c_void_p, W.LPCWSTR]
_kernel.CreateJobObjectW.restype = W.HANDLE
_kernel.SetInformationJobObject.argtypes = [W.HANDLE, C.c_int, C.c_void_p, W.DWORD]
_kernel.QueryInformationJobObject.argtypes = [
    W.HANDLE,
    C.c_int,
    C.c_void_p,
    W.DWORD,
    C.c_void_p,
]
_kernel.TerminateJobObject.argtypes = [W.HANDLE, W.UINT]
_kernel.CloseHandle.argtypes = [W.HANDLE]
_kernel.GetHandleInformation.argtypes = [W.HANDLE, C.POINTER(W.DWORD)]
_kernel.GetCurrentProcess.restype = W.HANDLE
_kernel.GetStdHandle.argtypes = [W.DWORD]
_kernel.GetStdHandle.restype = W.HANDLE
_kernel.DuplicateHandle.argtypes = [
    W.HANDLE,
    W.HANDLE,
    W.HANDLE,
    C.POINTER(W.HANDLE),
    W.DWORD,
    W.BOOL,
    W.DWORD,
]
_kernel.InitializeProcThreadAttributeList.argtypes = [
    C.c_void_p,
    W.DWORD,
    W.DWORD,
    C.POINTER(C.c_size_t),
]
_kernel.UpdateProcThreadAttribute.argtypes = [
    C.c_void_p,
    W.DWORD,
    C.c_size_t,
    C.c_void_p,
    C.c_size_t,
    C.c_void_p,
    C.c_void_p,
]
_kernel.DeleteProcThreadAttributeList.argtypes = [C.c_void_p]
_kernel.DeleteProcThreadAttributeList.restype = None
_kernel.CreateProcessW.argtypes = [
    W.LPCWSTR,
    W.LPWSTR,
    C.c_void_p,
    C.c_void_p,
    W.BOOL,
    W.DWORD,
    C.c_void_p,
    W.LPCWSTR,
    C.POINTER(_StartupInfoEx),
    C.POINTER(_ProcessInfo),
]
_kernel.WaitForSingleObject.argtypes = [W.HANDLE, W.DWORD]
_kernel.WaitForSingleObject.restype = W.DWORD
_kernel.GetExitCodeProcess.argtypes = [W.HANDLE, C.POINTER(W.DWORD)]


def _check(result: int, operation: str) -> None:
    if not result:
        error = C.get_last_error()
        raise OSError(None, f"{operation}: {C.FormatError(error).strip()}", None, error)


def _wait(handle: int, seconds: float) -> bool:
    result = _kernel.WaitForSingleObject(handle, max(0, int(seconds * 1000)))
    if result == 0x102:  # WAIT_TIMEOUT
        return False
    _check(result == 0, "WaitForSingleObject")
    return True


def _inherit(handle: int, files: ExitStack) -> int:
    current = _kernel.GetCurrentProcess()
    duplicate = W.HANDLE()
    _check(
        _kernel.DuplicateHandle(
            current, handle, current, C.byref(duplicate), 0, True, 2
        ),
        "DuplicateHandle",
    )
    inherited = duplicate.value
    assert inherited is not None
    files.callback(_kernel.CloseHandle, inherited)
    return inherited


def _set_attribute(
    attributes: C.Array[C.c_char], key: int, handles: C.Array[W.HANDLE]
) -> None:
    _check(
        _kernel.UpdateProcThreadAttribute(
            attributes, 0, key, handles, C.sizeof(handles), None, None
        ),
        "UpdateProcThreadAttribute",
    )


def _create(
    job: int,
    args: list[str],
    cwd: Path,
    env: dict[str, str],
    log: BinaryIO,
    stdin: BinaryIO | None,
    info: _ProcessInfo,
) -> None:
    command = C.create_unicode_buffer(subprocess.list2cmdline(args))
    block = C.create_unicode_buffer(
        "\0".join(f"{key}={env[key]}" for key in sorted(env, key=str.upper)) + "\0"
    )
    with ExitStack() as files:
        if stdin is not None:
            source = msvcrt.get_osfhandle(stdin.fileno())
        else:
            source = _kernel.GetStdHandle(-10)
            if source in (None, C.c_void_p(-1).value):
                null = files.enter_context(open(os.devnull, "rb"))
                source = msvcrt.get_osfhandle(null.fileno())
        input_handle = _inherit(source, files)
        output_handle = _inherit(msvcrt.get_osfhandle(log.fileno()), files)
        inherited = (W.HANDLE * 2)(input_handle, output_handle)
        jobs = (W.HANDLE * 1)(job)

        size = C.c_size_t()
        _kernel.InitializeProcThreadAttributeList(None, 2, 0, C.byref(size))
        attributes = C.create_string_buffer(size.value)
        _check(
            _kernel.InitializeProcThreadAttributeList(attributes, 2, 0, C.byref(size)),
            "InitializeProcThreadAttributeList",
        )
        files.callback(_kernel.DeleteProcThreadAttributeList, attributes)
        _set_attribute(attributes, _HANDLE_LIST, inherited)
        _set_attribute(attributes, _JOB_LIST, jobs)
        startup = _StartupInfoEx()
        startup.StartupInfo.cb = C.sizeof(startup)
        startup.StartupInfo.dwFlags = _STARTF_USESTDHANDLES
        startup.StartupInfo.hStdInput = input_handle
        startup.StartupInfo.hStdOutput = output_handle
        startup.StartupInfo.hStdError = output_handle
        startup.lpAttributeList = C.addressof(attributes)
        # Windows adds the child to the job atomically. If assignment fails,
        # CreateProcessW fails the launch and returns no process to run or clean up.
        _check(
            _kernel.CreateProcessW(
                None,
                command,
                None,
                None,
                True,
                _EXTENDED_STARTUPINFO_PRESENT | _CREATE_UNICODE_ENVIRONMENT,
                block,
                str(cwd),
                C.byref(startup),
                C.byref(info),
            ),
            "CreateProcessW with private job",
        )


class JobProcess:
    """Wait on the original child handle and clean up its entire job at exit."""

    def __init__(self, job: int, process: int, args: list[str]) -> None:
        self._job = job
        self._process = process
        self._args = args
        self._returncode: int | None = None

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()

    def _exit_code(self) -> int:
        code = W.DWORD()
        _check(
            _kernel.GetExitCodeProcess(self._process, C.byref(code)),
            "GetExitCodeProcess",
        )
        self._returncode = code.value
        return code.value

    def poll(self) -> int | None:
        return (
            self._exit_code()
            if self._process and _wait(self._process, 0)
            else self._returncode
        )

    def wait(self, timeout: float) -> int:
        if self._returncode is not None:
            return self._returncode
        if not _wait(self._process, timeout):
            raise subprocess.TimeoutExpired(self._args, timeout)
        return self._exit_code()

    def active_processes(self) -> int:
        counts = _Accounting()
        _check(
            _kernel.QueryInformationJobObject(
                self._job, 1, C.byref(counts), C.sizeof(counts), None
            ),
            "QueryInformationJobObject",
        )
        return int(counts.ActiveProcesses)

    def close(self) -> None:
        if not self._job:
            return
        try:
            if self.active_processes():
                _check(_kernel.TerminateJobObject(self._job, 1), "TerminateJobObject")
                deadline = time.monotonic() + 10
                while self.active_processes():
                    if time.monotonic() >= deadline:
                        raise TimeoutError(
                            "Harness job did not empty after termination"
                        )
                    time.sleep(0.01)
            self.wait(10)
        finally:
            _kernel.CloseHandle(
                self._job
            )  # Also terminates members if cleanup was interrupted.
            _kernel.CloseHandle(self._process)
            self._job = self._process = 0


def launch(
    args: list[str],
    *,
    cwd: Path,
    env: dict[str, str],
    log: BinaryIO,
    stdin: BinaryIO | None = None,
) -> JobProcess:
    """Use the Windows 10+ job-list attribute and an explicit stdio handle list.

    `stdin` replaces this process's own standard input, for a pipe the caller holds.
    """
    info = _ProcessInfo()
    job = _kernel.CreateJobObjectW(None, None)  # Unnamed and non-inheritable.
    _check(job, "CreateJobObjectW")
    try:
        flags = W.DWORD()
        _check(
            _kernel.GetHandleInformation(job, C.byref(flags)), "GetHandleInformation"
        )
        if flags.value & _INHERITABLE:
            raise RuntimeError("Harness job handle is inheritable")
        limits = _ExtendedLimits()
        limits.BasicLimitInformation.LimitFlags = _KILL_ON_JOB_CLOSE
        _check(
            _kernel.SetInformationJobObject(job, 9, C.byref(limits), C.sizeof(limits)),
            "SetInformationJobObject",
        )
        _create(job, args, cwd, env, log, stdin, info)
        return JobProcess(job, int(info.hProcess), args)
    except BaseException:
        _kernel.CloseHandle(job)
        if info.hProcess:
            _kernel.CloseHandle(info.hProcess)
        raise
    finally:
        if info.hThread:
            _kernel.CloseHandle(info.hThread)
