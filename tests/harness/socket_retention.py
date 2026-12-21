"""Measure the WebSocket references a Rekap shadow session keeps (F747).

Loopback only: a standard-library HTTP and WebSocket server on 127.0.0.1 and
headless Firefox through the real `PlaywrightSession`. No shop, account,
database or dotenv file is used. Windows only, like the owner's computer.

    uv run --locked python tests/harness/socket_retention.py --runs 5 --out <file>

Four scenarios share one page and one load:

- ``off-steady`` and ``off-reconnect``: shadow off, the page talks to the server.
- ``on-steady`` and ``on-reconnect``: shadow on, the session proxies the sockets.
- ``on-reconnect-noread``: as ``on-reconnect``, but the session ends without the
  read mode, as when diagnostics keep the shadow off or the run fails first.

``reconnect`` makes the server close the page's socket ``groups x reconnects``
times; the page opens a new one each time. ``steady`` keeps one socket for the
same wall time. The teardown checkpoint is taken after the session has
closed, holding nothing but the session object. Each checkpoint records the session's endpoint pairs, the
``WebSocketRoute`` objects alive in Python and in Playwright's object registry,
open connections at the server, and memory and handles of Python, the
Playwright driver and Firefox. The summary gives median and range per
checkpoint across runs.
"""

from __future__ import annotations

import argparse
import base64
import ctypes
import gc
import hashlib
import json
import os
import socket
import statistics
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from ctypes import wintypes
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

from loopback import LoopbackHTTPServer

PROJECT = Path(__file__).resolve().parents[2]
SCENARIOS = (
    "off-steady",
    "off-reconnect",
    "on-steady",
    "on-reconnect",
    "on-reconnect-noread",
)
_ACCEPT_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
_CLOSE_FRAME = b"\x88\x02\x03\xe8"  # Close, code 1000, unmasked (server side).
# Reconnects as soon as the server closes, like a live app that keeps its socket.
_PAGE = b"""<!doctype html><title>socket retention</title><script>
const url = location.origin.replace('http', 'ws') + '/socket';
function open() { const ws = new WebSocket(url); ws.onclose = () => setTimeout(open, 10); }
open();
</script>"""
_STEADY_WAIT_MS = 60  # About one reconnect on this loopback page.
_TIMEOUT_S = 15.0


class _SocketServer(LoopbackHTTPServer):
    """Serve the page and accept WebSockets; count open connections."""

    daemon_threads = True

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.lock = threading.Lock()
        self.connections: set[socket.socket] = set()
        self.handshakes = 0

    @property
    def origin(self) -> str:
        return f"http://127.0.0.1:{self.server_port}"

    @property
    def open_count(self) -> int:
        with self.lock:
            return len(self.connections)

    def hold(self, connection: socket.socket) -> None:
        with self.lock:
            self.connections.add(connection)
            self.handshakes += 1
        connection.settimeout(0.05)
        try:
            while True:
                try:
                    data = connection.recv(4096)
                except TimeoutError:
                    continue
                except OSError:
                    break
                if not data:
                    break
                if data[0] & 0x0F == 0x8:  # The browser closes: answer and end.
                    with suppress(OSError):
                        connection.sendall(_CLOSE_FRAME)
                    break
        finally:
            with self.lock:
                self.connections.discard(connection)
            with suppress(OSError):
                connection.shutdown(socket.SHUT_RDWR)

    def drop_all(self) -> None:
        """Close every open socket from the server side."""
        with self.lock:
            connections = list(self.connections)
        for connection in connections:
            with suppress(OSError):
                connection.sendall(_CLOSE_FRAME)
                connection.shutdown(socket.SHUT_RDWR)


class _Handler(BaseHTTPRequestHandler):
    server: _SocketServer
    protocol_version = "HTTP/1.1"  # Browsers refuse an HTTP/1.0 upgrade.

    def log_message(self, format: str, *args: Any) -> None:
        return

    def do_GET(self) -> None:
        if self.path == "/":
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(_PAGE)))
            self.end_headers()
            self.wfile.write(_PAGE)
            return
        if self.path == "/socket" and "Sec-WebSocket-Key" in self.headers:
            key = self.headers["Sec-WebSocket-Key"] + _ACCEPT_GUID
            accept = base64.b64encode(hashlib.sha1(key.encode()).digest()).decode()
            self.send_response_only(101)
            self.send_header("Upgrade", "websocket")
            self.send_header("Connection", "Upgrade")
            self.send_header("Sec-WebSocket-Accept", accept)
            self.end_headers()
            self.close_connection = True
            self.server.hold(self.connection)
            return
        self.send_error(404)


# --- Process figures (Windows) -------------------------------------------------


