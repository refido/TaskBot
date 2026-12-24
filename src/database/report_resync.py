"""Synchronize one saved report with its operator table again (parity P6, Database Q29).

`read_report` reads a managed run's own report for **Re-sync report**, and
`read_saved_report` the file that the owner names for the `sync-report` command.
`store_report` applies the rows of either by the same rules. A report is
only a copy of what a run saw. The database also knows receipts, voids, corrections and
deduplicated rows, which the report does not. So a row is stored only when nothing says that
the database already knows it or that somebody removed it on purpose.

A sale adds to the quota only when no trace of it exists: no receipt, no voided receipt, no
sale time in either operator table, no deduplicated or deleted row, no unexplained sale in the
monthly history, no earlier synchronization that added a sale of this report, and nothing newer
than its attempt. Every other sale is `unchanged` when it is known for certain and `held` when
it is not. The quota can then be too low, which the owner can correct, but this never makes it
count a sale twice.

A sale stored here gets no receipt, because the event ID of the original delivery is unknown.
It goes through the ordinary report sync, which remembers it in the monthly history of
migration 010 as a sale without a receipt. Without that history no sale is stored: it is the
only trace that survives when the row and its archive are gone.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import stat
from collections.abc import Callable, Iterable, Mapping
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from src.database import customer_anomalies
from src.database.app_store import maintenance_lock
from src.database.customer_anomalies import MonthHistoryError
from src.database.operator_quota_store._operator_sql import (
    COLUMN_NAMES,
    TECHNICAL_ERROR_CODE,
)
from src.database.operator_quota_store.operator_store import OPERATOR_TABLE_NAMES
from src.database.operator_quota_store.report_payload_records import (
    SALE_STATUSES,
    counts_toward_quota,
    read_report_time,
)
from src.shared import status_rules
from src.shared.privacy import public_operator
from src.shared.rekap_settlement_projection import (
    ARTIFACT,
    FINAL_OUTCOMES,
    SettlementRecord,
    StoredEffects,
    read_effects,
)
from src.shared.report_snapshot import SnapshotTooLargeError, read_report_snapshot
from src.shared.transaction_outcome import SALE_UNCONFIRMED

if TYPE_CHECKING:
    from src.database.app_store.connection import Cursor
    from src.database.operator_quota_store.operator_store import OperatorDatabaseManager

MAX_BYTES = 32 * 1024 * 1024
# A receipt can carry the shop's own time, by another clock and without the seconds. The
# clock rule of the Rekap check allows at most one minute of difference.
CLOCK_MARGIN = timedelta(minutes=5)
WIB = timezone(timedelta(hours=7))
_NUMBER = re.compile(r"[0-9]{1,18}")
_PAYLOAD_FIELDS = (
    "operator_id",
    "nik",
    "status",
    "finished_at",
    "nama_pengguna",
    "jenis_pengguna",
    "reason",
    "error_label",
    "error",
)

type TableState = Literal["missing", "ready", "differs"]
type Outcome = Literal["updated", "sales_added", "unchanged", "held"]


class ReportRefused(Exception):
    """The report cannot be used. `code` is one of a few fixed words."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True, slots=True)
class ReportRow:
    payload: dict[str, Any]
    number: int
    sale: bool
    started: datetime
    finished: datetime


@dataclass(frozen=True, slots=True)
class Report:
    run_id: str
    operator_id: str
    # Of the rows and of the corrections: either one can change what is stored.
    sha256: str
    rows: tuple[ReportRow, ...]
    # Rows with nothing to store: a decision already settled them, or nobody can use them.
    settled: int
    held: int
    # False for a file without the summary that names its corrections: nobody knows then
    # whether a sale in it was corrected later.
    corrections_known: bool = True


# --- Reading the file --------------------------------------------------------------------


