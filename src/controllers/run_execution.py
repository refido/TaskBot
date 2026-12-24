"""The worker's database steps around a run: claim, prepare, finish, recover.

`api_worker.py` claims runs (`claim_runs`), starts one worker process for them, and that
process loads each run's operator, credentials and customer numbers (`prepare_runs`), runs
the CLI's account runner, and records the result (`finish_run`). Runs a stopped worker left
`running` become `needs_review` (`recover_interrupted_runs`) and are never resumed on their
own; the quota journal recovers any sale that was confirmed but not yet written.

With `TASKBOT_REKAP_SETTLEMENT=1` (migration 007) a sale that stayed Unverified records a
durable Rekap hold, and in a batch run also holds its item, so the customer is never
retried or queued again automatically (`batch_store`). Every source is fenced: batch
selection skips held customers, the account runner drops them from a database-queue
selection, and the processor asks again just before each sale (`held_customer_numbers`,
DEC-091). Another source is refused (`SettlementSourceUnsupportedError`). The worker refuses to prepare runs without the migration. With the switch off
every step calls the store exactly as before.

Only the worker imports this module; the HTTP process never does.
"""

from __future__ import annotations

import re
import sqlite3
import uuid
from collections.abc import Callable, Mapping, Sequence
from contextlib import ExitStack, closing, suppress
from dataclasses import dataclass
from datetime import datetime
from functools import partial
from typing import Any

from src.controllers.worker_ownership import run_receipts
from src.database.app_store import (
    batch_store,
    maintenance_lock,
    operator_registry,
    run_store,
    settings_store,
)
from src.database.app_store.connection import AppDatabase
from src.database.app_store.run_store import RunRecord
from src.database.app_store.settings_store import RuntimeSettings
from src.database.operator_quota_store.operator_targets import DatabaseConfig
from src.database.quota_delivery.journal_fence import JournalFence
from src.database.quota_delivery.quota_journal import QuotaJournal, recovery_directory
from src.database.quota_delivery.recovery_reader import (
    JournalLocation,
    needs_owner_check,
    read_operator_review,
    review_report_reference,
)
from src.shared.credential_cipher import CredentialCipher
from src.shared.rekap_settlement_projection import settlement_enabled
from src.shared.transaction_outcome import (
    DASHBOARD_UNUSABLE,
    SALE_UNCONFIRMED,
    STOPPED_BY_OWNER,
)
from src.shared.wait_times import WAIT_TIMES

NO_LIMIT = 1_000


# The run sources the Rekap settlement fence covers (DEC-091).
SETTLED_SOURCES = frozenset({"batch", "database_queue"})


class SettlementSourceUnsupportedError(RuntimeError):
    """With settlement on, a run of a source the Rekap fence does not cover is refused."""


@dataclass(frozen=True, slots=True)
class PreparedRun:
    run: RunRecord
    slot: int
    display_name: str
    legacy_table: str
    email: str
    pin: str
    customer_numbers: tuple[str, ...]


def journal_lease_free(
    config: DatabaseConfig,
    legacy_table: str,
    operator_id: str,
    held: ExitStack | None = None,
) -> bool:
    """True when no writer and no open or undelivered quota event fences this operator.

    With `held` the free lease is not given back at once: it stays taken until `held`
    ends, so nothing can take it between this answer and the caller's commit.

    Opening the journal already writes to it, so an unverified one is only looked at.
    """
    location = JournalLocation(
        recovery_directory(), config.host, config.port, config.name
    )
    if needs_owner_check(location, operator_id, legacy_table):
        return False
    destination = (
        config.host.casefold(),
        config.port,
        config.name,
        legacy_table,
        operator_id,
    )
    try:
        with ExitStack() as opened:
            journal = opened.enter_context(
                closing(QuotaJournal(recovery_directory(), destination, operator_id))
            )
            if journal.review_event_ids() or journal.has_undelivered():
                return False
            if held is not None:
                held.push(opened.pop_all())
            return True
    except RuntimeError, sqlite3.Error, OSError:
        # A damaged journal keeps its own operator waiting, not the whole worker.
        return False


