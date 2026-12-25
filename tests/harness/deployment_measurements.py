"""Measure the packaged backend, large reports and the GUI as they run on this PC (issue #22).

    uv run --locked python tests/harness/deployment_measurements.py <new folder> <ZIP> --parts runs

The ZIP comes from `scripts/backend_package/build.py`. `package_rehearsal.py` gives the
isolated home, the private PostgreSQL server and the refused ports; every row is synthetic,
and TaskBot itself is not changed. Nothing else should be busy on the PC meanwhile.

- `runs`: start, rest, one run, two operators at the same time, stop. Five times.
- `day`: two operators at the same time with 100 customers each, to see whether memory
  grows. About 15 minutes; for a median, five times with a new folder each.
- `reports`: `GET /v1/runs/{id}/items` for three sizes, and the GUI with the largest one.
- `starts`: how long the GUI needs to its first window and to its dashboard, in four cases.
  None of them is the first start after a restart of the PC. That needs a person.

`reports` and `starts` need the GUI built with its `bench` feature, and `starts` its fixture:
see "Benchmark" in `gui/README.md`. The folder keeps `summary.json`, also after a failure.
"""

import argparse
import ctypes as C
import json
import msvcrt
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from hashlib import file_digest
from http.client import HTTPConnection
from pathlib import Path
from statistics import median
from typing import Any, cast
from uuid import UUID, uuid4

from adoption_rehearsal import Evidence, RehearsalFailed, revision
from disposable_cluster import HOST
from isolation import PROJECT, check_dotenv
from limited_logins import OPERATORS
from maintenance_acceptance import STANDING, prepare, served
from memory_watch import Usage, mebibytes, readable, total, usages, watching
from package_rehearsal import (
    Pilot,
    finished,
    free_port,
    seconds_to_health,
    set_trap,
    start,
    stop,
    unpack,
    wait_for,
)
from process_watch import contain, members
from puzzle_shop import PuzzleShop

ROUNDS = 5
SETTLE = 5  # Seconds, as in gui/bench/measure.ps1.
SALES, OVER_QUOTA = 3, 1  # Customers of one operator in a measured run.
DAY = 100  # Customers of each operator, as many as in Rekap pilot 6.
# A usual run, more than six hours of work for one operator, and the largest batch.
ROWS = (300, 3_000, 50_000)
RELEASE = PROJECT / "gui/target/release"
# The fixed values of the GUI's `bench` feature: gui/src/synthetic.rs and gui/src/bench.rs.
TOKEN = "taskbot-synthetic-fixture-bearer-v1"
BENCH_RUN = UUID(int=0xF175_0000_0000_4000_8000_0000_0000_0000)
GUI = RELEASE / "taskbot-gui.exe"
_kernel = C.WinDLL("kernel32", use_last_error=True)
_kernel.CreateFileW.restype = C.c_void_p
_INVALID = C.c_void_p(-1).value


