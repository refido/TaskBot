"""The in-run settlement in the real browser flow, against the loopback shop.

The operator workflow, guarded reader, journal, settlement engine and report are real. The
quota writer and the application database are replaced; every value is synthetic.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterator, Sequence
from contextlib import closing
from datetime import datetime, timedelta
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock

import pytest
import test_rekap_shadow
from test_rekap_shadow import run_pilot  # noqa: F401 - fixture

from src.business_workflow.operator_run import rekap_settlement
from src.business_workflow.operator_run.account_runner import AccountRunner
from src.business_workflow.operator_run.rekap_settlement import Approval, Policy
from src.business_workflow.pacing.rate_limiter import LoginRetryRateLimiter
from src.controllers import rekap_recovery, run_execution
from src.database.app_store.run_store import RunRecord
from src.database.operator_quota_store.operator_store import OperatorDatabaseManager
from src.database.operator_quota_store.operator_targets import (
    DatabaseConfig,
    OperatorTarget,
    OperatorTargets,
)
from src.database.quota_delivery import report_syncer

pytestmark = pytest.mark.usefixtures("away_from_midnight")

OPERATOR = "operator_01"
RUN_ID = uuid.UUID(int=7)
NOW = datetime(2026, 12, 14, 5, 0).astimezone()
RECORD = RunRecord(
    run_id=RUN_ID,
    operator_id=OPERATOR,
    source="batch",
    batch_id=uuid.UUID(int=8),
    max_items=None,
    first_processing_day=False,
    status="running",
    status_reason=None,
    settings_version=1,
    report_run_id=None,
    execution_status=None,
    persistence_status=None,
    counts=None,
    submitted_at=NOW,
    started_at=NOW,
    ended_at=None,
)


@pytest.fixture
def settled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[SimpleNamespace]:
    for name, value in {
        "TASKBOT_QUOTA_DEFERRED_EVENTS": "1",
        "TASKBOT_REKAP_SETTLEMENT": "1",
        "TASKBOT_REKAP_RECEIPT_CAPTURE": "1",
    }.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(
        report_syncer, "recovery_directory", lambda: tmp_path / "journal"
    )
    monkeypatch.setattr(
        rekap_settlement, "APPROVED", Approval(Policy("positive-test"), 5, 300)
    )
    defaults = rekap_settlement.Settlement.__init__.__kwdefaults__ or {}
    monkeypatch.setitem(defaults, "host_offset", lambda: timedelta(hours=7))
    world = SimpleNamespace(batch=[], acknowledged=[], quota=[])
    monkeypatch.setattr(
        run_execution,
        "apply_settlement_effect",
        lambda _, **effect: world.batch.append(effect["outcome"]),
    )
    monkeypatch.setattr(
        run_execution,
        "acknowledge_settlement_effect",
        lambda _, *, event_id: world.acknowledged.append(event_id),
    )
    syncer = report_syncer.DatabaseReportSyncer(api_run_id=RUN_ID)
    syncer._manager = OperatorDatabaseManager(
        DatabaseConfig("127.0.0.1", 9, "taskbot_fixture", "fixture", ""),
        OperatorTargets(
            (OperatorTarget("OPERATOR_1", "Fixture", operator_id=OPERATOR),)
        ),
    )
    monkeypatch.setattr(
        syncer, "_sync", lambda _, __, rows, **___: world.quota.extend(rows)
    )
    monkeypatch.setattr(syncer, "settle_review_batch", Mock())
    world.syncer = syncer

    def factory(reporter: Any, owner: Any) -> Any:
        return rekap_recovery.run_settlement(
            Mock(), RECORD, "OPERATOR_1", reporter=reporter, syncer=owner
        )

    monkeypatch.setattr(
        test_rekap_shadow,
        "AccountRunner",
        partial(AccountRunner, settlement_factory=factory),
    )
    yield world


@pytest.mark.parametrize(
    ("case", "approved", "verdicts"),
    [
        ("unconfirmed_present", True, {"sold": 1}),
        ("unconfirmed_absent", True, {"unverified_hold": 1}),
        ("unconfirmed_present", False, {}),
    ],
)
def test_the_run_settles_its_held_sale_in_the_same_session(
    run_pilot,  # noqa: F811
    settled: SimpleNamespace,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    case: str,
    approved: bool,
    verdicts: dict[str, int],
) -> None:
    monkeypatch.setenv("TASKBOT_REKAP_SECONDS", "60")
    monkeypatch.setenv("TASKBOT_REKAP_REQUESTS", "60")
    if not approved:
        monkeypatch.setattr(rekap_settlement, "APPROVED", None)
    run = run_pilot(case, quota_syncer=settled.syncer)
    assert (run.submit_count, run.login_count) == (1, 1)
    assert run.ledger.forbidden == 0
    (event,) = [
        call.kwargs
        for call in run.logger.bind.call_args_list
        if call.kwargs.get("event") == "account.rekap_settlement"
    ]
    assert event["state"] == ("settled" if approved else "policy_unapproved"), event
    assert event["verdicts"] == verdicts, event
    sold = verdicts == {"sold": 1}
    assert len(settled.quota) == len(settled.acknowledged) == int(sold)
    assert settled.batch == list(verdicts)
    # A run whose last held sale was settled leaves nothing to review.
    assert run.outcome["status"] == (
        "completed_with_errors" if sold else "needs_review"
    )
    assert ("review" in run.outcome) is not sold
    (path,) = tmp_path.rglob("summary.json")
    block = json.loads(path.read_text(encoding="utf-8"))["rekap_settlement"]
    assert block["held"] == int(not sold)
    assert (block["effective_counts"].get("completed", 0)) == int(sold)
    # The comparison itself is unchanged by the settlement after it.
    assert run.payload["attempts"][0]["verdict"] == (
        "match" if case == "unconfirmed_present" else "no_match_yet"
    )


def test_a_shop_that_renames_its_report_rows_keeps_the_sale_held(
    run_pilot,  # noqa: F811
    settled: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """F806: with a new `customerReportId` in every response, nothing proves that the
    searched row is the listed one. The check names this and the hold stays."""
    monkeypatch.setenv("TASKBOT_REKAP_SECONDS", "60")
    monkeypatch.setenv("TASKBOT_REKAP_REQUESTS", "60")
    run = run_pilot(
        "unconfirmed_present", quota_syncer=settled.syncer, rotating_ids=True
    )
    assert (run.submit_count, run.login_count, run.ledger.forbidden) == (1, 1, 0)
    assert len(run.ledger.issued_ids) > 1
    (attempt,) = run.payload["attempts"]
    assert (attempt["verdict"], attempt["reason"]) == (
        "ambiguous",
        "search_report_id_changed",
    )
    assert settled.batch == ["unverified_hold"] and settled.quota == []
    assert run.outcome["status"] == "needs_review"


def test_a_detail_with_a_second_page_keeps_the_sale_held(
    run_pilot,  # noqa: F811
    settled: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The dummy page asks for the second page by itself, and the guard lets no such
    request through (Rekap pilot Q11)."""
    monkeypatch.setenv("TASKBOT_REKAP_SECONDS", "60")
    monkeypatch.setenv("TASKBOT_REKAP_REQUESTS", "60")
    run = run_pilot("unconfirmed_present", quota_syncer=settled.syncer, paginated=True)
    assert (run.submit_count, run.login_count, run.ledger.forbidden) == (1, 1, 0)
    assert run.ledger.later_pages == []
    assert run.payload["guard_aborts"]["not_allowed"]["other"] >= 1
    (attempt,) = run.payload["attempts"]
    assert (attempt["verdict"], attempt["reason"]) == (
        "ambiguous",
        "detail_pagination_unverified",
    )
    assert settled.batch == ["unverified_hold"] and settled.quota == []
    assert run.outcome["status"] == "needs_review"


