"""P5: effective settlement outcomes in report files, the API run summary and batches.

Every value is synthetic. Customer numbers start with 9999; event IDs are random UUIDs.
With `TASKBOT_REKAP_SETTLEMENT` off, every surface keeps its exact legacy bytes.
"""

import json
import uuid
from dataclasses import replace
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from test_api_run_summary import NOW, REPORT_ID, RUN, TOKEN, _Server, report_path

from src.controllers import ControllerContext
from src.controllers import runs as run_cases
from src.database.app_store.connection import AppDatabase
from src.reporting import transaction_report_coordinator as reporting
from src.reporting.run_summaries import analytics
from src.shared.rekap_settlement_projection import ARTIFACT, SettlementEffect
from src.shared.transaction_outcome import SALE_UNCONFIRMED

SOLD_NUMBER = "9999000000000001"
HELD_NUMBER = "9999000000000002"
DONE_NUMBER = "9999000000000003"
STARTS = [f"2026-12-02T09:0{index}:00+07:00" for index in range(3)]
EXPECTED_BLOCK = {
    "revision": 1,
    "publication": "complete",
    "outcomes": {"sold": 1, "not_sold": 0, "unverified_hold": 0, "audit_hold": 0},
    "held": 1,
    "audit_holds": 0,
    "effective_counts": {"total": 3, "completed": 2, "error": 1},
    "reason_counts": {"exact_detail_match": 1},
}


def _reporter(tmp_path):
    reporter = reporting.TransactionReporter(
        operator_id=RUN.operator_id,
        run_context=SimpleNamespace(
            run_id=REPORT_ID, started_at=NOW.isoformat(), run_dir=tmp_path
        ),
    )
    reporter.complete(DONE_NUMBER, STARTS[2])
    for number, started in ((SOLD_NUMBER, STARTS[0]), (HELD_NUMBER, STARTS[1])):
        reporter.error(
            number,
            started,
            RuntimeError("synthetic unconfirmed sale"),
            unconfirmed_sale=True,
        )
    return reporter


def _sold(started=STARTS[0], event_id=None):
    return SettlementEffect(
        event_id=event_id or str(uuid.uuid4()),
        item_started_at=started,
        outcome="sold",
        reason="exact_detail_match",
        rule_version="v1",
    )


class _FrozenClock(datetime):
    @classmethod
    def now(cls, tz=None):
        return NOW


@pytest.fixture
def frozen(monkeypatch):
    monkeypatch.setattr(reporting, "now_iso", NOW.isoformat)
    monkeypatch.setattr(analytics, "datetime", _FrozenClock)


def test_switch_off_report_bytes_and_settlement_refused(tmp_path, monkeypatch, frozen):
    monkeypatch.delenv("TASKBOT_REKAP_SETTLEMENT", raising=False)
    reporter = _reporter(tmp_path)
    reporter.write_files()
    baseline = reporter.meta_path.read_bytes()
    with pytest.raises(RuntimeError):
        reporter.apply_settlement(_sold())
    assert not (reporter.run_dir / ARTIFACT).exists()
    # A leftover artifact from an enabled run is ignored while the switch is off.
    monkeypatch.setenv("TASKBOT_REKAP_SETTLEMENT", "1")
    reporter.apply_settlement(_sold())
    monkeypatch.setenv("TASKBOT_REKAP_SETTLEMENT", "0")
    reporter.write_files()
    assert reporter.meta_path.read_bytes() == baseline
    assert reporter.settlement_batch_results() is None


def test_enabled_summary_projects_one_effective_outcome(tmp_path, monkeypatch, frozen):
    monkeypatch.setenv("TASKBOT_REKAP_SETTLEMENT", "1")
    reporter = _reporter(tmp_path)
    reporter.write_files()
    before = json.loads(reporter.meta_path.read_text(encoding="utf-8"))
    # An unsettled unconfirmed sale is an explicit hold before any decision.
    assert before["rekap_settlement"]["held"] == 2
    assert before["rekap_settlement"]["revision"] == 0
    sold = _sold()
    assert reporter.apply_settlement(sold) is True
    assert reporter.apply_settlement(sold) is False  # replay
    text = reporter.meta_path.read_text(encoding="utf-8")
    summary = json.loads(text)
    assert summary["rekap_settlement"] == EXPECTED_BLOCK
    # The original processing events stay in the legacy fields and rows.
    assert summary["counts"] == before["counts"]
    assert [row.status for row in reporter.rows] == ["completed", "error", "error"]
    for private in (SOLD_NUMBER, HELD_NUMBER, DONE_NUMBER, sold.event_id):
        assert private not in json.dumps(summary["rekap_settlement"])
    artifact = (reporter.run_dir / ARTIFACT).read_text(encoding="utf-8")
    assert all(number not in artifact for number in (SOLD_NUMBER, HELD_NUMBER))
    assert reporter.settlement_batch_results() == (
        {
            DONE_NUMBER: "completed",
            SOLD_NUMBER: "completed",
            HELD_NUMBER: "unverified",
        },
        {SOLD_NUMBER: "sold", HELD_NUMBER: "unverified_hold"},
    )


def test_settlement_needs_exactly_one_original_row(tmp_path, monkeypatch, frozen):
    monkeypatch.setenv("TASKBOT_REKAP_SETTLEMENT", "1")
    reporter = _reporter(tmp_path)
    with pytest.raises(LookupError):
        reporter.apply_settlement(_sold(started="2026-12-02T10:00:00+07:00"))
    reporter.error(
        HELD_NUMBER, STARTS[1], RuntimeError("synthetic"), unconfirmed_sale=True
    )
    with pytest.raises(LookupError):
        reporter.apply_settlement(_sold(started=STARTS[1]))
    assert not (reporter.run_dir / ARTIFACT).exists()


