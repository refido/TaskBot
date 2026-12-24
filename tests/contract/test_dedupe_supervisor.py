"""Prove that actual supervisor polling isolates deduplication failures."""

from contextlib import nullcontext
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import psycopg2
import pytest

import api_worker
from src.controllers import (
    dedupe_execution,
    maintenance_jobs,
    recovery_lane,
    rekap_capture_job,
    run_execution,
    session_export_job,
    shop_login_jobs,
    worker_ownership,
)
from src.database.app_store import dedupe_store, maintenance_lock
from src.database.app_store.connection import AppDatabase
from src.database.operator_quota_store.operator_targets import DatabaseConfig
from src.shared import environment


class SQLStateError(psycopg2.Error):
    def __init__(self, state: str) -> None:
        super().__init__("synthetic details that must not enter the worker log")
        self.state = state

    @property
    def pgcode(self) -> str:
        return self.state


class StopSupervisor(BaseException):
    """Stop the test loop without taking the maintenance failure path."""


@pytest.fixture(autouse=True)
def held_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    """These fakes have no PostgreSQL session.

    test_worker_ownership covers the gate, test_recovery_lane_postgres the recovery lane,
    test_maintenance_worker_postgres the shared maintenance queue,
    test_session_export_worker_postgres and test_rekap_capture_worker_postgres the shop
    logins and the purge of their files.
    """

    def supervisor_database(database: SimpleNamespace) -> SimpleNamespace:
        gate = SimpleNamespace(ensure=lambda: False)
        return SimpleNamespace(transaction=database.transaction, gate=gate)

    monkeypatch.setattr(worker_ownership, "supervisor_database", supervisor_database)
    monkeypatch.setattr(recovery_lane, "stopped_operators", lambda _: [])
    monkeypatch.setattr(maintenance_jobs.MaintenanceTurn, "take", lambda _: False)
    monkeypatch.setattr(shop_login_jobs.ShopLogins, "end_left_behind", lambda _: [])
    monkeypatch.setattr(session_export_job, "purging", nullcontext)
    monkeypatch.setattr(rekap_capture_job, "purging", nullcontext)