def test_a_customer_with_two_rows_on_the_day_keeps_only_that_sale_held(
    run_pilot,  # noqa: F811
    settled: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """F845: the page lists the customer twice and nothing tells the rows apart, so no
    detail is opened. The check goes on, and so does the settlement of other sales."""
    monkeypatch.setenv("TASKBOT_REKAP_SECONDS", "60")
    monkeypatch.setenv("TASKBOT_REKAP_REQUESTS", "60")
    run = run_pilot(
        "unconfirmed_present", quota_syncer=settled.syncer, counter_sale=True
    )
    assert (run.submit_count, run.login_count, run.ledger.forbidden) == (1, 1, 0)
    days = [sale.when.date() for sale in run.ledger.sales[OPERATOR]]
    assert len(days) == 2 and days[0] == days[1]
    assert "shadow_failed" not in run.payload["reasons"], run.payload
    (attempt,) = run.payload["attempts"]
    assert (attempt["verdict"], attempt["reason"]) == (
        "ambiguous",
        "search_attribution_ambiguous",
    )
    assert run.payload["failed_step"] is None
    assert settled.batch == ["unverified_hold"] and settled.quota == []
    assert run.outcome["status"] == "needs_review"


@pytest.mark.parametrize("failures", [1, 2])
def test_one_failed_read_is_repeated_once_in_the_same_session(
    run_pilot,  # noqa: F811
    settled: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
    failures: int,
) -> None:
    """F807: the settlement's first reads fail in passing. One fresh guarded tab may
    read again; a second failure keeps the hold. No login and no sale is repeated."""
    from src.business_workflow.operator_run.rekap_in_run import RunSettlement
    from src.business_workflow.operator_run.rekap_matching import RekapError
    from src.business_workflow.operator_run.rekap_reader import BrowserReader

    monkeypatch.setenv("TASKBOT_REKAP_SECONDS", "60")
    monkeypatch.setenv("TASKBOT_REKAP_REQUESTS", "60")
    failed: list[int] = []
    restarted: list[bool] = []
    settling: list[bool] = []
    day_payloads, restart = BrowserReader.day_payloads, BrowserReader.restart
    settle = RunSettlement.settle

    def reading(reader: BrowserReader, *args: Any, **kwargs: Any) -> Any:
        if settling and len(failed) < failures:
            failed.append(1)
            reader.failure = "unexpected_route"
            raise RekapError("unexpected_route")
        return day_payloads(reader, *args, **kwargs)

    def restarting(reader: BrowserReader) -> bool:
        restarted.append(restart(reader))
        return restarted[-1]

    def settling_now(self: Any, *args: Any, **kwargs: Any) -> Any:
        settling.append(True)
        return settle(self, *args, **kwargs)

    monkeypatch.setattr(BrowserReader, "day_payloads", reading)
    monkeypatch.setattr(BrowserReader, "restart", restarting)
    monkeypatch.setattr(RunSettlement, "settle", settling_now)
    run = run_pilot("unconfirmed_present", quota_syncer=settled.syncer)
    assert (run.submit_count, run.login_count, run.ledger.forbidden) == (1, 1, 0)
    assert failed == [1] * failures and restarted == [True]
    sold = failures == 1
    assert settled.batch == ["sold" if sold else "unverified_hold"]
    assert len(settled.quota) == int(sold)


@pytest.mark.parametrize(
    ("sign_out", "follow_up", "logins"),
    [
        ("pending", True, 2),
        ("login", True, 2),
        # No customer follows: only the interrupted sale logged in before DEC-094.
        ("pending", False, 1),
        ("login", False, 2),
    ],
)
def test_a_sign_out_at_the_sale_logs_in_once_and_goes_on(
    run_pilot,  # noqa: F811
    settled: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
    sign_out: str,
    follow_up: bool,
    logins: int,
) -> None:
    """DEC-094 in the real browser: the sale stays held, one login follows, the next
    customer is served, and the run's own check settles the held sale."""
    monkeypatch.setenv("TASKBOT_REKAP_SECONDS", "60")
    monkeypatch.setenv("TASKBOT_REKAP_REQUESTS", "60")
    monkeypatch.setattr(LoginRetryRateLimiter, "_reserve_delay_seconds", lambda *_: 0.1)
    run = run_pilot(
        "unconfirmed_present",
        quota_syncer=settled.syncer,
        follow_up=follow_up,
        sign_out=sign_out,
    )
    assert (run.submit_count, run.login_count, run.ledger.forbidden) == (1, logins, 0)
    assert run.lookup_count == 1 + follow_up
    if logins == 1:
        assert run.payload["reasons"] == ["session_lost"]
        assert settled.batch == [] and settled.quota == []
        assert run.outcome["review"]["hold_count"] == 1
        assert run.outcome["review"]["stop_cause"] == "shop_signed_out"
        return
    assert settled.batch == ["sold"] and len(settled.quota) == 1 + follow_up
    assert run.outcome["status"] == "completed_with_errors"
    assert "review" not in run.outcome


def test_a_confirmed_sale_is_captured_and_leaves_nothing_to_settle(
    run_pilot,  # noqa: F811
    settled: SimpleNamespace,
) -> None:
    run = run_pilot("normal", quota_syncer=settled.syncer)
    assert run.outcome["status"] == "completed"
    states = [
        call.kwargs["state"]
        for call in run.logger.bind.call_args_list
        if call.kwargs.get("event") == "account.rekap_settlement"
    ]
    assert states == ["nothing_held"]
    assert settled.batch == [] and len(settled.quota) == 1


@pytest.mark.parametrize("hold", ["none", "before_customer", "at_sale", "read_error"])
def test_a_customer_held_during_the_run_is_never_sold(
    run_pilot,  # noqa: F811
    settled: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
    hold: str,
) -> None:
    """DEC-091: the worker's fence is asked before each customer and again just before
    the sale, in the real browser flow. A hold that appears after the customer's lookup
    (`at_sale`) and a fence that cannot be read both stop that customer before the click,
    with no row and no open quota event."""
    from worker_shop import QUEUES

    first, second = QUEUES[0]
    asked: list[list[str]] = []

    def fence(numbers: Sequence[str]) -> set[str]:
        asked.append(list(numbers))
        if first not in numbers:
            return set()
        if hold == "before_customer" or (hold == "at_sale" and len(asked) > 1):
            return {first}
        if hold == "read_error" and len(asked) > 1:
            raise RuntimeError("synthetic fence read failure")
        return set()

    wired = test_rekap_shadow.AccountRunner
    monkeypatch.setattr(
        test_rekap_shadow,
        "AccountRunner",
        partial(wired, customer_fence=fence),
    )
    run = run_pilot("normal", quota_syncer=settled.syncer, follow_up=True)
    assert run.login_count == 1
    written = [str(getattr(row, "nik", None) or row["nik"]) for row in settled.quota]
    if hold == "none":
        assert asked == [[first], [first], [second]]
        assert (run.lookup_count, run.submit_count) == (2, 1)
        assert written == [first, second]
        assert run.outcome["requested_nik_count"] == 2
    elif hold == "before_customer":
        # Held before any page step: no lookup and no sale.
        assert asked == [[first], [second]]
        assert (run.lookup_count, run.submit_count) == (1, 0)
        assert written == [second]
        assert run.outcome["requested_nik_count"] == 1
    elif hold == "at_sale":
        # Looked up, then held at the last check: no click, no row, the run goes on.
        assert asked == [[first], [first], [second]]
        assert (run.lookup_count, run.submit_count) == (2, 0)
        assert written == [second]
        assert run.outcome["requested_nik_count"] == 1
        pilot = run.payload["pilot_evidence"]
        assert pilot["fenced_attempts"] == 1
        assert pilot["unclassified_attempts"] == 0
    else:
        # The fence could not be read: the run stops before the click, no retry.
        assert asked == [[first], [first]]
        assert (run.lookup_count, run.submit_count) == (1, 0)
        assert written == []
        assert run.outcome["status"] == "failed"
    with closing(report_syncer.DatabaseReportSyncer()) as reader:
        journal = reader.open_journal(OPERATOR, settled.syncer._manager)
        journal.require_resolved()


@pytest.mark.parametrize("present", [True, False])
def test_dashboard_stop_checks_the_last_sale_without_resubmitting(
    run_pilot,  # noqa: F811 - fixture
    settled,
    monkeypatch,
    present,
):
    from src.business_workflow.customer_transaction.transaction_processor import (
        TransactionProcessor,
    )

    def blocked(processor, *_):
        processor.review_stop_cause = "dashboard_unusable"
        return False

    monkeypatch.setattr(
        TransactionProcessor, "_recover_timeout_on_same_session", blocked
    )
    monkeypatch.setenv("TASKBOT_REKAP_SECONDS", "60")
    monkeypatch.setenv("TASKBOT_REKAP_REQUESTS", "60")
    run = run_pilot(
        "unconfirmed_present" if present else "unconfirmed_absent",
        quota_syncer=settled.syncer,
    )
    assert (run.submit_count, run.login_count, run.ledger.forbidden) == (1, 1, 0)
    assert settled.batch == ["sold" if present else "unverified_hold"]
    assert len(settled.quota) == int(present)
    if present:
        assert "review" not in run.outcome
        assert run.outcome["status"] == "completed_with_errors"
        assert run.outcome["status_reason"] == "dashboard_unusable"
    else:
        assert run.outcome["status"] == "needs_review"
        assert run.outcome["review"]["hold_count"] == 1