def claim_runs(database: AppDatabase, config: DatabaseConfig) -> list[RunRecord]:
    """Claim the oldest queued runs that can share one worker process.

    At most `max_concurrent_accounts` runs, one per operator, all with the same input mode.
    An operator with a held quota journal or an open quota event is skipped.
    Its run stays queued (API Q9).

    The journal leases stay taken until the claim is committed. A recovery that takes a
    lease and then looks for a running run therefore either keeps the run queued or sees
    it running; the two never work on one operator together. No lease is waited for.
    """
    with ExitStack() as leases, database.transaction() as cursor:
        if not maintenance_lock.try_join(cursor):
            return []
        settings = settings_store.read_settings(cursor, for_update=True)
        if not settings.database_queue_enabled:
            run_store.cancel_disabled_database_runs(cursor)
        limit = settings.max_concurrent_accounts or NO_LIMIT
        busy = set(run_store.active_operator_ids(cursor))
        for operator_id in run_store.queued_operator_ids(cursor):
            record = operator_registry.get_operator(cursor, operator_id)
            if record is None or not journal_lease_free(
                config, record.legacy_table, operator_id, leases
            ):
                busy.add(operator_id)
        claimed: list[RunRecord] = []
        while len(claimed) < limit:
            first = claimed[0] if claimed else None
            run = run_store.claim_next(
                cursor,
                settings_version=settings.version,
                skip_operators=busy,
                source=None if first is None else first.source,
                first_processing_day=None
                if first is None
                else first.first_processing_day,
            )
            if run is None:
                break
            claimed.append(run)
            busy.add(run.operator_id)
        receipts = run_receipts(database)
        if receipts is not None:
            receipts.create([run.run_id for run in claimed])
        return claimed


def prepare_runs(
    database: AppDatabase, cipher: CredentialCipher, run_ids: Sequence[uuid.UUID]
) -> tuple[RuntimeSettings, list[PreparedRun]]:
    """Load settings, operators, credentials and customer numbers of claimed runs.

    A batch run takes its next pending items here (`in_run`); numbers that gained an
    operator-table row since intake are skipped as `already_in_database`.
    """
    prepared: list[PreparedRun] = []
    fence = {"settlement": True} if settlement_enabled() else {}
    with database.transaction() as cursor:
        if fence:
            batch_store.require_settlement_schema(cursor)
        settings = settings_store.read_settings(cursor)
        tables = batch_store.operator_tables(cursor)
        for run_id in run_ids:
            run = run_store.get_run(cursor, run_id, for_update=True)
            if run is None or run.status != "running":
                raise RuntimeError(f"Run {run_id} is not claimed by this worker.")
            if fence and run.source not in SETTLED_SOURCES:
                # Fail closed before any login or sale for a source nothing fences.
                raise SettlementSourceUnsupportedError(
                    "TASKBOT_REKAP_SETTLEMENT=1 covers only batch and database-queue "
                    f"runs, not source {run.source!r}."
                )
            operator = operator_registry.get_operator(cursor, run.operator_id)
            stored = operator_registry.read_credentials(cursor, run.operator_id)
            if operator is None or stored is None:
                raise RuntimeError(f"Run {run_id} has no operator credentials.")
            numbers: list[str] = []
            if run.source == "batch" and run.batch_id is not None:
                numbers = batch_store.take_items_for_run(
                    cursor,
                    run.batch_id,
                    run.run_id,
                    max_items=run.max_items,
                    already_in_database=lambda values: (
                        batch_store.existing_in_operator_tables(cursor, tables, values)
                    ),
                    **fence,
                )
            prepared.append(
                PreparedRun(
                    run=run,
                    slot=operator.slot,
                    display_name=operator.display_name,
                    legacy_table=operator.legacy_table,
                    email=cipher.decrypt(stored.email_ciphertext),
                    pin=cipher.decrypt(stored.pin_ciphertext),
                    customer_numbers=tuple(numbers),
                )
            )
    return settings, prepared