def _require_plain(root: Path, path: Path) -> os.stat_result:
    """Refuse a link or junction anywhere below the reports folder."""
    current = root
    parts = path.relative_to(root).parts
    for index, part in enumerate(parts, start=1):
        if part in {"", ".", ".."}:
            raise ReportRefused("report_unsafe")
        current /= part
        info = current.lstat()
        linked = stat.S_ISLNK(info.st_mode) or bool(
            getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        )
        expected = stat.S_ISREG if index == len(parts) else stat.S_ISDIR
        if linked or not expected(info.st_mode):
            raise ReportRefused("report_unsafe")
    return info


def _read_bytes(root: Path, path: Path) -> bytes:
    try:
        _require_plain(root, path)
        with path.open("rb") as stream:
            # Checked again with the file open, so what was checked is what is read.
            if not os.path.samestat(
                _require_plain(root, path), os.fstat(stream.fileno())
            ):
                raise ReportRefused("report_unsafe")
            data = stream.read(MAX_BYTES + 1)
    except FileNotFoundError:
        raise ReportRefused("report_missing") from None
    except OSError:
        raise ReportRefused("report_unreadable") from None
    if len(data) > MAX_BYTES:
        raise ReportRefused("report_too_large")
    return data


def _time(value: object) -> datetime | None:
    try:
        moment = datetime.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        return None
    return moment if moment is not None and moment.tzinfo is not None else None


def _parse(record: Mapping[str, Any]) -> ReportRow | None:
    """The row, or None when it proves nothing that the database could store."""
    number, status = record.get("nik"), record.get("status")
    started, finished = (
        _time(record.get("started_at")),
        _time(record.get("finished_at")),
    )
    if (
        not isinstance(number, str)
        or _NUMBER.fullmatch(number) is None
        or not isinstance(status, str)
        or not status.strip()
        or record.get("error_label") == SALE_UNCONFIRMED
        or started is None
        or finished is None
        or not started <= finished <= datetime.now().astimezone()
    ):
        return None
    payload = {name: record.get(name) for name in _PAYLOAD_FIELDS}
    return ReportRow(
        payload, int(number), counts_toward_quota(status), started, finished
    )


def _decision(
    record: Mapping[str, Any], decisions: Mapping[str, SettlementRecord]
) -> Outcome | None:
    """What a stored Rekap or owner decision says about the row; None when nothing."""
    decision = decisions.get(str(record.get("started_at")))
    if decision is None:
        return None
    if decision.held or decision.audit:
        return "held"
    same = (decision.effective_status, decision.effective_error_label) == (
        record.get("status"),
        record.get("error_label"),
    )
    # A decided sale was delivered, or not, by the decision itself.
    return (
        None
        if same
        else "unchanged"
        if decision.effect.outcome in FINAL_OUTCOMES
        else "held"
    )


def _corrections(root: Path, folder: Path, identity: tuple[str, str]) -> StoredEffects:
    """The stored decisions, refused when anything about them is missing or unreadable.

    The reporter writes the summary before the first row and names the corrections there.
    So a report without a readable summary is damaged, and a missing correction file then
    does not mean that nothing was corrected.
    """
    stored: StoredEffects | None = StoredEffects(0, {})
    try:
        _require_plain(root, folder / "summary.json")
        summary = read_report_snapshot(
            folder / "summary.json",
            lambda data: (data.get("run_id"), data.get("operator_id")) == identity,
        )
        if os.path.lexists(folder / ARTIFACT):
            _require_plain(root, folder / ARTIFACT)
            stored = read_effects(folder)
    except OSError, SnapshotTooLargeError:
        raise ReportRefused("report_unreadable") from None
    if stored is None or summary is None:
        raise ReportRefused("report_unreadable")
    published = summary.get("rekap_settlement", {"revision": 0})
    known = published.get("revision") if isinstance(published, dict) else None
    if type(known) is not int or stored.revision < known:
        raise ReportRefused("report_unreadable")
    return stored