class _MemoryCounters(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("PageFaultCount", wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
        ("PrivateUsage", ctypes.c_size_t),
    ]


class _ProcessEntry(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * 260),
    ]


def _kernel() -> Any:
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.GetProcessHandleCount.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(wintypes.DWORD),
    ]
    kernel.K32GetProcessMemoryInfo.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(_MemoryCounters),
        wintypes.DWORD,
    ]
    kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    for name in ("Process32FirstW", "Process32NextW"):
        getattr(kernel, name).argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(_ProcessEntry),
        ]
    return kernel


_KERNEL: Any = _kernel() if sys.platform == "win32" else None


def _figures(handle: int) -> dict[str, int]:
    counters = _MemoryCounters()
    counters.cb = ctypes.sizeof(counters)
    handles = wintypes.DWORD()
    if not _KERNEL.K32GetProcessMemoryInfo(
        handle, ctypes.byref(counters), counters.cb
    ) or not _KERNEL.GetProcessHandleCount(handle, ctypes.byref(handles)):
        return {"private": 0, "working_set": 0, "handles": 0}
    return {
        "private": int(counters.PrivateUsage),
        "working_set": int(counters.WorkingSetSize),
        "handles": int(handles.value),
    }


def _descendants() -> dict[str, dict[str, int]]:
    """Memory and handles of this process's descendants, per program name.

    Read-only. Parent links come from one snapshot; this process is alive, so
    its own ID is not reused while the snapshot is read.
    """
    snapshot = _KERNEL.CreateToolhelp32Snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
    entries: list[tuple[int, int, str]] = []
    try:
        entry = _ProcessEntry()
        entry.dwSize = ctypes.sizeof(entry)
        ok = _KERNEL.Process32FirstW(snapshot, ctypes.byref(entry))
        while ok:
            entries.append(
                (
                    int(entry.th32ProcessID),
                    int(entry.th32ParentProcessID),
                    entry.szExeFile.lower(),
                )
            )
            ok = _KERNEL.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        _KERNEL.CloseHandle(snapshot)
    children: dict[int, list[tuple[int, str]]] = {}
    for pid, parent, name in entries:
        if pid != parent:
            children.setdefault(parent, []).append((pid, name))
    totals: dict[str, dict[str, int]] = {}
    pending = [os.getpid()]
    while pending:
        for pid, name in children.get(pending.pop(), []):
            pending.append(pid)
            group = {"node.exe": "driver", "firefox.exe": "browser"}.get(name)
            if group is None:
                continue
            handle = _KERNEL.OpenProcess(0x1000 | 0x0010, False, pid)
            if not handle:
                continue
            try:
                figures = _figures(handle)
            finally:
                _KERNEL.CloseHandle(handle)
            total = totals.setdefault(
                group, {"processes": 0, "private": 0, "working_set": 0, "handles": 0}
            )
            total["processes"] += 1
            for key, value in figures.items():
                total[key] += value
    return totals


# --- Measurement ---------------------------------------------------------------


def _route_types() -> tuple[type, type]:
    from playwright._impl._network import WebSocketRoute as ImplRoute
    from playwright.sync_api import WebSocketRoute

    return ImplRoute, WebSocketRoute


def _sample(
    label: str,
    session: Any,
    server: _SocketServer,
    connection: Any,
    **extra: object,
) -> dict[str, object]:
    gc.collect()
    impl_route, sync_route = _route_types()
    objects = gc.get_objects()
    registry = getattr(connection, "_objects", {})
    descendants = _descendants()
    return {
        "checkpoint": label,
        "pairs": len(session._shop_sockets),
        "routes_python": sum(type(item) is impl_route for item in objects),
        "wrappers_python": sum(type(item) is sync_route for item in objects),
        "routes_registry": sum(
            type(item) is impl_route for item in list(registry.values())
        ),
        "server_open": server.open_count,
        "handshakes": server.handshakes,
        "python": _figures(_KERNEL.GetCurrentProcess()),
        "driver": descendants.get("driver", {}),
        "browser": descendants.get("browser", {}),
        **extra,
    }


def _wait(page: Any, condition: Callable[[], bool]) -> None:
    deadline = time.monotonic() + _TIMEOUT_S
    while not condition():
        if time.monotonic() >= deadline:
            raise TimeoutError("The loopback page did not reach the expected state")
        page.wait_for_timeout(5)  # Sync Playwright delivers events inside its calls.


