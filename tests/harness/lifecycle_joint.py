"""Joint lifecycle scenario: the backend dies after the click, a new one starts (W15).

The integration check of docs/plans/2026-12-12-plan-lifecycle.md: the supervisor dies
right after the sale's click, a replacement supervisor starts, the old executing child
finishes late, and the GUI asks to stop. This driver plays two GUI sessions with the
GUI's own contract (`gui/src/backend/mod.rs`): each starts
`uv run --locked python taskbot_serve.py --gui-control <folder>` in a clean checkout of
HEAD, holds the launcher's stdin pipe, writes `stop` in the folder and reads `finished`.

1. GUI A starts launcher A; one batch run for one synthetic customer is queued.
2. Supervisor A dies (exit 70) as soon as the dummy shop has the sale's click.
   Launcher A stops its API server and waits for the executing child, which goes on
   with the sale and is then held just before it records the run's result.
3. GUI A asks to stop. GUI B starts launcher B on the same database. Supervisor B
   takes the database lock and waits for the child; nothing about the run changes.
4. The child records its result late and ends. Launcher A proves its end. GUI B
   asks to stop and launcher B proves its end.

Checks: one click and one receipt at the shop, one quota receipt row, the run reaches
`completed` once and is never sent to review, nothing changes while B waits, every
process of both launchers is gone (their harness jobs are empty), and both `finished`
files say `stopped`. Everything is local: a loopback dummy shop, a disposable database
on the isolated cluster whose name matches the test allow-list, synthetic accounts, no
dotenv file. Every backend process starts through `joint_startup.py`, which ends it
before its body runs if the GUI rehearsal's guard does not load or, in the child that
sells, did not replace the database connection, the browser and the puzzle.

    python -I -B -X utf8 tests/harness/lifecycle_joint.py <project> <cluster> <result>
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from contextlib import ExitStack, closing
from pathlib import Path
from secrets import token_urlsafe
from typing import Any, cast
from uuid import uuid4

project, cluster, result_path = (Path(arg).resolve() for arg in sys.argv[1:])
sys.path.insert(0, str(project / "tests" / "harness"))
from api_http import request
from api_roles import grant_preview, install_schema, test_role
from entry import block_dotenv
from evidence import database_snapshot, dump
from isolation import (
    HOST,
    MAINTENANCE,
    PORT,
    PROJECT,
    check_dotenv,
    connect,
    database_name,
    disposable_database,
    system_environment,
)
from loopback import bind_loopback, isolated_port
from process_job import JobProcess, launch
from worker_shop import OPERATORS, QUEUES, WorkerHandler, WorkerShop

assert project == PROJECT
assert os.environ["PYTHON_DOTENV_DISABLED"] == "1"
assert HOST == "127.0.0.1" and PORT == 55432
check_dotenv(project)
sys.addaudithook(block_dotenv)
sys.path.insert(0, str(project))

from src.shared.credential_cipher import generate_key

CUSTOMER = QUEUES[0][0]  # operator_01's synthetic customer with a plain sale.
OPERATOR = OPERATORS[0]
GUARD = project / "gui" / "rehearsal" / "fixture_startup" / "sitecustomize.py"
# Copied as sitecustomize.py onto both backends' PYTHONPATH; it ends any process whose
# startup fails. Only launcher A's processes get JOINT_DIE_AFTER and JOINT_HOLD_FINISH,
# so only supervisor A dies and only child A is held.
STARTUP = project / "tests" / "harness" / "joint_startup.py"


class _ClickShop(WorkerShop):
    """The worker dummy shop; it marks the moment it answered the sale's click."""

    def __init__(self, clicked: Path) -> None:
        super().__init__(0)
        self.RequestHandlerClass = _ClickHandler
        self.clicked = clicked
        self.clicks = 0


class _ClickHandler(WorkerHandler):
    def do_POST(self) -> None:
        super().do_POST()
        if self.path == "/submit":
            shop = cast(_ClickShop, self.server)
            shop.clicks += 1
            shop.clicked.touch()