def spread(values: list[float]) -> dict[str, float]:
    return {
        "median": round(median(values), 2),
        "lowest": round(min(values), 2),
        "highest": round(max(values), 2),
        "runs": len(values),
    }


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Median and range of every number that all rows have, also in nested parts."""
    found: dict[str, Any] = {}
    for name, first in rows[0].items():
        values = [row.get(name) for row in rows]
        if isinstance(first, dict) and all(isinstance(value, dict) for value in values):
            if inner := summarize(cast("list[dict[str, Any]]", values)):
                found[name] = inner
        elif all(isinstance(value, int | float) for value in values):
            found[name] = spread(cast("list[float]", values))
    return found


# --- The backend ------------------------------------------------------------------------------


def customers(operator: str, first: int, count: int) -> list[str]:
    """Made-up numbers that the database does not know: a batch takes only such ones."""
    block = 1000 if operator == "operator_01" else 5000
    return [f"357305010100{block + first + index:04}" for index in range(count)]


def parts_of(pilot: Pilot, known: set[int]) -> Callable[..., dict[str, Any]]:
    """The backend with everything it started, and the private PostgreSQL server."""

    def pick(found: dict[int, Usage]) -> dict[str, dict[int, Usage]]:
        ours = {pid: found[pid] for pid in members(pilot.job) if pid in found}
        server = {pid: use for pid, use in ours.items() if use.name == "postgres.exe"}
        backend = ours.keys() - known - server.keys()
        return {"backend": {pid: ours[pid] for pid in backend}, "postgresql": server}

    return pick


def batch(pilot: Pilot, operator: str, numbers: list[str]) -> str:
    status, batch = pilot.ask(
        "POST",
        f"/operators/{operator}/batches",
        {"customer_numbers": ",".join(numbers)},
        Idempotency_Key=str(uuid4()),
    )
    if status != 201 or batch["counts"]["pending"] != len(numbers):
        raise RehearsalFailed(f"The batch was not taken: {status} {batch}")
    return str(batch["batch_id"])


def queue(pilot: Pilot, batches: dict[str, str]) -> list[str]:
    """In one request, so that the worker takes the runs together.

    With one request for each operator it may look in between. The later run then waits until
    the earlier one has ended.
    """
    status, found = pilot.ask(
        "POST", "/runs", {"batch_ids": batches}, Idempotency_Key=str(uuid4())
    )
    if status != 202 or len(found["runs"]) != len(batches):
        raise RehearsalFailed(f"The runs were not queued: {status} {found}")
    return [str(run["run_id"]) for run in found["runs"]]


def measured_run(
    pilot: Pilot, shop: PuzzleShop, known: set[int], lists: dict[str, list[str]]
) -> tuple[dict[str, Any], list[tuple[float, float]]]:
    """Queue one run per operator at once. Every sale must be a real one for the shop."""
    shop.forget()
    batches = {name: batch(pilot, name, listed) for name, listed in lists.items()}
    with watching(parts_of(pilot, known)) as watch:
        began = time.perf_counter()
        runs = [finished_run(pilot, run) for run in queue(pilot, batches)]
        seconds = time.perf_counter() - began
    expected = [
        [operator, number]
        for operator, listed in lists.items()
        for number in listed
        if number not in shop.over_quota
    ]
    skips = sum(map(len, lists.values())) - len(expected)
    statuses = Counter(
        status for run in runs for status in reported(pilot, run, run["operator_id"])
    )
    pilot.seen.check(
        f"{len(lists)} run(s) at the same time",
        max(run["started_at"] for run in runs) < min(run["ended_at"] for run in runs),
    )
    pilot.seen.check(
        f"{len(expected)} sales and {skips} skips of {len(lists)} operator(s)",
        sorted(shop.receipts) == sorted(expected)
        and statuses == {"completed": len(expected), "skipped_max_kuota": skips},
        statuses=statuses,
        seconds=round(seconds, 1),
    )
    result = {
        "seconds_from_queueing_to_finished": round(seconds, 2),
        "looks": watch.looks,
        "longest_gap_ms": round(watch.longest_gap * 1000),
        **{name: group.result() for name, group in watch.groups.items()},
    }
    return result, watch.groups["backend"].course


def reported(pilot: Pilot, run: dict[str, Any], operator: str) -> list[str]:
    (items,) = (pilot.home / "reports").rglob(
        f"{run['report_run_id']}/operators/{operator}/items.jsonl"
    )
    lines = items.read_text(encoding="utf-8").splitlines()
    return [json.loads(line)["status"] for line in lines]


def finished_run(pilot: Pilot, run: str) -> dict[str, Any]:
    """`finished` gives up after 90 seconds, too early for a whole day."""
    while True:
        try:
            return finished(pilot, run)
        except RehearsalFailed:
            if pilot.get("/worker")["running_runs"] == 0:
                raise


def at_rest(pilot: Pilot, known: set[int]) -> dict[str, Any]:
    time.sleep(SETTLE)
    parts = parts_of(pilot, known)(usages())
    return {name: readable(total(found.values())) for name, found in parts.items()}


def set_up(pilot: Pilot) -> None:
    """The owner's settings: the dummy shop and a login for each operator."""
    version = pilot.get("/settings")["version"]
    statuses = [
        pilot.ask(
            "PATCH",
            "/settings",
            {"url_application": pilot.shop.origin, "headless": True},
            If_Match=f'"{version}"',
        )[0]
    ]
    for index, operator in enumerate(OPERATORS, 1):
        login = {
            "email": f"operator{index}@example.invalid",
            "pin": f"fixture-{index}",
        }
        path = f"/operators/{operator}/credentials"
        statuses.append(pilot.ask("PUT", path, login)[0])
    pilot.seen.check(
        "the settings are stored", statuses == [200, 204, 204], statuses=statuses
    )


