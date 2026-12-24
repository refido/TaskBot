"""Finish what is already recorded for an operator that does not sell. No shop login.

A crash or a stop can leave three kinds of work behind. Each needs no new evidence and no
answer from the owner, and each is safe to repeat:

1. a sale whose outcome is in the quota journal but not yet in the database;
2. a Rekap decision whose last steps are missing (`Settlement.replay`);
3. an uncertain sale whose hold was never published, so its batch shows the customer as
   free and no other operator is warned.

Nothing here decides about a sale. An uncertain sale stays with the owner. Nothing here
writes to a journal whose owner or file TaskBot cannot verify (`read_own_journal`); such a
journal waits for the owner, and the queued run says so.

The recovery lane calls this for each operator without a running run. The journal's writer
lease keeps a run from starting meanwhile, because a claim takes the same lease.
"""

from __future__ import annotations

import uuid
from contextlib import closing

from src.database.app_store import batch_store, operator_registry, run_store
from src.database.app_store.connection import AppDatabase
from src.database.app_store.operator_registry import OperatorRecord
from src.database.operator_quota_store.operator_store import OperatorDatabaseManager
from src.database.operator_quota_store.operator_targets import (
    DatabaseConfig,
    OperatorTarget,
    OperatorTargets,
)
from src.database.quota_delivery import recover_quota
from src.database.quota_delivery.quota_journal import QuotaJournal, recovery_directory
from src.database.quota_delivery.recovery_reader import (
    JournalEvent,
    JournalLocation,
    read_own_journal,
)
from src.database.quota_delivery.rekap_settlement_store import unfinished_records
from src.database.quota_delivery.report_syncer import DatabaseReportSyncer
from src.shared.rekap_settlement_projection import settlement_enabled


class OutcomeWaitsError(RuntimeError):
    """Something recorded cannot be finished now. Ask again later; nothing is lost."""


def stopped_operators(database: AppDatabase) -> list[OperatorRecord]:
    """The operators without a running run."""
    with database.transaction(readonly=True) as cursor:
        running = run_store.active_operator_ids(cursor)
        return [
            operator
            for operator in operator_registry.list_operators(cursor)
            if operator.operator_id not in running
        ]


def finish_stored_outcomes(
    database: AppDatabase, config: DatabaseConfig, operator: OperatorRecord
) -> bool:
    """Do the operator's recorded work; False when there is none.

    The first look only reads and takes no lease, so an idle operator costs two small
    file reads.
    """
    location = JournalLocation(
        recovery_directory(), config.host, config.port, config.name
    )
    manager = OperatorDatabaseManager(
        config,
        OperatorTargets(
            (
                OperatorTarget(
                    operator.legacy_table,
                    operator.display_name,
                    operator_id=operator.operator_id,
                ),
            )
        ),
    )
    if recover_quota.verified_journal(manager, operator.operator_id).needs_rollback:
        try:
            recover_quota.undo_cut_write(manager, operator.operator_id)
        except recover_quota.JournalUnavailable:
            raise OutcomeWaitsError("Another process uses the journal.") from None
    if not _has_work(database, location, operator):
        return False
    with closing(DatabaseReportSyncer()) as syncer:
        try:
            journal = recover_quota.open_recovery_journal(
                syncer,
                operator.operator_id,
                manager,
                # Never migrate a journal: that is the run's own decision.
                allow_deferrals=recover_quota.opens_unchanged(
                    manager, operator.operator_id
                ),
            )
        except recover_quota.JournalUnavailable:
            raise OutcomeWaitsError("Another process uses the journal.") from None
        with database.transaction(readonly=True) as cursor:
            if operator.operator_id in run_store.active_operator_ids(cursor):
                return False
        syncer.finish_delivery()
        if settlement_enabled():
            complete = _resume_decisions(database, syncer, journal)
            _publish_holds(database, location, operator)
            if not complete:
                raise OutcomeWaitsError("A recorded decision cannot be applied now.")
    return True


def _has_work(
    database: AppDatabase, location: JournalLocation, operator: OperatorRecord
) -> bool:
    snapshot = read_own_journal(location, operator.operator_id, operator.legacy_table)
    if snapshot.state not in ("empty", "outstanding"):
        return False
    folder = location.folder(operator.operator_id, operator.legacy_table)
    return any(event.ready for event in snapshot.events) or (
        settlement_enabled()
        and bool(
            unfinished_records(folder)
            or _unpublished_holds(database, operator.operator_id, snapshot.events)
        )
    )


def _unpublished_holds(
    database: AppDatabase, operator_id: str, events: tuple[JournalEvent, ...]
) -> list[tuple[uuid.UUID, str, str]]:
    """The uncertain sales of stopped runs that have no hold: (run, customer, event)."""
    open_events = [
        (uuid.UUID(event.api_run_id), event.customer_number, str(event.event_id))
        for event in events
        if event.ready == 0 and event.api_run_id and event.customer_number
    ]
    if not open_events:
        return []
    with database.transaction(readonly=True) as cursor:
        batch_store.require_settlement_schema(cursor)
        return [
            event
            for event in open_events
            if batch_store.can_publish_hold(cursor, operator_id, event[0], event[1])
        ]


def _publish_holds(
    database: AppDatabase, location: JournalLocation, operator: OperatorRecord
) -> None:
    events = read_own_journal(
        location, operator.operator_id, operator.legacy_table
    ).events
    for run_id, number, event_id in _unpublished_holds(
        database, operator.operator_id, events
    ):
        with database.transaction() as cursor:
            batch_store.apply_settlement(
                cursor,
                run_id=run_id,
                customer_number=number,
                event_id=event_id,
                outcome="unverified_hold",
            )


def _resume_decisions(
    database: AppDatabase, syncer: DatabaseReportSyncer, journal: QuotaJournal
) -> bool:
    """Replay the recorded Rekap decisions; False when one still has to wait."""
    records = unfinished_records(journal.folder)
    if not records:
        return True
    if not journal.allow_deferrals:
        return False
    # The settlement engine loads the browser workflow, so only when it is needed.
    from src.business_workflow.operator_run.rekap_settlement import SettlementHeld
    from src.controllers import rekap_recovery

    scope = rekap_recovery.AppRunScope(
        syncer.require_manager(), journal.operator_id, database
    )
    complete = True
    for run_id in dict.fromkeys(record.command.run_id for record in records):
        with database.transaction(readonly=True) as cursor:
            run = run_id and run_store.get_run(cursor, uuid.UUID(run_id))
        report_run_id = run.report_run_id if run else None
        stopped = scope.stopped_run(report_run_id) if report_run_id else None
        if stopped is None or stopped.settlement_run_id != run_id:
            complete = False
            continue
        engine = rekap_recovery.recovery_engine(
            journal,
            syncer,
            rekap_recovery.EngineScope(
                journal.operator_id, stopped.run_id, dry_run=False, run=stopped
            ),
        )
        for record in records:
            if record.command.run_id != run_id:
                continue
            try:
                engine.replay(record.command.event_id)
            except SettlementHeld:
                complete = False
    return complete
