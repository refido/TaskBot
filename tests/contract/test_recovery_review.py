"""Read-only API evidence from synthetic quota journals and registry rows."""

import asyncio
import hashlib
import json
import logging
import sqlite3
import subprocess
import sys
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import psycopg2
import pytest

from src.api.http import create_app
from src.api.http.recovery_routes import HideRecoveryAccess
from src.controllers import ControllerContext, recovery_review
from src.controllers.runs import items_path
from src.database.app_store import operator_registry, run_store
from src.database.app_store.connection import AppDatabase
from src.database.operator_customer_views import PreviewDatabase, RecoveryCustomer
from src.database.quota_delivery import recovery_reader as reader
from src.database.quota_delivery.quota_journal import QuotaJournal, recovery_directory
from src.database.quota_delivery.rekap_settlement_store import (
    SettlementCommand,
    SettlementStore,
)
from src.shared import privacy

NUMBER = "0000000000001473"
OPERATOR = "registered-one"
TABLE = "OPERATOR_1"
START = "2026-11-30T12:00:00+07:00"
FINISH = "2026-11-30T12:00:12+07:00"
REPORT = "20261130_120000_cafe"
HOST, PORT, DATABASE = "127.0.0.1", 55432, "taskbot_quota_test_cafe0000"
TOKEN = "synthetic-token-" + "x" * 32
API = "/v1/recovery/events"


def _destination(operator=OPERATOR, table=TABLE):
    return HOST, PORT, DATABASE, table, operator


@pytest.fixture
def context(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "profile"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "profile"))

    class StubDatabase(AppDatabase):
        @contextmanager
        def transaction(self, *, readonly=False):
            assert readonly, "Recovery registry reads must use a read-only transaction"
            yield None

    monkeypatch.setattr(
        operator_registry,
        "list_operators",
        lambda cursor: [
            SimpleNamespace(operator_id=OPERATOR, legacy_table=TABLE),
            SimpleNamespace(operator_id="registered-two", legacy_table="OPERATOR_2"),
        ],
    )
    monkeypatch.setattr(run_store, "recovery_interrupted_runs", lambda cursor: [])
    monkeypatch.setattr(run_store, "active_operator_ids", lambda cursor: set())
    monkeypatch.setattr(
        run_store, "find_report_run", lambda cursor, operator, report: None
    )
    return ControllerContext(
        StubDatabase(lambda: pytest.fail("Unexpected PostgreSQL connection")),
        reports_root=tmp_path / "synthetic-output",
        recovery_journals=reader.JournalLocation(
            recovery_directory(), HOST, PORT, DATABASE
        ),
    )


def _journal(context, operator=OPERATOR, table=TABLE):
    return QuotaJournal(
        context.recovery_journals.root, _destination(operator, table), operator
    )


def _event(context, *, report=REPORT):
    path = items_path(context.reports_root, report, OPERATOR)
    with closing(_journal(context)) as journal:
        journal.begin(NUMBER, START, str(path))
        return journal.active_id, path


def _request(app, path=API, *, query=b"", token=TOKEN):
    async def execute():
        messages = []
        received = False

        async def receive():
            nonlocal received
            if received:
                await asyncio.Future()
            received = True
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message):
            messages.append(message)

        await app(
            {
                "type": "http",
                "asgi": {"version": "3.0", "spec_version": "2.4"},
                "http_version": "1.1",
                "method": "GET",
                "scheme": "http",
                "path": path,
                "raw_path": path.encode(),
                "root_path": "",
                "query_string": query,
                "client": ("127.0.0.1", 12345),
                "server": ("127.0.0.1", 8765),
                "headers": [(b"authorization", f"Bearer {token}".encode())],
            },
            receive,
            send,
        )
        start, *body = messages
        raw = b"".join(message.get("body", b"") for message in body)
        return start["status"], dict(start["headers"]), json.loads(raw)

    # Playwright can own an event loop in the pytest thread during the full suite.
    with ThreadPoolExecutor(max_workers=1) as thread:
        return thread.submit(lambda: asyncio.run(execute())).result(timeout=10)


