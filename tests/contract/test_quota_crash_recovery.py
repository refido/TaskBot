"""Crash boundaries for the private quota journal (no network or shop required)."""

import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from datetime import UTC, datetime, timedelta
from io import BytesIO, TextIOWrapper
from pathlib import Path
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from psycopg2 import OperationalError

from src.database.operator_quota_store.operator_store import OperatorDatabaseManager
from src.database.quota_delivery import recover_quota, report_syncer
from src.database.quota_delivery.quota_journal import QuotaJournal
from src.database.quota_delivery.recover_quota import receipt_time

DEST = ("fixture", 1, "test", "OPERATOR_1", "operator_01")
START = "2026-11-30T23:59:59+07:00"
END = "2026-12-01T00:00:01+07:00"


def open_journal(root):
    return QuotaJournal(root, DEST, "operator_01")


def sale(nik="fixture"):
    return {
        "operator_id": "operator_01",
        "nik": nik,
        "status": "completed",
        "finished_at": END,
    }


@pytest.mark.parametrize("checkpoint", ["begin", "confirm", "stage"])
def test_journal_survives_abrupt_process_exit(tmp_path, checkpoint):
    # os._exit bypasses Python finalizers and releases the writer's OS lock.
    script = """
import json, os, sys
from pathlib import Path
from src.database.quota_delivery.quota_journal import QuotaJournal
path, checkpoint, destination, start, end = sys.argv[1:]
journal = QuotaJournal(Path(path), tuple(json.loads(destination)), "operator_01")
journal.begin("fixture", start, "items.jsonl")
if checkpoint != "begin":
    journal.confirm("fixture", start, "Fixture", "test")
if checkpoint == "stage":
    journal.stage(dict(operator_id="operator_01", nik="fixture", status="completed", finished_at=end), "items.jsonl")
os._exit(73)
"""
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[2])}
    run = subprocess.run(
        [
            sys.executable,
            "-B",
            "-c",
            script,
            str(tmp_path),
            checkpoint,
            json.dumps(DEST),
            START,
            END,
        ],
        env=env,
        timeout=30,
        check=False,
    )
    assert run.returncode == 73
    with closing(open_journal(tmp_path)) as journal:
        (event,) = journal.entries()
        delivered = []
        if checkpoint == "begin":
            with pytest.raises(RuntimeError, match="no recorded outcome"):
                journal.require_resolved()
            assert (
                journal.drain(lambda *args: pytest.fail("uncertain sale sent to DB"))
                == 0
            )
            journal.reconcile(event["id"], confirmed_at=START)
        assert journal.drain(lambda *args: delivered.append(args)) == 1
        event_id, source, payload = delivered[0]
        assert (event_id, source) == (event["id"], "items.jsonl")
        expected_time = END if checkpoint == "stage" else START
        assert (payload["nik"], payload["status"], payload["finished_at"]) == (
            "fixture",
            "completed",
            expected_time,
        )
        assert journal.drain(lambda *args: pytest.fail("duplicate delivery")) == 0


def test_uncertain_item_can_only_be_resolved_by_its_own_id(tmp_path):
    with closing(open_journal(tmp_path)) as journal:
        journal.begin("fixture", START, "items.jsonl")
        (event,) = journal.entries()
        with pytest.raises(ValueError, match="Unknown"):
            journal.reconcile("wrong-id", confirmed_at=None)
        with pytest.raises(RuntimeError, match="no recorded outcome"):
            journal.begin("another", END, "items.jsonl")
        journal.reconcile(event["id"], confirmed_at=None)
        assert list(journal.entries()) == []
        assert journal.drain(lambda *args: pytest.fail("no-sale changed quota")) == 0


def test_other_writer_cannot_touch_live_operator_journal(tmp_path):
    with closing(open_journal(tmp_path)) as journal:
        journal.begin("fixture", START, "items.jsonl")
        with pytest.raises(RuntimeError, match="locked or unavailable") as error:
            open_journal(tmp_path)
        assert type(error.value) is RuntimeError
        with closing(
            QuotaJournal(
                tmp_path, (*DEST[:-2], "OPERATOR_2", "operator_02"), "operator_02"
            )
        ) as other:
            assert list(other.entries()) == []


