"""P5's side of P1's settlement contract: `EffectsPort.publish` and `acknowledge`.

P1's applier calls, per journal event and again after any crash:

1. `publish(command)` once the decision is durable, before W2's resolver. P5 records the
   batch effect (`batch_store.apply_settlement`: a hold, or a final decision kept
   pending) and then the report correction (`TransactionReporter.apply_settlement`, or
   P3's out-of-run writer). Both are idempotent per `event_id`, so a replay converges;
   they are two stores, a database row and a report file, not one transaction. Any
   failure raises, and then P1 resolves nothing.
2. W2's resolver.
3. `acknowledge(event_id)`: the final decision's batch item becomes `done`, or returns to
   `pending` after a not-sold decision when the status allows it (DEC-083). The report
   correction is already final, and a hold is never acknowledged.

Run ID: `SettlementContext.run_id`, and so `SettlementCommand.run_id`, is the
application run UUID as a string (`run_store.RunRecord.run_id`, the key of `rekap_hold`
and of `batch_item.last_run_id`), never the report run ID. Its caller builds one adapter
per run and the adapter refuses a command for another run.

The customer number arrives in the command and is passed only to the database. It never
appears in a message, log or report.

Behind `TASKBOT_REKAP_SETTLEMENT` (default 0): with the switch off both calls refuse.
"""

from __future__ import annotations

import uuid
from typing import Protocol, cast

from src.controllers import run_execution
from src.database.app_store.connection import AppDatabase
from src.shared.rekap_settlement_projection import (
    Outcome,
    SettlementEffect,
    settlement_enabled,
)

# P1's effect names: `quota` is W2's, the others are P5's.
_KNOWN_EFFECTS = frozenset({"report", "batch", "quota", "audit"})
_BATCH_VERDICTS = frozenset({"unverified_hold", "sold", "not_sold"})


class SettlementCommandView(Protocol):
    """The fields of P1's `SettlementCommand` that P5 reads."""

    @property
    def event_id(self) -> str: ...

    @property
    def run_id(self) -> str | None: ...

    @property
    def verdict(self) -> str: ...

    @property
    def reason(self) -> str: ...

    @property
    def rule_version(self) -> str: ...

    @property
    def effects(self) -> tuple[str, ...]: ...

    @property
    def item_started_at(self) -> str | None: ...

    @property
    def customer_number(self) -> str | None: ...


class ReportCorrector(Protocol):
    """In-run, the run's `TransactionReporter`; out of run, P3's report writer."""

    def apply_settlement(self, effect: SettlementEffect) -> bool: ...


class RekapSettlementEffects:
    """P1's `EffectsPort` for one application run."""

    def __init__(
        self,
        database: AppDatabase,
        *,
        run_id: uuid.UUID,
        report: ReportCorrector | None,
    ) -> None:
        self._database = database
        self._run_id = run_id
        self._report = report

    def publish(self, command: SettlementCommandView) -> None:
        if not settlement_enabled():
            raise RuntimeError("TASKBOT_REKAP_SETTLEMENT is off")
        effects = frozenset(command.effects)
        if not effects or not effects <= _KNOWN_EFFECTS:
            raise ValueError("Unknown settlement effects")
        report_effect = bool(effects & {"report", "audit"})
        correction = None
        if report_effect:
            if command.item_started_at is None:
                raise ValueError("A report correction needs the item's start time")
            correction = SettlementEffect(
                event_id=command.event_id,
                item_started_at=command.item_started_at,
                outcome=cast(Outcome, command.verdict),
                reason=command.reason,
                rule_version=command.rule_version,
            )
            if self._report is None:
                raise RuntimeError("No report writer for this run")
        if "batch" in effects:
            if command.verdict not in _BATCH_VERDICTS:
                raise ValueError("This verdict has no batch effect")
            if command.run_id is None or command.run_id != str(self._run_id):
                raise ValueError("The command is for another application run")
            if command.customer_number is None:
                raise ValueError("A batch effect needs the customer number")
            run_execution.apply_settlement_effect(
                self._database,
                run_id=self._run_id,
                customer_number=command.customer_number,
                event_id=command.event_id,
                outcome=command.verdict,
            )
        if correction is not None and self._report is not None:
            self._report.apply_settlement(correction)

    def acknowledge(self, event_id: str) -> None:
        if not settlement_enabled():
            raise RuntimeError("TASKBOT_REKAP_SETTLEMENT is off")
        if str(uuid.UUID(event_id)) != event_id:
            raise ValueError("event_id must be a canonical UUID")
        run_execution.acknowledge_settlement_effect(self._database, event_id=event_id)
