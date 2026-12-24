"""Inspect and recover quota records without starting a shop session."""

# The docstring above is the --help description, so it stays word for word.
# The owner runs this command by hand:
# python -m src.database.quota_delivery.recover_quota.

import argparse
import json
import os
import sqlite3
import sys
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import Enum
from typing import Any
from uuid import UUID

import psycopg2
from psycopg2 import Error as PostgresError
from psycopg2 import sql
from psycopg2.errorcodes import UNDEFINED_TABLE

from src.database.app_store.batch_store import SettlementConflictError
from src.database.operator_quota_store.operator_store import OperatorDatabaseManager
from src.database.quota_delivery import manual_correction, report_syncer
from src.database.quota_delivery.quota_journal import (
    JOURNAL_UNAVAILABLE,
    LEASE_FILE,
    DeliveryWriter,
    QuotaJournal,
    _journal_folder,
    read_event_state,
)
from src.database.quota_delivery.recovery_reader import (
    JournalLocation,
    JournalSnapshot,
    read_own_journal,
)
from src.database.quota_delivery.rekap_settlement_store import STORE_FILE
from src.database.quota_delivery.report_syncer import (
    DatabaseReportSyncer,
    ReviewBatchSettlementError,
)
from src.database.quota_delivery.sale_void import (
    SaleReceipt,
    VoidDeclined,
    VoidPlan,
    VoidRefused,
    list_sales,
    void_sale,
)


@dataclass(frozen=True)
class RecoveryEntry:
    event_id: str
    state: int
    customer_number: str
    customer_name: str | None
    customer_type: str | None
    source: str
    started_at: str | None
    finished_at: str | None


class ReceiptCheckRequired(RuntimeError):
    def __init__(self, operator_id: str, event_id: str) -> None:
        self.operator_id = operator_id
        self.event_id = event_id
        super().__init__(event_id)


class JournalUnavailable(RuntimeError):
    """The selected operator's exclusive recovery journal is unavailable."""


def open_recovery_journal(
    syncer: DatabaseReportSyncer,
    operator_id: str,
    manager: OperatorDatabaseManager,
    *,
    allow_deferrals: bool = False,
) -> QuotaJournal:
    """Translate the shared journal's lease error for recovery callers.

    The returned journal holds the operator's exclusive writer lease until the
    syncer closes, so TaskBot cannot start that operator meanwhile.
    """
    try:
        return syncer.open_journal(
            operator_id, manager, allow_deferrals=allow_deferrals
        )
    except RuntimeError as exc:
        if exc.args != (JOURNAL_UNAVAILABLE,):
            raise
        raise JournalUnavailable(operator_id) from exc


@dataclass(frozen=True)
class RecoveryAttempt:
    event_id: str
    operator_id: str
    masked_customer_number: str


@dataclass(frozen=True)
class ReceiptConfirmation(RecoveryAttempt):
    receipt_time: str


class InvalidReceiptTime(ValueError):
    """The proposed receipt time cannot be used to settle the event."""


class ConfirmationDeclined(RuntimeError):
    """No explicit confirmation was given."""


class EventStatus(Enum):
    OTHER_OPERATOR = "other_operator"
    PENDING_DELIVERY = "pending_delivery"
    SETTLED = "settled"
    MISSING = "missing"
    UNVERIFIED = "unverified"


class EventNotOpen(ValueError):
    def __init__(
        self,
        event_id: str,
        operator_id: str,
        status: EventStatus,
        *,
        unavailable_operators: tuple[str, ...] = (),
        receipts_unavailable: bool = False,
    ) -> None:
        self.event_id = event_id
        self.operator_id = operator_id
        self.status = status
        self.unavailable_operators = unavailable_operators
        self.receipts_unavailable = receipts_unavailable
        super().__init__(event_id, status.value)


def _open_lookup_connection(manager: OperatorDatabaseManager):
    """Bound recovery lookups without using the delivery connection or its logs."""
    config = manager.config
    options = os.environ.get("PGOPTIONS", "")
    return psycopg2.connect(
        host=config.host,
        port=config.port,
        dbname=config.name,
        user=config.user,
        password=config.password,
        connect_timeout=3,
        options=f"{options} -c statement_timeout=3000".lstrip(),
    )