def test_retry_retains_event_id_and_preserves_order(tmp_path):
    with closing(open_journal(tmp_path)) as journal:
        for nik in ("first", "second"):
            journal.stage(sale(nik), "items.jsonl")
        attempts = []

        def no_ack(event_id, source, payload):
            attempts.append(event_id)
            raise OSError("commit acknowledgement interrupted")

        with pytest.raises(OSError, match="acknowledgement"):
            journal.drain(no_ack)
    with closing(open_journal(tmp_path)) as journal:
        rows = []
        journal.drain(
            lambda event, source, payload: rows.append((event, payload["nik"]))
        )
        assert [nik for _, nik in rows] == ["first", "second"]
        assert attempts == [rows[0][0]]
        assert rows[0][0] != rows[1][0]


def test_confirmed_event_cannot_be_dismissed_or_replaced_with_skip(tmp_path):
    with closing(open_journal(tmp_path)) as journal:
        journal.begin("fixture", START, "items.jsonl")
        journal.confirm("fixture", START, "", "")
        (event,) = journal.entries()
        with pytest.raises(ValueError, match="Unknown or already resolved"):
            journal.reconcile(event["id"], confirmed_at=None)
        with pytest.raises(ValueError, match="must stay completed"):
            journal.stage(dict(sale(), status="skipped_quota"), "items.jsonl")
        with pytest.raises(ValueError, match="different operator"):
            journal.stage(dict(sale(), operator_id="operator_02"), "items.jsonl")
        (row,) = journal.entries()
        assert json.loads(row["payload"])["status"] == "completed"


def test_manual_receipt_time_requires_timezone():
    from argparse import ArgumentTypeError

    with pytest.raises(ArgumentTypeError):
        receipt_time("2026-11-23 12:00:00")
    assert receipt_time(START) == START


def test_invalid_zero_quota_skip_cannot_block_the_next_sale(tmp_path):
    from src.database.quota_delivery.report_syncer import DatabaseReportSyncer
    from src.reporting.report_files.models import TransactionRow

    with closing(open_journal(tmp_path)) as journal:
        syncer = DatabaseReportSyncer()
        syncer._journal = journal
        journal.begin("invalid-id", START, "items.jsonl")
        syncer._stage_row(
            TransactionRow("invalid-id", "skipped_nik_parsing_failed"), "items.jsonl"
        )
        assert list(journal.entries()) == []
        journal.begin("fixture", START, "items.jsonl")
        journal.confirm("fixture", START, "", "")
        with pytest.raises(ValueError):
            journal.finish_without_quota("fixture")
        delivered = []
        journal.drain(
            lambda event, source, payload: delivered.append(payload["status"])
        )
        assert delivered == ["completed"]


CUSTOMER = "0000000000001234"
SOURCE = "fixture-run/operators/operator_01/items.jsonl"


@pytest.fixture
def recovery_cli(tmp_path, monkeypatch):
    manager = OperatorDatabaseManager.from_env(
        {
            "DB_HOST": DEST[0],
            "DB_PORT": str(DEST[1]),
            "DB_NAME": DEST[2],
            "DB_USER": "fixture",
            "DB_PASSWORD": "fixture",
            "NAME_OPERATORS_1": "Fixture 1",
            "NAME_OPERATORS_2": "Fixture 2",
        }
    )
    monkeypatch.setattr(
        recover_quota.OperatorDatabaseManager, "from_env", lambda: manager
    )
    monkeypatch.setattr(report_syncer, "recovery_directory", lambda: tmp_path)
    monkeypatch.setattr(
        recover_quota.psycopg2,
        "connect",
        lambda **_: pytest.fail("Unexpected database lookup"),
    )
    return manager


def test_recovery_list_shows_customer_run_and_both_times(
    tmp_path, recovery_cli, monkeypatch, capsys
):
    connection = MagicMock()
    monkeypatch.setenv("PGOPTIONS", "-c search_path=public")
    cursor = connection.cursor.return_value.__enter__.return_value
    cursor.fetchall.return_value = [(1234, "Fixture Customer", "Fixture Type")]
    connect = MagicMock(return_value=connection)
    monkeypatch.setattr(recover_quota.psycopg2, "connect", connect)
    with closing(open_journal(tmp_path)) as journal:
        journal.begin(CUSTOMER, START, SOURCE)
        event_id = journal.active_id
        journal.stage(sale(CUSTOMER), SOURCE)
    recover_quota.main(["operator_01", "list"])
    result = capsys.readouterr()
    assert result.err == ""
    assert result.out.strip() == (
        f"{event_id} pending delivery | Customer number: {CUSTOMER} "
        f"| Name: Fixture Customer | Type: Fixture Type | Run: {SOURCE} "
        f"| Started: {START} | Finished: {END}"
    )
    connection.set_session.assert_called_once_with(readonly=True)
    assert connect.call_args.kwargs["connect_timeout"] == 3
    assert (
        connect.call_args.kwargs["options"]
        == "-c search_path=public -c statement_timeout=3000"
    )
    assert [call[0] for call in connection.method_calls[:2]] == [
        "set_session",
        "cursor",
    ]
    assert cursor.execute.call_args.args[1] == ([1234],)
    assert "SELECT" in repr(cursor.execute.call_args.args[0])
    connection.close.assert_called_once()