def _files_snapshot(root: Path):
    output = {}
    for path in sorted(root.rglob("*")):
        digest = (
            hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
        )
        info = path.stat()
        # The filesystem can update st_atime_ns (last-access time) on a read.
        output[path.relative_to(root)] = {
            "size": info.st_size,
            "last_write_time_ns": info.st_mtime_ns,
            "creation_time_ns": getattr(info, "st_birthtime_ns", info.st_ctime_ns),
            "metadata_change_time_ns": info.st_ctime_ns,
            "sha256": digest,
        }
    return output


def _sidecars(snapshot):
    return {
        path: attributes
        for path, attributes in snapshot.items()
        if path.name.endswith(("-journal", "-wal", "-shm"))
    }


def test_inventory_all_event_states_and_other_cli_id_without_writes(
    context, monkeypatch
):
    root = context.recovery_journals.root
    path = items_path(context.reports_root, REPORT, OPERATOR)
    active = {
        "operator_id": OPERATOR,
        "nik": NUMBER,
        "status": "completed",
        "started_at": START,
        "finished_at": FINISH,
    }
    with closing(_journal(context)) as journal:
        journal.stage(active, str(path))
        journal.begin(NUMBER, START, str(path))
        journal.confirm(NUMBER, FINISH, "", "")
        journal.begin(NUMBER, START, str(path))
    with closing(_journal(context, "different-cli-id", "OPERATOR_2")) as journal:
        journal.begin(NUMBER, START, str(path))
    run = SimpleNamespace(
        run_id=uuid.uuid4(),
        operator_id=OPERATOR,
        status_reason="worker_stopped_during_run",
    )
    monkeypatch.setattr(run_store, "recovery_interrupted_runs", lambda cursor: [run])
    before = _files_snapshot(root)
    assert _sidecars(before) == {}
    app = create_app(lambda: context, token=TOKEN)
    status, headers, data = _request(app)
    assert status == 200 and headers[b"cache-control"] == b"no-store"
    assert data["has_outstanding"] is True and data["complete"] is True
    first, second = data["operators"]
    assert first["journal_state"] == "outstanding"
    assert [event["state"] for event in first["events"]] == [
        "pending_delivery",
        "confirmed",
        "needs_receipt_check",
    ]
    assert first["events"][0]["run_reference"] == REPORT
    assert first["events"][0]["attempt_started_at"] == START
    assert first["events"][0]["attempt_finished_at"] == FINISH
    assert first["events"][-1]["attempt_finished_at"] is None
    assert first["events"][0]["last_four_digits"] == "1473"
    assert first["events"][0]["name"] == {"available": False, "value": None}
    assert second["journal_state"] == "empty" and second["events"] == []
    assert data["other_journal_count"] == 1
    assert data["interrupted_runs"] == [
        {
            "run_id": str(run.run_id),
            "operator_id": OPERATOR,
            "reason": run.status_reason,
            "link": f"/v1/runs/{run.run_id}",
        }
    ]
    assert NUMBER not in json.dumps(data) and "different-cli-id" not in json.dumps(data)
    after = _files_snapshot(root)
    assert _sidecars(after) == {}
    assert after == before