def _receipt_table(manager: OperatorDatabaseManager, event_id: str) -> str | None:
    try:
        receipt_id = str(UUID(event_id))
    except ValueError:
        return None
    # The journal's IDs use canonical UUID spelling. Use the same exact ID for both checks.
    if receipt_id != event_id:
        return None
    try:
        with closing(_open_lookup_connection(manager)) as connection:
            connection.set_session(readonly=True)
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT operator_table FROM public.taskbot_quota_receipts WHERE event_id=%s",
                    (receipt_id,),
                )
                row = cursor.fetchone()
                return str(row[0]) if row else None
    except PostgresError as exc:
        if exc.pgcode == UNDEFINED_TABLE:
            return None
        raise


def require_open_event(
    journal: QuotaJournal, manager: OperatorDatabaseManager, event_id: str
) -> None:
    """Validate a manual action using local journal entries and delivery receipts."""
    state = journal.event_state(event_id)
    if state == 0:
        return
    if state is not None:
        raise EventNotOpen(event_id, journal.operator_id, EventStatus.PENDING_DELIVERY)

    assert manager.targets is not None
    config = manager.config
    directory = report_syncer.recovery_directory()
    unavailable = []
    for target in manager.targets.targets:
        if target.operator_id == journal.operator_id:
            continue
        destination = (
            config.host.casefold(),
            config.port,
            config.name,
            target.table_name,
            target.operator_id,
        )
        try:
            state = read_event_state(directory, destination, event_id)
        except sqlite3.Error, OSError:
            unavailable.append(target.operator_id)
            continue
        if state is not None:
            status = (
                EventStatus.OTHER_OPERATOR
                if state == 0
                else EventStatus.PENDING_DELIVERY
            )
            raise EventNotOpen(event_id, target.operator_id, status)

    receipts_unavailable = False
    try:
        table = _receipt_table(manager, event_id)
    except PostgresError, OSError, UnicodeDecodeError:
        table = None
        receipts_unavailable = True
    if table is not None:
        for target in manager.targets.targets:
            if target.table_name == table:
                raise EventNotOpen(event_id, target.operator_id, EventStatus.SETTLED)
        receipts_unavailable = (
            True  # The receipt's table has no configured operator ID.
        )

    status = (
        EventStatus.UNVERIFIED
        if unavailable or receipts_unavailable
        else EventStatus.MISSING
    )
    raise EventNotOpen(
        event_id,
        journal.operator_id,
        status,
        unavailable_operators=tuple(unavailable),
        receipts_unavailable=receipts_unavailable,
    )


def event_error_message(error: EventNotOpen) -> str:
    event = f"Quota event {error.event_id}"
    operator = error.operator_id
    prefix = f"uv run python -m src.database.quota_delivery.recover_quota {operator}"
    match error.status:
        case EventStatus.OTHER_OPERATOR:
            return f"{event} belongs to operator {operator}. Run `{prefix} list` before deciding how to recover it."
        case EventStatus.PENDING_DELIVERY:
            return (
                f"{event} already has an outcome. Use `{prefix} drain` to deliver it."
            )
        case EventStatus.SETTLED:
            return f"{event} is already settled for operator {operator} according to its database receipt."
        case EventStatus.MISSING:
            return (
                f"{event} was not found in the configured journals or database receipts. "
                f"Verify the ID and operator in the interruption log, then run `{prefix} list`."
            )
        case EventStatus.UNVERIFIED:
            unavailable = list(error.unavailable_operators)
            if error.receipts_unavailable:
                unavailable.append("database receipts")
            return (
                f"{event} could not be verified. Unavailable: {', '.join(unavailable)}. "
                f"Check the interruption log and retry with the operator shown there (current: {operator})."
            )


def drain_recovery(syncer: DatabaseReportSyncer, journal: QuotaJournal) -> None:
    """Deliver known outcomes before reporting an unresolved event."""
    syncer.finish_delivery()
    if event_id := journal.unresolved_event_id():
        raise ReceiptCheckRequired(journal.operator_id, event_id)