def run_once(scenario: str, groups: int, reconnects: int) -> list[dict[str, object]]:
    from src.web_automation.browser_session.playwright_session import (
        PlaywrightSession,
    )

    shadow = scenario.startswith("on-")
    reconnecting = "-reconnect" in scenario
    read = not scenario.endswith("-noread")
    samples: list[dict[str, object]] = []
    with _serving() as server:
        session = PlaywrightSession(
            cast(Any, SimpleNamespace(headless=True)), rekap_shadow=shadow
        )
        with session:
            page = session.require_page()
            connection = page._impl_obj._connection
            page.goto(server.origin + "/")
            _wait(page, lambda: server.open_count == 1)
            page.wait_for_timeout(200)
            samples.append(_sample("warmup", session, server, connection))
            for group in range(1, groups + 1):
                for _ in range(reconnects):
                    if reconnecting:
                        before = server.handshakes
                        server.drop_all()
                        _wait(
                            page,
                            lambda before=before: (
                                server.handshakes > before  # type: ignore[misc]
                                and server.open_count == 1
                            ),
                        )
                    else:
                        page.wait_for_timeout(_STEADY_WAIT_MS)
                page.wait_for_timeout(200)
                samples.append(_sample(f"group{group}", session, server, connection))
            if read:
                handshakes = server.handshakes
                started = time.perf_counter()
                entered = session.prepare_rekap_shadow()
                prepare_ms = (time.perf_counter() - started) * 1000
                page.wait_for_timeout(500)  # The page tries to reconnect meanwhile.
                samples.append(
                    _sample(
                        "read",
                        session,
                        server,
                        connection,
                        read_mode=entered,
                        prepare_ms=round(prepare_ms, 2),
                        handshakes_in_read=server.handshakes - handshakes,
                    )
                )
            del page, connection  # Only the session may keep anything now.
        samples.append(_sample("teardown", session, server, None))
    return samples


@contextmanager
def _serving() -> Iterator[_SocketServer]:
    server = _SocketServer()
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.drop_all()
        server.shutdown()
        server.server_close()
        thread.join(5)


_METRICS: tuple[tuple[str, ...], ...] = (
    ("pairs",),
    ("routes_python",),
    ("routes_registry",),
    ("server_open",),
    ("handshakes",),
    ("prepare_ms",),
    ("handshakes_in_read",),
    ("python", "private"),
    ("python", "handles"),
    ("driver", "private"),
    ("driver", "handles"),
    ("browser", "private"),
    ("browser", "handles"),
)


def _value(sample: dict[str, object], path: tuple[str, ...]) -> float | None:
    value: object = sample
    for key in path:
        if not isinstance(value, dict) or key not in value:
            return None
        value = value[key]
    return float(value) if isinstance(value, int | float) else None


def summarize(
    results: dict[str, list[list[dict[str, object]]]],
) -> dict[str, dict[str, dict[str, dict[str, float]]]]:
    """Median, minimum and maximum of each figure, per scenario and checkpoint."""
    summary: dict[str, dict[str, dict[str, dict[str, float]]]] = {}
    for scenario, runs in results.items():
        per_checkpoint: dict[str, dict[str, dict[str, float]]] = {}
        for index, first in enumerate(runs[0]):
            label = str(first["checkpoint"])
            figures: dict[str, dict[str, float]] = {}
            for path in _METRICS:
                values = [
                    value
                    for run in runs
                    if (value := _value(run[index], path)) is not None
                ]
                if values:
                    figures[".".join(path)] = {
                        "median": statistics.median(values),
                        "min": min(values),
                        "max": max(values),
                    }
            per_checkpoint[label] = figures
        summary[scenario] = per_checkpoint
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--groups", type=int, default=5)
    parser.add_argument("--reconnects", type=int, default=40)
    parser.add_argument("--scenario", choices=SCENARIOS, action="append")
    parser.add_argument("--out", type=Path, required=True)
    arguments = parser.parse_args()
    if sys.platform != "win32":
        parser.error("The process figures need Windows.")
    for name in ("TASKBOT_INTERACTION_DEBUG", "DEBUG", "PWDEBUG"):
        if os.environ.get(name):
            parser.error(f"Unset {name}: it keeps the session out of read mode.")
    sys.path.insert(0, str(PROJECT))
    results: dict[str, list[list[dict[str, object]]]] = {}
    for scenario in arguments.scenario or SCENARIOS:
        for run in range(arguments.runs):
            started = time.perf_counter()
            samples = run_once(scenario, arguments.groups, arguments.reconnects)
            results.setdefault(scenario, []).append(samples)
            print(
                f"{scenario} run {run + 1}: {time.perf_counter() - started:.1f} s, "
                f"pairs {[sample['pairs'] for sample in samples]}",
                flush=True,
            )
    arguments.out.write_text(
        json.dumps(
            {
                "groups": arguments.groups,
                "reconnects": arguments.reconnects,
                "runs": arguments.runs,
                "summary": summarize(results),
                "results": results,
            },
            indent=1,
        )
        + "\n",
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