@pytest.mark.parametrize(
    "mode", ["directory_missing", "identity_mismatch", "unreadable", "busy", "empty"]
)
def test_inventory_distinguishes_empty_from_incomplete_reads(
    context, monkeypatch, mode
):
    root = context.recovery_journals.root
    folder = context.recovery_journals.folder(OPERATOR, TABLE)
    db = None
    if mode == "empty":
        root.mkdir(parents=True)
    elif mode == "identity_mismatch":
        root.mkdir(parents=True)
        monkeypatch.setattr(reader, "_expected_owner", lambda *args: False)
    elif mode == "unreadable":
        folder.mkdir(parents=True)
        (folder / "pending.sqlite3").write_bytes(b"not a journal")
        unknown = root / ("f" * 64)
        unknown.mkdir()
        (unknown / "pending.sqlite3").write_bytes(b"unreadable")
    elif mode == "busy":
        _event(context)
        db = sqlite3.connect(folder / "pending.sqlite3")
        db.execute("BEGIN EXCLUSIVE")
    try:
        app = create_app(lambda: context, token=TOKEN)
        _, _, data = _request(app)
        assert data["operators"][0]["journal_state"] == mode
        assert data["has_outstanding"] is (False if mode == "empty" else None)
        assert data["complete"] is (mode == "empty")
        status, _, detail = _request(app, f"{API}/{uuid.uuid4()}")
        assert status == (404 if mode == "empty" else 503)
        assert NUMBER not in json.dumps(detail)
        if mode == "unreadable":
            assert data["other_journal_count"] == 1
    finally:
        if db is not None:
            db.close()


def test_reader_ignores_uncommitted_row_while_writer_holds_lease(context, monkeypatch):
    location = context.recovery_journals
    with closing(_journal(context)) as writer:
        writer.begin(NUMBER, START, "synthetic")
        committed = writer.active_id
        writer._db.execute("BEGIN IMMEDIATE")
        writer._db.execute("DELETE FROM events")
        before = _files_snapshot(location.root)
        sidecars = _sidecars(before)
        assert "pending.sqlite3-journal" in {path.name for path in sidecars}
        connect = Mock(wraps=sqlite3.connect)
        monkeypatch.setattr(reader.sqlite3, "connect", connect)
        inventory = reader.read_journals(location, {OPERATOR: TABLE})
        assert [
            str(event.event_id) for event in inventory.operators[OPERATOR].events
        ] == [committed]
        database = location.folder(OPERATOR, TABLE) / "pending.sqlite3"
        connect.assert_called_once_with(
            f"{database.as_uri()}?mode=ro", uri=True, timeout=0
        )
        assert _files_snapshot(location.root) == before
        writer._db.rollback()


def test_recovery_read_does_not_roll_back_a_hot_journal(context):
    location = context.recovery_journals
    with closing(_journal(context)):
        pass
    database = location.folder(OPERATOR, TABLE) / "pending.sqlite3"
    clean_bytes = database.read_bytes()
    crash = """
import os
import sqlite3
import sys

db = sqlite3.connect(sys.argv[1], isolation_level=None)
db.execute("PRAGMA cache_size=1")
db.execute("BEGIN")
db.executemany(
    "INSERT INTO events(id, ready, source, payload) VALUES (?, 1, 'synthetic', ?)",
    ((str(index), "x" * 3000) for index in range(400)),
)
# Leave uncommitted pages and their rollback journal on disk.
os._exit(0)
"""
    subprocess.run(
        [sys.executable, "-I", "-S", "-B", "-c", crash, str(database)],
        check=True,
        timeout=15,
    )
    assert database.read_bytes() != clean_bytes, "The child must spill dirty pages"
    before = _files_snapshot(location.root)
    assert {path.name for path in _sidecars(before)} == {"pending.sqlite3-journal"}

    status, _, data = _request(create_app(lambda: context, token=TOKEN))
    assert status == 200
    assert (
        data["operators"][0]["journal_state"],
        _files_snapshot(location.root) == before,
    ) == ("unreadable", True)
    assert data["has_outstanding"] is None
    assert data["complete"] is False

    # A normal writer can recover the rollback journal after the API read.
    with closing(_journal(context)) as writer:
        assert not list(writer.entries())
        assert not database.with_name("pending.sqlite3-journal").exists()