def test_recovery_list_survives_failed_name_lookup(
    tmp_path, recovery_cli, monkeypatch, capsys
):
    connect = MagicMock(side_effect=OperationalError("dummy database unavailable"))
    monkeypatch.setattr(recover_quota.psycopg2, "connect", connect)
    with closing(open_journal(tmp_path)) as journal:
        journal.begin(CUSTOMER, START, SOURCE)
        event_id = journal.active_id
    recover_quota.main(["operator_01", "list"])
    result = capsys.readouterr()
    assert result.err == ""
    assert result.out.strip() == (
        f"{event_id} needs receipt check | Customer number: {CUSTOMER} "
        f"| Name: unavailable | Type: unavailable | Run: {SOURCE} "
        f"| Started: {START} | Finished: unavailable"
    )
    connect.side_effect = UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid byte")
    recover_quota.main(["operator_01", "list"])
    assert capsys.readouterr() == result


def test_recovery_list_preserves_entry_with_unencodable_name(
    tmp_path, recovery_cli, monkeypatch
):
    connection = MagicMock()
    connection.cursor.return_value.__enter__.return_value.fetchall.return_value = [
        (1234, "Fixture 雪", "Fixture Type"),
    ]
    monkeypatch.setattr(recover_quota.psycopg2, "connect", lambda **_: connection)
    with closing(open_journal(tmp_path)) as journal:
        journal.begin(CUSTOMER, START, SOURCE)
        event_id = journal.active_id
    with TextIOWrapper(BytesIO(), encoding="cp1252") as output:
        with monkeypatch.context() as patch:
            patch.setattr(sys, "stdout", output)
            recover_quota.main(["operator_01", "list"])
        output.flush()
        assert output.buffer.getvalue().decode("cp1252").strip() == (
            f"{event_id} needs receipt check | Customer number: {CUSTOMER} "
            rf"| Name: Fixture \u96ea | Type: Fixture Type | Run: {SOURCE} "
            f"| Started: {START} | Finished: unavailable"
        )


def test_recovery_drain_delivers_known_outcomes_before_guiding_open_item(
    tmp_path, recovery_cli, monkeypatch, capsys
):
    delivered = []
    monkeypatch.setattr(
        report_syncer.DatabaseReportSyncer,
        "_deliver_event",
        lambda self, event_id, source, payload: delivered.append(event_id),
    )
    with closing(open_journal(tmp_path)) as journal:
        journal.stage(sale(CUSTOMER), SOURCE)
        journal.begin(CUSTOMER, START, SOURCE)
        journal.confirm(CUSTOMER, END, "", "")
        pending, confirmed = journal.entries()
        journal.begin(CUSTOMER, START, SOURCE)
        open_id = journal.active_id
    with pytest.raises(SystemExit) as error:
        recover_quota.main(["operator_01", "drain"])
    assert error.value.code == 3
    assert delivered == [pending["id"], confirmed["id"]]
    result = capsys.readouterr()
    assert result.out == ""
    assert result.err == (
        f"Quota event {open_id} needs a receipt check. Check the shop, then run "
        "`uv run python -m src.database.quota_delivery.recover_quota operator_01 "
        f"confirmed {open_id} RECEIPT_TIME` or "
        "`uv run python -m src.database.quota_delivery.recover_quota operator_01 "
        f"no-sale {open_id}`.\n"
    )
    with closing(open_journal(tmp_path)) as journal:
        assert [(row["id"], row["ready"]) for row in journal.entries()] == [
            (open_id, 0)
        ]