def _digest(data: bytes, corrections: StoredEffects) -> str:
    decisions = {key: asdict(item) for key, item in corrections.records.items()}
    digest = hashlib.sha256(data)
    digest.update(json.dumps(decisions, sort_keys=True).encode())
    return digest.hexdigest()


def read_report(
    root: Path, path: Path, *, report_run_id: str, operator_id: str
) -> Report:
    """Read one operator's `items.jsonl` once, and refuse it as a whole when in doubt.

    A masked customer number is refused, never guessed: customers of one district and birth
    year often share the visible digits.
    """
    data = _read_bytes(root, path)
    identity = (report_run_id, public_operator(operator_id))
    corrections = _corrections(root, path.parent, identity)
    records, broken = _json_lines(data.splitlines())
    if any(
        (record.get("run_id"), record.get("operator_id")) != identity
        for record in records
    ):
        raise ReportRefused("report_mismatch")
    rows, settled, held = _undecided(records, corrections, _parse)
    digest = _digest(data, corrections)
    return Report(report_run_id, operator_id, digest, rows, settled, held + broken)


def _json_lines(lines: Iterable[bytes]) -> tuple[list[dict[str, Any]], int]:
    records, broken = [], 0
    for line in lines:
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except ValueError:
            broken += 1  # A crash cut this line off. The report keeps the rest.
            continue
        if not isinstance(record, dict):
            raise ReportRefused("report_mismatch")
        records.append(record)
    return records, broken


def _undecided(
    records: Iterable[Mapping[str, Any]],
    corrections: StoredEffects,
    parse: Callable[[Mapping[str, Any]], ReportRow | None],
) -> tuple[tuple[ReportRow, ...], int, int]:
    """The rows to compare with the database, and how many are settled or held already."""
    decisions = {
        item.effect.item_started_at: item for item in corrections.records.values()
    }
    rows: list[ReportRow] = []
    settled = held = 0
    for record in records:
        if "*" in str(record.get("nik") or record.get("NIK")):
            raise ReportRefused("report_masked")
        decision = _decision(record, decisions)
        row = parse(record) if decision is None else None
        if row is not None:
            rows.append(row)
        elif decision == "unchanged":
            settled += 1
        else:
            held += 1
    return tuple(rows), settled, held


def read_saved_report(path: Path) -> Report:
    """Read one report file that the owner names, by the rules of `read_report`.

    TaskBot writes the same rows as `items.jsonl`, `items.csv` and `items_snapshot.json`.
    An older or hand-made file can have less. Its statuses are used as before, but a sale
    needs everything that can prove it new: when the attempt began and ended, with the time
    zone, and the summary beside the file, which names the corrections.
    """
    path = path.expanduser().resolve()
    data = _read_bytes(path.parent, path)
    records, broken = _saved_records(path.suffix.lower(), data)
    if not records:
        return Report("", "", _digest(data, StoredEffects(0, {})), (), 0, broken)
    identity = _identity(records[0])
    if any(_identity(record) != identity for record in records):
        raise ReportRefused("report_mismatch")
    beside = [path.with_name(name) for name in ("summary.json", ARTIFACT)]
    known = any(os.path.lexists(file) for file in beside)
    corrections = (
        _corrections(path.parent, path.parent, identity)
        if known
        else StoredEffects(0, {})
    )
    rows, settled, held = _undecided(records, corrections, _parse_saved)
    digest = _digest(data, corrections)
    return Report(*identity, digest, rows, settled, held + broken, known)


def _identity(record: Mapping[str, Any]) -> tuple[str, str]:
    operator = record.get("operator_id") or record.get("operator")
    return str(record.get("run_id") or ""), str(operator or "")


