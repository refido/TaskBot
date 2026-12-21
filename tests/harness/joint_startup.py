"""Startup of every backend process in the joint lifecycle scenario (W15).

tests/harness/lifecycle_joint.py copies this file as `sitecustomize.py` into a folder on
the backends' PYTHONPATH, so Python runs it before each program's own code. Python only
prints an exception raised by `sitecustomize` and then runs the program anyway, so every
failure here, of any kind, ends the process with exit 65 before the program's body runs.

Every process blocks the dotenv files and loads the GUI rehearsal's guard from
JOINT_GUARD. An executing child (`api_worker.py --execute`) then proves that the guard
replaced the database connection, the browser launch, the browser context and the
puzzle, and marks that in the JOINT_GUARD_SEEN folder when it is set. Supervisor A
(JOINT_DIE_AFTER) dies with exit 70 once the sale's click is marked. Child A
(JOINT_HOLD_FINISH) waits, before it records the run's result, until the release file
exists.
"""

from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path
from typing import Any, NoReturn

GUARD_MODULE = "joint_guard"
DOTENV_FILES = {".env", ".env.local", ".env.backup.prod"}


def _fail(reason: str) -> NoReturn:
    print(f"Joint scenario startup failed: {reason}", file=sys.stderr, flush=True)
    os._exit(65)


def _block_dotenv(event: str, args: tuple[Any, ...]) -> None:
    if (
        event == "open"
        and isinstance(args[0], (str, bytes, os.PathLike))
        and Path(os.fsdecode(args[0])).name.casefold() in DOTENV_FILES
    ):
        raise PermissionError("Operational dotenv access is prohibited")


def _load_guard() -> None:
    import importlib.util

    path = os.environ["JOINT_GUARD"]
    spec = importlib.util.spec_from_file_location(GUARD_MODULE, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"No guard module at {path}")
    # Not runpy: it would show the guard its own path as sys.argv[0].
    spec.loader.exec_module(importlib.util.module_from_spec(spec))


def _replaced_by_guard(value: object) -> bool:
    """A function the guard's install() made, not the original nor anyone else's."""
    return getattr(value, "__module__", None) == GUARD_MODULE and str(
        getattr(value, "__qualname__", "")
    ).startswith("install.<locals>.")


def _check_guard() -> None:
    import psycopg2
    from playwright.sync_api import Browser, BrowserType

    from src.business_workflow.customer_transaction.transaction_processor import (
        TransactionProcessor,
    )

    replaced: dict[str, object] = {
        "database connection": psycopg2.connect,
        "browser launch": BrowserType.launch,
        "browser context": Browser.new_context,
        "puzzle": TransactionProcessor._get_puzzle_service,
    }
    missing = [
        name for name, value in replaced.items() if not _replaced_by_guard(value)
    ]
    if missing:
        _fail("the guard did not replace the " + ", ".join(missing))
    seen = os.environ.get("JOINT_GUARD_SEEN")
    if seen:
        (Path(seen) / f"guarded-{os.getpid()}").touch()


def _die_after_click(clicked: Path) -> None:
    def die() -> None:
        while not clicked.exists():
            time.sleep(0.02)
        os._exit(70)  # The supervisor dies right after the sale's click.

    threading.Thread(target=die, name="joint-die", daemon=True).start()


def _hold_finish(release: Path) -> None:
    from unittest.mock import patch

    from src.controllers import run_execution

    finish = run_execution.finish_run

    def late_finish(*args: Any, **kwargs: Any) -> Any:
        release.with_name("held").touch()
        deadline = time.monotonic() + 150
        while not release.exists():
            if time.monotonic() > deadline:
                os._exit(66)
            time.sleep(0.05)
        return finish(*args, **kwargs)

    patch.object(run_execution, "finish_run", late_finish).start()


def _start() -> None:
    sys.addaudithook(_block_dotenv)
    script = Path(sys.argv[0]).name if sys.argv and sys.argv[0] else ""
    worker = script == "api_worker.py"
    executing = worker and sys.argv[1:2] == ["--execute"]
    _load_guard()
    if executing:
        _check_guard()
        if os.environ.get("JOINT_HOLD_FINISH"):
            _hold_finish(Path(os.environ["JOINT_HOLD_FINISH"]))
    elif worker and os.environ.get("JOINT_DIE_AFTER"):
        _die_after_click(Path(os.environ["JOINT_DIE_AFTER"]))


try:
    _start()
except BaseException as error:  # noqa: BLE001 - Python would print it and go on.
    _fail(f"{type(error).__name__}: {error}")