class _Gui:
    """One GUI session: it starts the launcher as the GUI does and holds its stdin."""

    def __init__(
        self, name: str, checkout: Path, root: Path, env: dict[str, str]
    ) -> None:
        self.name = name
        self.control = root / "local" / "TaskBot" / "gui" / "backend-logs" / name
        self.control.mkdir(parents=True)
        self.log = root / f"launcher-{name}.log"
        uv = shutil.which("uv", path=env["PATH"])
        assert uv is not None
        read, self.pipe = os.pipe()
        with open(read, "rb", buffering=0) as stdin, self.log.open("wb") as log:
            self.launcher: JobProcess = launch(
                [uv, "run", "--locked", "python", "taskbot_serve.py", "--gui-control"]
                + [str(self.control)],
                cwd=checkout,
                env=env,
                log=log,
                stdin=stdin,
            )

    def stop(self) -> None:
        (self.control / "stop").touch()

    def finished(self) -> str | None:
        path = self.control / "finished"
        return path.read_text(encoding="ascii") if path.exists() else None

    def backend_log(self) -> str:
        path = self.control / "backend.log"
        return (
            path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""
        )

    def launcher_log(self) -> str:
        return self.log.read_text(encoding="utf-8", errors="replace")

    def close(self) -> None:
        if self.pipe != -1:
            os.close(self.pipe)
            self.pipe = -1
        self.launcher.close()


def wait_for[T](
    fetch: Callable[[], T], predicate: Callable[[T], bool], label: str, seconds: float
) -> T:
    deadline = time.monotonic() + seconds
    while True:
        value = fetch()
        if predicate(value):
            return value
        if time.monotonic() >= deadline:
            raise AssertionError(f"Timed out waiting for {label}")
        time.sleep(0.1)


def run_state(db: str, admin: str) -> list[Any]:
    """What a premature recovery or a late writer would change, and nothing else."""
    with closing(connect(cluster, db, admin)) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT status, status_reason, report_run_id IS NOT NULL, counts::text "
            "FROM taskbot_app.run ORDER BY submitted_at"
        )
        runs = cur.fetchall()
        cur.execute(
            "SELECT state, outcome, attempts FROM taskbot_app.batch_item "
            "ORDER BY batch_id, position"
        )
        items = cur.fetchall()
        cur.execute("SELECT status, pending_count FROM taskbot_app.customer_batch")
        batches = cur.fetchall()
        # The first delivery creates the receipt table.
        cur.execute("SELECT to_regclass('public.taskbot_quota_receipts') IS NOT NULL")
        (delivered,) = cur.fetchone()
        receipts = 0
        if delivered:
            cur.execute("SELECT count(*) FROM public.taskbot_quota_receipts")
            (receipts,) = cur.fetchone()
        conn.rollback()
    return [runs, items, receipts, batches]


class _StatusWatch:
    """Every status the run passes through, seen every 50 ms on its own connection."""

    def __init__(self, db: str, admin: str) -> None:
        self.seen: list[list[Any]] = []
        self.errors: list[str] = []
        self._done = threading.Event()
        self._thread = threading.Thread(
            target=self._watch, args=(db, admin), daemon=True
        )
        self._thread.start()

    def _watch(self, db: str, admin: str) -> None:
        try:
            with closing(connect(cluster, db, admin)) as conn:
                conn.autocommit = True
                with conn.cursor() as cur:
                    while not self._done.is_set():
                        cur.execute("SELECT status, status_reason FROM taskbot_app.run")
                        rows = [list(row) for row in cur.fetchall()]
                        for row in rows:
                            if not self.seen or self.seen[-1] != row:
                                self.seen.append(row)
                        time.sleep(0.05)
        except Exception as error:  # noqa: BLE001 - reported with the result.
            self.errors.append(type(error).__name__)

    def close(self) -> None:
        self._done.set()
        self._thread.join(5)