@pytest.mark.parametrize("leased", [False, True])
def test_recovery_unknown_event_names_other_operator(
    tmp_path, recovery_cli, monkeypatch, capsys, leased
):
    monkeypatch.setattr(
        recover_quota.psycopg2,
        "connect",
        lambda **_: pytest.fail("Local match needs no DB"),
    )
    other = QuotaJournal(
        tmp_path, (*DEST[:-2], "OPERATOR_2", "operator_02"), "operator_02"
    )
    try:
        other.begin(CUSTOMER, START, SOURCE)
        event_id = other.active_id
        if not leased:
            other.close()
        with pytest.raises(SystemExit) as error:
            recover_quota.main(["operator_01", "no-sale", event_id])
        assert error.value.code == 4
        assert capsys.readouterr().err == (
            f"Quota event {event_id} belongs to operator operator_02. "
            "Run `uv run python -m src.database.quota_delivery.recover_quota operator_02 list` before deciding how to recover it.\n"
        )
    finally:
        if leased:
            other.close()


@pytest.mark.parametrize("receipt_table", ["OPERATOR_2", None])
def test_recovery_unknown_event_checks_receipt_and_reports_evidence(
    tmp_path, recovery_cli, monkeypatch, capsys, receipt_table
):
    event_id = str(uuid4())
    connection = MagicMock()
    cursor = connection.cursor.return_value.__enter__.return_value
    cursor.fetchone.return_value = (receipt_table,) if receipt_table else None
    monkeypatch.setattr(recover_quota.psycopg2, "connect", lambda **_: connection)
    with pytest.raises(SystemExit) as error:
        recover_quota.main(["operator_01", "no-sale", event_id])
    assert error.value.code == 4
    result = capsys.readouterr()
    assert result.out == ""
    if receipt_table:
        assert result.err == (
            f"Quota event {event_id} is already settled for operator operator_02 "
            "according to its database receipt.\n"
        )
    else:
        assert result.err == (
            f"Quota event {event_id} was not found in the configured journals or database receipts. "
            "Verify the ID and operator in the interruption log, then run `uv run python -m src.database.quota_delivery.recover_quota operator_01 list`.\n"
        )
    connection.set_session.assert_called_once_with(readonly=True)
    assert cursor.execute.call_args.args[1] == (event_id,)
    assert (
        len(list(tmp_path.iterdir())) == 1
    )  # No journal created for the other operator.


def test_recovery_unknown_event_reports_locked_pending_database(
    tmp_path, recovery_cli, monkeypatch, capsys
):
    event_id = str(uuid4())
    connection = MagicMock()
    connection.cursor.return_value.__enter__.return_value.fetchone.return_value = None
    monkeypatch.setattr(recover_quota.psycopg2, "connect", lambda **_: connection)
    with closing(
        QuotaJournal(tmp_path, (*DEST[:-2], "OPERATOR_2", "operator_02"), "operator_02")
    ):
        (pending,) = tmp_path.glob("*/pending.sqlite3")
        with closing(sqlite3.connect(pending)) as db:
            db.execute("BEGIN EXCLUSIVE")
            with pytest.raises(SystemExit) as error:
                recover_quota.main(["operator_01", "no-sale", event_id])
    assert error.value.code == 4
    assert capsys.readouterr().err == (
        f"Quota event {event_id} could not be verified. Unavailable: operator_02. "
        "Check the interruption log and retry with the operator shown there (current: operator_01).\n"
    )


def test_recovery_handles_locked_selected_operator(tmp_path, recovery_cli, capsys):
    with closing(open_journal(tmp_path)), pytest.raises(SystemExit) as error:
        recover_quota.main(["operator_01", "list"])
    assert error.value.code == 5
    assert capsys.readouterr().err == (
        "Quota journal for operator_01 is locked or unavailable. "
        "Wait for TaskBot or the other recovery command to finish and retry.\n"
    )


@pytest.mark.parametrize(
    ("timestamp", "message"),
    [
        ("2026-11-30T16:59:58+00:00", "is before the attempt started"),
        ("future", "is in the future"),
    ],
)
def test_recovery_refuses_receipt_time_outside_attempt_window(
    tmp_path, recovery_cli, capsys, monkeypatch, timestamp, message
):
    if timestamp == "future":
        timestamp = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    with closing(open_journal(tmp_path)) as journal:
        journal.begin(CUSTOMER, START, SOURCE)
        event_id = journal.active_id
    monkeypatch.setattr(
        recover_quota,
        "_prompt_confirmation",
        lambda _: pytest.fail("Invalid receipt prompted"),
    )
    with pytest.raises(SystemExit) as error:
        recover_quota.main(["operator_01", "confirmed", event_id, timestamp])
    assert error.value.code == 6
    assert capsys.readouterr().err == f"The receipt time {message}.\n"
    with closing(open_journal(tmp_path)) as journal:
        assert journal.open_item(event_id)["started_at"] == START


