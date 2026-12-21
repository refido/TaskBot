"""P0: why a run ended, the worker's state and a day's evidence, over the API.

Every value is synthetic: customer numbers start with 9999, report IDs are made up, and no
shop or real database is used. The database is a mock; the report files are written in
`tmp_path` in the shapes the worker writes.
"""

from __future__ import annotations

import json
import re
import uuid
from contextlib import nullcontext
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, Mock

import pytest
from playwright.sync_api import Playwright
from test_api_http import TOKEN, _Server

from src.api import run_diagnosis, run_evidence
from src.api.run_diagnosis import diagnose
from src.api.run_totals import report_directory
from src.controllers import (
    ControllerContext,
    recovery_review,
    worker_ownership,
    worker_status,
)
from src.controllers import runs as run_cases
from src.database.app_store import run_store
from src.database.app_store.connection import AppDatabase
from src.database.app_store.run_store import RunRecord

REPORT_ID = "20261216_185049_9766"
NOW = datetime(2026, 12, 16, 11, 50, tzinfo=UTC)
CUSTOMER = "9999000000000001"
FULL_NUMBER = re.compile(r"(?<![0-9])[0-9]{16}(?![0-9])")
RUN = RunRecord(
    run_id=uuid.UUID(int=1),
    operator_id="operator_01",
    source="database_queue",
    batch_id=None,
    max_items=None,
    first_processing_day=False,
    status="completed_with_errors",
    status_reason=None,
    settings_version=1,
    report_run_id=REPORT_ID,
    execution_status="completed",
    persistence_status="successful",
    counts={
        "completed": 100,
        "skipped_nik_mismatch": 1,
        "skipped_out_of_stock": 1,
        "total": 102,
    },
    submitted_at=NOW,
    started_at=NOW,
    ended_at=NOW,
)
EVENING_OUTCOMES = {
    "requested": 1952,
    "processed": 102,
    "remaining": 1850,
    "completed": 100,
    "transaction_errors": 0,
    "customers_skipped": 1,
    "out_of_stock": 1,
    "unconfirmed": 0,
}
FENCE = {
    "selection_held": 0,
    "sale_step_held": 0,
    "fence_failed": False,
    "settlement_state": "nothing_held",
}