@pytest.mark.parametrize(
    ("problem", "expected_state"),
    [
        ("missing-schema", "unreadable"),
        ("missing-folder-after-listing", "unreadable"),
        ("missing-pending-file", "unreadable"),
        ("wrong-file-owner", "identity_mismatch"),
    ],
)
def test_recovery_inventory_preserves_uncertain_operator_states(
    context, monkeypatch, problem, expected_state
):
    location = context.recovery_journals
    folder = location.folder(OPERATOR, TABLE)
    database = folder / "pending.sqlite3"
    folder.mkdir(parents=True)
    if problem == "missing-schema":
        with closing(sqlite3.connect(database)) as db:
            db.execute("CREATE TABLE unexpected (id INTEGER)")
    elif problem == "missing-folder-after-listing":
        iterdir = Path.iterdir

        def enumerate_then_remove(path):
            children = tuple(iterdir(path))
            if path == location.root:
                assert folder in children
                folder.rmdir()
            return iter(children)

        monkeypatch.setattr(Path, "iterdir", enumerate_then_remove)
    elif problem == "wrong-file-owner":
        _event(context)
        expected_owner = reader._expected_owner
        monkeypatch.setattr(
            reader,
            "_expected_owner",
            lambda path, info: path != database and expected_owner(path, info),
        )

    status, _, data = _request(create_app(lambda: context, token=TOKEN))
    assert status == 200
    assert data["operators"][0]["journal_state"] == expected_state
    assert data["operators"][0]["events"] == []
    assert data["has_outstanding"] is None
    assert data["complete"] is False


def test_recovery_inventory_marks_a_journal_with_a_malformed_row_incomplete(context):
    with closing(_journal(context)) as journal:
        journal.begin(NUMBER, START, "synthetic")
        journal.confirm(NUMBER, FINISH, "", "")
        confirmed_id = journal.active_id
        journal.begin(NUMBER, START, "synthetic")
        with journal._db:
            journal._db.execute(
                "UPDATE events SET payload = ? WHERE id = ?",
                ("invalid JSON", journal.active_id),
            )
    status, _, data = _request(create_app(lambda: context, token=TOKEN))
    assert status == 200
    operator = data["operators"][0]
    assert operator["journal_state"] == "unreadable"
    assert [event["event_id"] for event in operator["events"]] == [confirmed_id]
    assert data["has_outstanding"] is True
    assert data["complete"] is False


def test_unreadable_other_journal_alone_makes_inventory_incomplete(context):
    folder = context.recovery_journals.folder("legacy-only", "OPERATOR_3")
    folder.mkdir(parents=True)
    (folder / "pending.sqlite3").write_bytes(b"not a journal")
    status, _, data = _request(create_app(lambda: context, token=TOKEN))
    assert status == 200
    assert all(operator["journal_state"] == "empty" for operator in data["operators"])
    assert data["other_journal_count"] == 1
    assert data["has_outstanding"] is None
    assert data["complete"] is False


def test_outstanding_other_journal_alone_counts_and_prevents_a_not_found(context):
    with closing(_journal(context, "legacy-only", "OPERATOR_3")) as journal:
        journal.begin(NUMBER, START, "synthetic")
        event_id = journal.active_id
    app = create_app(lambda: context, token=TOKEN)
    status, _, data = _request(app)
    assert status == 200
    assert all(operator["events"] == [] for operator in data["operators"])
    assert data["other_journal_count"] == 1
    assert data["has_outstanding"] is True
    assert data["complete"] is True
    status, _, detail = _request(app, f"{API}/{event_id}")
    assert status == 503
    assert detail["error"]["code"] == "recovery_event_unverified"


def test_writer_can_stage_during_recovery_read(context, monkeypatch):
    location = context.recovery_journals
    parse = reader._parse_event
    with closing(_journal(context)) as writer:
        writer.begin(NUMBER, START, "synthetic")
        sidecars = _sidecars(_files_snapshot(location.root))

        def stage_while_parsing(row, operator):
            writer.stage(
                {
                    "operator_id": OPERATOR,
                    "nik": NUMBER,
                    "status": "completed",
                    "finished_at": FINISH,
                },
                "synthetic",
            )
            return parse(row, operator)

        with monkeypatch.context() as patch:
            patch.setattr(reader, "_parse_event", stage_while_parsing)
            result = reader.read_journals(location, {OPERATOR: TABLE})
        assert result.operators[OPERATOR].events[0].ready == 0
        assert _sidecars(_files_snapshot(location.root)) == sidecars
        assert (
            reader.read_journals(location, {OPERATOR: TABLE})
            .operators[OPERATOR]
            .events[0]
            .ready
            == 1
        )


