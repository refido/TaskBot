"""`recover_quota` with the manual correction switch (Manual correction Q7, RB7).

The journal and report files are real, in a temporary folder. PostgreSQL is never
reached: a legacy journal's open event needs no lookup, and delivery is replaced. With
the switch off the command must behave exactly as before; the existing recovery tests in
`tests/contract/test_quota_crash_recovery.py` pin that output.
"""

from __future__ import annotations

import json
import sys
import uuid
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "harness"))

from settlement_run import Run, Sale, write_run

from src.database.operator_quota_store.operator_store import OperatorDatabaseManager
from src.database.quota_delivery import recover_quota, report_syncer
from src.database.quota_delivery.quota_journal import QuotaJournal
from src.shared import rekap_settlement_projection as projection
from src.shared.rekap_settlement_projection import (
    ARTIFACT,
    SettlementEffect,
    read_effects,
    record_effect,
)
from src.shared.transaction_outcome import SALE_UNCONFIRMED

DEST = ("fixture", 1, "test", "OPERATOR_1", "operator_01")
NUMBER = "9999000000001234"


@pytest.fixture
def cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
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
    journals = tmp_path / "journals"
    journals.mkdir()
    monkeypatch.setattr(report_syncer, "recovery_directory", lambda: journals)
    monkeypatch.setattr(
        recover_quota.psycopg2,
        "connect",
        lambda **_: pytest.fail("Unexpected database lookup"),
    )
    monkeypatch.delenv(projection.SWITCH, raising=False)
    monkeypatch.delenv(projection.MANUAL_SWITCH, raising=False)
    return journals


def _attempt(root: Path, journals: Path, *, minutes_ago: int) -> tuple[Run, str]:
    started = datetime.now(UTC).replace(microsecond=0) - timedelta(minutes=minutes_ago)
    run = Run(root / "reports", started)
    sale = Sale(NUMBER, started)
    run.sales.append(sale)
    with closing(QuotaJournal(journals, DEST, "operator_01")) as journal:
        journal.begin(NUMBER, sale.started_at, run.source)
        event_id = journal.active_id
    assert event_id is not None
    sale.event_id = event_id
    write_run(run)
    return run, event_id


def _open_events(journals: Path) -> list[str]:
    with closing(QuotaJournal(journals, DEST, "operator_01")) as journal:
        return [row["id"] for row in journal.entries()]