def _lookup_customers(
    manager: OperatorDatabaseManager, operator_id: str, numbers: list[int]
) -> dict[int, tuple[str, str]]:
    assert manager.targets is not None
    target = manager.targets.resolve(operator_id)
    with closing(_open_lookup_connection(manager)) as connection:
        connection.set_session(readonly=True)
        with connection.cursor() as cursor:
            cursor.execute(
                sql.SQL(
                    'SELECT "NIK", "NAMA_KONSUMER", "JENIS_PENGGUNA" '
                    'FROM {} WHERE "NIK" = ANY(%s)'
                ).format(sql.Identifier(target.table_name)),
                (numbers,),
            )
            return {number: (name, kind) for number, name, kind in cursor.fetchall()}


def _database_customer_number(value: str) -> int | None:
    if value.isascii() and value.isdecimal() and len(value) <= 19:
        number = int(value)
        if number <= 2**63 - 1:
            return number
    return None


def list_recovery_entries(
    journal: QuotaJournal, manager: OperatorDatabaseManager
) -> list[RecoveryEntry]:
    rows = [(row, json.loads(row["payload"])) for row in journal.entries()]
    numbers = {
        number
        for _, payload in rows
        if (number := _database_customer_number(str(payload["nik"]))) is not None
    }
    details: dict[int, tuple[str, str]] = {}
    if numbers:
        try:
            details = _lookup_customers(manager, journal.operator_id, sorted(numbers))
        except PostgresError, OSError, UnicodeDecodeError:
            # The journal remains the source of truth when PostgreSQL is down.
            pass
    entries = []
    for row, payload in rows:
        customer_number = str(payload["nik"])
        number = _database_customer_number(customer_number)
        name, kind = details.get(number, ("", "")) if number is not None else ("", "")
        entries.append(
            RecoveryEntry(
                row["id"],
                row["ready"],
                customer_number,
                name or None,
                kind or None,
                row["source"],
                payload.get("started_at"),
                payload.get("finished_at"),
            )
        )
    return entries


def _parse_receipt_time(value: str) -> datetime:
    try:
        timestamp = datetime.fromisoformat(value)
    except ValueError as exc:
        raise InvalidReceiptTime(
            "Provide the receipt time in ISO format with its time zone"
        ) from exc
    if timestamp.utcoffset() is None:
        raise InvalidReceiptTime("The receipt time must include its time zone")
    return timestamp


def receipt_time(value: str) -> str:
    try:
        return _parse_receipt_time(value).isoformat()
    except InvalidReceiptTime as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def _masked_customer_number(number: str) -> str:
    return "****" + (number[-4:] if len(number) > 4 else "")


def attempt_start(started: object) -> datetime:
    """The checkpoint's attempt start, which every recovery path requires."""
    try:
        if not isinstance(started, str):
            raise TypeError("The attempt time is missing")
        started_at = datetime.fromisoformat(started)
        if started_at.utcoffset() is None:
            raise ValueError("The attempt time must have an offset")
    except (TypeError, ValueError) as exc:
        raise InvalidReceiptTime(
            "The journal has no valid attempt start time with its time zone."
        ) from exc
    return started_at


def _validated_receipt_time(receipt: str, started: str | None) -> str:
    timestamp = _parse_receipt_time(receipt)
    started_at = attempt_start(started)
    if timestamp < started_at:
        raise InvalidReceiptTime("The receipt time is before the attempt started.")
    if timestamp > datetime.now(UTC):
        raise InvalidReceiptTime("The receipt time is in the future.")
    return timestamp.isoformat()


