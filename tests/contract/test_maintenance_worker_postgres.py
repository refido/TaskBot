"""The shared maintenance queue in the real supervisor loop, on a disposable database.

Opt-in like `test_recovery_lane_postgres.py`, whose supervisor this uses: only the run's own
process is a stand-in. The jobs themselves are in `test_database_maintenance_postgres.py`.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from uuid import UUID

import pytest
from test_api_app_store_postgres import _run_script
from test_api_app_store_postgres import context as app_context  # noqa: F401 - fixture
from test_recovery_lane_postgres import (
    MIGRATIONS,
    Desk,
    context,  # noqa: F401 - fixture
    world,  # noqa: F401 - fixture
)
from test_recovery_lane_postgres import desk as lane_desk  # noqa: F401 - fixture

from src.controllers import database_maintenance
from src.controllers.maintenance_jobs import MaintenanceTurn
from src.shared import environment


@pytest.fixture
def desk(lane_desk: Desk) -> Iterator[Desk]:  # noqa: F811 - fixture
    database = os.environ["TASKBOT_QUOTA_TEST_DB"]
    _run_script(database, MIGRATIONS / "011-maintenance-jobs.sql")
    lane_desk.world.start(1)
    lane_desk.world.finish({}, {})
    switch(lane_desk, "1")
    yield lane_desk
    _run_script(database, MIGRATIONS / "011-maintenance-jobs.undo.sql")


def switch(desk: Desk, value: str) -> None:
    source = {**environment.load_environment(), database_maintenance.SWITCH: value}
    desk.monkeypatch.setattr(environment, "load_environment", lambda *_, **__: source)


def ask(desk: Desk, key: str) -> UUID:
    return database_maintenance.request_init(desk.world.context, key)[0].job_id


def state(desk: Desk, job_id: UUID) -> tuple[str, str | None]:
    job = database_maintenance.read_job(desk.world.context, job_id)
    return job.state, job.result_code


def test_a_queue_that_never_empties_does_not_starve_maintenance(desk: Desk) -> None:
    desk.queue("busy-0", "operator_01", 10)
    jobs: list[UUID] = []
    seen: list[str] = []

    def child(run_ids: list[UUID]) -> None:
        desk.take(run_ids)
        turn = len(desk.children)
        if turn == 1:
            jobs.append(ask(desk, "init"))
        seen.append(state(desk, jobs[0])[0])
        if turn == 2:
            desk.stop.touch()
        else:
            desk.queue(f"busy-{turn}", "operator_01", 10 + turn)

    desk.supervise(child)
    assert seen == ["queued", "succeeded"]
    assert state(desk, jobs[0]) == ("succeeded", "tables_ready")


@pytest.mark.parametrize("value", ["0", "", "on"])
def test_a_worker_without_the_switch_refuses_the_job(desk: Desk, value: str) -> None:
    switch(desk, value)
    job = ask(desk, "init")
    desk.supervise(lambda _: None, turns=1)
    assert state(desk, job) == ("refused", "capability_disabled")


def test_runs_continue_without_the_job_table(
    desk: Desk, capsys: pytest.CaptureFixture[str]
) -> None:
    with desk.database.transaction() as cursor:
        cursor.execute(
            "ALTER TABLE taskbot_app.maintenance_job RENAME COLUMN kind TO k"
        )
    run_id = desk.queue("selling", "operator_01", 10)

    def child(run_ids: list[UUID]) -> None:
        desk.take(run_ids)
        desk.stop.touch()

    desk.supervise(child)
    assert desk.status(run_id) == "completed"
    assert "maintenance queue rests after UndefinedColumn" in capsys.readouterr().err


def test_a_stop_during_maintenance_claims_nothing(desk: Desk) -> None:
    run_id = desk.queue("selling", "operator_01", 10)
    take = MaintenanceTurn.take

    def stopped(turn: MaintenanceTurn) -> bool:
        desk.stop.touch()
        return take(turn)

    desk.monkeypatch.setattr(MaintenanceTurn, "take", stopped)
    desk.supervise(lambda _: None)
    assert desk.status(run_id) == "queued"
    assert desk.children == []