def test_unexpected_wal_is_unreadable_without_creating_sidecars(context):
    _event(context)
    location = context.recovery_journals
    file = location.folder(OPERATOR, TABLE) / "pending.sqlite3"
    with closing(sqlite3.connect(file)) as db:
        assert db.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
        with db:
            db.execute("UPDATE events SET payload=payload || ' '")
        before = _files_snapshot(location.root)
        sidecars = _sidecars(before)
        assert {path.name for path in sidecars} == {
            "pending.sqlite3-wal",
            "pending.sqlite3-shm",
        }
        result = reader.read_journals(location, {OPERATOR: TABLE})
        assert result.operators[OPERATOR].state == "unreadable"
        after = _files_snapshot(location.root)
        assert _sidecars(after) == sidecars
        assert after == before


def test_detail_returns_only_matched_report_fields_and_preview_evidence(
    context, monkeypatch
):
    event_id, path = _event(context)
    path.parent.mkdir(parents=True)
    row = {
        "operator_id": OPERATOR,
        "run_id": REPORT,
        "nik": NUMBER,
        "status": "completed",
        "started_at": START,
        "finished_at": FINISH,
        "url": f"https://synthetic.invalid/{NUMBER}",
    }
    path.write_text(json.dumps(row) + "\n", encoding="utf-8")
    run = SimpleNamespace(run_id=uuid.uuid4(), status="needs_review")
    monkeypatch.setattr(run_store, "active_operator_ids", lambda cursor: {OPERATOR})
    monkeypatch.setattr(
        run_store, "find_report_run", lambda cursor, operator, reference: run
    )
    preview = Mock(spec=PreviewDatabase)
    changed = datetime(2026, 11, 30, tzinfo=UTC)
    preview.recovery_customers.return_value = {
        int(NUMBER): RecoveryCustomer(
            "Fixture", "Direct", changed, f"Changed {NUMBER}", 1, changed, 2
        ),
    }
    context = replace(context, preview_database=preview)
    with monkeypatch.context() as patch:
        patch.setattr(privacy, "_mask_nik", False)
        app = create_app(lambda: context, token=TOKEN)
        status, _, result = _request(app, f"{API}/{event_id}")
    assert status == 200
    assert result["attempt_window"] == {
        "available": True,
        "value": {"started_at": START, "finished_at": None},
    }
    assert result["run"]["value"]["status"] == {
        "available": True,
        "value": "needs_review",
    }
    assert result["run"]["value"]["link"] == f"/v1/runs/{run.run_id}"
    assert result["report_row"]["value"] == {
        "status": "completed",
        "started_at": START,
        "finished_at": FINISH,
    }
    assert result["event"]["name"]["value"] == "Fixture"
    assert result["customer_row"]["value"]["quota"] == 2
    assert (
        result["customer_row"]["value"]["last_transaction_at"] == "2026-11-30T00:00:00Z"
    )
    assert result["operator_has_active_run"] == {"available": True, "value": True}
    assert result["receipt_window"]["value"]["earliest"] == START
    assert result["receipt_window"]["value"]["inclusive"] is True
    assert result["receipt_window"]["value"]["precision"] == "seconds"
    assert result["delivery_receipt"] == {
        "available": False,
        "value": None,
        "policy": "checked_when_worker_acts",
    }
    assert "Rekap Penjualan" in result["shop_check"]
    assert NUMBER not in json.dumps(result)
    preview.recovery_customers.assert_called_once_with(TABLE, [int(NUMBER)])

    for records in [[dict(row, nik="000000****001473")], [row, row]]:
        path.write_text("\n".join(map(json.dumps, records)), encoding="utf-8")
        _, _, detail = _request(app, f"{API}/{event_id}")
        assert detail["report_row"] == {"available": False, "value": None}


