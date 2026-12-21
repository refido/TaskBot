"""Run the production GUI launcher and queue client against the isolated test stack."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from contextlib import ExitStack, closing
from pathlib import Path
from secrets import token_urlsafe
from threading import Thread
from uuid import uuid4

project, cluster, rust_exe, result_path = (Path(arg).resolve() for arg in sys.argv[1:])
sys.path.insert(0, str(project / "tests" / "harness"))
from api_roles import grant_preview, install_schema, test_role
from entry import block_dotenv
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
from worker_shop import QUEUES, WorkerShop

assert project == PROJECT
assert rust_exe.is_relative_to(project / "gui" / "target")
assert os.environ["PYTHON_DOTENV_DISABLED"] == "1"
assert HOST == "127.0.0.1" and PORT == 55432
check_dotenv(project)
sys.addaudithook(block_dotenv)
sys.path.insert(0, str(project))

from src.shared.credential_cipher import generate_key

root = cluster / "verification" / ("gui-runs-" + uuid4().hex)
root.mkdir(parents=True)
checkout = root / "checkout"
checkout.mkdir()
python = project / ".venv" / "Scripts" / "python.exe"
assert python.is_file()
archive = root / "source.tar"
rev = (
    subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=project).decode().strip()
)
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
for subdir in ("local", "tmp", "logs"):
    (root / subdir).mkdir()
admin = os.environ.pop("PILOT_DB_PASSWORD")
passfile = root / "db-pass"
steps = (
    "launcher_healthy",
    "same_port_detected",
    "queued_two",
    "completed_two",
    "graceful_exit",
)
checks = dict.fromkeys((*steps, "two_dummy_receipts", "cleanup"), False)
evidence = {
    "commit": rev,
    "host": HOST,
    "port": PORT,
    "files": str(root),
    "checks": checks,
}
try:
    with ExitStack() as resources:
        shop = resources.enter_context(WorkerShop(0))
        isolated_port(shop.origin)
        staff = Thread(target=shop.serve_forever, daemon=True)
        staff.start()
        resources.callback(staff.join, 3)
        resources.callback(shop.shutdown)
        api_role, api_secret = resources.enter_context(test_role(cluster, admin, "api"))
        preview_role, preview_secret = resources.enter_context(
            test_role(cluster, admin, "preview")
        )
        db = resources.enter_context(
            disposable_database(
                cluster,
                admin,
                "direct",
                accounts=((QUEUES[0][0],), (QUEUES[1][0],)),
                clear_operator_tables=True,
            )
        )
        database_name(db)
        with closing(connect(cluster, db, admin)):
            pass
        install_schema(cluster, db, admin, api_role)
        grant_preview(cluster, db, admin, preview_role, writable=False)
        resources.callback(passfile.unlink, missing_ok=True)
        with passfile.open("x", encoding="ascii") as file:
            file.write(f"{HOST}:{PORT}:{db}:{api_role}:{api_secret}\n")
            file.write(f"{HOST}:{PORT}:{db}:{preview_role}:{preview_secret}\n")
        with closing(bind_loopback(0)) as reserved:
            port = reserved.getsockname()[1]
        env = {
            **system_environment(),
            "APPDATA": str(root / "local"),
            "LOCALAPPDATA": str(root / "local"),
            "USERPROFILE": str(root / "local"),
            "TEMP": str(root / "tmp"),
            "TMP": str(root / "tmp"),
            "PYTHON_DOTENV_DISABLED": "1",
            "PYTHONPATH": os.pathsep.join(
                (str(project / "gui/rehearsal/fixture_startup"), str(checkout))
            ),
            "PLAYWRIGHT_BROWSERS_PATH": str(cluster.parent.parent / "ms-playwright"),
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
            "TASKBOT_API_PORT": str(port),
            "TASKBOT_API_TOKEN": token_urlsafe(32),
            "TASKBOT_SECRET_KEY": generate_key(),
            "TASKBOT_WORKER_POLL_SECONDS": "0.2",
            "TASKBOT_GUI_RUNS_ORIGIN": f"http://{HOST}:{port}",
            "TASKBOT_GUI_RUNS_SHOP": shop.origin,
            "TASKBOT_GUI_RUNS_PROJECT": str(checkout),
            "TASKBOT_GUI_RUNS_LOGS": str(root / "logs"),
        }
        evidence.update(database=db, apiPort=port)
        print(
            f"Rehearsal {rev} verified database {HOST}:{PORT}/{db}, "
            f"API {HOST}:{port} and dummy shop {shop.origin}",
            flush=True,
        )
        outcome = subprocess.run(
            [
                str(rust_exe),
                "--ignored",
                "--exact",
                "backend::tests::isolated_gui_runs_rehearsal",
                "--nocapture",
            ],
            cwd=checkout,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=230,
            check=False,
        )
        stamp = f"Rehearsal commit {rev}\n".encode("ascii")
        (root / "rust.log").write_bytes(stamp + outcome.stdout)
        for session in (root / "logs").iterdir():
            for log in session.glob("*.log*"):
                with log.open("ab") as output:
                    output.write(stamp)
        text = outcome.stdout.decode("utf-8", errors="replace")
        for step in steps:
            checks[step] = f"GUI_RUNS_STEP {step}" in text
        checks["two_dummy_receipts"] = sorted(shop.receipts) == [
            ["operator_01", "sale"],
            ["operator_02", "other"],
        ]
        evidence["rustExit"] = outcome.returncode
    checks["cleanup"] = not passfile.exists()
    assert outcome.returncode == 0 and all(checks[step] for step in steps)
    assert checks["two_dummy_receipts"] and checks["cleanup"]
except Exception as error:
    evidence["errorType"] = type(error).__name__
    raise
finally:
    result_path.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
