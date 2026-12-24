"""Settle a run's held sales in the run itself, after its last customer (Phase 2).

`ShadowRun` calls `RunSettlement.settle` in the open shop session, after the comparison and
with the same guarded reader and the same read budget. Only the events this run deferred
are settled. A run that the owner stopped, or whose dashboard or login stayed lost, never
gets here; `scripts.rekap_reconcile` settles those.

A read that failed in passing (a slow answer, a stray page) is repeated once from a blank
reader tab in the same session and budget. Otherwise a failed read discards everything
read and records nothing. The customers then stay held, as they do without this step.
Confirmed sales are not written here: the day check already requires a Rekap row for each
of them before any held sale on that day can be settled.

Needs `TASKBOT_REKAP_SETTLEMENT=1`, the deferred quota journal, the Rekap check
(`TASKBOT_REKAP_SHADOW=1`) and the owner's approved policy.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from functools import partial
from typing import Any, Protocol

from playwright.sync_api import Error as PlaywrightError

from src.business_workflow.operator_run import rekap_day, rekap_settlement
from src.business_workflow.operator_run.rekap_day import DayPolicy, LocalSale
from src.business_workflow.operator_run.rekap_history import ReportHistory
from src.business_workflow.operator_run.rekap_matching import RekapError
from src.business_workflow.operator_run.rekap_observation import (
    gather_observation,
    unavailable_observation,
)
from src.business_workflow.operator_run.rekap_receipt import ReceiptRecorder
from src.business_workflow.operator_run.rekap_settlement import (
    Observation,
    Policy,
    Receipt,
    Settlement,
    SettlementHeld,
    approved_policy,
)
from src.business_workflow.operator_run.rekap_shadow import Settings

# Codes of a read that failed in passing. A sign-out, a throttled or refused reader, a
# spent budget and an answer that fails its own checks are never read again.
RETRYABLE = frozenset(
    {
        rekap_day.READ_FAILED,
        "expected_read_missing",
        "guarded_request_failed",
        "navigation_control_missing",
        "unexpected_route",
    }
)


class HeldEvents(Protocol):
    """The part of `DatabaseReportSyncer` this step reads."""

    def list_deferred(self) -> tuple[str, ...]: ...


@dataclass(frozen=True)
class SettlementResult:
    """Fixed codes and counts only; safe for logs."""

    state: str
    verdicts: dict[str, int] = field(default_factory=dict)
    reasons: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class RunSettlement:
    operator_id: str
    report_run_id: str
    events: HeldEvents
    history: ReportHistory
    engine: Callable[[], Settlement]
    policy: Callable[[Settings], Policy | None] = approved_policy
    clock: Callable[[], datetime] = lambda: datetime.now(UTC)

    prepare: Callable[[], None] | None = None

    def settle(
        self, reader: Any, settings: Settings, receipts: ReceiptRecorder | None
    ) -> SettlementResult:
        if self.prepare is not None:
            self.prepare()
        event_ids = self.events.list_deferred()
        if not event_ids:
            return SettlementResult("nothing_held")
        policy = self.policy(settings)
        if policy is None:
            return SettlementResult("policy_unapproved")
        engine = self.engine()
        try:
            evidence = self._evidence(
                reader,
                partial(
                    self._observe, reader, settings, receipts, event_ids, engine, policy
                ),
            )
        except RekapError as exc:
            code = str(exc)
            known = code if code in rekap_day.DAY_REASON_CODES else "read_failed"
            return SettlementResult("read_failed", reasons={known: 1})
        verdicts: Counter[str] = Counter()
        reasons: Counter[str] = Counter()
        state = "settled"
        for event_id, observation, held in evidence:
            try:
                command = engine.settle(event_id, observation, policy).command
            except SettlementHeld as exc:
                verdicts["unverified_hold"] += 1
                reasons[str(exc)] += 1
                continue
            except Exception:  # noqa: BLE001 - the journal still fences the operator.
                # A stored decision resumes in the recovery command; decide no more.
                state = "apply_failed"
                break
            verdicts[command.verdict] += 1
            reasons[held or command.reason] += 1
        return SettlementResult(state, dict(verdicts), dict(reasons))

    @staticmethod
    def _evidence(
        reader: Any, observe: Callable[[], list[tuple[str, Observation, str | None]]]
    ) -> list[tuple[str, Observation, str | None]]:
        """Observe, and once more when the first read failed in passing (F807).

        Nothing is decided before this returns, so the second pass starts clean. When it
        cannot finish, the first pass counts as it would have without a retry.
        """
        try:
            found = observe()
        except RekapError as exc:
            if str(exc) not in RETRYABLE or not reader.restart():
                raise
        except PlaywrightError:
            if not reader.restart():
                raise
        else:
            if not any(held in RETRYABLE for _, _, held in found):
                return found
            if not reader.restart():
                return found
            try:
                return observe()
            except RekapError, PlaywrightError:
                return found
        return observe()

    def _observe(
        self,
        reader: Any,
        settings: Settings,
        receipts: ReceiptRecorder | None,
        event_ids: tuple[str, ...],
        engine: Settlement,
        policy: Policy,
    ) -> list[tuple[str, Observation, str | None]]:
        day_policy = DayPolicy.from_settings(settings)
        checkpoints = {
            event_id: engine.journal.deferred_checkpoint(event_id)
            for event_id in event_ids
        }
        sales: dict[str, LocalSale | None] = {
            event_id: self.history.held_sale(
                event_id, str(checkpoint.nik), checkpoint.started_at, self.report_run_id
            )
            if checkpoint is not None and checkpoint.nik is not None
            else None
            for event_id, checkpoint in checkpoints.items()
        }
        days: list[date] = sorted(
            {day for sale in sales.values() if sale for day in sale.days(day_policy)}
        )
        local = rekap_day.collect_history(
            days, self.history.pages(self.operator_id, days)
        )
        gate = rekap_day.check_days(reader, days, local, day_policy, clock=self.clock)
        found: list[tuple[str, Observation, str | None]] = []
        for event_id, sale in sales.items():
            checkpoint = checkpoints[event_id]
            if sale is None:
                held: str | None = "attempt_history_missing"
            else:
                held = gate.hold_reason(sale)
            if held is not None or sale is None or checkpoint is None:
                found.append(
                    (event_id, unavailable_observation(rekap_settlement), held)
                )
                continue
            observation = gather_observation(
                rekap_settlement,
                rekap_day,
                reader,
                sale,
                str(checkpoint.nik),
                gate,
                policy,
                self.clock,
                customer_attempts=self.history.customer_attempts,
                receipt_of=partial(receipt_evidence, receipts, event_id),
            )
            found.append((event_id, observation, None))
        checked = engine.screen([item[1] for item in found])
        return [
            (event_id, observation, held)
            for (event_id, _, held), observation in zip(found, checked, strict=True)
        ]


def receipt_evidence(
    receipts: ReceiptRecorder | None, event_id: str, canonical: str | None
) -> Receipt:
    """Compare the shop transaction with the receipts this run saw at confirmed sales.

    A held sale normally has no receipt. A transaction whose receipt was shown for
    another customer's confirmed sale is that sale, so it is a conflict here.
    """
    if receipts is None or canonical is None:
        return Receipt.ABSENT
    claimed = canonical.lower()
    if any(
        capture.transaction_id == claimed and capture.event_id != event_id
        for capture in receipts.captures
    ):
        return Receipt.CONFLICT
    own = receipts.capture_for(event_id)
    if own is None:
        return Receipt.ABSENT
    if own.transaction_id is None:
        return Receipt.UNLINKED
    return Receipt.LINKED if own.transaction_id == claimed else Receipt.CONFLICT