def test_number_reveal_is_authenticated_no_store_and_rate_limited(context, monkeypatch):
    event_id, _ = _event(context)
    app = create_app(lambda: context, token=TOKEN)
    monkeypatch.setattr(privacy, "_mask_nik", True)
    counter = Mock()
    monkeypatch.setattr(logging.getLogger("uvicorn.error"), "info", counter)
    path = f"{API}/{event_id}/customer-number"
    before = _files_snapshot(context.recovery_journals.root)
    status, headers, denied = _request(app, path, token="wrong")
    assert status == 401 and headers[b"cache-control"] == b"no-store"
    assert NUMBER not in json.dumps(denied)
    assert _request(app, f"{API}/{NUMBER}/customer-number")[0] == 422
    for _ in range(10):
        status, headers, result = _request(app, path)
        assert (status, headers[b"cache-control"], result) == (
            200,
            b"no-store",
            {"available": True, "customer_number": NUMBER},
        )
    status, headers, denied = _request(app, path)
    assert status == 429 and b"retry-after" in headers
    assert headers[b"cache-control"] == b"no-store"
    assert NUMBER not in json.dumps(denied)
    assert counter.call_count == 10
    assert counter.call_args.args == (
        "Recovery customer number revealed (count=%d)",
        10,
    )
    assert NUMBER not in repr(counter.call_args_list)
    assert _files_snapshot(context.recovery_journals.root) == before
    record = logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        __file__,
        1,
        "%s %s %s %s %s",
        ("127.0.0.1", "GET", f"{API}/{NUMBER}?value={NUMBER}", "1.1", 422),
        None,
    )
    assert not HideRecoveryAccess().filter(record)


def test_preview_uses_guarded_module_connection_and_bound_values(monkeypatch):
    connection = Mock()
    db_cursor = Mock()
    from unittest.mock import MagicMock

    connection.cursor.return_value = MagicMock()
    connection.cursor.return_value.__enter__.return_value = db_cursor
    db_cursor.fetchone.return_value = (datetime(2026, 11, 30, tzinfo=UTC).date(), True)
    db_cursor.fetchall.return_value = [
        (int(NUMBER), "Fixture", "Direct", None, None, None, None, 2)
    ]
    guarded = Mock(return_value=connection)
    monkeypatch.setattr(psycopg2, "connect", guarded)
    preview = PreviewDatabase(HOST, PORT, DATABASE, "fixture_reader")
    result = preview.recovery_customers(TABLE, [int(NUMBER)])
    assert result[int(NUMBER)].quota == 2
    assert guarded.call_args.kwargs["user"] == "fixture_reader"
    assert "password" not in guarded.call_args.kwargs
    assert guarded.call_args.kwargs["connect_timeout"] == 5
    assert guarded.call_args.kwargs["options"].endswith("-c statement_timeout=3000")
    connection.set_session.assert_called_once_with(
        isolation_level="REPEATABLE READ", readonly=True
    )
    assert db_cursor.execute.call_args.args[1] == ([int(NUMBER)],)
    assert NUMBER not in repr(db_cursor.execute.call_args.args[0])
    connection.close.assert_called_once()


def test_run_status_can_come_from_matching_local_metadata(context):
    event_id, report = _event(context)
    meta = report.parents[2] / "run_meta.json"
    meta.parent.mkdir(parents=True)
    meta.write_text(
        json.dumps({"run_id": REPORT, "operators": [OPERATOR], "status": "failed"}),
        encoding="utf-8",
    )
    status, _, result = _request(
        create_app(lambda: context, token=TOKEN), f"{API}/{event_id}"
    )
    assert status == 200
    assert result["run"]["value"]["status"] == {"available": True, "value": "failed"}
    assert result["run"]["value"]["link"] is None
    assert result["operator_has_active_run"] == {"available": True, "value": False}