def _saved_records(suffix: str, data: bytes) -> tuple[list[dict[str, Any]], int]:
    """The rows of a report file, and how many lines nobody can read."""
    if suffix == ".jsonl":
        return _json_lines(data.splitlines())
    if suffix not in {".csv", ".json"}:
        raise ReportRefused("report_format")
    try:
        text = data.decode("utf-8")
        if suffix == ".csv":
            return list(csv.DictReader(io.StringIO(text, newline=""))), 0
        saved = json.loads(text)
    except ValueError, csv.Error, RecursionError:
        raise ReportRefused("report_unreadable") from None
    rows = saved.get("items") if isinstance(saved, dict) else saved
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ReportRefused("report_unreadable")
    return rows, 0


def _parse_saved(record: Mapping[str, Any]) -> ReportRow | None:
    """The row, also from an older file, or None when it proves nothing."""
    status = record.get("status")
    if record.get("error_label") == SALE_UNCONFIRMED or not isinstance(status, str):
        return None
    if counts_toward_quota(status):
        if read_report_time(record) is None:
            raise ReportRefused("sale_time_unreadable")
        return _parse(record)
    number = str(record.get("nik") or record.get("NIK") or "").strip()
    finished = read_report_time(record)
    if _NUMBER.fullmatch(number) is None or not status.strip() or finished is None:
        return None
    finished = finished.astimezone()
    if finished > datetime.now().astimezone():
        return None
    payload = {key: value for key, value in record.items() if value is not None}
    payload |= {"nik": number, "finished_at": finished.isoformat()}
    return ReportRow(payload, int(number), False, finished, finished)


# --- The operator table ------------------------------------------------------------------


def table_state(cursor: Cursor, table: str) -> TableState:
    """Whether the operator table exists with the columns and key that TaskBot writes."""
    cursor.execute(
        """
        SELECT c.relkind = 'r'
               AND EXISTS (
                   SELECT FROM pg_catalog.pg_index AS i
                   JOIN pg_catalog.pg_attribute AS a
                     ON a.attrelid = i.indrelid AND a.attnum = i.indkey[0]
                   WHERE i.indrelid = c.oid AND i.indisprimary AND i.indnkeyatts = 1
                     AND a.attname = 'NIK' AND a.atttypid = 'bigint'::regtype
               )
               AND %s <@ ARRAY(
                   SELECT attname::text FROM pg_catalog.pg_attribute
                   WHERE attrelid = c.oid AND attnum > 0 AND NOT attisdropped
               )
        FROM pg_catalog.pg_class AS c WHERE c.oid = to_regclass(%s)
        """,
        (list(COLUMN_NAMES), f'public."{table}"'),
    )
    found = cursor.fetchone()
    if found is None:
        return "missing"
    return "ready" if found[0] else "differs"


def lock_table(cursor: Cursor, table: str) -> None:
    """Keep the evidence of a report still until the transaction ends.

    Nobody may write to `table` between the check of a customer's row and the change to it.
    The other operator tables stay free for their runs, so a second synchronization of the
    same report into one of them has to wait: each would miss the sale that the other adds.
    """
    maintenance_lock.lock_report_sync(cursor)
    # The table name comes from the fixed allow-list or the configured targets.
    cursor.execute(f'LOCK TABLE public."{table}" IN SHARE ROW EXCLUSIVE MODE')


@dataclass(slots=True)
class _Stored:
    """The times in a customer's operator row, in the database's local time."""

    updated: datetime
    sales: set[datetime]


@dataclass(slots=True)
class _Evidence:
    own: dict[int, _Stored]
    # The rows in the other operator tables, by table.
    elsewhere: dict[str, dict[int, _Stored]]
    receipts: dict[int, list[tuple[str, datetime, str]]]
    removed: dict[int, datetime]
    # Customers whose months under this table are remembered. Each had a row in it.
    remembered: set[int]
    # The tables with a sale that has no receipt, by customer and WIB month.
    unreceipted: dict[tuple[int, tuple[int, int]], set[str]]
    # An earlier synchronization added a sale of this report.
    synchronized: bool
    # When the attempts began that Rekap contradicted.
    doubted: frozenset[datetime]
    # The customers with an open sale in a quota journal.
    waiting: frozenset[int]
    # No sale of this report can be proven new.
    hold_sales: bool