def main() -> None:
    root = cluster / "verification" / ("lifecycle-joint-" + uuid4().hex)
    root.mkdir(parents=True)
    checkout = root / "checkout"
    checkout.mkdir()
    python = project / ".venv" / "Scripts" / "python.exe"
    assert python.is_file()
    rev = (
        subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=project)
        .decode()
        .strip()
    )
    archive = root / "source.tar"
    subprocess.run(
        [
            "git",
            "archive",
            f"--output={archive}",
            rev,
            "api_server.py",
            "api_worker.py",
            "taskbot_serve.py",
            "src",
            "db_query/queries/db2-customer-selection-preview.sql",
            "main.py",
            "user_sessions.py",
            "nik_region_mapping.json",
            ".python-version",
            "pyproject.toml",
            "uv.lock",
        ],
        cwd=project,
        check=True,
    )
    subprocess.run(["tar", "-xf", str(archive), "-C", str(checkout)], check=True)
    archive.unlink()
    check_dotenv(checkout)
    startup = root / "startup"
    startup.mkdir()
    shutil.copyfile(STARTUP, startup / "sitecustomize.py")
    for folder in ("local", "tmp", "marks", "guarded"):
        (root / folder).mkdir()
    marks = root / "marks"
    admin = os.environ.pop("PILOT_DB_PASSWORD")
    passfile = root / "db-pass"
    moments: dict[str, float] = {}
    checks: dict[str, bool] = {}
    evidence: dict[str, Any] = {
        "commit": rev,
        "host": HOST,
        "port": PORT,
        "files": str(root),
        "checks": checks,
        "moments_s": moments,
    }
    begin = time.monotonic()

    def mark(name: str) -> None:
        moments[name] = round(time.monotonic() - begin, 3)
        print(f"JOINT {name} {moments[name]}", flush=True)

    guis: list[_Gui] = []
    watch: _StatusWatch | None = None
    try:
        with ExitStack() as resources:
            shop = resources.enter_context(_ClickShop(marks / "clicked"))
            isolated_port(shop.origin)
            staff = threading.Thread(target=shop.serve_forever, daemon=True)
            staff.start()
            resources.callback(staff.join, 3)
            resources.callback(shop.shutdown)
            api_role, api_secret = resources.enter_context(
                test_role(cluster, admin, "api")
            )
            preview_role, preview_secret = resources.enter_context(
                test_role(cluster, admin, "preview")
            )
            db = resources.enter_context(
                disposable_database(
                    cluster,
                    admin,
                    "direct",
                    accounts=((),),  # A batch run, as in api_runner's direct case.
                    clear_operator_tables=True,
                )
            )
            database_name(db)  # The allow-list, again, before anything else uses it.
            install_schema(cluster, db, admin, api_role)
            grant_preview(cluster, db, admin, preview_role, writable=False)
            resources.callback(passfile.unlink, missing_ok=True)
            with passfile.open("x", encoding="ascii") as file:
                file.write(f"{HOST}:{PORT}:{db}:{api_role}:{api_secret}\n")
                file.write(f"{HOST}:{PORT}:{db}:{preview_role}:{preview_secret}\n")
            token = token_urlsafe(32)
            shared = {
                **system_environment(),
                "APPDATA": str(root / "local"),
                "LOCALAPPDATA": str(root / "local"),
                "USERPROFILE": str(root / "local"),
                "TEMP": str(root / "tmp"),
                "TMP": str(root / "tmp"),
                "PYTHON_DOTENV_DISABLED": "1",
                "PYTHONPATH": os.pathsep.join((str(startup), str(checkout))),
                "PLAYWRIGHT_BROWSERS_PATH": str(
                    cluster.parent.parent / "ms-playwright"
                ),
                "UV_PROJECT_ENVIRONMENT": str(python.parent.parent),
                "UV_NO_SYNC": "1",
                "UV_OFFLINE": "1",
                "DB_HOST": HOST,
                "DB_PORT": str(PORT),
                "DB_NAME": db,
                "DB_MAINTENANCE_NAME": MAINTENANCE,
                "DB_USER": MAINTENANCE,
                "DB_PASSWORD": admin,
                "DB_API_USER": api_role,
                "DB_PREVIEW_USER": preview_role,
                "PGPASSFILE": str(passfile),
                "TASKBOT_API_HOST": HOST,
                "TASKBOT_API_TOKEN": token,
                "TASKBOT_SECRET_KEY": generate_key(),
                "TASKBOT_WORKER_POLL_SECONDS": "0.2",
                "TASKBOT_GUI_RUNS_SHOP": shop.origin,
                "TASKBOT_GUI_RUNS_PROJECT": str(checkout),
                "JOINT_GUARD": str(GUARD),
                "JOINT_GUARD_SEEN": str(root / "guarded"),
            }

            def api_port() -> int:
                with closing(bind_loopback(0)) as reserved:
                    return int(reserved.getsockname()[1])

            port_a, port_b = api_port(), api_port()
            evidence.update(database=db, shop=shop.origin, apiPorts=[port_a, port_b])
            print(
                f"Joint scenario {rev} verified database {HOST}:{PORT}/{db}, "
                f"APIs {HOST}:{port_a} and {HOST}:{port_b}, dummy shop {shop.origin}",
                flush=True,
            )

            def healthy(origin: str) -> bool:
                try:
                    return bool(
                        request(origin, token, "GET", "/v1/health") == {"status": "ok"}
                    )
                except OSError:  # Refused or timed out while it starts.
                    return False

            # 1. GUI A starts launcher A and queues one run.
            gui_a = _Gui(
                "a",
                checkout,
                root,
                {
                    **shared,
                    "TASKBOT_API_PORT": str(port_a),
                    "JOINT_DIE_AFTER": str(marks / "clicked"),
                    "JOINT_HOLD_FINISH": str(marks / "release"),
                },
            )
            guis.append(gui_a)
            origin_a = f"http://{HOST}:{port_a}"
            wait_for(lambda: healthy(origin_a), bool, "API A health", 90)
            mark("api_a_healthy")

            def http_a(method: str, path: str, **kwargs: Any) -> Any:
                return request(origin_a, token, method, "/v1" + path, **kwargs)

            current = http_a("GET", "/settings")
            http_a(
                "PATCH",
                "/settings",
                body={
                    "url_application": shop.origin,
                    "headless": True,
                    "mask_nik": True,
                    "max_concurrent_accounts": 1,
                    "customer_update_min_interval_seconds": 0,
                    "customer_update_jitter_seconds": 0,
                    "database_queue_enabled": False,
                },
                **{"If-Match": str(current["version"])},
            )
            http_a(
                "POST",
                "/operators",
                status=201,
                body={
                    "operator_id": OPERATOR,
                    "display_name": "Fixture 1",
                    "legacy_table": "OPERATOR_1",
                    "email": "operator1@example.invalid",
                    "pin": "fixture-1",
                },
            )
            batch = http_a(
                "POST",
                f"/operators/{OPERATOR}/batches",
                status=201,
                body={"customer_numbers": CUSTOMER},
                **{"Idempotency-Key": "joint-batch"},
            )
            assert batch["pending_count"] == 1, batch["pending_count"]
            watch = _StatusWatch(db, admin)
            queued = http_a(
                "POST",
                f"/operators/{OPERATOR}/runs",
                status=202,
                body={"source": "batch", "batch_id": batch["batch_id"]},
                **{"Idempotency-Key": "joint-run"},
            )
            assert queued["status"] == "queued"
            mark("queued")

            # 2. The click, supervisor A's death, and the held child.
            wait_for(
                lambda: (marks / "clicked").exists(), bool, "the sale's click", 120
            )
            mark("clicked")
            wait_for(
                gui_a.launcher_log,
                lambda text: "api_worker.py stopped with exit code 70" in text,
                "launcher A to see its supervisor die",
                30,
            )
            mark("supervisor_a_dead_seen")
            wait_for(lambda: (marks / "held").exists(), bool, "the late child", 120)
            mark("child_held")
            # The child that sells proved the guard before its body ran.
            guarded = sorted(path.name for path in (root / "guarded").iterdir())
            evidence["guarded_children"] = len(guarded)
            checks["child_guard_verified"] = len(guarded) == 1
            checks["launcher_a_waits_for_child"] = (
                gui_a.launcher.poll() is None and gui_a.finished() is None
            )

            # 3. GUI A asks to stop; GUI B starts the replacement supervisor.
            gui_a.stop()
            mark("gui_a_stop")
            before_b = run_state(db, admin)
            gui_b = _Gui(
                "b", checkout, root, {**shared, "TASKBOT_API_PORT": str(port_b)}
            )
            guis.append(gui_b)
            origin_b = f"http://{HOST}:{port_b}"
            wait_for(lambda: healthy(origin_b), bool, "API B health", 90)
            mark("api_b_healthy")
            # A supervisor that does not wait would start, and recover the run, instead.
            first = wait_for(
                gui_b.backend_log,
                lambda text: (
                    "Waiting for it to finish." in text
                    or "TaskBot worker started;" in text
                ),
                "supervisor B to wait for the old child, or to start",
                90,
            )
            mark("supervisor_b_waits")
            checks["supervisor_b_waited_for_child"] = (
                "Waiting for it to finish." in first
            )
            during_b = run_state(db, admin)
            time.sleep(3)
            later_b = run_state(db, admin)
            evidence["state_before_b"] = before_b
            evidence["state_while_b_waits"] = [during_b, later_b]
            checks["no_change_while_b_waits"] = before_b == during_b == later_b
            checks["run_still_running_while_b_waits"] = [
                row[0] for row in later_b[0]
            ] == ["running"]
            checks["launcher_a_still_waits"] = (
                gui_a.launcher.poll() is None and gui_a.finished() is None
            )

            # 4. The old child records its result late; both backends end.
            (marks / "release").touch()
            mark("child_released")
            code_a = gui_a.launcher.wait(120)
            mark("launcher_a_ended")
            evidence["launcher_a_exit"] = code_a
            checks["launcher_a_exit_70"] = code_a == 70
            checks["launcher_a_finished_stopped"] = gui_a.finished() == "stopped\n"
            checks["launcher_a_job_empty"] = gui_a.launcher.active_processes() == 0
            started = wait_for(
                gui_b.backend_log,
                lambda text: "TaskBot worker started;" in text,
                "supervisor B to start",
                60,
            )
            mark("supervisor_b_started")
            checks["supervisor_b_recovered_nothing"] = (
                "TaskBot worker started; 0 interrupted runs marked needs_review."
                in started
            )
            gui_b.stop()
            mark("gui_b_stop")
            code_b = gui_b.launcher.wait(120)
            mark("launcher_b_ended")
            evidence["launcher_b_exit"] = code_b
            checks["launcher_b_exit_0"] = code_b == 0
            checks["launcher_b_finished_stopped"] = gui_b.finished() == "stopped\n"
            checks["launcher_b_job_empty"] = gui_b.launcher.active_processes() == 0
            watch.close()

            # The sale, the database and the logs.
            final = run_state(db, admin)
            evidence["state_final"] = final
            evidence["statuses_seen"] = watch.seen
            evidence["status_watch_errors"] = watch.errors
            statuses = [row[0] for row in watch.seen]
            checks["one_click"] = shop.clicks == 1
            checks["one_shop_sale"] = shop.events == [
                [OPERATOR, "login", ""],
                [OPERATOR, "lookup", "sale"],
                [OPERATOR, "submit", "sale"],
            ] and shop.receipts == [[OPERATOR, "sale"]]
            checks["run_completed_once_never_reviewed"] = (
                not watch.errors
                and statuses[-1:] == ["completed"]
                and statuses.count("completed") == 1
                and "needs_review" not in statuses
                and set(statuses) <= {"queued", "running", "completed"}
            )
            # A finished batch keeps only its counts: its items are deleted.
            checks["final_state"] = (
                [row[0] for row in final[0]] == ["completed"]
                and json.loads(final[0][0][3]) == {"total": 1, "completed": 1}
                and final[1] == []
                and final[2] == 1
                and [list(row) for row in final[3]] == [["finished", 0]]
            )
            log_b = gui_b.backend_log()
            checks["supervisor_b_claimed_nothing"] = "Starting " not in log_b
            dump(root / "final-db.json", database_snapshot(cluster, db, admin))
    except Exception as error:
        evidence["errorType"] = type(error).__name__
        evidence["error"] = str(error)
        raise
    finally:
        if watch is not None:
            watch.close()
        for gui in guis:
            gui.close()
        checks["cleanup"] = not passfile.exists()
        result_path.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
    failed = [name for name, passed in checks.items() if not passed]
    assert not failed, failed
    print(f"PASS joint lifecycle scenario: {root}", flush=True)


main()