def test_missing_start_tells_operator_to_leave_event_open(context):
    with closing(_journal(context)) as journal:
        journal.begin(NUMBER, "", "synthetic")
        event_id = journal.active_id
    app = create_app(lambda: context, token=TOKEN)
    status, _, result = _request(app, f"{API}/{event_id}")
    assert status == 200
    assert result["receipt_window"] == {"available": False, "value": None}
    assert "Leave it open and review it with the owner." in result["shop_check"]
    assert "Never clear it with Record no sale." in result["shop_check"]


@pytest.fixture
def waits(context, monkeypatch):
    """What a queued run of the operator waits for, as (cause, number of sales)."""
    monkeypatch.setattr(
        operator_registry,
        "get_operator",
        lambda cursor, operator: SimpleNamespace(legacy_table=TABLE),
    )

    def answer(status="queued"):
        run = SimpleNamespace(status=status, operator_id=OPERATOR)
        wait = recovery_review.queued_wait(context, run)
        return wait and (wait.cause, wait.count)

    return answer


def _decided(journal, event, **changes):
    decision = {
        "verdict": "sold",
        "reason": "exact_detail_match",
        "shop_time": START,
        "effects": ("report", "batch", "quota"),
        **changes,
    }
    with closing(SettlementStore(journal)) as store:
        store.record(
            SettlementCommand(
                event_id=event,
                operator_id=OPERATOR,
                destination="synthetic",
                run_id=str(uuid.UUID(int=7)),
                item_ref="item-1",
                local="unconfirmed",
                row=11,
                rule_version="v1",
                evidence_time=FINISH,
                **decision,
            )
        )


def test_a_queued_run_names_what_it_waits_for(context, waits):
    """The owner is asked only for a sale that TaskBot cannot finish by itself."""
    assert waits() is None
    journal = QuotaJournal(
        context.recovery_journals.root,
        _destination(),
        OPERATOR,
        allow_deferrals=True,
    )
    with closing(journal):
        journal.begin(NUMBER, START, "synthetic")
        event = journal.active_id
        assert waits() == ("waiting_for_settlement", 1)
        assert waits("running") is None

        # Rekap found this sale before the process ended; the last steps are left.
        _decided(journal, event)
        assert waits() == ("waiting_for_delivery", 1)
        (listed,) = recovery_review.list_events(context).operators[0].events
        assert listed.hold_reason == recovery_review.DECISION_RECORDED

        journal.reconcile(event, confirmed_at=START)
        assert waits() == ("waiting_for_delivery", 1)
        assert journal.drain(lambda *_: None) == 1
    assert waits() is None


@pytest.mark.parametrize(
    ("administrators", "sale", "expected"),
    [
        (True, True, ("waiting_for_journal_check", None)),
        (True, False, None),
        (False, True, ("waiting_for_journal_check", None)),
        (False, False, ("waiting_for_journal_check", None)),
    ],
)
def test_a_queued_run_names_a_journal_that_taskbot_cannot_verify(
    context, waits, monkeypatch, administrators, sale, expected
):
    """An elevated start leaves the journal to the Administrators. Empty, it blocks nothing."""
    with closing(_journal(context)) as journal:
        if sale:
            journal.begin(NUMBER, START, "synthetic")
    monkeypatch.setattr(reader, "_expected_owner", lambda *_: False)
    monkeypatch.setattr(reader, "_administrators_own", lambda _: administrators)
    assert waits() == expected


def test_a_queued_run_names_a_damaged_journal(context, waits):
    with closing(_journal(context)) as journal:
        path = journal.folder / "pending.sqlite3"
    path.write_bytes(b"not a journal")
    assert waits() == ("waiting_for_journal_check", None)