def run_environment(
    settings: RuntimeSettings, runs: Sequence[PreparedRun]
) -> dict[str, str]:
    """The `.env`-shaped values the CLI code reads, built from the database for one process.

    Slot `n` of `OPERATOR_n` carries the operator's credentials, ID and name, so the writer
    sends quota to the same table as before. `NIK_n` is never set: the customer numbers
    are passed in memory.
    """
    modes = {(item.run.source, item.run.first_processing_day) for item in runs}
    if len(modes) > 1:
        raise ValueError("These runs require different process-wide settings.")
    environment = {
        "URL_APPLICATION": settings.url_application,
        "HEADLESS": "TRUE" if settings.headless else "FALSE",
        "MASK": "1" if settings.mask_nik else "0",
        "MAX_CONCURRENT_ACCOUNTS": (
            ""
            if settings.max_concurrent_accounts is None
            else str(settings.max_concurrent_accounts)
        ),
        "CUSTOMER_UPDATE_MIN_INTERVAL_SECONDS": repr(
            settings.customer_update_min_interval_seconds
        ),
        "CUSTOMER_UPDATE_JITTER_SECONDS": repr(settings.customer_update_jitter_seconds),
        "USE_DATABASE_CUSTOMERS": "TRUE"
        if runs and runs[0].run.source == "database_queue"
        else "FALSE",
        "DB_PREVIEW_FIRST_PROCESSING_DAY": (
            "TRUE" if runs and runs[0].run.first_processing_day else "FALSE"
        ),
    }
    for wait in WAIT_TIMES:
        # None: the database has no wait settings yet, so the run keeps the defaults.
        seconds = getattr(settings, wait.field)
        if seconds is not None:
            environment[wait.variable] = repr(seconds)
    for prepared in runs:
        slot = prepared.slot
        environment[f"EMAIL_{slot}"] = prepared.email
        environment[f"PIN_{slot}"] = prepared.pin
        environment[f"OPERATOR_{slot}_ID"] = prepared.run.operator_id
        environment[f"NAME_OPERATORS_{slot}"] = prepared.display_name
    return environment


PREPARATION_FAILED = "preparation_failed"
_ERROR_TYPE = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,99}")


def preparation_failure_reason(error_type: str) -> str:
    """`preparation_failed:<exception class name>`, like `worker_error:<name>`."""
    name = error_type if _ERROR_TYPE.fullmatch(error_type) else "Error"
    return f"{PREPARATION_FAILED}:{name}"


def record_preparation_failure(
    database: AppDatabase, run_ids: Sequence[uuid.UUID], error_type: str
) -> list[uuid.UUID]:
    """Send claimed runs whose preparation failed to review with the error's name.

    Nothing ran: `prepare_runs` rolled back, so no item was taken, no login and no sale
    happened. The status stays `needs_review`, as the supervisor's recovery sets it; only
    the reason names the error. Runs no longer `running` are left as they are.
    """
    reason = preparation_failure_reason(error_type)
    recorded: list[uuid.UUID] = []
    with database.transaction() as cursor:
        for run_id in run_ids:
            run = run_store.get_run(cursor, run_id, for_update=True)
            if run is None or run.status != "running":
                continue
            run_store.finish_run(
                cursor, run_id, status="needs_review", status_reason=reason
            )
            recorded.append(run_id)
    return recorded


def link_running_reports(
    database: AppDatabase, run_ids: Sequence[uuid.UUID], report_run_id: str
) -> None:
    with database.transaction() as cursor:
        cursor.execute("SET LOCAL lock_timeout = '100ms'")
        cursor.execute("SET LOCAL statement_timeout = '250ms'")
        cursor.execute("SET LOCAL idle_in_transaction_session_timeout = '250ms'")
        run_store.link_running_reports(cursor, run_ids, report_run_id)