@pytest.mark.parametrize(
    ("interactive", "answer", "message"),
    [
        (True, "", "Confirmation declined. The event is still open."),
        (
            False,
            "yes",
            "Confirmation requires an interactive terminal. The event is still open.",
        ),
        (True, "yes", ""),
        (True, "yep", "Confirmation declined. The event is still open."),
        (True, EOFError, "Confirmation declined. The event is still open."),
        (True, KeyboardInterrupt, "Confirmation declined. The event is still open."),
    ],
)
def test_recovery_remote_only_requires_explicit_masked_confirmation(
    tmp_path, recovery_cli, capsys, monkeypatch, interactive, answer, message
):
    with closing(open_journal(tmp_path)) as journal:
        journal.begin(CUSTOMER, START, SOURCE)
        event_id = journal.active_id
    # Independent dummy shop receipt exists while the journal has only the attempt.
    shop_receipts = [(CUSTOMER, END)]
    prompts = []
    delivered = []

    def reply(prompt):
        prompts.append(prompt)
        if isinstance(answer, type):
            raise answer()
        return answer

    monkeypatch.setattr(sys.stdin, "isatty", lambda: interactive)
    monkeypatch.setattr("builtins.input", reply)
    monkeypatch.setattr(
        report_syncer.DatabaseReportSyncer,
        "_deliver_event",
        lambda self, delivery_id, source, payload: delivered.append(
            (
                delivery_id,
                source,
                payload["nik"],
                payload["finished_at"],
                payload["status"],
            )
        ),
    )
    command = ["operator_01", "confirmed", event_id, shop_receipts[0][1]]
    if message:
        with pytest.raises(SystemExit) as error:
            recover_quota.main(command)
        assert error.value.code == 7
        result = capsys.readouterr()
        assert result.err == message + "\n"
        assert result.out == ""
        assert delivered == []
        with closing(open_journal(tmp_path)) as journal:
            assert journal.open_item(event_id)["started_at"] == START
    else:
        recover_quota.main(command)
        recover_quota.main(["operator_01", "drain"])
        assert capsys.readouterr().out == "Quota recovery complete.\n" * 2
        assert delivered == [(event_id, SOURCE, *shop_receipts[0], "completed")]
        with closing(open_journal(tmp_path)) as journal:
            assert list(journal.entries()) == []
    assert prompts == (
        [f"Record a sale for customer number ****1234 at {END}? [y/N] "]
        if interactive
        else []
    )
    assert shop_receipts == [(CUSTOMER, END)]


def test_recovery_after_begin_leaves_quota_untouched(
    tmp_path, recovery_cli, monkeypatch, capsys
):
    with closing(open_journal(tmp_path)) as journal:
        journal.begin(CUSTOMER, START, SOURCE)
        event_id = journal.active_id
    monkeypatch.setattr(
        report_syncer.DatabaseReportSyncer,
        "_deliver_event",
        lambda *args: pytest.fail(
            "The shop had no sale, so no quota should be delivered"
        ),
    )
    recover_quota.main(["operator_01", "no-sale", event_id])
    recover_quota.main(["operator_01", "drain"])
    assert capsys.readouterr().out == "Quota recovery complete.\n" * 2
    with closing(open_journal(tmp_path)) as journal:
        assert list(journal.entries()) == []


def test_recovery_approval_must_be_boolean_true(tmp_path, recovery_cli):
    with closing(open_journal(tmp_path)) as journal:
        journal.begin(CUSTOMER, START, SOURCE)
        event_id = journal.active_id
        with pytest.raises(recover_quota.ConfirmationDeclined):
            recover_quota.confirm_recovery(
                journal, recovery_cli, event_id, END, lambda _: 1
            )
        assert journal.event_state(event_id) == 0

        approval = MagicMock(return_value="yes")
        with pytest.raises(recover_quota.ConfirmationDeclined):
            recover_quota.dismiss_no_sale(journal, recovery_cli, event_id, approval)
        approval.assert_called_once_with(
            recover_quota.RecoveryAttempt(event_id, "operator_01", "****1234")
        )
        assert journal.event_state(event_id) == 0