def _exists(cursor: Cursor, relation: str) -> bool:
    cursor.execute("SELECT to_regclass(%s) IS NOT NULL", (relation,))
    return bool(cursor.fetchone()[0])


def _customers(cursor: Cursor, table: str, numbers: list[int]) -> dict[int, _Stored]:
    # The table name comes from the fixed allow-list, never from a request or a report.
    cursor.execute(
        'SELECT "NIK", "UPDATED_TIME", "LAST_TRANSACTION_TIME", '
        f'"PREVIOUS_TRANSACTION_TIME" FROM public."{table}" WHERE "NIK" = ANY(%s)',
        (numbers,),
    )
    return {
        number: _Stored(updated, {moment for moment in sales if moment is not None})
        for number, updated, *sales in cursor.fetchall()
    }


def _month_history(
    cursor: Cursor, numbers: list[int]
) -> list[tuple[str, int, date, bool]]:
    cursor.execute(
        "SELECT COALESCE(has_table_privilege("
        "to_regclass('public.taskbot_customer_months'), 'SELECT'), false)"
    )
    if not cursor.fetchone()[0]:
        raise MonthHistoryError(customer_anomalies.UNREADABLE_HISTORY)
    cursor.execute(
        "SELECT operator_table, customer_number, month_start, sale_without_receipt "
        "FROM public.taskbot_customer_months WHERE customer_number = ANY(%s)",
        (numbers,),
    )
    return cursor.fetchall()


def _removed(cursor: Cursor, table: str, numbers: list[int]) -> dict[int, datetime]:
    """When deduplication removed these customers from the table on purpose."""
    # Migration 011 gives the writer this function. Migration 006 has only the archive.
    cursor.execute(
        "SELECT to_regprocedure("
        "'taskbot_app.deduplicated_customers(text, bigint[])') IS NOT NULL"
    )
    if cursor.fetchone()[0]:
        cursor.execute(
            "SELECT customer_number, archived_at "
            "FROM taskbot_app.deduplicated_customers(%s, %s)",
            (table, numbers),
        )
        return dict(cursor.fetchall())
    if not _exists(cursor, "taskbot_app.dedupe_archive"):
        return {}
    cursor.execute("SELECT has_table_privilege('taskbot_app.dedupe_archive', 'SELECT')")
    if not cursor.fetchone()[0]:
        raise ReportRefused("archive_unreadable")
    cursor.execute(
        "SELECT customer_number, max(archived_at) FROM taskbot_app.dedupe_archive "
        "WHERE source_table = %s AND customer_number = ANY(%s) AND restored_at IS NULL "
        "GROUP BY customer_number",
        (table, numbers),
    )
    return dict(cursor.fetchall())


def history_installed(cursor: Cursor) -> bool:
    """Whether migration 010 is there, so that a sale without a receipt is remembered."""
    return _exists(cursor, "public.taskbot_customer_months")


