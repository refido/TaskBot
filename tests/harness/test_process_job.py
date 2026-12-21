"""Process-only checks for harness ownership, runnable separately on Windows."""

import _winapi
import ctypes as C
import os
import re
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import ExitStack
from ctypes import wintypes as W
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from subprocess import Popen as StandInProcess
from threading import Thread
from typing import Any, NoReturn

import process_job
import pytest
from loopback import HOST, LoopbackHTTPServer
from process_job import JobProcess, launch

SLEEP = "import time; time.sleep(30)"
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


def test_harness_source_has_no_external_process_tree_cleanup() -> None:
    test_file = Path(__file__).resolve()
    forbidden = re.compile(r"\b(?:taskkill|psutil|stop-process)\b", re.IGNORECASE)
    matches = []
    for path in sorted(test_file.parent.iterdir()):
        if path == test_file or path.suffix.lower() not in {".py", ".ps1"}:
            continue
        for number, line in enumerate(
            path.read_text(encoding="utf-8-sig").splitlines(), 1
        ):
            if match := forbidden.search(line):
                matches.append(f"{path.name}:{number}: {match.group()}")
    assert not matches, "\n".join(matches)


@pytest.fixture(autouse=True)
def require_job_owned_processes(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*args: Any, **kwargs: Any) -> NoReturn:
        pytest.fail("Harness launch and cleanup must use the private Windows job")

    monkeypatch.setattr(subprocess, "run", forbidden)
    monkeypatch.setattr(subprocess, "Popen", forbidden)
    monkeypatch.setattr(os, "kill", forbidden)


@pytest.fixture(autouse=True)
def sentinel() -> Iterator[None]:
    # Only the tests' own stand-ins may bypass the guard in this process.
    with StandInProcess(
        [sys.executable, "-c", "import time; time.sleep(300)"]
    ) as process:
        try:
            yield
            assert process.poll() is None
        finally:
            if process.poll() is None:
                process.kill()


def start(tmp_path: Path, code: str) -> JobProcess:
    with (tmp_path / "child.log").open("wb") as log:
        return launch(
            [sys.executable, "-c", code], cwd=tmp_path, env=dict(os.environ), log=log
        )


def test_normal_exit(tmp_path: Path) -> None:
    code = "import sys; print('stdout'); print('stderr', file=sys.stderr); sys.exit(77)"
    with start(tmp_path, code) as child:
        assert child.wait(10) == 77
        assert child.poll() == 77
    assert sorted((tmp_path / "child.log").read_text().splitlines()) == [
        "stderr",
        "stdout",
    ]


def test_timeout_and_sibling(tmp_path: Path) -> None:
    with start(tmp_path, SLEEP) as sibling:
        with pytest.raises(subprocess.TimeoutExpired), start(tmp_path, SLEEP) as child:
            child.wait(0.1)
        assert sibling.poll() is None
    assert sibling.poll() == 1


def test_parent_exits_first(tmp_path: Path) -> None:
    pidfile = tmp_path / "grandchild.pid"
    stand_in = f"import os, pathlib; pathlib.Path({str(pidfile)!r}).write_text(str(os.getpid())); {SLEEP}"
    code = (
        "import subprocess, sys; "
        f"subprocess.Popen([sys.executable, '-c', {stand_in!r}])"
    )
    handle = None
    try:
        with start(tmp_path, code) as child:
            assert child.wait(10) == 0
            handle = _winapi.OpenProcess(
                _winapi.SYNCHRONIZE, False, wait_for_pid(pidfile)
            )
            assert child.active_processes() >= 1
        assert process_job._wait(handle, 5)
    finally:
        if handle is not None:
            _winapi.CloseHandle(handle)


def test_job_at_process_creation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    create = process_job._kernel.CreateProcessW
    observed: list[bool] = []
    jobs: list[int] = []
    set_attribute = process_job._set_attribute
    in_job = process_job._kernel.IsProcessInJob
    in_job.argtypes = [W.HANDLE, W.HANDLE, C.POINTER(W.BOOL)]

    def capture_job(attributes: Any, key: int, handles: Any) -> None:
        if key == 0x0002000D:
            jobs.append(handles[0])
        set_attribute(attributes, key, handles)

    def capture(*args: Any) -> int:
        result = create(*args)
        if result:
            member = W.BOOL()
            if jobs:
                assert in_job(args[-1]._obj.hProcess, jobs[0], C.byref(member))
            observed.append(bool(member.value))
        return int(result)

    monkeypatch.setattr(process_job, "_set_attribute", capture_job)
    monkeypatch.setattr(process_job._kernel, "CreateProcessW", capture)
    with start(tmp_path, SLEEP) as child:
        assert not os.get_handle_inheritable(child._job)
        assert observed == [True]


def test_assignment_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Invalid job handle in the creation attribute. The kernel rejects the entire launch.
    set_attribute = process_job._set_attribute

    def invalid_job(attributes: Any, key: int, handles: Any) -> None:
        if key == process_job._JOB_LIST:
            handles[0] = 0
        set_attribute(attributes, key, handles)

    monkeypatch.setattr(process_job, "_set_attribute", invalid_job)
    with pytest.raises(OSError, match="CreateProcessW"):
        start(tmp_path, "open('ran', 'w').close()")
    assert not (tmp_path / "ran").exists()


