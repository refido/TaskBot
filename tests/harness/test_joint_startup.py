"""The joint scenario's startup ends a worker before its body when the guard fails (W15).

Each case starts a harmless stand-in `api_worker.py` through the startup file, the way
the scenario's backends start, and reads what it printed. No case opens a browser or a
database connection: the stand-in only reports that its body ran and what
`psycopg2.connect` is, and the real guard only replaces functions.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

import pytest
from isolation import SYSTEM_VARS
from process_job import launch

HARNESS = Path(__file__).resolve().parent
PROJECT = HARNESS.parents[1]
REHEARSAL_GUARD = PROJECT / "gui" / "rehearsal" / "fixture_startup" / "sitecustomize.py"
FAILED = "Joint scenario startup failed:"
BODY = "BODY_REACHED"
# Its project folder has no dotenv file: without the block, opening one only fails.
STAND_IN = f"""import psycopg2

print("{BODY}", psycopg2.connect.__module__, flush=True)
try:
    open(".env", encoding="utf-8")
except PermissionError:
    print("DOTENV_BLOCKED", flush=True)
except FileNotFoundError:
    print("DOTENV_NOT_BLOCKED", flush=True)
"""
# A guard that replaces only the puzzle, the way the real one does.
PARTIAL_GUARD = """from unittest.mock import patch


def install():
    from src.business_workflow.customer_transaction.transaction_processor import (
        TransactionProcessor,
    )

    patch.object(TransactionProcessor, "_get_puzzle_service", lambda self: None).start()


install()
"""


def start_worker(
    tmp_path: Path, guard: str | None, *, executing: bool = True
) -> tuple[int, str]:
    startup = tmp_path / "startup"
    project = tmp_path / "project"
    temp = tmp_path / "tmp"
    for folder in (startup, project, temp):
        folder.mkdir()
    shutil.copyfile(HARNESS / "joint_startup.py", startup / "sitecustomize.py")
    (project / "api_worker.py").write_text(STAND_IN, encoding="utf-8")
    env = {key: value for key, value in os.environ.items() if key in SYSTEM_VARS}
    env.update(
        PYTHONPATH=os.pathsep.join((str(startup), str(PROJECT))),
        PYTHON_DOTENV_DISABLED="1",
        TEMP=str(temp),
        TMP=str(temp),
        # What the real guard checks before it replaces anything. Nothing connects.
        TASKBOT_GUI_RUNS_PROJECT=str(project),
        TASKBOT_GUI_RUNS_SHOP="http://127.0.0.1:9",
        DB_NAME="taskbot_quota_test_0123abcd",
    )
    if guard is not None:
        env["JOINT_GUARD"] = guard
    args = [sys.executable, "-B", "api_worker.py"]
    if executing:
        args.append("--execute")
    output = tmp_path / "output.log"
    with output.open("wb") as log, launch(args, cwd=project, env=env, log=log) as child:
        code = child.wait(120)
    return code, output.read_text(encoding="utf-8", errors="replace")


def write_guard(tmp_path: Path, text: str) -> str:
    path = tmp_path / "guard.py"
    path.write_text(text, encoding="utf-8")
    return str(path)


@pytest.mark.parametrize("executing", [True, False], ids=["child", "supervisor"])
@pytest.mark.parametrize(
    ("case", "reason"),
    [
        ("absent", "KeyError: 'JOINT_GUARD'"),
        ("missing", "FileNotFoundError"),
        ("raising", "RuntimeError: guard failed"),
    ],
    ids=["absent", "missing", "raising"],
)
def test_a_guard_that_does_not_load_ends_every_process_before_its_body(
    tmp_path: Path, case: str, reason: str, executing: bool
) -> None:
    guard = {
        "absent": None,
        "missing": str(tmp_path / "no-guard.py"),
        "raising": write_guard(tmp_path, "raise RuntimeError('guard failed')\n"),
    }[case]

    code, output = start_worker(tmp_path, guard, executing=executing)

    assert code == 65, output
    assert f"{FAILED} {reason}" in output
    assert BODY not in output


@pytest.mark.parametrize(
    ("guard", "missing"),
    [
        ("", "database connection, browser launch, browser context, puzzle"),
        (PARTIAL_GUARD, "database connection, browser launch, browser context"),
    ],
    ids=["no-op", "partial"],
)
def test_a_child_whose_guard_replaced_too_little_ends_before_its_body(
    tmp_path: Path, guard: str, missing: str
) -> None:
    code, output = start_worker(tmp_path, write_guard(tmp_path, guard))

    assert code == 65, output
    assert f"{FAILED} the guard did not replace the {missing}" in output
    assert BODY not in output


def test_the_rehearsal_guard_lets_the_child_run_guarded(tmp_path: Path) -> None:
    code, output = start_worker(tmp_path, str(REHEARSAL_GUARD))

    assert code == 0, output
    assert f"{BODY} joint_guard" in output
    assert "DOTENV_BLOCKED" in output
    assert FAILED not in output


def test_a_supervisor_runs_with_the_guard_loaded_but_not_installed(
    tmp_path: Path,
) -> None:
    code, output = start_worker(tmp_path, str(REHEARSAL_GUARD), executing=False)

    assert code == 0, output
    assert f"{BODY} psycopg2" in output
    assert "DOTENV_BLOCKED" in output
