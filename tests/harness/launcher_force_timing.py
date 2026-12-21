"""Time the launcher's force stop and its check with a browser in the tree (W15).

Windows only. Starts the launcher's real `ProcessGroup` (a private job) with one
synthetic worker that opens headless Firefox on a loopback page and ignores every
stop request, then times `_kill_verified`: from the force until the job holds no
process. No shop, account, database or dotenv file is used.

`--mode deadline` measures instead what the real clock adds to an exact stop limit: a
group that nothing can end makes every force fail, so the launcher's own deadline is the
only thing that ends `_shut_down`. What remains is Windows returning from sleeps and
the last check.

    uv run --locked python tests/harness/launcher_force_timing.py --runs 5 --out <file>
    uv run --locked python tests/harness/launcher_force_timing.py --mode deadline \
        --runs 20 --out <file>
"""

from __future__ import annotations

import argparse
import ctypes
import json
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any, cast

from loopback import LoopbackHTTPServer

PROJECT = Path(__file__).resolve().parents[2]
_WORKER = """
import sys, time
from pathlib import Path
from playwright.sync_api import sync_playwright
with sync_playwright() as playwright:
    browser = playwright.firefox.launch(headless=True)
    page = browser.new_page()
    page.goto(sys.argv[2])
    Path(sys.argv[1]).touch()
    time.sleep(600)  # Never looks at a stop request.
"""
_PAGE = b"<!doctype html><title>force timing</title><p>loopback"


class _Page(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        return

    def do_GET(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(_PAGE)))
        self.end_headers()
        self.wfile.write(_PAGE)


def _active(group: Any) -> int:
    counts = (ctypes.c_uint32 * 12)()  # JOBOBJECT_BASIC_ACCOUNTING_INFORMATION
    group._check(
        group._kernel.QueryInformationJobObject(
            group._job, 1, counts, ctypes.sizeof(counts), None
        ),
        "QueryInformationJobObject",
    )
    return int(counts[10])  # ActiveProcesses


def run_once(origin: str, scratch: Path) -> dict[str, float | int | bool]:
    import taskbot_serve

    worker = scratch / "worker.py"
    worker.write_text(_WORKER, encoding="utf-8")
    ready = scratch / "ready"
    ready.unlink(missing_ok=True)
    group = taskbot_serve.ProcessGroup()
    try:
        group.start(
            [sys.executable, str(worker), str(ready), origin],
            cwd=scratch,
            stdin=subprocess.DEVNULL,
        )
        deadline = time.monotonic() + 60
        while not ready.exists():
            if time.monotonic() >= deadline or group.launched_ended():
                raise RuntimeError("The synthetic worker did not open its browser")
            time.sleep(0.05)
        before = _active(group)
        started = time.perf_counter()
        ended = taskbot_serve._kill_verified(
            group, time.monotonic() + taskbot_serve.KILL_LIMIT_SECONDS
        )
        took = time.perf_counter() - started
        return {
            "processes_before": before,
            "force_and_check_s": round(took, 4),
            "verified_empty": ended and _active(group) == 0,
        }
    finally:
        group.kill()
        group.close()


class _NeverEmpty:
    """A group that no force can end: only the deadline ends the stop."""

    def __init__(self) -> None:
        self.kills: list[float] = []

    def kill(self) -> None:
        self.kills.append(time.monotonic())

    def empty(self) -> bool:
        return False

    def launched_ended(self) -> bool:
        return False


def deadline_once(scratch: Path, run: int, limit: float) -> dict[str, float]:
    import taskbot_serve

    control = scratch / f"deadline-{run}"
    control.mkdir()
    group = _NeverEmpty()
    asked = time.monotonic()
    try:
        taskbot_serve._shut_down(cast(Any, group), control, limit, asked_at=asked)
    except RuntimeError:
        failed = time.monotonic()
    else:
        raise RuntimeError("The stop ended without its deadline")
    (kill,) = group.kills
    force_at = asked + limit - taskbot_serve.KILL_LIMIT_SECONDS
    return {
        "force_late_ms": round((kill - force_at) * 1000, 3),
        "end_late_ms": round((failed - asked - limit) * 1000, 3),
    }


def deadlines(runs: int, out: Path) -> int:
    """What a real clock adds to the launcher's exact deadlines, in milliseconds."""
    import taskbot_serve

    taskbot_serve.KILL_LIMIT_SECONDS = 1.0  # A 3 s limit, the force 1 s before it.
    results: list[dict[str, float]] = []
    with tempfile.TemporaryDirectory(prefix="taskbot-deadline-") as folder:
        for run in range(runs):
            result = deadline_once(Path(folder), run, 3.0)
            results.append(result)
            print(f"run {run + 1}: {result}", flush=True)
    summary: dict[str, dict[str, float]] = {}
    for name in ("force_late_ms", "end_late_ms"):
        values = [result[name] for result in results]
        summary[name] = {
            "median": statistics.median(values),
            "min": min(values),
            "max": max(values),
        }
    print(summary)
    out.write_text(
        json.dumps({"runs": results, "summary": summary}, indent=1) + "\n",
        encoding="utf-8",
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--mode", choices=("force", "deadline"), default="force")
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--out", type=Path, required=True)
    arguments = parser.parse_args()
    if sys.platform != "win32":
        parser.error("The launcher's private job needs Windows.")
    sys.path.insert(0, str(PROJECT))
    if arguments.mode == "deadline":
        return deadlines(arguments.runs, arguments.out)
    server = LoopbackHTTPServer(("127.0.0.1", 0), _Page)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    results: list[dict[str, float | int | bool]] = []
    try:
        with tempfile.TemporaryDirectory(prefix="taskbot-force-timing-") as folder:
            for run in range(arguments.runs):
                result = run_once(
                    f"http://127.0.0.1:{server.server_port}/", Path(folder)
                )
                results.append(result)
                print(f"run {run + 1}: {result}", flush=True)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(5)
    times = [float(result["force_and_check_s"]) for result in results]
    summary = {
        "median_s": statistics.median(times),
        "min_s": min(times),
        "max_s": max(times),
        "all_verified_empty": all(result["verified_empty"] for result in results),
    }
    print(summary)
    arguments.out.write_text(
        json.dumps({"runs": results, "summary": summary}, indent=1) + "\n",
        encoding="utf-8",
    )
    return 0 if summary["all_verified_empty"] else 1


if __name__ == "__main__":
    sys.exit(main())