def resolve_deferred_event(
    journal: QuotaJournal,
    event_id: str,
    *,
    confirmed_at: str | None,
    deliver: DeliveryWriter,
    before_dismiss: Callable[[str], None] | None = None,
) -> None:
    """Apply an explicit outcome to one deferral under the writer lease.

    None records no sale. A known sale is recorded locally before delivery,
    so a replay after a delivery failure uses the same event and timestamp.
    """
    state, payload = journal.deferred_item(event_id)
    if state == 0:
        timestamp = (
            _validated_receipt_time(confirmed_at, payload.get("started_at"))
            if confirmed_at is not None
            else None
        )
        if timestamp is None and before_dismiss is not None:
            before_dismiss(event_id)
        journal.reconcile(event_id, confirmed_at=timestamp)
        if timestamp is None:
            return
    elif (
        state != 1
        or confirmed_at is None
        or _parse_receipt_time(confirmed_at)
        != _parse_receipt_time(payload["finished_at"])
    ):
        raise ValueError("The requested outcome conflicts with the recorded outcome")
    journal.deliver_deferred(event_id, deliver)


class JournalFormat(Enum):
    MISSING = "missing"
    LEGACY = "legacy"
    DEFERRED = "deferred"


def journal_destination(
    manager: OperatorDatabaseManager, operator_id: str
) -> tuple[object, ...]:
    """The destination key `DatabaseReportSyncer.open_journal` uses."""
    if manager.targets is None:
        raise ValueError("Quota recovery needs configured operator targets")
    target = manager.targets.resolve(operator_id)
    config = manager.config
    return (
        config.host.casefold(),
        config.port,
        config.name,
        target.table_name,
        target.operator_id,
    )


def probe_journal(manager: OperatorDatabaseManager, operator_id: str) -> JournalFormat:
    """Read the journal's format without the lease, creating or migrating nothing.

    Opening a `QuotaJournal` creates its folder and files, and with deferrals
    allowed it migrates a legacy journal one way. Callers that must not write
    check the format first.
    """
    folder = _journal_folder(
        report_syncer.recovery_directory(),
        journal_destination(manager, operator_id),
    )
    path = folder / "pending.sqlite3"
    try:
        path.stat()
    except FileNotFoundError:
        return JournalFormat.MISSING
    with closing(
        sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=0)
    ) as db:
        columns = {str(row[1]) for row in db.execute("PRAGMA table_info(events)")}
    if not columns:
        return JournalFormat.MISSING
    return JournalFormat.DEFERRED if "deferred" in columns else JournalFormat.LEGACY


def opens_unchanged(manager: OperatorDatabaseManager, operator_id: str) -> bool:
    """Whether opening the journal with deferrals would create or migrate nothing."""
    folder = _journal_folder(
        report_syncer.recovery_directory(),
        journal_destination(manager, operator_id),
    )
    path = folder / "pending.sqlite3"
    if not (folder / LEASE_FILE).is_file() or not path.is_file():
        return False
    with closing(
        sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=0)
    ) as db:
        columns = {str(row[1]) for row in db.execute("PRAGMA table_info(events)")}
        indexes = {str(row[1]) for row in db.execute("PRAGMA index_list(events)")}
    return (
        "deferred" in columns
        and "one_active_checkpoint" in indexes
        and "one_open_item" not in indexes
    )


def verified_journal(
    manager: OperatorDatabaseManager, operator_id: str
) -> JournalSnapshot:
    """What `read_own_journal` finds where `open_recovery_journal` would write."""
    host, port, database, table, operator = journal_destination(manager, operator_id)
    location = JournalLocation(
        report_syncer.recovery_directory(), str(host), int(str(port)), str(database)
    )
    return read_own_journal(location, str(operator), str(table))


def undo_cut_write(manager: OperatorDatabaseManager, operator_id: str) -> None:
    """Undo a write that a crash cut short, under the writer lease. Migrates nothing.

    SQLite does it when a writer reads the file. Only for a journal that
    `read_own_journal` has verified.
    """
    try:
        journal = QuotaJournal(
            report_syncer.recovery_directory(),
            journal_destination(manager, operator_id),
            operator_id,
        )
    except RuntimeError as exc:
        raise JournalUnavailable(operator_id) from exc
    with closing(journal):
        decisions = journal.folder / STORE_FILE
        if decisions.exists():
            with closing(sqlite3.connect(decisions)) as db:
                db.execute("SELECT 1 FROM sqlite_master").fetchone()