def _evidence(
    cursor: Cursor,
    table: str,
    others: list[str],
    report: Report,
    doubted: frozenset[datetime],
    waiting: frozenset[int],
    *,
    hold_sales: bool,
) -> _Evidence:
    """Everything the database knows about these customers, read under the table lock."""
    numbers = sorted({row.number for row in report.rows})
    remembered: set[int] = set()
    unreceipted: dict[tuple[int, tuple[int, int]], set[str]] = {}
    # Without the history a sale may not be stored, so it is missing only when none is.
    if not hold_sales or history_installed(cursor):
        for where, number, month, sale in _month_history(cursor, numbers):
            if where == table:
                remembered.add(number)
            if sale:
                key = (number, (month.year, month.month))
                unreceipted.setdefault(key, set()).add(where)
    receipts: dict[int, list[tuple[str, datetime, str]]] = {}
    if _exists(cursor, "public.taskbot_quota_receipts"):
        cursor.execute(
            "SELECT nik, operator_table, event_time, status "
            "FROM public.taskbot_quota_receipts WHERE nik = ANY(%s)",
            (numbers,),
        )
        for number, *receipt in cursor.fetchall():
            receipts.setdefault(number, []).append(tuple(receipt))
    elsewhere: dict[str, dict[int, _Stored]] = {}
    for other in others:
        state = table_state(cursor, other)
        if state == "differs":  # What it knows about these customers stays unknown.
            raise ReportRefused("table_layout_differs")
        if state == "ready":
            elsewhere[other] = _customers(cursor, other, numbers)
    synchronized = False
    if report.run_id and _exists(cursor, "taskbot_app.maintenance_job"):
        cursor.execute(
            "SELECT EXISTS (SELECT FROM taskbot_app.maintenance_job "
            "WHERE kind = 'report_sync' AND state = 'succeeded' AND operator_id = %s "
            "AND request ->> 'report_run_id' = %s "
            "AND (result ->> 'sales_added')::int > 0)",
            (report.operator_id, report.run_id),
        )
        synchronized = bool(cursor.fetchone()[0])
    return _Evidence(
        _customers(cursor, table, numbers),
        elsewhere,
        receipts,
        _removed(cursor, table, numbers),
        remembered,
        unreceipted,
        synchronized=synchronized,
        doubted=doubted,
        waiting=waiting,
        hold_sales=hold_sales,
    )


def _local(moment: datetime) -> datetime:
    """The operator tables hold local time without an offset."""
    return moment.astimezone().replace(tzinfo=None)


def _is_elsewhere(row: ReportRow, table: str, seen: _Evidence) -> bool:
    """Whether another table holds this very outcome, so the run did not use `table`.

    Two operators cannot end one customer's attempt at the same microsecond.
    """
    finished = _local(row.finished)
    return any(
        where != table and moment == row.finished
        for where, moment, _ in seen.receipts.get(row.number, ())
    ) or any(
        finished in {stored.updated, *stored.sales} for stored in _others(row, seen)
    )


def _others(row: ReportRow, seen: _Evidence) -> list[_Stored]:
    """The customer's rows in the other operator tables."""
    return [rows[row.number] for rows in seen.elsewhere.values() if row.number in rows]


def _wib_month(moment: datetime) -> tuple[int, int]:
    wib = moment.astimezone(WIB)
    return wib.year, wib.month


def _may_be_remembered(row: ReportRow, table: str, seen: _Evidence) -> bool:
    """Whether the monthly history of a table may mean this very sale.

    It knows only that the customer had a sale without a receipt in that month. Another such
    sale that the customer's row still shows explains it. Without one, for example because
    the row was deleted and came back from older data, it can be this sale.
    """
    month = _wib_month(row.finished)
    for where in seen.unreceipted.get((row.number, month), ()):
        rows = seen.own if where == table else seen.elsewhere.get(where, {})
        stored = rows.get(row.number)
        receipted = {
            _local(moment)
            for place, moment, status in seen.receipts.get(row.number, ())
            if place == where and status.strip().lower() in SALE_STATUSES
        }
        if stored is None or not any(
            _wib_month(moment) == month for moment in stored.sales - receipted
        ):
            return True
    return False