def finish_run(
    database: AppDatabase,
    prepared: PreparedRun,
    *,
    outcome: Mapping[str, Any],
    customer_outcomes: Mapping[str, str],
    report_run_id: str | None,
    failure: str | None = None,
    holds: Mapping[str, str] | None = None,
) -> str:
    """Record one run's result and its items' outcomes; return the run's final status.

    `holds` is given only with Rekap settlement on: each originally Unverified sale's
    settlement so far (`unverified_hold`, `sold` or `not_sold`), published in the same
    transaction as the item outcomes, where the item outcome `unverified` holds the item.
    """
    with database.transaction() as cursor:
        settings = settings_store.read_settings(cursor)
        run = prepared.run
        fence = {} if holds is None else {"settlement": True}
        if fence:
            batch_store.require_settlement_schema(cursor)
        if report_run_id is not None:
            run_store.set_report_run_id(cursor, run.run_id, report_run_id)
        if run.batch_id is not None:
            batch_store.record_run_results(
                cursor,
                run.batch_id,
                run.run_id,
                dict(customer_outcomes),
                max_attempts=settings.max_attempts,
                **fence,
            )
        if holds:
            batch_store.publish_holds(
                cursor,
                operator_id=run.operator_id,
                run_id=run.run_id,
                batch_id=run.batch_id,
                holds=holds,
            )
        execution = outcome.get("execution_status")
        reason: str | None
        if failure is not None:
            status, reason = "failed", failure
        elif execution == "not_started":
            # prepare_delivery recovered an earlier run's quota: the owner checks first.
            status, reason = "needs_review", "previous_quota_recovered"
        elif outcome.get("status") == "needs_review":
            status, reason = "needs_review", SALE_UNCONFIRMED
        elif not prepared.customer_numbers and run.source == "batch":
            status, reason = "completed", "nothing_to_process"
        else:
            status = str(outcome.get("status") or "failed")
            if status not in {"completed", "completed_with_errors"}:
                status = "failed"
            stop_reason = outcome.get("status_reason")
            reason = (
                str(stop_reason)
                if status == "completed_with_errors"
                and stop_reason in (DASHBOARD_UNUSABLE, STOPPED_BY_OWNER)
                else None
            )
        counts = outcome.get("counts")
        if review := outcome.get("review"):
            counts = {**(counts or {}), "review": review}
        run_store.finish_run(
            cursor,
            run.run_id,
            status=status,
            status_reason=reason,
            execution_status=None if execution is None else str(execution),
            persistence_status=(
                None
                if outcome.get("persistence_status") is None
                else str(outcome["persistence_status"])
            ),
            counts=counts,
        )
        if run.batch_id is not None:
            batch_store.finish_if_done(cursor, run.batch_id)
        return status


def recover_interrupted_runs(
    database: AppDatabase,
    run_ids: Sequence[uuid.UUID] | None = None,
    *,
    quota_config: DatabaseConfig | None = None,
) -> list[uuid.UUID]:
    """Mark runs left `running` as `needs_review` and return their items to `pending`.

    The supervisor must first prove that no process still executes them: the receipts stay
    locked until this commits, and any doubt raises before the first change.
    """
    if quota_config is None:
        with suppress(ValueError):
            quota_config = DatabaseConfig.from_env(load_env_file=False)
    recovered: list[uuid.UUID] = []
    fence = {"settlement": True} if settlement_enabled() else {}
    receipts = run_receipts(database)
    with ExitStack() as held, database.transaction() as cursor:
        interrupted = [
            run
            for run in run_store.interrupted_runs(cursor)
            if run_ids is None or run.run_id in run_ids
        ]
        if receipts is not None:
            held.enter_context(receipts.take_over([run.run_id for run in interrupted]))
        for run in interrupted:
            if fence:
                batch_store.require_settlement_schema(cursor)
            batch_store.release_run_items(cursor, run.run_id, **fence)
            counts = None
            if quota_config is not None:
                operator = operator_registry.get_operator(cursor, run.operator_id)
                if operator is not None:
                    location = JournalLocation(
                        recovery_directory(),
                        quota_config.host,
                        quota_config.port,
                        quota_config.name,
                    )
                    snapshot = read_operator_review(
                        location, run.operator_id, operator.legacy_table
                    )
                    holds = sum(
                        event.api_run_id == str(run.run_id)
                        or (
                            event.api_run_id is None
                            and run.report_run_id is not None
                            and review_report_reference(event.source, run.operator_id)
                            == run.report_run_id
                        )
                        for event in snapshot.events
                    )
                    if holds:
                        counts = {
                            **(run.counts or {}),
                            "review": {
                                "hold_count": holds
                                if snapshot.state == "outstanding"
                                else None,
                                "stop_cause": "run_interrupted",
                                "recovery_path": "/v1/recovery",
                            },
                        }
            run_store.finish_run(
                cursor,
                run.run_id,
                status="needs_review",
                status_reason="worker_stopped_during_run",
                counts=counts,
            )
            recovered.append(run.run_id)
    if receipts is not None:
        receipts.retire(recovered if run_ids is None else run_ids)
    return recovered