def test_settlement_summary_http_is_gated_and_pending_aware(
    tmp_path, monkeypatch, playwright
):
    run = replace(RUN, status="needs_review", ended_at=NOW)
    monkeypatch.setattr(run_cases, "get_run", lambda *_: run)
    monkeypatch.delenv("TASKBOT_REKAP_SETTLEMENT", raising=False)
    summary = report_path(tmp_path)
    counts = {"total": 3, "completed": 1, "error": 2}
    legacy = {
        "counts": counts,
        "analytics": {"error_analysis": {"error_labels": {SALE_UNCONFIRMED: 2}}},
    }
    summary.write_text(json.dumps(legacy), encoding="utf-8")
    context = ControllerContext(database=Mock(spec=AppDatabase), reports_root=tmp_path)
    endpoint = f"/v1/runs/{run.run_id}/summary"
    with _Server(context) as origin:
        request = playwright.request.new_context(
            base_url=origin, extra_http_headers={"Authorization": f"Bearer {TOKEN}"}
        )
        try:
            baseline = request.get(endpoint)
            assert baseline.status == 200
            assert "rekap_settlement" not in baseline.json()
            # Correction recorded out of run; the summary has not been rebuilt yet.
            monkeypatch.setenv("TASKBOT_REKAP_SETTLEMENT", "1")
            folder = summary.parent
            reporter_effect = _sold()
            from src.shared.rekap_settlement_projection import record_effect

            record_effect(folder, reporter_effect, "error", SALE_UNCONFIRMED)
            pending = request.get(endpoint).json()["rekap_settlement"]
            assert pending == {**EXPECTED_BLOCK, "publication": "pending"}
            # Once the summary carries the same revision, publication is complete.
            summary.write_text(
                json.dumps({**legacy, "rekap_settlement": EXPECTED_BLOCK}),
                encoding="utf-8",
            )
            complete = request.get(endpoint)
            assert complete.json()["rekap_settlement"] == EXPECTED_BLOCK
            assert reporter_effect.event_id not in complete.text()
            # Switch off: exact legacy bytes and ETag even with the artifact present.
            summary.write_text(json.dumps(legacy), encoding="utf-8")
            monkeypatch.setenv("TASKBOT_REKAP_SETTLEMENT", "0")
            disabled = request.get(endpoint)
            assert disabled.body() == baseline.body()
            assert disabled.headers["etag"] == baseline.headers["etag"]
            # Enabled, but an unreadable artifact omits the block.
            monkeypatch.setenv("TASKBOT_REKAP_SETTLEMENT", "1")
            (folder / ARTIFACT).write_text("{", encoding="utf-8")
            assert "rekap_settlement" not in request.get(endpoint).json()
        finally:
            request.dispose()


def test_run_detail_and_items_project_the_effective_outcome(
    tmp_path, monkeypatch, playwright
):
    from src.shared.rekap_settlement_projection import record_effect

    run = replace(RUN, status="needs_review", ended_at=NOW)
    monkeypatch.setattr(run_cases, "get_run", lambda *_: run)
    monkeypatch.delenv("TASKBOT_REKAP_SETTLEMENT", raising=False)
    summary = report_path(tmp_path)
    summary.write_text(
        json.dumps(
            {
                "counts": {"total": 3, "completed": 1, "error": 2},
                "analytics": {
                    "error_analysis": {"error_labels": {SALE_UNCONFIRMED: 2}}
                },
            }
        ),
        encoding="utf-8",
    )
    rows = [
        {"nik": DONE_NUMBER, "status": "completed", "started_at": STARTS[2]},
        {
            "nik": SOLD_NUMBER,
            "status": "error",
            "error_label": SALE_UNCONFIRMED,
            "started_at": STARTS[0],
        },
        {
            "nik": HELD_NUMBER,
            "status": "error",
            "error_label": SALE_UNCONFIRMED,
            "started_at": STARTS[1],
        },
    ]
    summary.with_name("items.jsonl").write_text(
        "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8"
    )
    record_effect(summary.parent, _sold(), "error", SALE_UNCONFIRMED)
    context = ControllerContext(database=Mock(spec=AppDatabase), reports_root=tmp_path)
    detail, items = f"/v1/runs/{run.run_id}", f"/v1/runs/{run.run_id}/items"
    with _Server(context) as origin:
        request = playwright.request.new_context(
            base_url=origin, extra_http_headers={"Authorization": f"Bearer {TOKEN}"}
        )
        try:
            legacy_detail = request.get(detail)
            legacy_items = request.get(items)
            assert legacy_detail.status == 200 and legacy_items.status == 200
            assert "rekap_settlement" not in legacy_detail.json()
            assert "effective_status" not in legacy_items.text()
            monkeypatch.setenv("TASKBOT_REKAP_SETTLEMENT", "1")
            enabled = request.get(detail).json()
            # The run keeps its original status; the effective view is additive.
            assert enabled["status"] == "needs_review"
            assert enabled["rekap_settlement"] == {
                **EXPECTED_BLOCK,
                "publication": "pending",
            }
            projected = [
                (
                    row["status"],
                    row["effective_status"],
                    row["effective_error_label"],
                    row["rekap_held"],
                    row["rekap_audit"],
                )
                for row in request.get(items).json()
            ]
            assert projected == [
                ("completed", "completed", "", False, False),
                ("error", "completed", "", False, False),
                ("error", "error", SALE_UNCONFIRMED, True, False),
            ]
            monkeypatch.setenv("TASKBOT_REKAP_SETTLEMENT", "0")
            assert request.get(detail).body() == legacy_detail.body()
            assert request.get(items).body() == legacy_items.body()
        finally:
            request.dispose()
