"""The GUI's Recovery page against the real API, database, journals and worker handler.

`gui/src/features/recovery/real_api_tests.rs` draws the page without a Windows window, clicks
its buttons and sends its requests over loopback HTTP. This module serves the API, runs the
worker's recovery handler when the page waits for it, and checks what was recorded.

Opt-in: `TASKBOT_QUOTA_TEST_DB` and `TASKBOT_GUI_TEST_PROGRAM`, the GUI's library test program.
`tests/harness/run.ps1 -Case gui_recovery` builds it, sets both and fails when a test here did
not run. Every value is synthetic.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from collections.abc import Callable
from contextlib import closing
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi import FastAPI
from test_api_app_store_postgres import _run_script, number
from test_api_app_store_postgres import context as app_context  # noqa: F401 - fixture
from test_api_http import TOKEN, _Server
from test_api_rekap_correction import Setup, setup  # noqa: F401 - fixture
from test_rekap_batch_fence_postgres import context  # noqa: F401 - fixture
from test_rekap_settlement_run_postgres import (
    World,
    world,  # noqa: F401 - fixture
    write_run,
)

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "harness"))

import settlement_run
from isolation import system_environment
from rekap_fixture import WIB

from src.api.http import recovery_correction_routes
from src.api.http.recovery_action_routes import install
from src.controllers.context import PROJECT_ROOT
from src.controllers.recovery_actions import SWITCH, process_next_recovery
from src.database.quota_delivery.recovery_reader import JournalLocation
from src.database.quota_delivery.report_syncer import DatabaseReportSyncer

PROGRAM = "TASKBOT_GUI_TEST_PROGRAM"
MIGRATIONS = PROJECT_ROOT / "db_query" / "migrations"
ASK = "GUI_RECOVERY_ASK "


@pytest.fixture
def program() -> Path:
    value = os.getenv(PROGRAM)
    if not value:
        pytest.skip(f"Set {PROGRAM}, or run the harness case gui_recovery")
    return Path(value).resolve(strict=True)


def rehearse(
    program: Path, test: str, origin: str, answers: dict[str, Callable[[], str]]
) -> list[str]:
    """Run one GUI test, answer what it asks, and return its questions in order."""
    process = subprocess.Popen(
        [
            str(program),
            f"features::recovery::real_api_tests::{test}",
            "--ignored",
            "--exact",
            "--nocapture",
        ],
        env={
            **system_environment(),
            "TASKBOT_GUI_REHEARSAL_ORIGIN": origin,
            "TASKBOT_GUI_REHEARSAL_TOKEN": TOKEN,
        },
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        encoding="utf-8",
    )
    assert process.stdin is not None and process.stdout is not None
    limit = threading.Timer(120, process.kill)
    limit.start()
    asked, output = [], []
    try:
        for line in process.stdout:
            output.append(line)
            if line.startswith(ASK):
                question = line.removeprefix(ASK).strip()
                asked.append(question)
                process.stdin.write(answers[question]() + "\n")
                process.stdin.flush()
        code = process.wait()
    finally:
        limit.cancel()
        process.kill()
        process.stdin.close()
        process.stdout.close()
        process.wait()
    text = "".join(output)
    # `--exact` with a wrong name runs nothing and still ends with 0.
    assert (code, "test result: ok. 1 passed" in text) == (0, True), text
    assert number(1) not in text
    return asked


def test_owner_decisions_from_the_page(
    program: Path,
    world: World,  # noqa: F811 - fixture
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Sold, not sold and a drain, with a lost reply and conflicting and stale windows."""
    database = os.environ["TASKBOT_QUOTA_TEST_DB"]
    _run_script(database, MIGRATIONS / "008-recovery-actions.sql")
    world.start(3)
    with closing(world.open()) as syncer:
        events = [
            world.attempt(syncer, 1, sold=True),
            world.attempt(syncer, 2, sold=False),
            world.attempt(syncer, 3, sold=True, deferred=False),
        ]
    write_run(world.report)
    held = {number(index): "unverified" for index in (1, 2, 3)}
    world.finish(held, dict.fromkeys(held, "unverified_hold"))
    config = world.manager().config
    ctx = replace(
        world.context,
        recovery_journals=JournalLocation(
            world.root / "journal", config.host, config.port, database
        ),
    )
    server = _Server(ctx)
    app = server.server.config.app
    assert isinstance(app, FastAPI)
    assert install(app, {SWITCH: "1"})

    def receipt(index: int) -> str:
        sold_at = world.report.sales[index - 1].sold_at
        return sold_at.astimezone(WIB).strftime("%Y-%m-%d %H:%M:%S")

    def work() -> str:
        assert process_next_recovery(ctx.database, config), "nothing was queued"
        assert not process_next_recovery(ctx.database, config), "two jobs were queued"
        return "done"

    def interrupted_work() -> str:
        def interrupt(*_: object, **__: object) -> None:
            raise OSError("synthetic delivery interruption")

        before = world.quota()
        with monkeypatch.context() as patch:
            patch.setattr(DatabaseReportSyncer, "_sync", interrupt)
            work()
        assert world.quota() == before
        return "done"

    with server as origin:
        asked = rehearse(
            program,
            "owner_decisions_reach_the_worker_once",
            origin,
            {
                "receipt 0001": lambda: receipt(1),
                "receipt 0003": lambda: receipt(3),
                "work": work,
                "work with a broken delivery": interrupted_work,
            },
        )
    assert asked == [
        "receipt 0001",
        "work",
        "work",
        "receipt 0003",
        "work with a broken delivery",
        "work",
    ]
    assert world.quota() == [(int(number(1)), 1), (int(number(3)), 1)]
    assert world.holds() == {
        number(1): ("sold", True),
        number(2): ("not_sold", True),
        number(3): ("sold", True),
    }
    with closing(world.open()) as syncer:
        journal = syncer._require_journal()
        journal.require_resolved()
        assert [journal.event_state(event) for event in events] == [None] * 3
    # The conflicting, the stale and the repeated requests made no job.
    with ctx.transaction() as cursor:
        cursor.execute(
            "SELECT event_id::text, action, status FROM taskbot_app.recovery_job "
            "ORDER BY queued_at"
        )
        assert cursor.fetchall() == [
            (events[0], "confirmed", "succeeded"),
            (events[1], "no-sale", "succeeded"),
            (events[2], "confirmed", "check_required"),
            (events[2], "drain", "succeeded"),
        ]
    _run_script(database, MIGRATIONS / "008-recovery-actions.undo.sql")