def apply_retention(database: AppDatabase) -> dict[str, int]:
    with database.transaction() as cursor:
        days = settings_store.read_settings(cursor).batch_retention_days
        return batch_store.apply_retention(
            cursor, retention_days=days, settlement=settlement_enabled()
        )


def held_customer_numbers(
    database: AppDatabase,
    numbers: Sequence[str],
    *,
    queue_rules: bool = False,
    sold_since: datetime | None = None,
) -> set[str]:
    """Customers fenced by a Rekap hold: the submit-boundary check for every source.

    Batch selection applies the holds itself; the worker calls this for a database-queue
    selection (`queue_rules=True`) and just before each customer's sale in every run.
    With `sold_since` (the run's start) a customer with a sale written to any operator
    table since then is fenced too, so a sale another run finished after this run chose
    its customers is never repeated. Use only with settlement on. A failure raises, so
    the run stops before that customer's sale.
    """
    with database.transaction(readonly=True) as cursor:
        batch_store.require_settlement_schema(cursor)
        fenced = batch_store.held_customer_numbers(
            cursor, numbers, queue_rules=queue_rules
        )
        if sold_since is not None:
            fenced |= batch_store.existing_in_operator_tables(
                cursor,
                batch_store.operator_tables(cursor),
                [number for number in numbers if number not in fenced],
                sold_since=sold_since,
            )
        return fenced


def watch_journals(
    database: AppDatabase, config: DatabaseConfig
) -> JournalFence | None:
    """Start watching every operator's journal; only with Rekap settlement on.

    The run process calls it before it loads or chooses customers (`JournalFence`).
    """
    if not settlement_enabled():
        return None
    with database.transaction(readonly=True) as cursor:
        tables = {
            operator.operator_id: operator.legacy_table
            for operator in operator_registry.list_operators(cursor)
        }
    location = JournalLocation(
        recovery_directory(), config.host, config.port, config.name
    )
    return JournalFence(location, tables)


def sale_fence(
    database: AppDatabase, run: RunRecord, journals: JournalFence | None
) -> Callable[[Sequence[str]], set[str]]:
    """The customers this run must not sell to, asked again just before each sale.

    The database queue leaves a final decision to its own rules (`queue_rules`). A sale
    written to an operator table since the run was claimed fences too, so a customer
    chosen before another run sold it is not sold again (`sold_since`).

    The journals are read before the database. A sale leaves its journal only after its
    row is committed, so it is always visible in one of the two.
    """
    stored = partial(
        held_customer_numbers,
        database,
        queue_rules=run.source == "database_queue",
        sold_since=run.started_at,
    )
    if journals is None:
        return stored

    def fenced(numbers: Sequence[str]) -> set[str]:
        return journals.held(run.operator_id, numbers) | stored(numbers)

    return fenced


def apply_settlement_effect(
    database: AppDatabase,
    *,
    run_id: uuid.UUID,
    customer_number: str,
    event_id: str,
    outcome: str,
) -> bool:
    """Apply one decision to the run's hold and batch item in one transaction (P1/P3).

    Idempotent per event; returns False for a replay. Call it before W2's resolver. A
    final decision stays pending until `acknowledge_settlement_effect`.
    """
    with database.transaction() as cursor:
        batch_store.require_settlement_schema(cursor)
        return batch_store.apply_settlement(
            cursor,
            run_id=run_id,
            customer_number=customer_number,
            event_id=event_id,
            outcome=outcome,
        )


def acknowledge_settlement_effect(database: AppDatabase, *, event_id: str) -> bool:
    """Mark one published final decision final after W2's resolver (P1's acknowledge).

    Idempotent; returns False for a replay or an event without a batch effect.
    """
    with database.transaction() as cursor:
        batch_store.require_settlement_schema(cursor)
        return batch_store.acknowledge_settlement(cursor, event_id=event_id)