@pytest.mark.parametrize(
    "when", ["already-stopped", "during-retention", "during-child"]
)
def test_supervisor_never_claims_after_stop_file(
    when: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stop = tmp_path / "stop"
    run_id = uuid4()
    monkeypatch.setattr(environment, "load_environment", lambda **_: {})
    monkeypatch.setattr(api_worker, "bootstrap_environment", lambda _: {})
    monkeypatch.setattr(api_worker, "_poll_seconds", lambda _: 0.2)
    monkeypatch.setattr(DatabaseConfig, "from_env", Mock())
    monkeypatch.setattr(AppDatabase, "for_writer", Mock())
    recover = Mock(return_value=[])
    monkeypatch.setattr(run_execution, "recover_interrupted_runs", recover)

    def retention(_: object) -> None:
        assert not stop.exists(), "Supervisor entered another poll after shutdown"
        if when == "during-retention":
            stop.touch()

    def claim(*_: object) -> list[object]:
        assert not stop.exists(), "Claim attempted after shutdown"
        return [SimpleNamespace(run_id=run_id)]

    def child(command: list[str], **_: object) -> int:
        assert command[2:] == ["--execute", "--stop-file", str(stop), str(run_id)]
        stop.touch()
        return 0

    monkeypatch.setattr(run_execution, "apply_retention", retention)
    claim_mock = Mock(side_effect=claim)
    child_mock = Mock(side_effect=child)
    monkeypatch.setattr(run_execution, "claim_runs", claim_mock)
    monkeypatch.setattr(api_worker.subprocess, "call", child_mock)
    if when == "already-stopped":
        stop.touch()
    api_worker.supervise(stop)
    expected = int(when == "during-child")
    assert claim_mock.call_count == child_mock.call_count == expected
    assert recover.call_count == 1 + expected


def test_worker_execute_command_receives_stop_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stop = tmp_path / "stop"
    run_id = uuid4()
    execute = Mock(return_value=0)
    monkeypatch.setattr(api_worker, "execute", execute)
    assert api_worker.main(["--execute", "--stop-file", str(stop), str(run_id)]) == 0
    execute.assert_called_once_with([run_id], stop)


@pytest.mark.parametrize(
    ("failure", "refusal", "reported"),
    [
        ("first-read-permission", None, None),
        ("transient-first-read", None, None),
        ("intake-timeout", "database_lock_timeout", None),
        ("postgresql-version", "unsupported_postgresql_version", None),
        ("finish-permission", None, "SQLStateError"),
        ("no-update-privilege", None, "MissingDedupeWriteAccess"),
        ("outside-old-try-value-error", "dedupe_error", None),
        ("inside-savepoint-type-error", "dedupe_error", None),
        ("unexpected-key-error", "dedupe_error", None),
    ],
)
def test_supervisor_keeps_claiming_after_deduplication_failure(
    failure: str,
    refusal: str | None,
    reported: str | None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    now = datetime.now(UTC)
    job = dedupe_store.Job(uuid4(), uuid4(), "queued", None, now, None)
    operators = {"OPERATOR_1": "one", "OPERATOR_2": "two"}
    plan = SimpleNamespace(
        plan_id=job.plan_id,
        destination={
            "host": "127.0.0.1",
            "port": 55432,
            "database": "synthetic",
            "operators": operators,
        },
        rule_version=2,
        baseline={"key": "ab" * 32, "unselected": []},
        selected=[],
        expired=False,
    )
    cursor = Mock()
    cursor.fetchone.return_value = (
        "160000" if failure == "postgresql-version" else "180000",
    )
    database = SimpleNamespace(transaction=lambda: nullcontext(cursor))
    source = {
        "DB_HOST": "127.0.0.1",
        "DB_PORT": "55432",
        "DB_NAME": "synthetic",
        "DB_USER": "fixture",
        "DB_PASSWORD": "synthetic",
    }
    monkeypatch.setattr(environment, "load_environment", lambda **_: source)
    monkeypatch.setattr(AppDatabase, "for_writer", lambda _: database)
    monkeypatch.setattr(run_execution, "recover_interrupted_runs", lambda *_: [])
    monkeypatch.setattr(run_execution, "apply_retention", lambda _: None)
    order: list[str] = []
    claim_limit = 4 if failure == "transient-first-read" else 3

    def claim_next(*_: object) -> list[object]:
        order.append("claim")
        if order.count("claim") == claim_limit:
            raise StopSupervisor
        return []

    claim = Mock(side_effect=claim_next)
    monkeypatch.setattr(run_execution, "claim_runs", claim)
    monkeypatch.setattr(api_worker.time, "sleep", lambda _: None)
    if failure == "transient-first-read":
        monkeypatch.setattr(
            api_worker.time, "monotonic", lambda: [0, 0, 2, 6, 8][claim.call_count]
        )
    monkeypatch.setattr(dedupe_execution, "purge_plans", lambda _: None)
    monkeypatch.setattr(dedupe_execution, "recovery_directory", lambda: None)
    monkeypatch.setattr(
        dedupe_execution, "hold_journal_leases", lambda *_: nullcontext()
    )
    monkeypatch.setattr(dedupe_execution, "registry_ids", lambda _: operators)
    monkeypatch.setattr(dedupe_store, "is_installed", lambda _: True)
    monkeypatch.setattr(dedupe_store, "get_plan", lambda *_: plan)
    monkeypatch.setattr(dedupe_store, "get_job", lambda *_, **__: job)
    monkeypatch.setattr(
        dedupe_store, "can_finish_jobs", lambda _: failure != "no-update-privilege"
    )
    monkeypatch.setattr(dedupe_store, "has_active_runs", lambda _: False)
    monkeypatch.setattr(dedupe_store, "has_affected_batch_items", lambda *_: False)
    monkeypatch.setattr(dedupe_execution, "lock_tables", lambda _: None)
    monkeypatch.setattr(dedupe_execution, "check_schema", lambda _: None)
    monkeypatch.setattr(dedupe_execution, "read_pairs", lambda _: [])
    monkeypatch.setattr(
        dedupe_execution,
        "read_allocation",
        lambda _: {"inside": [0, 0], "outside": [0, 0]},
    )
    monkeypatch.setattr(dedupe_execution, "archive_and_delete", lambda *_, **__: [0, 0])
    monkeypatch.setattr(dedupe_execution, "verify_keepers", lambda *_: None)
    monkeypatch.setattr(maintenance_lock, "try_exclusive", lambda _: True)
    remaining = iter([job, None])

    def read_next(_: object) -> dedupe_store.Job | None:
        order.append("dedupe")
        if failure == "first-read-permission":
            raise SQLStateError("42501")
        if failure == "transient-first-read" and next_job.call_count == 1:
            raise SQLStateError("57014")
        return next(remaining)

    next_job = Mock(side_effect=read_next)
    finish = Mock()
    monkeypatch.setattr(dedupe_store, "next_job", next_job)
    monkeypatch.setattr(dedupe_store, "finish_job", finish)
    if failure == "intake-timeout":
        monkeypatch.setattr(
            maintenance_lock, "try_exclusive", Mock(side_effect=SQLStateError("55P03"))
        )
    elif failure == "finish-permission":
        finish.side_effect = SQLStateError("42501")
    elif failure == "outside-old-try-value-error":
        monkeypatch.setattr(
            dedupe_execution,
            "registry_ids",
            Mock(side_effect=ValueError("private detail")),
        )
    elif failure == "inside-savepoint-type-error":
        monkeypatch.setattr(
            dedupe_execution,
            "check_schema",
            Mock(side_effect=TypeError("private detail")),
        )
    elif failure == "unexpected-key-error":
        monkeypatch.setattr(
            dedupe_execution,
            "hold_journal_leases",
            Mock(side_effect=KeyError("private detail")),
        )
    with pytest.raises(StopSupervisor):
        api_worker.supervise()
    assert claim.call_count == claim_limit
    assert order[:2] == ["claim", "dedupe"]
    if failure == "transient-first-read":
        assert order == ["claim", "dedupe", "claim", "claim", "dedupe", "claim"]
        assert [call.args[2] for call in finish.call_args_list] == ["succeeded"]
    if refusal is not None:
        finish.assert_called_once_with(cursor, job.job_id, "refused", {"code": refusal})
    if failure == "finish-permission":
        assert [call.args[2] for call in finish.call_args_list] == [
            "succeeded",
            "refused",
        ]
    out, err = capsys.readouterr()
    assert "private detail" not in out + err
    assert "synthetic details" not in out + err
    if reported is None:
        assert not err
    else:
        assert err == f"Deduplication paused for this worker: {reported}\n"
        assert next_job.call_count == 1