def test_interrupted_start(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    create = process_job._create
    handles: list[int] = []

    def interrupt(*args: Any) -> None:
        create(*args)
        handles.append(
            _winapi.OpenProcess(_winapi.SYNCHRONIZE, False, args[-1].dwProcessId)
        )
        raise KeyboardInterrupt

    monkeypatch.setattr(process_job, "_create", interrupt)
    try:
        with pytest.raises(KeyboardInterrupt):
            start(tmp_path, SLEEP)
        assert process_job._wait(handles[0], 5)
    finally:
        for handle in handles:
            _winapi.CloseHandle(handle)


def wait_for_pid(path: Path, timeout: float = 15) -> int:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.exists() and (value := path.read_text()).isdigit():
            return int(value)
        time.sleep(0.05)
    raise AssertionError("Stand-in did not publish a PID")


def test_abrupt_owner_exit(tmp_path: Path) -> None:
    pidfile = tmp_path / "child.pid"
    code = f"import os, pathlib; pathlib.Path({str(pidfile)!r}).write_text(str(os.getpid())); {SLEEP}"
    owner_code = (
        f"import sys; sys.path.insert(0, {str(Path(process_job.__file__).parent)!r}); "
        "import os; from pathlib import Path; from process_job import launch; "
        f"job=launch([sys.executable, '-c', {code!r}], cwd=Path.cwd(), "
        "env=dict(os.environ), log=open('owner.log', 'wb')); "
        f"{SLEEP}"
    )
    with StandInProcess([sys.executable, "-c", owner_code], cwd=tmp_path) as owner:
        try:
            child = _winapi.OpenProcess(
                _winapi.SYNCHRONIZE, False, wait_for_pid(pidfile)
            )
            try:
                owner.kill()
                owner.wait(10)
                assert process_job._wait(child, 5)
            finally:
                _winapi.CloseHandle(child)
        finally:
            if owner.poll() is None:
                owner.kill()


class _BrowserFixture(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        body = b"<title>Harness synthetic loopback</title>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class _JobPids(C.Structure):
    _fields_ = [
        ("assigned", W.DWORD),
        ("listed", W.DWORD),
        ("pids", C.c_size_t * 64),
    ]


def _member_handles(child: JobProcess, files: ExitStack) -> dict[int, str]:
    members = _JobPids()
    assert process_job._kernel.QueryInformationJobObject(
        child._job, 3, C.byref(members), C.sizeof(members), None
    )
    assert members.assigned == members.listed
    image_name = process_job._kernel.QueryFullProcessImageNameW
    image_name.argtypes = [W.HANDLE, W.DWORD, W.LPWSTR, C.POINTER(W.DWORD)]
    is_member = process_job._kernel.IsProcessInJob
    is_member.argtypes = [W.HANDLE, W.HANDLE, C.POINTER(W.BOOL)]
    handles = {}
    for pid in members.pids[: members.listed]:
        try:
            handle = _winapi.OpenProcess(
                _winapi.SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION, False, pid
            )
        except OSError as error:
            if error.winerror == 87:  # The member exited after enumeration.
                continue
            raise
        files.callback(_winapi.CloseHandle, handle)
        member = W.BOOL()
        if not is_member(handle, child._job, C.byref(member)):
            assert process_job._wait(handle, 0)
            continue
        if not member.value:
            continue  # The PID was reused after enumeration.
        path = C.create_unicode_buffer(32768)
        size = W.DWORD(len(path))
        if image_name(handle, 0, path, C.byref(size)):
            handles[handle] = Path(path.value).name.lower()
        else:
            # The process can be exiting before its handle becomes signaled.
            handles[handle] = "<image unavailable>"
    return handles


@pytest.mark.parametrize("forced", [False, True], ids=["normal", "forced"])
def test_firefox_loopback_cleanup(tmp_path: Path, forced: bool) -> None:
    ready = tmp_path / "ready"
    finish = tmp_path / "finish"
    with LoopbackHTTPServer((HOST, 0), _BrowserFixture) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            code = f"""
import os
import time
from pathlib import Path
from playwright.sync_api import sync_playwright

with sync_playwright() as playwright:
    browser = playwright.firefox.launch()
    page = browser.new_page()
    page.goto('http://{HOST}:{server.server_port}')
    assert page.title() == 'Harness synthetic loopback'
    Path({str(ready)!r}).write_text(str(os.getpid()))
    deadline = time.monotonic() + 60
    while not Path({str(finish)!r}).exists() and time.monotonic() < deadline:
        time.sleep(0.05)
    browser.close()
"""
            with ExitStack() as observed:
                with start(tmp_path, code) as child:
                    wait_for_pid(ready, timeout=60)
                    handles = _member_handles(child, observed)
                    assert {"python.exe", "node.exe", "firefox.exe"} <= set(
                        handles.values()
                    )
                    if not forced:
                        finish.touch()
                        assert child.wait(30) == 0
                still_running = [
                    name
                    for handle, name in handles.items()
                    if not process_job._wait(handle, 5)
                ]
                assert not still_running
        finally:
            server.shutdown()
            thread.join(5)