def _judge(row: ReportRow, table: str, seen: _Evidence) -> Outcome | None:
    """Why the row must not be stored, or None when it may be."""
    receipts = seen.receipts.get(row.number, [])
    exact = {
        status.strip().lower()
        for where, moment, status in receipts
        if (where, moment) == (table, row.finished)
    }
    if row.sale and exact:
        # Counted, or voided later: both stay as they are. Any other status contradicts it.
        return "unchanged" if exact & SALE_STATUSES else "held"
    removed = seen.removed.get(row.number)
    if removed is not None and row.finished <= removed:
        return "held"
    stored = seen.own.get(row.number)
    if stored is None and (
        row.number in seen.remembered or any(where == table for where, _, _ in receipts)
    ):
        return "held"  # Somebody deleted the row. A new one would lose its other sales.
    if not row.sale:
        # Deduplication may have left the customer with the other operator on purpose.
        return "held" if stored is None and _others(row, seen) else None
    started, finished = _local(row.started), _local(row.finished)
    if stored is not None and finished in stored.sales:
        return "unchanged"  # Synchronized by hand before.
    if (
        seen.hold_sales
        or seen.synchronized
        or row.started in seen.doubted
        or row.number in seen.waiting
    ):
        return "held"
    earliest = row.started - CLOCK_MARGIN
    if (
        any(moment >= earliest for _, moment, _ in receipts)
        or any(
            moment >= _local(earliest)
            for other in _others(row, seen)
            for moment in other.sales
        )
        or _may_be_remembered(row, table, seen)
        or (
            stored is not None
            and (
                stored.updated >= started
                or any(moment >= _local(earliest) for moment in stored.sales)
            )
        )
    ):
        return "held"
    return None


def _apply(
    cursor: Cursor,
    manager: OperatorDatabaseManager,
    table: str,
    row: ReportRow,
    seen: _Evidence,
) -> Outcome:
    finished, stored = _local(row.finished), seen.own.get(row.number)
    # Also for an older status: the monthly history may still learn its month from it.
    manager.upsert_report_payload(row.payload, cursor=cursor, table_name=table)
    if row.sale:
        # As for a late delivery: a sale belongs to its own month.
        cursor.execute(
            f'UPDATE public."{table}" SET "KUOTA" = 0 WHERE "NIK" = %s '
            "AND \"UPDATED_TIME\" < date_trunc('month', LOCALTIMESTAMP)",
            (row.number,),
        )
    elif stored is not None and (
        finished <= stored.updated
        or status_rules.rule_for(status_rules.normalize(row.payload["status"])).code
        == TECHNICAL_ERROR_CODE
    ):
        return "unchanged"
    sales = set() if stored is None else stored.sales
    seen.own[row.number] = _Stored(
        finished, sales | ({finished} if row.sale else set())
    )
    return "sales_added" if row.sale else "updated"


def store_report(
    cursor: Cursor,
    manager: OperatorDatabaseManager,
    table: str,
    report: Report,
    *,
    doubted: frozenset[datetime] = frozenset(),
    waiting: frozenset[int] = frozenset(),
    hold_sales: bool = False,
    go_on: Callable[[], None] = lambda: None,
) -> dict[str, int]:
    """Apply the rows in the caller's transaction and count what happened to each.

    The caller holds the operator's journal lease and `lock_table`, so neither a run, a
    delivery nor another program changes the evidence meanwhile. `doubted` holds the start
    times of the attempts whose sale Rekap contradicted, and `waiting` the customers with an
    open sale in any quota journal: its delivery may still count the sale of this report.
    `hold_sales` adds no sale at all, for a report, a journal or a database that cannot prove
    one new. `go_on` runs before each row and may raise to end the work. Nothing is stored
    when anything here raises.
    """
    counts = {"rows": 0, "updated": 0, "sales_added": 0, "unchanged": 0, "held": 0}
    configured = () if manager.targets is None else manager.targets.targets
    known = {*OPERATOR_TABLE_NAMES, *(target.table_name for target in configured)}
    others = sorted(known - {table})
    seen = _evidence(
        cursor, table, others, report, doubted, waiting, hold_sales=hold_sales
    )
    if any(_is_elsewhere(row, table, seen) for row in report.rows):
        raise ReportRefused("report_in_other_table")
    for row in report.rows:
        go_on()
        outcome = _judge(row, table, seen) or _apply(cursor, manager, table, row, seen)
        counts[outcome] += 1
    counts["unchanged"] += report.settled
    counts["held"] += report.held
    counts["rows"] = len(report.rows) + report.settled + report.held
    return counts