def require_open_payload(
    journal: QuotaJournal, manager: OperatorDatabaseManager, event_id: str
) -> dict[str, Any]:
    """Validate that the event is open in this operator's journal and load it."""
    require_open_event(journal, manager, event_id)
    return journal.open_item(event_id)


def confirm_recovery(
    journal: QuotaJournal,
    manager: OperatorDatabaseManager,
    event_id: str,
    receipt: str,
    approve: Callable[[ReceiptConfirmation], bool],
    *,
    before_confirm: Callable[[str], None] | None = None,
) -> ReceiptConfirmation:
    """Validate an open sale and record it only after explicit approval.

    `before_confirm` runs after approval and before the journal records the sale, like
    `dismiss_no_sale`'s `before_dismiss`.
    """
    payload = require_open_payload(journal, manager, event_id)
    timestamp = _validated_receipt_time(receipt, payload.get("started_at"))
    confirmation = ReceiptConfirmation(
        event_id,
        journal.operator_id,
        _masked_customer_number(str(payload["nik"])),
        timestamp,
    )
    if approve(confirmation) is not True:
        raise ConfirmationDeclined("Confirmation declined. The event is still open.")
    if before_confirm is not None:
        before_confirm(event_id)
    journal.reconcile(event_id, confirmed_at=confirmation.receipt_time)
    return confirmation


def dismiss_no_sale(
    journal: QuotaJournal,
    manager: OperatorDatabaseManager,
    event_id: str,
    approve: Callable[[RecoveryAttempt], bool],
    *,
    before_dismiss: Callable[[str], None] | None = None,
) -> None:
    """Clear an open event after the caller verifies that no sale took place."""
    payload = require_open_payload(journal, manager, event_id)
    confirmation = RecoveryAttempt(
        event_id,
        journal.operator_id,
        _masked_customer_number(str(payload["nik"])),
    )
    if approve(confirmation) is not True:
        raise ConfirmationDeclined("Confirmation declined. The event is still open.")
    if before_dismiss is not None:
        before_dismiss(event_id)
    journal.reconcile(event_id, confirmed_at=None)


def customer_number(value: str) -> int:
    number = _database_customer_number(value)
    if number is None:
        raise argparse.ArgumentTypeError("Provide the customer number as digits")
    return number


def _print_line(line: str) -> None:
    if encoding := sys.stdout.encoding:
        line = line.encode(encoding, errors="backslashreplace").decode(encoding)
    print(line)


def _print_sale(sale: SaleReceipt) -> None:
    voided = sale.voided_at.astimezone().isoformat() if sale.voided_at else "no"
    _print_line(
        f"{sale.event_id} | Sale time: {sale.sale_time.astimezone().isoformat()}"
        f" | Status: {sale.status} | Voided: {voided}"
    )


def _void_value(value: object) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, datetime):
        return value.isoformat(sep=" ")
    if value == "":
        return "''"
    return str(value)


def _prompt_void(plan: VoidPlan) -> bool:
    if not sys.stdin.isatty():
        raise VoidDeclined(
            "Confirmation requires an interactive terminal. Nothing was changed."
        )
    _print_line(
        f"Void sale {plan.event_id} for customer number {plan.masked_customer_number} "
        f"on {plan.operator_id} ({plan.table_name}), "
        f"sold at {plan.sale_time.astimezone().isoformat()}:"
    )
    for field, before, after in plan.changes():
        old, new = _void_value(before), _void_value(after)
        _print_line(
            f"  {field}: {old} -> {new}"
            if before != after
            else f"  {field}: {old} (unchanged)"
        )
    try:
        answer = input("Void this sale and write these changes? [y/N] ")
    except EOFError, KeyboardInterrupt:
        return False
    return answer.strip().casefold() in {"y", "yes"}


def _print_recovery_entry(entry: RecoveryEntry) -> None:
    labels = ("needs receipt check", "pending delivery", "confirmed")
    line = (
        f"{entry.event_id} {labels[entry.state]}"
        f" | Customer number: {entry.customer_number}"
        f" | Name: {entry.customer_name or 'unavailable'}"
        f" | Type: {entry.customer_type or 'unavailable'}"
        f" | Run: {entry.source}"
        f" | Started: {entry.started_at or 'unavailable'}"
        f" | Finished: {entry.finished_at or 'unavailable'}"
    )
    if encoding := sys.stdout.encoding:
        line = line.encode(encoding, errors="backslashreplace").decode(encoding)
    print(line)