@contextmanager
def running(pilot: Pilot) -> Iterator[tuple[set[int], float]]:
    known = members(pilot.job)
    answer = start(pilot, "the backend is healthy")
    try:
        yield known, seconds_to_health(answer)
    finally:
        stop(pilot, known)


def runs(pilot: Pilot, shop: PuzzleShop) -> dict[str, Any]:
    each, rows = SALES + OVER_QUOTA, []
    for turn in range(ROUNDS):
        with running(pilot) as (known, healthy):
            row: dict[str, Any] = {
                "seconds_to_healthy": healthy,
                "at_rest": at_rest(pilot, known),
            }
            for place, (name, operators) in enumerate(
                (
                    ("one_operator", ["operator_01"]),
                    ("two_operators", list(OPERATORS)),
                )
            ):
                lists = {
                    operator: customers(operator, (2 * turn + place) * each, each)
                    for operator in operators
                }
                row[name], _ = measured_run(pilot, shop, known, lists)
            row["at_rest_after_the_runs"] = at_rest(pilot, known)
        rows.append(row)
    return {"summary": summarize(rows), "rounds": rows}


def growth(course: list[tuple[float, float]], customers: int) -> dict[str, float]:
    """How much memory a long run adds, from its second minute to its last full one.

    The first minute is left out because the browsers still start in it, and the rest of the
    last one because they end in it.
    """
    end = course[-1][0]
    last = int(end // 60) - 1

    def level(minute: int) -> float:
        return median(mib for at, mib in course if minute <= at / 60 < minute + 1)

    added = level(last) - level(1)
    handled = customers * (last - 1) * 60 / end
    return {
        "second_minute_mib": round(level(1), 1),
        "last_full_minute_mib": round(level(last), 1),
        "mib_for_each_customer": round(added / handled, 2),
    }


def day(pilot: Pilot, shop: PuzzleShop) -> dict[str, Any]:
    lists = {operator: customers(operator, 1000, DAY) for operator in OPERATORS}
    with running(pilot) as (known, _):
        result, course = measured_run(pilot, shop, known, lists)
    return {
        "customers_of_each_operator": DAY,
        "growth": growth(course, DAY * len(OPERATORS)),
        **result,
        "private_mib_by_second": course,
    }


# --- Large reports ----------------------------------------------------------------------------


def write_report(pilot: Pilot, old: str, rows: int, run: UUID) -> None:
    """A copy of a real run's report with many more rows, and a finished run for it."""
    new = f"20261225_010203_{rows % 0x10000:04x}"
    (source,) = (pilot.home / "reports").rglob(old)
    target = pilot.home / "reports/2026/12/25" / new
    shutil.copytree(source, target)
    for file in target.rglob("*.json"):
        text = file.read_text(encoding="utf-8")
        file.write_text(text.replace(old, new), encoding="utf-8")
    (items,) = target.rglob("operator_01/items.jsonl")
    real = [json.loads(line) for line in items.read_text(encoding="utf-8").splitlines()]
    with items.open("w", encoding="utf-8", newline="\n") as stream:
        for index in range(rows):
            row = real[index % len(real)] | {"run_id": new, "nik": f"{index:016}"}
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
    pilot.trial.sql(
        "INSERT INTO taskbot_app.run (run_id, operator_id, source, idempotency_key, "
        "request_digest, status, report_run_id, submitted_at, started_at, ended_at) "
        "VALUES (%s, 'operator_01', 'batch', %s, '\\x00', 'completed', %s, "
        "now(), now(), now())",
        str(run),
        str(uuid4()),
        new,
    )


def fetch(pilot: Pilot, run: UUID) -> tuple[float, float, int, int]:
    connection = HTTPConnection(HOST, pilot.port, timeout=120)
    try:
        began = time.perf_counter()
        headers = {"Authorization": f"Bearer {pilot.token}"}
        connection.request("GET", f"/v1/runs/{run}/items", headers=headers)
        reply = connection.getresponse()
        first = time.perf_counter() - began
        body = reply.read()
        seconds = time.perf_counter() - began
    finally:
        connection.close()
    if reply.status != 200:
        raise RehearsalFailed(f"The report answered {reply.status}")
    return first, seconds, len(body), len(json.loads(body))


def reports(pilot: Pilot, _shop: PuzzleShop) -> dict[str, Any]:
    found: dict[str, Any] = {}
    ids = {rows: uuid4() for rows in ROWS} | {ROWS[-1]: BENCH_RUN}
    ((model,),) = pilot.trial.sql(
        "SELECT report_run_id FROM taskbot_app.run ORDER BY submitted_at LIMIT 1"
    )
    for rows, run in ids.items():
        write_report(pilot, model, rows, run)
        # A backend of its own for each size, so no size inherits another one's memory.
        with running(pilot) as (known, _):
            rest, answers = at_rest(pilot, known), []
            for _ in range(ROUNDS):
                with watching(parts_of(pilot, known), pause=0.005) as watch:
                    first, seconds, size, count = fetch(pilot, run)
                if count != rows:
                    raise RehearsalFailed(f"{count} rows instead of {rows}")
                answers.append(
                    {
                        "ms_to_the_first_byte": round(first * 1000, 1),
                        "ms": round(seconds * 1000, 1),
                        "backend": readable(watch.groups["backend"].peak),
                    }
                )
            found[f"{rows}_rows"] = {
                "mebibytes": mebibytes(size),
                "bytes_per_row": round(size / rows),
                "backend_at_rest": rest["backend"],
                "backend_after": at_rest(pilot, known)["backend"],
                "summary": summarize(answers),
                "requests": answers,
            }
            if rows == ROWS[-1]:
                origin = f"http://{HOST}:{pilot.port}"
                launches = [
                    launch(pilot.folder / f"gui-{turn}", origin, report=True)
                    for turn in range(ROUNDS)
                ]
                found["gui_with_the_largest"] = {
                    "summary": summarize(launches),
                    "launches": launches,
                }
    return found


# --- The GUI ----------------------------------------------------------------------------------


def ticks() -> int:
    """The clock of the GUI's markers."""
    now = C.c_longlong()
    _kernel.QueryPerformanceCounter(C.byref(now))
    return now.value


def ticks_per_second() -> int:
    rate = C.c_longlong()
    _kernel.QueryPerformanceFrequency(C.byref(rate))
    return rate.value


def launch(
    folder: Path, origin: str, report: bool = False, program: Path = GUI
) -> dict[str, Any]:
    """One start of the GUI up to its dashboard, and with `report` also the largest report.

    The address in the environment keeps it off the user's saved token, and a profile folder
    of its own off every other setting.
    """
    folder.mkdir()
    markers, signal = folder / "markers", folder / "signal"
    variables = {
        name: value
        for name, value in os.environ.items()
        if not name.upper().startswith("TASKBOT")
    }
    variables |= {
        "TASKBOT_GUI_API_ORIGIN": origin,
        "LOCALAPPDATA": str(folder),
        "APPDATA": str(folder),
        "TASKBOT_GUI_BENCH_MARKERS": str(markers),
        "TASKBOT_GUI_BENCH_TOKEN": TOKEN,
        "TASKBOT_GUI_BENCH_ACTION": "report",
        "TASKBOT_GUI_BENCH_PASTE_SIGNAL": str(signal),
    }
    read, began = disk_reads(), ticks()
    with subprocess.Popen([str(program)], cwd=folder, env=variables) as gui:

        def marker(name: str) -> int:
            def look() -> int | None:
                if gui.poll() is not None:
                    raise RehearsalFailed(f"The GUI ended before {name}")
                text = markers.read_text() if markers.exists() else ""
                found = re.search(rf"^{name} (\d+)$", text, re.MULTILINE)
                return int(found[1]) if found else None

            return wait_for(look, f"the GUI's {name}")

        def ms(start: int, end: int) -> float:
            return round((end - start) * 1000 / ticks_per_second(), 1)

        def mine() -> Usage:
            return usages()[gui.pid]

        try:
            row: dict[str, Any] = {
                "shell_ms": ms(began, marker("shell")),
                "dashboard_ms": ms(began, marker("dashboard")),
                "hard_faults": mine().hard_faults,
                "mib_read_from_the_disks": mebibytes(disk_reads() - read),
            }
            if report:
                time.sleep(SETTLE)
                row["dashboard_at_rest"] = readable(total([mine()]))
                with watching(
                    lambda found: {"gui": {gui.pid: found[gui.pid]}}, 0.005
                ) as watch:
                    asked = ticks()
                    signal.touch()
                    row["report_ms"] = ms(asked, marker("report_rendered"))
                    time.sleep(SETTLE)
                row["report"] = readable(watch.groups["gui"].peak)
                row["lifetime_peak_working_set_mib"] = mebibytes(
                    mine().peak_working_set
                )
                row["report_at_rest"] = readable(total([mine()]))
        finally:
            gui.kill()
    time.sleep(0.3)
    return row


class _Disk(C.Structure):
    """DISK_PERFORMANCE; only the first field is used."""

    _fields_ = [("read", C.c_longlong), ("rest", C.c_byte * 80)]


def disk_reads() -> int:
    """Bytes that all disks have read for anyone since Windows started.

    The hard faults of a program do not tell whether it started from the disk: Windows reads
    the files of a program that it knows ahead of it.
    """
    found = 0
    for number in range(16):
        disk = _kernel.CreateFileW(
            rf"\\.\PhysicalDrive{number}", 0, 3, None, 3, 0, None
        )
        if disk == _INVALID:
            continue
        numbers, size = _Disk(), C.c_ulong()
        try:
            if not _kernel.DeviceIoControl(
                C.c_void_p(disk),
                0x70020,  # IOCTL_DISK_PERFORMANCE
                None,
                0,
                C.byref(numbers),
                C.sizeof(numbers),
                C.byref(size),
                None,
            ):
                raise C.WinError(C.get_last_error())
        finally:
            _kernel.CloseHandle(C.c_void_p(disk))
        found += numbers.read
    return found


def forget_files(folder: Path) -> None:
    """Read so much of an empty file that Windows drops the other files from memory.

    It takes only memory that Windows counts as available, and changes no setting. What a
    running program uses stays in memory, so this is less than a restart of the PC.
    """
    empty = folder / "empty"
    available = _available()
    size = int(available * 1.1)
    chunk = 1 << 24
    try:
        with empty.open("wb") as stream:
            _extend(stream.fileno(), size)

        def read(part: int) -> None:
            buffer = bytearray(chunk)
            with empty.open("rb", buffering=0) as stream:
                for place in range(part * chunk, size, 8 * chunk):
                    stream.seek(place)
                    stream.readinto(buffer)

        readers = [threading.Thread(target=read, args=(part,)) for part in range(8)]
        for reader in readers:
            reader.start()
        for reader in readers:
            reader.join()
    finally:
        empty.unlink(missing_ok=True)


def _extend(file: int, size: int) -> None:
    """Make a file longer without a write: Python's `truncate` fills it with real zeros."""
    handle = C.c_void_p(msvcrt.get_osfhandle(file))
    if not (
        _kernel.SetFilePointerEx(handle, C.c_longlong(size), None, 0)
        and _kernel.SetEndOfFile(handle)
    ):
        raise C.WinError(C.get_last_error())


class _Memory(C.Structure):
    _fields_ = [
        ("length", C.c_ulong),
        ("load", C.c_ulong),
        *((name, C.c_ulonglong) for name in ("all", "available", "a", "b", "c", "d")),
        ("e", C.c_ulonglong),
    ]


def _available() -> int:
    memory = _Memory(length=C.sizeof(_Memory))
    if not _kernel.GlobalMemoryStatusEx(C.byref(memory)):
        raise C.WinError(C.get_last_error())
    return int(memory.available)


@contextmanager
def fixture(folder: Path, scenario: str) -> Iterator[str]:
    """The GUI's own synthetic API, on a port that Windows chooses."""
    folder.mkdir()
    with (
        (folder / "address").open("w") as output,
        subprocess.Popen(
            [str(RELEASE / "taskbot-fixture.exe"), scenario, "0"],
            stdout=output,
            cwd=folder,
        ) as program,
    ):
        try:

            def look() -> str | None:
                text = (folder / "address").read_text()
                return text.strip() if text.endswith("\n") else None

            yield wait_for(look, "the fixture")
        finally:
            program.kill()


def starts(folder: Path) -> dict[str, Any]:
    """A `new_file` is a copy that Windows has never started, as after an update of the GUI.

    `from_disk` means that Windows had to read the files again. `relaunch` is the start right
    after another one.
    """
    rows: dict[str, list[dict[str, Any]]] = {
        "new_file_from_disk": [],
        "known_file_from_disk": [],
        "relaunch": [],
        "new_file": [],
    }
    with fixture(folder / "fixture", "populated") as origin:
        launch(folder / "known", origin)
        for turn in range(ROUNDS):
            for name, launches in rows.items():
                program = GUI
                if name.startswith("new_file"):
                    program = folder / f"program-{name}-{turn}" / GUI.name
                    program.parent.mkdir()
                    shutil.copyfile(GUI, program)
                if name.endswith("from_disk"):
                    forget_files(folder)
                launches.append(
                    launch(folder / f"{name}-{turn}", origin, program=program)
                )
                if program != GUI:
                    shutil.rmtree(program.parent)
    return {
        name: {"summary": summarize(launches), "launches": launches}
        for name, launches in rows.items()
    }


# --- Everything ---------------------------------------------------------------------------------


@contextmanager
def deployed(
    folder: Path, archive: Path, postgres: Path, seen: Evidence, job: int
) -> Iterator[tuple[Pilot, PuzzleShop]]:
    name = archive.name.removesuffix("-win-amd64.zip")
    each = SALES + OVER_QUOTA
    numbers = {
        operator: customers(operator, 0, 2 * ROUNDS * each)
        + customers(operator, 1000, DAY)
        + customers(operator, 2000, each)
        for operator in OPERATORS
    }
    over = frozenset(
        number
        for listed in numbers.values()
        for number in listed
        if int(number[-4:]) % 1000 % each == SALES
    )
    (folder / "bench").mkdir()
    with (
        PuzzleShop(free_port(), numbers, over) as shop,
        served(folder / "bench", postgres) as bench,
    ):
        threading.Thread(target=shop.serve_forever, daemon=True).start()
        _, template = prepare(bench)
        rights = {login: STANDING for login in ("api", "preview")}
        with bench.trial(template, rights) as trial:
            pilot = Pilot(
                folder,
                name,
                name,
                seen,
                job,
                trial,
                cast(Any, shop),
                free_port(),
                postgres.resolve(),
                set(),
                TOKEN,
            )
            try:
                (pilot.home / "versions").mkdir(parents=True)
                set_trap(pilot)
                unpack(pilot, archive)
                chosen = pilot.type("activate", version=name)
                pilot.expect("the package is the active version", chosen, 0)
                pilot.write_settings()
                with running(pilot) as (known, _):
                    set_up(pilot)
                    # Not measured: Playwright checks a new browser at its first start.
                    first = customers("operator_01", 2000, each)
                    measured_run(pilot, shop, known, {"operator_01": first})
                yield pilot, shop
            finally:
                shop.shutdown()


def programs() -> dict[str, str]:
    found = {}
    for name in ("taskbot-gui.exe", "taskbot-fixture.exe"):
        if (RELEASE / name).exists():
            with (RELEASE / name).open("rb") as stream:
                found[name] = file_digest(stream, "sha256").hexdigest()
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("folder", type=Path, help="a new folder for the evidence")
    parser.add_argument("archive", type=Path, help="the ZIP of the backend package")
    parser.add_argument(
        "--parts",
        nargs="+",
        required=True,
        choices=("runs", "day", "reports", "starts"),
    )
    parser.add_argument(
        "--postgres",
        type=Path,
        default=Path(os.environ.get("PROGRAMFILES", "C:/Program Files"))
        / "PostgreSQL/18/bin",
    )
    chosen = parser.parse_args()
    check_dotenv(PROJECT)
    folder = chosen.folder.resolve()
    folder.mkdir(parents=True)
    seen, results = Evidence(), {}
    seen.facts.update(package=chosen.archive.name, **revision(), programs=programs())
    passed = False
    try:
        if "starts" in chosen.parts:
            results["starts"] = starts(folder)
        if backend := [part for part in chosen.parts if part != "starts"]:
            job = contain()
            archive = chosen.archive.resolve()
            with deployed(folder, archive, chosen.postgres, seen, job) as (pilot, shop):
                for part in backend:
                    measure = {"runs": runs, "day": day, "reports": reports}[part]
                    results[part] = measure(pilot, shop)
        passed = True
    finally:
        summary = {**seen.summary(), "finished": passed, "results": results}
        (folder / "summary.json").write_text(
            json.dumps(summary, indent=2, default=str), encoding="utf-8"
        )
        for name in ("trap", "stranger", "bench"):
            shutil.rmtree(folder / name, ignore_errors=True)
    print(f"Evidence: {folder / 'summary.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