def test_switch_off_keeps_todays_no_sale(
    tmp_path: Path, cli: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run, event_id = _attempt(tmp_path, cli, minutes_ago=5)
    recover_quota.main(["operator_01", "no-sale", event_id])
    out = capsys.readouterr()
    assert (out.out, out.err) == ("Quota recovery complete.\n", "")
    assert _open_events(cli) == []
    assert not (run.folder / ARTIFACT).exists()


def test_switch_on_corrects_the_report_before_removing_the_event(
    tmp_path: Path,
    cli: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(projection.MANUAL_SWITCH, "1")
    run, event_id = _attempt(tmp_path, cli, minutes_ago=90)
    items = (run.folder / "items.jsonl").read_bytes()
    recover_quota.main(["operator_01", "no-sale", event_id])
    out = capsys.readouterr()
    assert out.err == ""
    assert out.out == (
        "Report corrected: no sale (owner decision).\nQuota recovery complete.\n"
    )
    assert _open_events(cli) == []
    stored = read_effects(run.folder)
    assert stored is not None
    record = stored.records[event_id]
    assert (record.effect.reason, record.effective_error_label) == (
        "owner_no_sale",
        "owner_no_sale",
    )
    summary = json.loads((run.folder / "summary.json").read_text(encoding="utf-8"))
    assert summary["rekap_settlement"]["effective_counts"]["no_sale"] == 1
    assert (run.folder / "items.jsonl").read_bytes() == items
    assert NUMBER not in out.out


def test_switch_on_refuses_a_recent_no_sale_and_changes_nothing(
    tmp_path: Path,
    cli: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(projection.MANUAL_SWITCH, "1")
    run, event_id = _attempt(tmp_path, cli, minutes_ago=10)
    with pytest.raises(SystemExit) as stopped:
        recover_quota.main(["operator_01", "no-sale", event_id])
    assert stopped.value.code == 6
    out = capsys.readouterr()
    assert out.out == ""
    assert out.err.startswith("Wait until 60 minutes after the attempt")
    assert _open_events(cli) == [event_id]
    assert not (run.folder / ARTIFACT).exists()


def test_switch_on_refuses_a_no_sale_against_a_stored_sale(
    tmp_path: Path,
    cli: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(projection.MANUAL_SWITCH, "1")
    run, event_id = _attempt(tmp_path, cli, minutes_ago=90)
    record_effect(
        run.folder,
        SettlementEffect(
            event_id=event_id,
            item_started_at=run.sales[0].started_at,
            outcome="sold",
            reason="exact_detail_match",
            rule_version="pilot6-2026-12-15",
        ),
        "error",
        SALE_UNCONFIRMED,
    )
    before = (run.folder / ARTIFACT).read_bytes()
    with pytest.raises(SystemExit) as stopped:
        recover_quota.main(["operator_01", "no-sale", event_id])
    assert stopped.value.code == 1
    assert "decided this sale the other way" in capsys.readouterr().err
    assert _open_events(cli) == [event_id]
    assert (run.folder / ARTIFACT).read_bytes() == before


def test_switch_on_without_a_report_row_still_clears_and_says_so(
    tmp_path: Path,
    cli: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(projection.MANUAL_SWITCH, "1")
    run, event_id = _attempt(tmp_path, cli, minutes_ago=90)
    (run.folder / "items.jsonl").write_text("", encoding="utf-8")
    recover_quota.main(["operator_01", "no-sale", event_id])
    assert capsys.readouterr().out == (
        "Report not corrected: no report row for this attempt.\n"
        "Quota recovery complete.\n"
    )
    assert _open_events(cli) == []
    assert not (run.folder / ARTIFACT).exists()


def test_switch_on_corrects_a_verified_sale(
    tmp_path: Path,
    cli: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(projection.MANUAL_SWITCH, "1")
    run, event_id = _attempt(tmp_path, cli, minutes_ago=10)
    delivered: list[tuple[str, Any]] = []
    monkeypatch.setattr(
        report_syncer.DatabaseReportSyncer,
        "_deliver_event",
        lambda self, delivery_id, source, payload: delivered.append(
            (delivery_id, payload["status"])
        ),
    )
    monkeypatch.setattr(recover_quota, "_prompt_confirmation", lambda _: True)
    receipt = (run.started + timedelta(seconds=10)).isoformat()
    recover_quota.main(["operator_01", "confirmed", event_id, receipt])
    assert capsys.readouterr().out == (
        "Report corrected: sale (owner decision).\nQuota recovery complete.\n"
    )
    assert delivered == [(event_id, "completed")]
    stored = read_effects(run.folder)
    assert stored is not None
    assert stored.records[event_id].effective_status == "completed"


def test_switch_on_declined_sale_writes_nothing(
    tmp_path: Path,
    cli: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(projection.MANUAL_SWITCH, "1")
    run, event_id = _attempt(tmp_path, cli, minutes_ago=10)
    monkeypatch.setattr(recover_quota, "_prompt_confirmation", lambda _: False)
    receipt = (run.started + timedelta(seconds=10)).isoformat()
    with pytest.raises(SystemExit) as stopped:
        recover_quota.main(["operator_01", "confirmed", event_id, receipt])
    assert stopped.value.code == 7
    assert _open_events(cli) == [event_id]
    assert not (run.folder / ARTIFACT).exists()
    assert str(uuid.UUID(event_id)) == event_id
