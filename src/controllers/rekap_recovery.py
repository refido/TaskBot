"""Connect Rekap settlement to the application's runs, reports and database.

Two callers use it:

- `scripts.rekap_reconcile`, for a run that stopped: `AppRunScope` (the run and its held
  events), `recovery_engine` (the settlement engine) and `StoppedRunReport` (the report
  correction of a run whose reporter is gone);
- `api_worker.py`, for a live run: `run_settlement`, which the account runner calls after
  the last customer.

Two run IDs meet here. The *report run ID* is the folder name under `reports/`; one worker
process can share it between operators. The *application run ID* is the UUID in
`taskbot_app.run`. Settlement commands, batch items and holds use the UUID.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, NoReturn

from src.business_workflow.operator_run.rekap_history import ReportHistory
from src.business_workflow.operator_run.rekap_in_run import RunSettlement
from src.business_workflow.operator_run.rekap_settlement import (
    Settlement,
    SettlementContext,
)
from src.controllers.context import PROJECT_ROOT
from src.controllers.rekap_settlement_effects import RekapSettlementEffects
from src.controllers.runs import items_path
from src.database.app_store import run_store
from src.database.app_store.connection import AppDatabase
from src.database.app_store.run_store import RunRecord
from src.database.operator_quota_store.operator_store import OperatorDatabaseManager
from src.database.quota_delivery import report_syncer
from src.database.quota_delivery.quota_journal import QuotaJournal
from src.database.quota_delivery.recovery_reader import (
    JournalLocation,
    read_operator_review,
    review_report_reference,
)
from src.database.quota_delivery.rekap_settlement_store import unfinished_events
from src.database.quota_delivery.report_syncer import DatabaseReportSyncer
from src.shared import rekap_report_correction

# The report writer moved to src/shared for the manual correction (W16).
StoppedRunReport = rekap_report_correction.StoppedRunReport

REPORTS_ROOT = PROJECT_ROOT / "reports"


@dataclass(frozen=True)
class StoppedRun:
    """One run and the journal events it holds.

    `run_id` is the report run ID, the folder name under `reports/`, which the journal
    records in each event's source path. `settlement_run_id` is the application run UUID
    that settlement records. `stop_reason` is the original stop cause, only read.
    """

    run_id: str
    operator_id: str
    legacy_table: str
    state: str
    stop_reason: str | None
    held_event_ids: tuple[str, ...]
    settlement_run_id: str | None = None
    source: str = "batch"


@dataclass(frozen=True)
class EngineScope:
    """What the engine factory needs to build P1's `SettlementContext`.

    With `dry_run` the factory must open the settlement store without writing.
    """

    operator_id: str
    run_id: str
    dry_run: bool
    # The joined application run and its events; not part of the scope's identity.
    run: StoppedRun | None = field(default=None, compare=False)


class RunStateUnreadable(RuntimeError):
    """The run's quota journal cannot be read now."""


def _operator_table(manager: OperatorDatabaseManager, operator_id: str) -> str:
    if manager.targets is None:
        raise ValueError("Rekap settlement needs configured operator targets")
    return manager.targets.resolve(operator_id).table_name