def test_manual_correction_from_the_page(
    program: Path,
    setup: Setup,  # noqa: F811 - fixture
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The wait, changed evidence, a lost reply and a second window; then one correction."""

    def an_hour_later() -> str:
        later = settlement_run.NOW + timedelta(hours=1)
        monkeypatch.setattr(settlement_run, "NOW", later)
        return "done"

    app = setup.server.server.config.app
    assert isinstance(app, FastAPI)
    (corrections,) = [
        route
        for route in app.router.routes
        if getattr(route, "original_router", None) is recovery_correction_routes.router
    ]

    def switch(on: bool) -> str:
        """The API as it answers after a restart with or without the correction switch."""
        if on:
            app.router.routes.append(corrections)
        else:
            app.router.routes.remove(corrections)
        app.state.manual_correction = on
        return "done"

    def new_evidence() -> str:
        with setup.context.transaction() as cursor:
            cursor.execute("UPDATE taskbot_app.batch_item SET attempts = attempts + 1")
            assert cursor.rowcount == 1
        return "done"

    def work() -> str:
        assert setup.open_event()
        assert setup.report_effect() is None
        setup.work()
        return "done"

    with setup.server as origin:
        asked = rehearse(
            program,
            "a_manual_no_sale_is_corrected_once",
            origin,
            {
                "an hour later": an_hour_later,
                "switch off": lambda: switch(False),
                "switch on": lambda: switch(True),
                "new evidence": new_evidence,
                "work": work,
            },
        )
    assert asked == [
        "an hour later",
        "switch off",
        "switch on",
        "new evidence",
        "work",
    ]
    with setup.context.transaction() as cursor:
        cursor.execute("SELECT job_id::text FROM taskbot_app.recovery_job")
        ((job,),) = cursor.fetchall()
    audit = setup.audit(job)
    assert (audit["result_code"], audit["source"]) == ("applied", "gui")
    assert audit["preview_fingerprint"] == audit["applied_fingerprint"]
    assert not setup.open_event()
    effects = json.dumps(setup.report_effect())
    assert setup.event in effects and "owner_no_sale" in effects
    assert setup.world.holds() == {number(1): ("not_sold", True)}
    assert setup.world.quota() == []
    assert setup.world.items()[number(1)][0] == "pending"