def _write_report(
    root: Path,
    run: RunRecord = RUN,
    *,
    outcome: dict[str, Any] | None = None,
    error_labels: dict[str, int] | None = None,
    shadow: dict[str, int] | None = None,
) -> Path:
    folder = report_directory(root, REPORT_ID)
    operator = folder / "operators" / run.operator_id
    operator.mkdir(parents=True, exist_ok=True)
    account = {
        "status": run.status,
        "counts": run.counts,
        "requested_nik_count": 1952,
        "processed_nik_count": 102,
        "remaining_nik_count": 1850,
        "transaction_error_count": 0,
        "rekap_fence": FENCE,
        **(outcome or {}),
    }
    meta = {
        "run_id": REPORT_ID,
        "status": run.status,
        "operators": [run.operator_id],
        "account_outcomes": {run.operator_id: account},
    }
    (folder / "run_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    summary = {
        "run_id": REPORT_ID,
        "counts": run.counts,
        # Private values the projection must never copy.
        "nik_lists": {"successful": [CUSTOMER]},
        "analytics": {"error_analysis": {"error_labels": error_labels or {}}},
    }
    (operator / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
    if shadow is not None:
        artifact = {"counts": shadow, "attempts": [{"customer": CUSTOMER}]}
        (operator / "rekap-shadow.json").write_text(
            json.dumps(artifact), encoding="utf-8"
        )
    return folder


def test_the_evening_run_explains_its_errors_without_any_error(tmp_path, monkeypatch):
    monkeypatch.setenv("TASKBOT_REKAP_SHADOW", "1")
    _write_report(
        tmp_path,
        shadow={"match": 100, "no_match_yet": 0, "ambiguous": 0, "error": 0},
    )
    result = diagnose(tmp_path, RUN)
    assert result == {
        "cause": "customer_outcomes",
        "error_type": None,
        "factors": ["customers_skipped", "out_of_stock", "queue_remaining"],
        "outcomes": EVENING_OUTCOMES,
        "rekap_fence": FENCE,
        "rekap_shadow": {"match": 100, "no_match_yet": 0, "ambiguous": 0, "error": 0},
    }
    assert not FULL_NUMBER.search(json.dumps(result))


def test_errors_and_unconfirmed_sales_are_named_apart(tmp_path):
    run = replace(
        RUN,
        counts={"completed": 3, "error": 2, "failed_puzzle_solve": 1, "total": 6},
    )
    _write_report(
        tmp_path,
        run,
        outcome={"remaining_nik_count": 0},
        error_labels={"sale_unconfirmed": 1, "network_level_error": 1},
    )
    result = diagnose(tmp_path, run)
    assert result["outcomes"]["transaction_errors"] == 3
    assert result["outcomes"]["unconfirmed"] == 1
    assert result["outcomes"]["out_of_stock"] == 0
    assert result["factors"] == ["transaction_errors", "sale_unconfirmed"]
    # Without the shadow switch nothing is claimed about Rekap.
    assert result["rekap_shadow"] is None


def test_held_customers_and_a_failed_fence_are_factors(tmp_path):
    run = replace(RUN, status="failed", counts={"completed": 1, "total": 1})
    fence = {**FENCE, "selection_held": 2, "sale_step_held": 1, "fence_failed": True}
    _write_report(
        tmp_path, run, outcome={"rekap_fence": fence, "remaining_nik_count": 0}
    )
    result = diagnose(tmp_path, run)
    assert result["cause"] == "rekap_fence_failed"
    assert result["factors"] == ["rekap_held", "rekap_fence_failed"]
    assert result["rekap_fence"] == fence


@pytest.mark.parametrize(
    ("status", "reason", "cause", "error_type"),
    [
        (
            "needs_review",
            "preparation_failed:SettlementSourceUnsupportedError",
            "preparation_failed",
            "SettlementSourceUnsupportedError",
        ),
        ("needs_review", "preparation_failed:not a name", "preparation_failed", None),
        ("failed", "worker_error:KeyError", "worker_error", "KeyError"),
        ("failed", None, "account_failed", None),
        ("needs_review", "worker_stopped_during_run", "worker_stopped", None),
        ("needs_review", "previous_quota_recovered", "previous_quota_recovered", None),
        ("needs_review", "sale_unconfirmed", "sale_unconfirmed", None),
        ("needs_review", "something_new", "review_required", None),
        ("completed", None, "all_completed", None),
        ("completed", "nothing_to_process", "nothing_to_process", None),
        ("completed_with_errors", "stopped_by_owner", "stopped_by_owner", None),
        ("completed_with_errors", "dashboard_unusable", "dashboard_unusable", None),
        ("cancelled", "database_queue_disabled", "database_queue_disabled", None),
        ("cancelled", None, "cancelled", None),
        ("queued", None, "queued", None),
        ("running", None, "running", None),
    ],
)
def test_every_status_reason_has_one_cause(tmp_path, status, reason, cause, error_type):
    run = replace(
        RUN, status=status, status_reason=reason, report_run_id=None, counts=None
    )
    result = diagnose(tmp_path, run)
    assert (result["cause"], result["error_type"]) == (cause, error_type)


def test_a_refused_preparation_has_no_counts_and_claims_none(tmp_path):
    run = replace(
        RUN,
        status="needs_review",
        status_reason="preparation_failed:SettlementSourceUnsupportedError",
        report_run_id=None,
        counts=None,
        execution_status=None,
        persistence_status=None,
    )
    result = diagnose(tmp_path, run)
    assert result["outcomes"] == dict.fromkeys(run_diagnosis.OUTCOME_KEYS)
    # No report was linked, so there is nothing that failed to be read.
    assert result["factors"] == []
    assert result["rekap_fence"] is None


def test_unreadable_counts_are_null_not_zero(tmp_path):
    run = replace(RUN, counts={"review": {"hold_count": 1}})
    folder = _write_report(tmp_path, run)
    (folder / "run_meta.json").write_text("{not json", encoding="utf-8")
    (folder / "operators" / run.operator_id / "summary.json").unlink()
    result = diagnose(tmp_path, run)
    assert result["outcomes"] == dict.fromkeys(run_diagnosis.OUTCOME_KEYS)
    assert result["factors"] == ["outcomes_unavailable"]
    assert result["rekap_fence"] is None


def test_the_report_counts_stand_in_for_missing_row_counts(tmp_path):
    # A run the worker stopped keeps only the review block in its row.
    run = replace(
        RUN,
        status="needs_review",
        status_reason="worker_stopped_during_run",
        counts={"review": {"hold_count": None}},
    )
    _write_report(tmp_path, replace(RUN, counts={"completed": 4, "total": 4}))
    result = diagnose(tmp_path, run)
    assert result["outcomes"]["completed"] == 4


def test_a_live_run_reads_no_file(tmp_path, monkeypatch):
    _write_report(tmp_path)
    monkeypatch.setattr(
        run_diagnosis, "read_report_snapshot", Mock(side_effect=AssertionError)
    )
    result = diagnose(tmp_path, replace(RUN, status="running"))
    assert result["outcomes"] == dict.fromkeys(run_diagnosis.OUTCOME_KEYS)


def test_an_unknown_settlement_state_is_not_echoed(tmp_path):
    _write_report(
        tmp_path, outcome={"rekap_fence": {**FENCE, "settlement_state": CUSTOMER}}
    )
    # An unknown state makes the whole block unreadable; the value is never echoed.
    assert diagnose(tmp_path, RUN)["rekap_fence"] is None


# --- The worker ------------------------------------------------------------------------


def test_worker_status_matches_the_supervisor_gate():
    assert worker_status.GATE_KEY == worker_ownership._GATE_KEY


def _cursor_context(rows: list[Any], fetch_all: list[Any]) -> ControllerContext:
    cursor = MagicMock()
    cursor.fetchone.side_effect = rows
    cursor.fetchall.return_value = fetch_all
    database = Mock(spec=AppDatabase)
    database.transaction = Mock(side_effect=lambda **_: nullcontext(cursor))
    return ControllerContext(database=database)


@pytest.mark.parametrize(("held", "lock"), [(True, "held"), (False, "absent")])
def test_worker_status_reads_the_lock_and_counts(held, lock):
    context = _cursor_context([(held,)], [("running", 2), ("queued", 1)])
    status = worker_status.worker_status(context)
    assert (status.supervisor_lock, status.running_runs, status.queued_runs) == (
        lock,
        2,
        1,
    )


# --- Over HTTP ------------------------------------------------------------------------


def test_run_detail_worker_and_evidence_over_http(
    tmp_path, monkeypatch, playwright: Playwright
):
    monkeypatch.setenv("TASKBOT_REKAP_SHADOW", "1")
    _write_report(
        tmp_path,
        shadow={"match": 100, "no_match_yet": 0, "ambiguous": 0, "error": 0},
    )
    refused = replace(
        RUN,
        run_id=uuid.UUID(int=2),
        operator_id="operator_02",
        status="needs_review",
        status_reason="preparation_failed:SettlementSourceUnsupportedError",
        report_run_id=None,
        counts=None,
    )
    runs = {RUN.run_id: RUN, refused.run_id: refused}
    monkeypatch.setattr(run_cases, "get_run", lambda _context, run_id: runs[run_id])
    monkeypatch.setattr(recovery_review, "queued_review_count", lambda *_: 0)
    between = Mock(return_value=[RUN, refused])
    monkeypatch.setattr(run_store, "runs_submitted_between", between)
    context = _cursor_context([(True,)], [("running", 1)])
    context = replace(context, reports_root=tmp_path)
    with _Server(context) as origin:
        request = playwright.request.new_context(
            base_url=origin, extra_http_headers={"Authorization": f"Bearer {TOKEN}"}
        )
        try:
            detail = request.get(f"/v1/runs/{RUN.run_id}")
            assert detail.ok
            body = detail.json()
            # The technical record is unchanged; the explanation is added beside it.
            assert body["status"] == "completed_with_errors"
            assert body["status_reason"] is None
            assert body["diagnosis"]["cause"] == "customer_outcomes"
            assert body["diagnosis"]["outcomes"] == EVENING_OUTCOMES
            assert body["diagnosis"]["rekap_shadow"]["match"] == 100
            refused_body = request.get(f"/v1/runs/{refused.run_id}").json()
            assert refused_body["diagnosis"]["error_type"] == (
                "SettlementSourceUnsupportedError"
            )
            assert refused_body["diagnosis"]["outcomes"]["completed"] is None

            worker = request.get("/v1/worker")
            assert worker.ok and worker.headers["cache-control"] == "no-store"
            assert worker.json()["supervisor_lock"] == "held"
            assert "state" not in worker.json()
            assert worker.json()["running_runs"] == 1
            assert worker.json()["queued_runs"] == 0

            evidence = request.get("/v1/run-evidence", params={"day": "2026-12-16"})
            assert evidence.ok, evidence.text()
            data = evidence.json()
            start, end = between.call_args.args[1:3]
            assert start.isoformat() == "2026-12-16T00:00:00+07:00"
            assert (end - start).days == 1
            assert data["runs"] == 2 and data["partial"] is False
            assert data["statuses"] == {"completed_with_errors": 1, "needs_review": 1}
            assert data["causes"] == {
                "customer_outcomes": 1,
                "preparation_failed": 1,
            }
            first, second = data["operators"]
            assert first["outcomes"] == EVENING_OUTCOMES
            assert first["unreadable"] == {}
            assert first["settlement_states"] == {"nothing_held": 1}
            assert first["rekap_fence_runs"] == first["rekap_shadow_runs"] == 1
            assert first["rekap_shadow"] == {
                "ambiguous": 0,
                "error": 0,
                "match": 100,
                "no_match_yet": 0,
            }
            # The refused run's counts are unreadable, not zero.
            assert second["outcomes"]["completed"] is None
            assert second["unreadable"]["completed"] == 1
            assert second["rekap_shadow"] is None
            assert second["rekap_fence_runs"] == 0
            assert second["selection_held"] is None
            assert second["fence_failed_runs"] is None
            # Neither the raw reason nor the report folder name leaves the API.
            assert "preparation_failed:" not in evidence.text()
            assert REPORT_ID not in evidence.text()
            assert not FULL_NUMBER.search(evidence.text())
            assert not FULL_NUMBER.search(detail.text())
            bad = request.get("/v1/run-evidence", params={"day": "16-12-2026"})
            assert bad.status == 422
            last = request.get("/v1/run-evidence", params={"day": "9999-12-31"})
            assert last.status == 422
            assert last.json()["error"]["code"] == "invalid_day"
        finally:
            request.dispose()


def test_evidence_says_when_the_day_has_more_runs(tmp_path, monkeypatch):
    many = [
        replace(RUN, run_id=uuid.UUID(int=index), report_run_id=None, counts=None)
        for index in range(run_evidence.DAY_LIMIT + 1)
    ]
    monkeypatch.setattr(run_store, "runs_submitted_between", Mock(return_value=many))
    context = replace(_cursor_context([], []), reports_root=tmp_path)
    data = run_evidence.run_evidence(context, date(2026, 12, 16))
    assert data["partial"] is True
    assert data["runs"] == run_evidence.DAY_LIMIT


def _evidence_run(index: int, **changes: Any) -> RunRecord:
    return replace(RUN, run_id=uuid.UUID(int=100 + index), **changes)


def test_evidence_mixes_readable_and_missing_rekap_facts(tmp_path, monkeypatch):
    """Three runs of one operator: one with every fact, one with none, one partial."""
    monkeypatch.setenv("TASKBOT_REKAP_SHADOW", "1")
    monkeypatch.setenv("TASKBOT_REKAP_SETTLEMENT", "1")
    full = _evidence_run(1)
    _write_report(
        tmp_path,
        full,
        outcome={"rekap_fence": {**FENCE, "selection_held": 2}},
        shadow={"match": 3, "no_match_yet": 1, "ambiguous": 0, "error": 0},
    )
    missing = _evidence_run(2, report_run_id=None, status="failed", counts=None)
    other_id = "20261216_200000_beef"
    partial = _evidence_run(3, report_run_id=other_id)
    folder = report_directory(tmp_path, other_id)
    operator = folder / "operators" / RUN.operator_id
    operator.mkdir(parents=True)
    fence = {
        **FENCE,
        "sale_step_held": 1,
        "fence_failed": True,
        "settlement_state": None,
    }
    (folder / "run_meta.json").write_text(
        json.dumps(
            {
                "run_id": other_id,
                "account_outcomes": {
                    RUN.operator_id: {"rekap_fence": fence},
                    # Another operator's facts in the same folder never count here.
                    "operator_02": {"rekap_fence": {**FENCE, "selection_held": 50}},
                },
            }
        ),
        encoding="utf-8",
    )
    held = {full.run_id: 1, partial.run_id: None, missing.run_id: None}
    monkeypatch.setattr(
        run_evidence,
        "run_settlement",
        lambda _root, run: (
            None if held[run.run_id] is None else {"held": held[run.run_id]}
        ),
    )
    monkeypatch.setattr(
        run_store, "runs_submitted_between", Mock(return_value=[full, missing, partial])
    )
    context = replace(_cursor_context([], []), reports_root=tmp_path)
    data = run_evidence.run_evidence(context, date(2026, 12, 16))
    (operator_row,) = data["operators"]
    assert operator_row["runs"] == operator_row["finished_runs"] == 3
    assert operator_row["rekap_fence_runs"] == 2
    assert operator_row["selection_held"] == 2
    assert operator_row["sale_step_held"] == 1
    assert operator_row["fence_failed_runs"] == 1
    assert operator_row["settlement_states"] == {"nothing_held": 1, "did_not_run": 1}
    assert operator_row["rekap_shadow_runs"] == 1
    assert operator_row["rekap_shadow"] == {
        "ambiguous": 0,
        "error": 0,
        "match": 3,
        "no_match_yet": 1,
    }
    assert (operator_row["held_runs"], operator_row["held"]) == (1, 1)
    # The failed run's counts are unreadable; the partial run's requested count too.
    assert operator_row["unreadable"]["completed"] == 1
    assert operator_row["unreadable"]["requested"] == 2
    assert operator_row["outcomes"]["completed"] == 200
    assert data["causes"] == {"customer_outcomes": 2, "account_failed": 1}


def _link_directory(link: Path, target: Path) -> None:
    """A directory link this account can make: a junction on Windows, else a symlink."""
    try:
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    except ImportError:
        link.symlink_to(target, target_is_directory=True)


def test_report_files_outside_the_reports_folder_are_not_read(tmp_path, monkeypatch):
    monkeypatch.setenv("TASKBOT_REKAP_SHADOW", "1")
    root = tmp_path / "reports"
    folder = _write_report(
        root,
        error_labels={"sale_unconfirmed": 1},
        shadow={"match": 1, "no_match_yet": 0, "ambiguous": 0, "error": 0},
    )
    inside = folder / "operators" / RUN.operator_id
    outside = tmp_path / "elsewhere"
    inside.rename(outside)
    _link_directory(inside, outside)
    assert (inside / "summary.json").is_file()
    result = diagnose(root, RUN)
    # run_meta.json is inside and still read; the linked operator folder is not.
    assert result["outcomes"]["requested"] == 1952
    assert result["outcomes"]["unconfirmed"] is None
    assert result["rekap_shadow"] is None


@pytest.mark.parametrize(
    "block",
    [
        {**FENCE, "settlement_state": []},
        {**FENCE, "settlement_state": {}},
        {**FENCE, "settlement_state": "not_a_state"},
        {**FENCE, "selection_held": -1},
        {**FENCE, "selection_held": "2"},
        {**FENCE, "sale_step_held": None},
        {**FENCE, "fence_failed": 0},
        {key: value for key, value in FENCE.items() if key != "fence_failed"},
        {key: value for key, value in FENCE.items() if key != "sale_step_held"},
        [],
        "nothing_held",
    ],
)
def test_a_malformed_rekap_block_is_dropped_whole(tmp_path, block):
    _write_report(tmp_path, outcome={"rekap_fence": block})
    result = diagnose(tmp_path, RUN)
    assert result["rekap_fence"] is None
    assert "rekap_held" not in result["factors"]
    # The rest of the run is still explained.
    assert result["outcomes"]["completed"] == 100


def test_a_settlement_that_did_not_run_is_a_valid_null_state(tmp_path):
    _write_report(
        tmp_path, outcome={"rekap_fence": {**FENCE, "settlement_state": None}}
    )
    assert diagnose(tmp_path, RUN)["rekap_fence"] == {**FENCE, "settlement_state": None}


@pytest.mark.parametrize(
    "counts",
    [
        {"completed": 1, "total": 2, "error": -1},
        {"completed": "1", "total": 1},
        {"completed": 1, "total": None},
        {"completed": 1, "total": 1, "skipped_out_of_stock": 1.5},
        {"completed": 1, "total": 1, "skipped_nik_mismatch": True},
    ],
)
def test_a_malformed_count_makes_the_counts_unreadable_not_zero(tmp_path, counts):
    run = replace(RUN, counts=counts)
    _write_report(tmp_path, replace(RUN, counts=None))
    result = diagnose(tmp_path, run)
    for key in ("completed", "transaction_errors", "customers_skipped", "out_of_stock"):
        assert result["outcomes"][key] is None, key
    assert "outcomes_unavailable" in result["factors"]


def test_a_status_absent_from_valid_counts_is_zero(tmp_path):
    run = replace(RUN, counts={"completed": 2, "total": 2})
    _write_report(tmp_path, run)
    outcomes = diagnose(tmp_path, run)["outcomes"]
    assert outcomes["transaction_errors"] == outcomes["out_of_stock"] == 0
    assert outcomes["customers_skipped"] == 0


def test_a_malformed_shadow_verdict_is_null_not_zero(tmp_path, monkeypatch):
    monkeypatch.setenv("TASKBOT_REKAP_SHADOW", "1")
    _write_report(tmp_path, shadow={"match": 2, "no_match_yet": "1", "ambiguous": -1})
    assert diagnose(tmp_path, RUN)["rekap_shadow"] == {
        "match": 2,
        "no_match_yet": None,
        "ambiguous": None,
        "error": None,
    }
    monkeypatch.setenv("TASKBOT_REKAP_SHADOW", "0")
    assert diagnose(tmp_path, RUN)["rekap_shadow"] is None


def test_one_malformed_run_never_breaks_the_day(tmp_path, monkeypatch):
    monkeypatch.setenv("TASKBOT_REKAP_SHADOW", "1")
    good = _evidence_run(1)
    _write_report(
        tmp_path,
        good,
        shadow={"match": 1, "no_match_yet": 0, "ambiguous": 0, "error": 0},
    )
    bad_id = "20261216_210000_dead"
    bad = _evidence_run(2, report_run_id=bad_id)
    folder = report_directory(tmp_path, bad_id)
    operator = folder / "operators" / RUN.operator_id
    operator.mkdir(parents=True)
    (folder / "run_meta.json").write_text(
        json.dumps(
            {
                "run_id": bad_id,
                "account_outcomes": {
                    RUN.operator_id: {
                        "rekap_fence": {**FENCE, "settlement_state": []},
                        "requested_nik_count": "many",
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    (operator / "rekap-shadow.json").write_text(
        json.dumps({"counts": {"match": "x"}}), encoding="utf-8"
    )
    monkeypatch.setattr(
        run_store, "runs_submitted_between", Mock(return_value=[good, bad])
    )
    context = replace(_cursor_context([], []), reports_root=tmp_path)
    data = run_evidence.run_evidence(context, date(2026, 12, 16))
    (row,) = data["operators"]
    assert data["runs"] == 2
    assert row["rekap_fence_runs"] == 1 and row["selection_held"] == 0
    assert row["rekap_shadow_runs"] == 1 and row["rekap_shadow"]["match"] == 1
    assert row["outcomes"]["requested"] == 1952
    assert row["unreadable"]["requested"] == 1