def _prompt_confirmation(confirmation: ReceiptConfirmation) -> bool:
    if not sys.stdin.isatty():
        raise ConfirmationDeclined(
            "Confirmation requires an interactive terminal. The event is still open."
        )
    try:
        answer = input(
            f"Record a sale for customer number {confirmation.masked_customer_number} "
            f"at {confirmation.receipt_time}? [y/N] "
        )
    except EOFError, KeyboardInterrupt:
        return False
    return answer.strip().casefold() in {"y", "yes"}


_REPORT_LINES = {
    "missing": "Report not corrected: no report row for this attempt.",
    "ambiguous": "Report not corrected: several report rows match this attempt.",
    "not_unconfirmed": "Report not corrected: the report row is not an unconfirmed sale.",
    "already_corrected": "Report already corrected.",
}
# Refusals about time keep the receipt-time exit code; the others are conflicts.
_TIME_REFUSALS = frozenset({"too_recent", "start_time_missing"})


def manual_step(
    journal: QuotaJournal,
    decision: manual_correction.Decision,
    then: Callable[[str], None] | None = None,
) -> manual_correction.ManualStep:
    """The report correction of an owner decision, run under this journal's lease."""
    return manual_correction.ManualStep(
        lambda event_id: (journal.event_source(event_id), journal.open_item(event_id)),
        journal.operator_id,
        decision,
        then,
    )


def report_line(step: manual_correction.ManualStep) -> str | None:
    result = step.result
    if result is None:
        return None
    if result.report == "found" and step.changed:
        kind = "no sale" if result.effect.outcome == "not_sold" else "sale"
        return f"Report corrected: {kind} (owner decision)."
    return _REPORT_LINES.get(result.report, _REPORT_LINES["already_corrected"])


SETTLED_REVIEW_REFUSAL = (
    "Rekap settlement already decided this sale the other way. The answer was refused "
    "and nothing was changed. Check the sale in Rekap Penjualan; the run's settlement "
    "finishes it."
)