class AppRunScope:
    """Read-only run state for one operator. It never changes a run."""

    def __init__(
        self,
        manager: OperatorDatabaseManager,
        operator_id: str,
        database: AppDatabase | None = None,
    ) -> None:
        self._manager = manager
        self._operator = operator_id
        self._database = database or AppDatabase.for_writer(manager.config)

    def operator_busy(self, operator_id: str) -> bool:
        """Whether a run is selling. The caller holds the operator's journal lease.

        A queued run does not count: it waits for the hold that this command settles. It
        cannot start meanwhile, because a claim takes the same lease and keeps it until
        the run is stored as running.
        """
        with self._database.transaction(readonly=True) as cursor:
            return operator_id in run_store.active_operator_ids(cursor)

    def stopped_run(self, run_id: str) -> StoppedRun | None:
        with self._database.transaction(readonly=True) as cursor:
            run = run_store.find_report_run(cursor, self._operator, run_id)
        if run is None:
            return None
        table = _operator_table(self._manager, self._operator)
        return StoppedRun(
            run_id=run_id,
            operator_id=run.operator_id,
            legacy_table=table,
            state=run.status,
            stop_reason=_stop_cause(run),
            held_event_ids=self._held_events(run, run_id, table),
            settlement_run_id=str(run.run_id),
            source=run.source,
        )

    def _held_events(
        self, run: RunRecord, report_run_id: str, table: str
    ) -> tuple[str, ...]:
        """The run's open events, and its decisions whose last steps are still due."""
        config = self._manager.config
        location = JournalLocation(
            report_syncer.recovery_directory(), config.host, config.port, config.name
        )
        snapshot = read_operator_review(location, self._operator, table)
        if snapshot.state not in ("empty", "outstanding"):
            raise RunStateUnreadable("The quota journal is unreadable")
        app_run_id = str(run.run_id)
        held = [
            str(event.event_id)
            for event in snapshot.events
            if event.ready == 0
            and review_report_reference(event.source, self._operator) == report_run_id
            and event.api_run_id in (None, app_run_id)
        ]
        folder = location.folder(self._operator, table)
        return tuple(dict.fromkeys([*held, *unfinished_events(folder, app_run_id)]))


def _stop_cause(run: RunRecord) -> str | None:
    review = (run.counts or {}).get("review")
    cause = review.get("stop_cause") if isinstance(review, dict) else None
    return cause if isinstance(cause, str) else run.status_reason


class _DryRunEffects:
    """A dry run only plans. Reaching an effect is a defect, so it raises."""

    def publish(self, command: object) -> NoReturn:
        raise RuntimeError("A dry run applies nothing")

    def acknowledge(self, event_id: str) -> NoReturn:
        raise RuntimeError("A dry run applies nothing")


def recovery_engine(
    journal: QuotaJournal, syncer: DatabaseReportSyncer, scope: EngineScope
) -> Settlement:
    """The settlement engine for one stopped run, under the command's writer lease."""
    run = scope.run
    if run is None or run.settlement_run_id is None:
        raise ValueError("The stopped run has no application run")
    manager = syncer.require_manager()
    syncer.settle_stopped(run.held_event_ids)
    return Settlement(
        syncer.open_settlement_store(read_only=scope.dry_run),
        syncer,
        _DryRunEffects()
        if scope.dry_run
        else RekapSettlementEffects(
            AppDatabase.for_writer(manager.config),
            run_id=uuid.UUID(run.settlement_run_id),
            report=StoppedRunReport(
                items_path(REPORTS_ROOT, run.run_id, run.operator_id).parent
            ),
        ),
        context=SettlementContext(
            operator_id=run.operator_id,
            destination=run.legacy_table,
            run_id=run.settlement_run_id,
        ),
    )


def run_settlement(
    database: AppDatabase,
    run: RunRecord,
    legacy_table: str,
    *,
    reporter: Any,
    syncer: DatabaseReportSyncer,
) -> RunSettlement:
    """The in-run settlement of one live run. The engine opens only when needed."""

    def engine() -> Settlement:
        return Settlement(
            syncer.open_settlement_store(),
            syncer,
            RekapSettlementEffects(database, run_id=run.run_id, report=reporter),
            context=SettlementContext(
                operator_id=run.operator_id,
                destination=legacy_table,
                run_id=str(run.run_id),
            ),
        )

    # <root>/yyyy/mm/dd/<run>/operators/<operator>
    folder = Path(reporter.run_dir)
    return RunSettlement(
        operator_id=run.operator_id,
        report_run_id=folder.parents[1].name,
        events=syncer,
        prepare=syncer.prepare_run_settlement,
        history=ReportHistory(folder.parents[5], run.operator_id),
        engine=engine,
    )