def _replace_open_checkpoint(journal, payload):
    with journal._db:
        journal._db.execute(
            "UPDATE events SET payload=? WHERE id=?",
            (json.dumps(payload), journal.active_id),
        )


@pytest.mark.parametrize("start", [None, "2026-11-30T23:59:59"])
def test_recovery_rejects_missing_or_naive_start(tmp_path, recovery_cli, start):
    with closing(open_journal(tmp_path)) as journal:
        journal.begin(CUSTOMER, START, SOURCE)
        payload = journal.open_item(journal.active_id)
        if start is None:
            del payload["started_at"]
        else:
            payload["started_at"] = start
        _replace_open_checkpoint(journal, payload)
        with pytest.raises(
            recover_quota.InvalidReceiptTime, match="no valid attempt start"
        ):
            recover_quota.confirm_recovery(
                journal,
                recovery_cli,
                journal.active_id,
                END,
                lambda _: pytest.fail("Invalid attempt was offered for approval"),
            )
        assert journal.event_state(journal.active_id) == 0


@pytest.mark.parametrize("receipt", ["2026-11-30T16:59:59+00:00", END])
def test_recovery_accepts_inclusive_receipt_bounds(
    tmp_path, recovery_cli, monkeypatch, receipt
):
    class FixedClock(datetime):
        @classmethod
        def now(cls, tz):
            return datetime.fromisoformat(END).astimezone(tz)

    monkeypatch.setattr(recover_quota, "datetime", FixedClock)
    with closing(open_journal(tmp_path)) as journal:
        journal.begin(CUSTOMER, START, SOURCE)
        result = recover_quota.confirm_recovery(
            journal, recovery_cli, journal.active_id, receipt, lambda _: True
        )
        (row,) = journal.entries()
        assert row["ready"] == 1
        assert (
            json.loads(row["payload"])["finished_at"] == result.receipt_time == receipt
        )


def test_recovery_failed_receipt_lookup_leaves_existence_unverified(
    tmp_path, recovery_cli, monkeypatch, capsys
):
    event_id = str(uuid4())
    for failure in (
        OperationalError("dummy DB error"),
        UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid byte"),
    ):
        guard = MagicMock(side_effect=failure)
        monkeypatch.setattr(recover_quota.psycopg2, "connect", guard)
        with pytest.raises(SystemExit) as error:
            recover_quota.main(["operator_01", "no-sale", event_id])
        assert error.value.code == 4
        assert (
            f"Quota event {event_id} could not be verified. Unavailable: database receipts."
            in capsys.readouterr().err
        )
        guard.assert_called_once()
    with closing(open_journal(tmp_path)) as journal:
        assert list(journal.entries()) == []


def test_recovery_probes_other_journal_in_read_only_mode(tmp_path, monkeypatch):
    with closing(open_journal(tmp_path)) as journal:
        journal.begin(CUSTOMER, START, SOURCE)
        event_id = journal.active_id
    connection = MagicMock(wraps=sqlite3.connect)
    monkeypatch.setattr(sqlite3, "connect", connection)
    assert recover_quota.read_event_state(tmp_path, DEST, event_id) == 0
    (uri,) = connection.call_args.args
    assert uri.endswith("/pending.sqlite3?mode=ro")
    assert connection.call_args.kwargs == {"uri": True, "timeout": 0}


def test_stage_accepts_legacy_checkpoint_without_start(tmp_path):
    with closing(open_journal(tmp_path)) as journal:
        journal.begin(CUSTOMER, START, SOURCE)
        payload = journal.open_item(journal.active_id)
        del payload["started_at"]
        _replace_open_checkpoint(journal, payload)
        journal.stage(sale(CUSTOMER), SOURCE)
        (row,) = journal.entries()
        assert row["ready"] == 1
        assert json.loads(row["payload"]) == sale(CUSTOMER)


def test_recovery_known_outcome_has_runnable_drain_command(
    tmp_path, recovery_cli, capsys
):
    with closing(open_journal(tmp_path)) as journal:
        journal.stage(sale(CUSTOMER), SOURCE)
        (row,) = journal.entries()
    with pytest.raises(SystemExit) as error:
        recover_quota.main(["operator_01", "no-sale", row["id"]])
    assert error.value.code == 4
    assert (
        "`uv run python -m src.database.quota_delivery.recover_quota operator_01 drain`"
        in capsys.readouterr().err
    )