def _refuse_settled_review(syncer: Any, event_id: str, confirmed: bool) -> None:
    """Refuse an owner's answer that Rekap settlement already decided otherwise (F775).

    Runs before the answer records anything. A database error refuses too, with exit 1.
    """
    try:
        conflict = syncer.review_settlement_conflict(event_id, confirmed=confirmed)
    except PostgresError, OSError, RuntimeError:
        print(
            "The Rekap settlement of this sale could not be checked. Nothing was "
            "changed. Retry when the database is reachable.",
            file=sys.stderr,
        )
        raise SystemExit(1) from None
    if conflict:
        raise SettlementConflictError(SETTLED_REVIEW_REFUSAL)


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operator", help="Configured operator ID")
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("list", help="List outstanding events with customer details")
    commands.add_parser("drain", help="Send known outcomes to the database")
    confirmed = commands.add_parser(
        "confirmed", help="Record a sale verified against the shop receipt"
    )
    confirmed.add_argument("event_id")
    confirmed.add_argument("receipt_time", type=receipt_time)
    no_sale = commands.add_parser(
        "no-sale", help="Clear an open item after verifying there was no sale"
    )
    no_sale.add_argument("event_id")
    sales = commands.add_parser(
        "sales", help="List one customer's delivered sales with their event IDs"
    )
    sales.add_argument("customer_number", type=customer_number)
    void = commands.add_parser(
        "void-sale", help="Reverse one delivered sale that the shop never made"
    )
    void.add_argument("event_id")
    args = parser.parse_args(argv)
    syncer = DatabaseReportSyncer()
    try:
        manager = OperatorDatabaseManager.from_env()
        journal = open_recovery_journal(syncer, args.operator, manager)
        if args.action == "list":
            for entry in list_recovery_entries(journal, manager):
                _print_recovery_entry(entry)
            return
        if args.action in {"sales", "void-sale"}:
            assert manager.targets is not None
            target = manager.targets.resolve(journal.operator_id)
            connect = lambda: _open_lookup_connection(manager)
            if args.action == "sales":
                found = list_sales(connect, target, args.customer_number)
                for sale in found:
                    _print_sale(sale)
                if not found:
                    print(
                        f"No delivered sales for this customer on {target.operator_id}."
                    )
                return
            plan = void_sale(connect, target, args.event_id, _prompt_void)
            print(f"Sale {plan.event_id} voided.")
            return
        requested_review = (
            args.action in {"confirmed", "no-sale"}
            and args.event_id in journal.review_event_ids()
        )
        if requested_review:
            _refuse_settled_review(syncer, args.event_id, args.action == "confirmed")
        # Manual correction Q7: with the switch on, the owner's answer also corrects the
        # run's report, and a no-sale waits 60 minutes. With it off nothing changes.
        step = (
            manual_step(
                journal,
                "sale" if args.action == "confirmed" else "no_sale",
                syncer.dismiss_review_batch if args.action == "no-sale" else None,
            )
            if args.action in {"confirmed", "no-sale"} and manual_correction.enabled()
            else None
        )
        if args.action == "confirmed":
            confirm_recovery(
                journal,
                manager,
                args.event_id,
                args.receipt_time,
                _prompt_confirmation,
                before_confirm=step,
            )
            if step is not None and (line := report_line(step)):
                print(line)
            if requested_review:
                try:
                    syncer.deliver_review_confirmation(args.event_id)
                except ReviewBatchSettlementError:
                    raise
                except PostgresError, OSError, RuntimeError:
                    print(
                        "Requested event confirmed. Delivery pending. Run drain.",
                        file=sys.stderr,
                    )
                    raise SystemExit(1) from None
                print("Requested event confirmed and delivered.")
        elif args.action == "no-sale":
            # The operator already gave explicit approval by invoking no-sale with this ID.
            dismiss_no_sale(
                journal,
                manager,
                args.event_id,
                lambda _: True,
                before_dismiss=syncer.dismiss_review_batch if step is None else step,
            )
            if step is not None and (line := report_line(step)):
                print(line)
            if requested_review:
                print("Requested event cleared as no sale.")
        drain_recovery(syncer, journal)
        print("Quota recovery complete.")
    except ReviewBatchSettlementError:
        print(
            "Receipt delivered. Batch settlement pending. Run drain.", file=sys.stderr
        )
        raise SystemExit(9) from None
    except SettlementConflictError:
        print(SETTLED_REVIEW_REFUSAL, file=sys.stderr)
        raise SystemExit(1) from None
    except manual_correction.CorrectionRefused as exc:
        print(exc, file=sys.stderr)
        raise SystemExit(6 if exc.code in _TIME_REFUSALS else 1) from None
    except ReceiptCheckRequired as exc:
        prefix = f"uv run python -m src.database.quota_delivery.recover_quota {exc.operator_id}"
        print(
            f"Quota event {exc.event_id} needs a receipt check. "
            f"Check the shop, then run `{prefix} confirmed {exc.event_id} RECEIPT_TIME` "
            f"or `{prefix} no-sale {exc.event_id}`.",
            file=sys.stderr,
        )
        raise SystemExit(3) from None
    except EventNotOpen as exc:
        print(event_error_message(exc), file=sys.stderr)
        raise SystemExit(4) from None
    except JournalUnavailable:
        print(
            f"Quota journal for {args.operator} is locked or unavailable. "
            "Wait for TaskBot or the other recovery command to finish and retry.",
            file=sys.stderr,
        )
        raise SystemExit(5) from None
    except InvalidReceiptTime as exc:
        print(exc, file=sys.stderr)
        raise SystemExit(6) from None
    except (ConfirmationDeclined, VoidDeclined) as exc:
        print(exc, file=sys.stderr)
        raise SystemExit(7) from None
    except VoidRefused as exc:
        print(exc, file=sys.stderr)
        raise SystemExit(8) from None
    finally:
        syncer.close()


if __name__ == "__main__":
    main()
