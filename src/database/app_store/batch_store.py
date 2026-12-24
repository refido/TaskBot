"""Customer batches, which replace `NIK_n`: intake checks, item states and retention.

An entry of the comma-separated list becomes one `batch_item`. Entries that are empty, not
exactly 16 ASCII digits, repeated in the same batch, already queued in another batch or
already present in an operator table are stored as `skipped` with a reason; only the
first three kinds are stored without their value. The rest wait as `pending` until a run
takes them (`in_run`) and records their outcome (`done`). A batch with nothing left to do
is `finished`: its items, and with them the customer numbers, are deleted at once and a
counts-only row stays for `batch_retention_days` (API Q4, Q5, Q10).

Rekap settlement (`TASKBOT_REKAP_SETTLEMENT`, migration 007) adds a durable fence. An item
whose sale stayed Unverified is `held`: never taken, retried, released, finished or
expired. `taskbot_app.rekap_hold` records every originally Unverified sale by run and
customer, outlives its batch and keeps the customer out of every later batch
(`rekap_hold` skip) until a no-sale settlement is acknowledged (DEC-082, see
`held_customer_numbers`). The `settlement` flags are set by the worker only with the
switch on; with it off these queries behave as before.
"""

from __future__ import annotations

import json
import re
import uuid
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any

from psycopg2.extras import execute_values

from src.database.app_store.operator_registry import LEGACY_TABLE_PATTERN
from src.shared import status_rules
from src.shared.transaction_outcome import SALE_UNCONFIRMED

if TYPE_CHECKING:
    from src.database.app_store.connection import Cursor

CUSTOMER_NUMBER = re.compile(r"[0-9]{16}")
TECHNICAL_OUTCOMES = frozenset({"error", "failed_puzzle_solve"})
# The outcome of a held item (`rekap_settlement_projection.BATCH_UNVERIFIED`).
UNVERIFIED_OUTCOME = "unverified"
_SETTLED_ITEM_OUTCOMES = {"sold": "completed", "not_sold": "no_sale"}
# P1's verdicts that touch a batch. An `audit_hold` has no batch effect.
HOLD_TABLE_OUTCOMES = ("unverified_hold", "sold", "not_sold")
# DEC-082 and DEC-083: a customer whose sale was settled as not sold queues again unless
# an operator table holds one of these `STATUS_CODE_DESCRIPTION` values: every description
# the queue never offers or holds for the owner's check (DEC-089, DEC-090).
REQUEUE_BLOCKED_STATUSES = tuple(
    sorted(
        status_rules.descriptions("never") | status_rules.descriptions("owner_review")
    )
)
SKIP_REASONS = (
    "invalid_format",
    "empty",
    "duplicate_in_batch",
    "already_in_database",
    "already_queued",
)
_INTAKE_LOCK = "taskbot_app.batch_intake"
_HELD_ITEM = "i.state IN ('pending', 'in_run') AND i.outcome = %s"
# With settlement on: an open item left by a run that needs review may hide an
# Unverified sale whose hold is not published yet.
_UNPUBLISHED_HOLD = (
    "i.state IN ('pending', 'in_run') AND EXISTS (SELECT 1 FROM taskbot_app.run r "
    "WHERE r.run_id = i.last_run_id AND r.status = 'needs_review')"
)


@dataclass(frozen=True, slots=True)
class BatchEntry:
    position: int
    customer_number: str | None
    skip_reason: str | None = None


@dataclass(frozen=True, slots=True)
class BatchRecord:
    batch_id: uuid.UUID
    operator_id: str
    status: str
    total_count: int
    pending_count: int
    counts: dict[str, Any]
    submitted_at: datetime
    last_activity_at: datetime
    finished_at: datetime | None


@dataclass(frozen=True, slots=True)
class BatchItem:
    position: int
    customer_number: str | None
    state: str
    skip_reason: str | None
    outcome: str | None
    attempts: int


def classify_entries(raw: str) -> list[BatchEntry]:
    """Split like `NIK_n` but without trimming, and mark entries that can never run."""
    entries: list[BatchEntry] = []
    seen: set[str] = set()
    for position, part in enumerate(raw.split(","), start=1):
        if part == "":
            entries.append(BatchEntry(position, None, "empty"))
        elif CUSTOMER_NUMBER.fullmatch(part) is None:
            entries.append(BatchEntry(position, None, "invalid_format"))
        elif part in seen:
            entries.append(BatchEntry(position, part, "duplicate_in_batch"))
        else:
            seen.add(part)
            entries.append(BatchEntry(position, part))
    return entries


def existing_in_operator_tables(
    cursor: Cursor,
    tables: Iterable[str],
    numbers: Sequence[str],
    *,
    statuses: Sequence[str] | None = None,
    sold_since: datetime | None = None,
) -> set[str]:
    """Return the numbers that have a row in any of `tables` (missing tables count as empty).

    `"NIK"` is bigint in the operator tables, so numbers are compared as integers. With
    `statuses`, only a row with one of those `STATUS_CODE_DESCRIPTION` values, without
    surrounding spaces, counts; with
    `sold_since`, only a row whose last sale is not older. The tables store WIB times
    without a time zone. A table without the filtered column is one TaskBot has not
    written since it added that column, so it has no such row.
    """
    if not numbers:
        return set()
    by_value = {int(number): number for number in numbers}
    found: set[str] = set()
    needed = ["NIK"]
    if statuses is not None:
        needed.append("STATUS_CODE_DESCRIPTION")
    if sold_since is not None:
        needed.append("LAST_TRANSACTION_TIME")
    for table in tables:
        if LEGACY_TABLE_PATTERN.fullmatch(table) is None:
            raise ValueError(f"Unexpected operator table {table!r}")
        cursor.execute("SELECT to_regclass(%s) IS NOT NULL", (f'public."{table}"',))
        (exists,) = cursor.fetchone()
        if not exists:
            continue
        if len(needed) > 1:
            cursor.execute(
                "SELECT count(*) FROM pg_catalog.pg_attribute WHERE NOT attisdropped "
                "AND attrelid = to_regclass(%s) AND attname = ANY(%s::text[])",
                (f'public."{table}"', needed),
            )
            (present,) = cursor.fetchone()
            if present < len(needed):
                continue
        # `table` matched LEGACY_TABLE_PATTERN, so quoting it is safe.
        query = f'SELECT "NIK" FROM public."{table}" WHERE "NIK" = ANY(%s::bigint[])'
        parameters: list[object] = [list(by_value)]
        if statuses is not None:
            # Trimmed, as the queue SQL reads it, so a padded blocked status still counts.
            query += ' AND BTRIM("STATUS_CODE_DESCRIPTION") = ANY(%s::text[])'
            parameters.append(list(statuses))
        if sold_since is not None:
            query += (
                ' AND "LAST_TRANSACTION_TIME" >= '
                "%s::timestamptz AT TIME ZONE 'Asia/Jakarta'"
            )
            parameters.append(sold_since)
        cursor.execute(query, parameters)
        found.update(by_value[int(value)] for (value,) in cursor.fetchall())
    return found


def operator_tables(cursor: Cursor) -> list[str]:
    """Every `OPERATOR_<n>` table in `public`, registered as an operator or not."""
    cursor.execute(
        "SELECT tablename FROM pg_catalog.pg_tables WHERE schemaname = 'public' "
        "AND tablename ~ '^OPERATOR_[1-9][0-9]{0,5}$'"
    )
    tables = [table for (table,) in cursor.fetchall()]
    return sorted(tables, key=lambda name: int(name.split("_")[1]))


def queued_elsewhere(cursor: Cursor, numbers: Sequence[str]) -> set[str]:
    if not numbers:
        return set()
    cursor.execute(
        "SELECT customer_number FROM taskbot_app.batch_item "
        "WHERE state IN ('pending', 'in_run', 'held') AND customer_number = ANY(%s)",
        (list(numbers),),
    )
    return {number for (number,) in cursor.fetchall()}


def lock_intake(cursor: Cursor) -> None:
    """Serialize intake so two batches never queue the same customer at once."""
    cursor.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (_INTAKE_LOCK,))


_BATCH_COLUMNS = (
    "batch_id, operator_id, status, total_count, pending_count, counts, "
    "submitted_at, last_activity_at, finished_at"
)


def _batch(row: tuple[object, ...]) -> BatchRecord:
    return BatchRecord(*row)  # type: ignore[arg-type]  # columns follow the field order


def find_by_key(
    cursor: Cursor, operator_id: str, idempotency_key: str
) -> tuple[BatchRecord, bytes] | None:
    cursor.execute(
        f"SELECT {_BATCH_COLUMNS}, request_digest FROM taskbot_app.customer_batch "
        "WHERE operator_id = %s AND idempotency_key = %s",
        (operator_id, idempotency_key),
    )
    row = cursor.fetchone()
    if row is None:
        return None
    return _batch(row[:-1]), bytes(row[-1])


def insert_batch(
    cursor: Cursor,
    *,
    operator_id: str,
    idempotency_key: str,
    request_digest: bytes,
    entries: Sequence[BatchEntry],
) -> uuid.UUID:
    batch_id = uuid.uuid4()
    states = Counter("skipped" if entry.skip_reason else "pending" for entry in entries)
    cursor.execute(
        "INSERT INTO taskbot_app.customer_batch (batch_id, operator_id, idempotency_key, "
        "request_digest, status, total_count, pending_count) "
        "VALUES (%s, %s, %s, %s, 'open', %s, %s)",
        (
            str(batch_id),
            operator_id,
            idempotency_key,
            request_digest,
            len(entries),
            states["pending"],
        ),
    )
    execute_values(  # type: ignore[no-untyped-call]  # psycopg2 ships no type annotations
        cursor,
        "INSERT INTO taskbot_app.batch_item "
        "(batch_id, position, customer_number, state, skip_reason) VALUES %s",
        [
            (
                str(batch_id),
                entry.position,
                entry.customer_number,
                "skipped" if entry.skip_reason else "pending",
                entry.skip_reason,
            )
            for entry in entries
        ],
        page_size=1000,
    )
    refresh_counts(cursor, batch_id)
    return batch_id


def refresh_counts(cursor: Cursor, batch_id: uuid.UUID) -> None:
    """Recompute the number-free counts of an open batch from its items."""
    cursor.execute(
        "SELECT state, skip_reason, outcome, count(*) FROM taskbot_app.batch_item "
        "WHERE batch_id = %s GROUP BY state, skip_reason, outcome",
        (str(batch_id),),
    )
    states: Counter[str] = Counter()
    skipped: Counter[str] = Counter()
    outcomes: Counter[str] = Counter()
    for state, skip_reason, outcome, count in cursor.fetchall():
        states[state] += count
        if skip_reason:
            skipped[skip_reason] += count
        if state == "done" and outcome:
            outcomes[outcome] += count
    counts: dict[str, Any] = {
        "pending": states["pending"],
        "in_run": states["in_run"],
        "done": states["done"],
        "skipped": states["skipped"],
    }
    # Only a settlement fence creates held items; without them the counts are unchanged.
    if states["held"]:
        counts["held"] = states["held"]
    counts["skip_reasons"] = dict(sorted(skipped.items()))
    counts["outcomes"] = dict(sorted(outcomes.items()))
    cursor.execute(
        "UPDATE taskbot_app.customer_batch SET counts = %s::jsonb, pending_count = %s, "
        "last_activity_at = now() WHERE batch_id = %s AND status = 'open'",
        (json.dumps(counts), states["pending"] + states["in_run"], str(batch_id)),
    )


def get_batch(
    cursor: Cursor, batch_id: uuid.UUID, *, for_update: bool = False
) -> BatchRecord | None:
    query = (
        f"SELECT {_BATCH_COLUMNS} FROM taskbot_app.customer_batch WHERE batch_id = %s"
    )
    if for_update:
        query += " FOR UPDATE"
    cursor.execute(query, (str(batch_id),))
    row = cursor.fetchone()
    return None if row is None else _batch(row)


def list_batches(
    cursor: Cursor,
    *,
    operator_id: str | None,
    status: str | None,
    limit: int,
    offset: int,
) -> list[BatchRecord]:
    cursor.execute(
        f"SELECT {_BATCH_COLUMNS} FROM taskbot_app.customer_batch "
        "WHERE (%(operator)s::text IS NULL OR operator_id = %(operator)s) "
        "AND (%(status)s::text IS NULL OR status = %(status)s) "
        "ORDER BY submitted_at DESC, batch_id LIMIT %(limit)s OFFSET %(offset)s",
        {"operator": operator_id, "status": status, "limit": limit, "offset": offset},
    )
    return [_batch(row) for row in cursor.fetchall()]


def lock_open_batches(cursor: Cursor, operator_id: str) -> list[BatchRecord]:
    """Lock up to two batches, enough to tell whether the choice is ambiguous."""
    cursor.execute(
        f"SELECT {_BATCH_COLUMNS} FROM taskbot_app.customer_batch "
        "WHERE operator_id = %s AND status = 'open' "
        "ORDER BY submitted_at, batch_id LIMIT 2 FOR UPDATE",
        (operator_id,),
    )
    return [_batch(row) for row in cursor.fetchall()]


def list_items(
    cursor: Cursor,
    batch_id: uuid.UUID,
    *,
    state: str | None,
    skip_reason: str | None,
    limit: int,
    offset: int,
) -> list[BatchItem]:
    cursor.execute(
        "SELECT position, customer_number, state, skip_reason, outcome, attempts "
        "FROM taskbot_app.batch_item WHERE batch_id = %(batch)s "
        "AND (%(state)s::text IS NULL OR state = %(state)s) "
        "AND (%(reason)s::text IS NULL OR skip_reason = %(reason)s) "
        "ORDER BY position LIMIT %(limit)s OFFSET %(offset)s",
        {
            "batch": str(batch_id),
            "state": state,
            "reason": skip_reason,
            "limit": limit,
            "offset": offset,
        },
    )
    return [BatchItem(*row) for row in cursor.fetchall()]


def has_active_run(cursor: Cursor, batch_id: uuid.UUID) -> bool:
    cursor.execute(
        "SELECT EXISTS (SELECT 1 FROM taskbot_app.run WHERE batch_id = %s "
        "AND status IN ('queued', 'running'))",
        (str(batch_id),),
    )
    (exists,) = cursor.fetchone()
    return bool(exists)


def has_held_item(cursor: Cursor, batch_id: uuid.UUID) -> bool:
    """Check for an unsettled sale recorded by a mode-1 batch run."""
    cursor.execute(
        "SELECT EXISTS (SELECT 1 FROM taskbot_app.batch_item i "
        f"WHERE i.batch_id = %s AND {_HELD_ITEM})",
        (str(batch_id), SALE_UNCONFIRMED),
    )
    (exists,) = cursor.fetchone()
    return bool(exists)


def has_held_items(cursor: Cursor, batch_id: uuid.UUID, *, settlement: bool) -> bool:
    """True while deleting the batch would drop a Rekap fence.

    Always for a `held` item. With `settlement`, also for an open item left by a run
    that needs review: an interrupted run may have an Unverified sale whose hold is not
    published yet, and only that batch item lets `apply_settlement` rebuild it.
    """
    unpublished = f" OR ({_UNPUBLISHED_HOLD})" if settlement else ""
    cursor.execute(
        "SELECT EXISTS (SELECT 1 FROM taskbot_app.batch_item i WHERE i.batch_id = %s "
        f"AND (i.state = 'held'{unpublished}))",
        (str(batch_id),),
    )
    (held,) = cursor.fetchone()
    return bool(held)


def delete_batch(cursor: Cursor, batch_id: uuid.UUID) -> None:
    cursor.execute(
        "DELETE FROM taskbot_app.customer_batch WHERE batch_id = %s", (str(batch_id),)
    )


# --- Worker side -------------------------------------------------------------------------


def _sold_since_intake(
    cursor: Cursor, batch_id: uuid.UUID, numbers: Sequence[str]
) -> set[str]:
    cursor.execute(
        "SELECT submitted_at FROM taskbot_app.customer_batch WHERE batch_id = %s",
        (str(batch_id),),
    )
    (submitted_at,) = cursor.fetchone()
    return existing_in_operator_tables(
        cursor, operator_tables(cursor), numbers, sold_since=submitted_at
    )


def take_items_for_run(
    cursor: Cursor,
    batch_id: uuid.UUID,
    run_id: uuid.UUID,
    *,
    max_items: int | None,
    already_in_database: Callable[[Sequence[str]], set[str]],
    settlement: bool = False,
) -> list[str]:
    """Move the next pending items to `in_run`, in position order, and return their numbers.

    Items never attempted are checked against the operator tables again first: a customer
    may have gained a row since intake. A retried item's own earlier attempt may have
    created that row, so only a sale since intake skips it: a run that sold it can die
    before the item's outcome is stored (F758). With `settlement`, a customer with a
    Rekap hold is skipped as `rekap_hold` before selection.
    """
    taken: list[str] = []
    after = 0
    while max_items is None or len(taken) < max_items:
        page = 500 if max_items is None else min(500, max_items - len(taken))
        cursor.execute(
            "SELECT position, customer_number, attempts FROM taskbot_app.batch_item "
            "WHERE batch_id = %s AND state = 'pending' AND position > %s "
            "ORDER BY position LIMIT %s FOR UPDATE",
            (str(batch_id), after, page),
        )
        rows = cursor.fetchall()
        if not rows:
            break
        after = rows[-1][0]
        fresh = [number for _, number, attempts in rows if attempts == 0]
        existing = already_in_database(fresh)
        if retried := [number for _, number, attempts in rows if attempts > 0]:
            existing = existing | _sold_since_intake(cursor, batch_id, retried)
        held = (
            held_customer_numbers(cursor, [number for _, number, _ in rows])
            if settlement
            else set()
        )
        for position, number, attempts in rows:
            if number in held:
                cursor.execute(
                    "UPDATE taskbot_app.batch_item SET state = 'skipped', "
                    "skip_reason = 'rekap_hold' WHERE batch_id = %s AND position = %s",
                    (str(batch_id), position),
                )
                continue
            if number in existing:
                cursor.execute(
                    "UPDATE taskbot_app.batch_item SET state = 'skipped', "
                    "skip_reason = 'already_in_database' WHERE batch_id = %s AND position = %s",
                    (str(batch_id), position),
                )
                continue
            cursor.execute(
                "UPDATE taskbot_app.batch_item SET state = 'in_run', last_run_id = %s "
                "WHERE batch_id = %s AND position = %s",
                (str(run_id), str(batch_id), position),
            )
            taken.append(number)
    refresh_counts(cursor, batch_id)
    return taken


def record_run_results(
    cursor: Cursor,
    batch_id: uuid.UUID,
    run_id: uuid.UUID,
    outcomes: dict[str, str],
    *,
    max_attempts: int,
    settlement: bool = False,
) -> None:
    """Store each in-run item's outcome; unreached items and early technical failures wait.

    `outcomes` maps a customer number to the reporter's terminal status. A number without
    an outcome was never reached (for example after the out-of-stock stop) and returns to
    `pending` with its attempt count unchanged. `error` and `failed_puzzle_solve` return to
    `pending` until `max_attempts` attempts were made (API Q12). With `settlement`, the
    effective outcome `unverified` holds the item; it is never retried.
    """
    cursor.execute(
        "SELECT position, customer_number, attempts FROM taskbot_app.batch_item "
        "WHERE batch_id = %s AND last_run_id = %s AND state = 'in_run' FOR UPDATE",
        (str(batch_id), str(run_id)),
    )
    for position, number, attempts in cursor.fetchall():
        outcome = outcomes.get(number)
        if outcome is None:
            state, new_attempts, stored = "pending", attempts, None
        elif outcome == SALE_UNCONFIRMED:
            state, new_attempts, stored = "pending", attempts, outcome
        elif settlement and outcome == UNVERIFIED_OUTCOME:
            state, new_attempts, stored = "held", attempts + 1, outcome
        else:
            new_attempts = attempts + 1
            retry = outcome in TECHNICAL_OUTCOMES and new_attempts < max_attempts
            state, stored = ("pending" if retry else "done"), outcome
        cursor.execute(
            "UPDATE taskbot_app.batch_item SET state = %s, attempts = %s, "
            "outcome = COALESCE(%s, outcome) WHERE batch_id = %s AND position = %s",
            (state, new_attempts, stored, str(batch_id), position),
        )
    refresh_counts(cursor, batch_id)


class SettlementConflictError(ValueError):
    """The owner's answer differs from a Rekap settlement that already decided the sale."""


def review_settlement_conflict(
    cursor: Cursor, run_id: uuid.UUID, number: str, *, confirmed: bool
) -> bool:
    """True when Rekap settlement already decided this sale against the owner's answer.

    Read before `recover_quota` records anything (F775), so a refused answer changes
    nothing. The same answer, an open hold or no hold is no conflict.
    """
    cursor.execute("SELECT to_regclass('taskbot_app.rekap_hold') IS NOT NULL")
    (exists,) = cursor.fetchone()
    if not exists:
        return False
    outcome = "sold" if confirmed else "not_sold"
    cursor.execute(
        "SELECT outcome FROM taskbot_app.rekap_hold "
        "WHERE run_id = %s AND customer_number = %s",
        (str(run_id), number),
    )
    hold = cursor.fetchone()
    if hold is not None and hold[0] not in ("unverified_hold", outcome):
        return True
    cursor.execute(
        "SELECT outcome FROM taskbot_app.batch_item WHERE last_run_id = %s "
        "AND customer_number = %s AND state = 'held'",
        (str(run_id), number),
    )
    return any(
        stored not in (UNVERIFIED_OUTCOME, _SETTLED_ITEM_OUTCOMES[outcome])
        for (stored,) in cursor.fetchall()
    )


def settle_review_item(
    cursor: Cursor,
    batch_id: uuid.UUID,
    run_id: uuid.UUID,
    number: str,
    *,
    confirmed: bool,
) -> None:
    """Apply manual settlement to the original item before releasing the operator fence."""
    cursor.execute(
        "UPDATE taskbot_app.batch_item SET state = %s, "
        "attempts = attempts + %s, "
        "outcome = CASE WHEN %s THEN 'completed' WHEN outcome = %s THEN NULL ELSE outcome END "
        "WHERE batch_id = %s AND last_run_id = %s AND customer_number = %s "
        "AND state IN ('pending', 'in_run')",
        (
            "done" if confirmed else "pending",
            int(confirmed),
            confirmed,
            SALE_UNCONFIRMED,
            str(batch_id),
            str(run_id),
            number,
        ),
    )
    if not cursor.rowcount:
        _settle_held_review(cursor, batch_id, run_id, number, confirmed=confirmed)
    elif not confirmed or not finish_if_done(cursor, batch_id):
        refresh_counts(cursor, batch_id)


def _settle_held_review(
    cursor: Cursor,
    batch_id: uuid.UUID,
    run_id: uuid.UUID,
    number: str,
    *,
    confirmed: bool,
) -> None:
    """Apply manual settlement to an item that Rekap settlement holds (F752).

    The owner's answer settles the hold row at once, so nothing is left to acknowledge.
    An item that Rekap settlement already decided is left to its own acknowledge step;
    a different answer from the owner is refused.
    """
    outcome = "sold" if confirmed else "not_sold"
    cursor.execute(
        "SELECT position, outcome FROM taskbot_app.batch_item WHERE batch_id = %s "
        "AND last_run_id = %s AND customer_number = %s AND state = 'held' FOR UPDATE",
        (str(batch_id), str(run_id), number),
    )
    item = cursor.fetchone() if cursor.rowcount else None
    if item is None:
        return
    position, stored = item
    if stored != UNVERIFIED_OUTCOME:
        if stored != _SETTLED_ITEM_OUTCOMES[outcome]:
            raise SettlementConflictError(
                "This hold already has a different settlement"
            )
        return
    cursor.execute(
        "UPDATE taskbot_app.rekap_hold SET outcome = %s, acknowledged_at = now(), "
        "updated_at = now() WHERE run_id = %s AND customer_number = %s "
        "AND outcome = 'unverified_hold'",
        (outcome, str(run_id), number),
    )
    _release_settled_item(cursor, batch_id, position, number, outcome)


def settle_review_hold(
    cursor: Cursor, run_id: uuid.UUID, number: str, *, confirmed: bool
) -> None:
    """Apply the owner's manual answer to the hold of a run without a batch (DEC-091).

    Like `_settle_held_review`: an open hold takes the answer and is final at once; a hold
    that Rekap settlement already decided waits for its own acknowledge step, and a
    different answer is refused. Without migration 007 or a hold nothing changes.
    """
    cursor.execute("SELECT to_regclass('taskbot_app.rekap_hold') IS NOT NULL")
    (exists,) = cursor.fetchone()
    if not exists:
        return
    outcome = "sold" if confirmed else "not_sold"
    cursor.execute(
        "SELECT outcome FROM taskbot_app.rekap_hold "
        "WHERE run_id = %s AND customer_number = %s FOR UPDATE",
        (str(run_id), number),
    )
    hold = cursor.fetchone()
    if hold is None:
        return
    (stored,) = hold
    if stored == "unverified_hold":
        cursor.execute(
            "UPDATE taskbot_app.rekap_hold SET outcome = %s, acknowledged_at = now(), "
            "updated_at = now() WHERE run_id = %s AND customer_number = %s",
            (outcome, str(run_id), number),
        )
    elif stored != outcome:
        raise SettlementConflictError("This hold already has a different settlement")


def _release_settled_item(
    cursor: Cursor, batch_id: uuid.UUID, position: int, number: str, outcome: str
) -> None:
    """End a held item whose settlement is final, or return a not-sold one (DEC-083)."""
    cursor.execute(
        "UPDATE taskbot_app.batch_item SET state = 'done', outcome = %s "
        "WHERE batch_id = %s AND position = %s",
        (_SETTLED_ITEM_OUTCOMES[outcome], str(batch_id), position),
    )
    # Checked after the item left `held`, which would itself count as a fence.
    if outcome == "not_sold" and not held_customer_numbers(cursor, [number]):
        # The old run no longer owns the item. `attempts` stays, so the status rule
        # decides and not the operator-row check that `take_items_for_run` makes for
        # an item never attempted.
        cursor.execute(
            "UPDATE taskbot_app.batch_item SET state = 'pending', outcome = NULL, "
            "last_run_id = NULL WHERE batch_id = %s AND position = %s",
            (str(batch_id), position),
        )
    refresh_counts(cursor, batch_id)
    finish_if_done(cursor, batch_id)


def release_run_items(
    cursor: Cursor, run_id: uuid.UUID, *, settlement: bool = False
) -> list[uuid.UUID]:
    """Return a stopped run's in-run items to `pending`; give the batches touched.

    With `settlement`, an item with an Unverified hold published by this run is held
    instead, and an item whose customer is fenced by another run's hold is skipped as
    `rekap_hold`. A hold not yet published is rebuilt by `apply_settlement`; until then
    the quota journal's deferred event keeps the operator from being claimed.
    """
    if settlement:
        cursor.execute(
            "UPDATE taskbot_app.batch_item i SET state = 'held', outcome = %s, "
            "attempts = attempts + 1 WHERE i.last_run_id = %s AND i.state = 'in_run' AND EXISTS ("
            "SELECT 1 FROM taskbot_app.rekap_hold h WHERE h.run_id = i.last_run_id "
            "AND h.customer_number = i.customer_number AND h.outcome = 'unverified_hold')",
            (UNVERIFIED_OUTCOME, str(run_id)),
        )
        cursor.execute(
            "SELECT customer_number FROM taskbot_app.batch_item "
            "WHERE last_run_id = %s AND state = 'in_run' FOR UPDATE",
            (str(run_id),),
        )
        fenced = held_customer_numbers(
            cursor, [number for (number,) in cursor.fetchall()]
        )
        cursor.execute(
            "UPDATE taskbot_app.batch_item SET state = 'skipped', "
            "skip_reason = 'rekap_hold' WHERE last_run_id = %s AND state = 'in_run' "
            "AND customer_number = ANY(%s)",
            (str(run_id), list(fenced)),
        )
    cursor.execute(
        "UPDATE taskbot_app.batch_item SET state = 'pending' "
        "WHERE last_run_id = %s AND state = 'in_run' RETURNING batch_id",
        (str(run_id),),
    )
    batches = sorted({uuid.UUID(str(batch_id)) for (batch_id,) in cursor.fetchall()})
    for batch_id in batches:
        refresh_counts(cursor, batch_id)
    return batches


def finish_if_done(cursor: Cursor, batch_id: uuid.UUID) -> bool:
    """Delete a batch's items once nothing is left to do; keep the counts-only row."""
    cursor.execute(
        "SELECT EXISTS (SELECT 1 FROM taskbot_app.batch_item WHERE batch_id = %s "
        "AND state IN ('pending', 'in_run', 'held'))",
        (str(batch_id),),
    )
    (open_items,) = cursor.fetchone()
    if open_items:
        return False
    refresh_counts(cursor, batch_id)
    cursor.execute(
        "DELETE FROM taskbot_app.batch_item WHERE batch_id = %s", (str(batch_id),)
    )
    cursor.execute(
        "UPDATE taskbot_app.customer_batch SET status = 'finished', pending_count = 0, "
        "finished_at = now() WHERE batch_id = %s AND status = 'open'",
        (str(batch_id),),
    )
    return True


def apply_retention(
    cursor: Cursor, *, retention_days: int, settlement: bool = False
) -> dict[str, int]:
    """Expire untouched open batches without active runs or unsettled sales.

    `settlement` also keeps a batch whose hold may not be published yet, by the same
    rule as `has_held_items`.
    """
    unpublished = f" OR ({_UNPUBLISHED_HOLD})" if settlement else ""
    cursor.execute(
        "SELECT batch_id FROM taskbot_app.customer_batch b WHERE status = 'open' "
        "AND last_activity_at < now() - make_interval(days => %s) "
        "AND NOT EXISTS (SELECT 1 FROM taskbot_app.run r WHERE r.batch_id = b.batch_id "
        "AND r.status IN ('queued', 'running')) "
        "AND NOT EXISTS (SELECT 1 FROM taskbot_app.batch_item i "
        f"WHERE i.batch_id = b.batch_id AND (i.state = 'held' OR ({_HELD_ITEM})"
        f"{unpublished})) FOR UPDATE",
        (retention_days, SALE_UNCONFIRMED),
    )
    expired = [uuid.UUID(str(batch_id)) for (batch_id,) in cursor.fetchall()]
    for batch_id in expired:
        refresh_counts(cursor, batch_id)
        cursor.execute(
            "DELETE FROM taskbot_app.batch_item WHERE batch_id = %s", (str(batch_id),)
        )
        cursor.execute(
            "UPDATE taskbot_app.customer_batch SET status = 'expired', pending_count = 0, "
            "finished_at = now() WHERE batch_id = %s",
            (str(batch_id),),
        )
    cursor.execute(
        "DELETE FROM taskbot_app.customer_batch WHERE status IN ('finished', 'expired') "
        "AND finished_at < now() - make_interval(days => %s)",
        (retention_days,),
    )
    return {"expired": len(expired), "deleted": cursor.rowcount}


# --- Rekap settlement fence (migration 007, TASKBOT_REKAP_SETTLEMENT) ---------------------


def require_settlement_schema(cursor: Cursor) -> None:
    """Fail closed before any claim or sale when migration 007 is missing."""
    cursor.execute("SELECT to_regclass('taskbot_app.rekap_hold') IS NOT NULL")
    (exists,) = cursor.fetchone()
    if not exists:
        raise RuntimeError(
            "TASKBOT_REKAP_SETTLEMENT needs db_query/migrations/007-rekap-settlement.sql."
        )


def held_customer_numbers(
    cursor: Cursor,
    numbers: Sequence[str],
    *,
    queue_rules: bool = False,
    read_status: bool = True,
) -> set[str]:
    """The numbers fenced by a Rekap hold, from any operator, run or batch.

    The submit-boundary contract: a fenced customer is never submitted automatically.
    An open, sold or not yet acknowledged hold always fences. An acknowledged no-sale
    fences only a customer whose status is in `REQUEUE_BLOCKED_STATUSES` (DEC-082).

    With `queue_rules` (the database queue, DEC-091) only a sale still being decided
    fences: an open hold, a decision not yet acknowledged or a `held` item. A final
    decision is left to the queue's own rules, which already see its written sale and
    never offer a blocked status, so a sold customer queues again next month.

    `read_status=False` leaves the status out, for the API login, which may read only
    `"NIK"` of the operator tables. Such a caller must refuse every customer with an
    operator row itself: only a row can hold a blocked status.
    """
    if not numbers:
        return set()
    final_fences = "false" if queue_rules else "outcome <> 'not_sold'"
    cursor.execute(
        "SELECT customer_number, bool_or(fences) FROM ("
        f"SELECT customer_number, {final_fences} OR acknowledged_at IS NULL "
        "AS fences FROM taskbot_app.rekap_hold "
        "WHERE customer_number = ANY(%(numbers)s) "
        "UNION ALL SELECT customer_number, true FROM taskbot_app.batch_item "
        "WHERE state = 'held' AND customer_number = ANY(%(numbers)s)"
        ") AS hold GROUP BY customer_number",
        {"numbers": list(numbers)},
    )
    rows = cursor.fetchall()
    fenced = {number for number, fences in rows if fences}
    settled = [number for number, fences in rows if not fences]
    if settled and read_status and not queue_rules:
        fenced |= existing_in_operator_tables(
            cursor,
            operator_tables(cursor),
            settled,
            statuses=REQUEUE_BLOCKED_STATUSES,
        )
    return fenced


def publish_holds(
    cursor: Cursor,
    *,
    operator_id: str,
    run_id: uuid.UUID,
    batch_id: uuid.UUID | None,
    holds: Mapping[str, str],
) -> None:
    """Record each originally Unverified sale of a run with its settlement so far.

    `holds` maps a customer number to `unverified_hold`, `sold` or `not_sold`. Replays are
    idempotent; an Unverified hold may later be settled, a settled one never changes.
    """
    for number, outcome in holds.items():
        if outcome not in HOLD_TABLE_OUTCOMES:
            raise ValueError("Unknown hold outcome")
        position = None
        if batch_id is not None:
            cursor.execute(
                "SELECT position FROM taskbot_app.batch_item WHERE batch_id = %s "
                "AND last_run_id = %s AND customer_number = %s",
                (str(batch_id), str(run_id), number),
            )
            row = cursor.fetchone()
            position = None if row is None else row[0]
        cursor.execute(
            "INSERT INTO taskbot_app.rekap_hold "
            "(run_id, customer_number, operator_id, batch_id, position, outcome) "
            "VALUES (%s, %s, %s, %s, %s, %s) "
            "ON CONFLICT (run_id, customer_number) DO UPDATE "
            "SET outcome = EXCLUDED.outcome, updated_at = now() "
            "WHERE taskbot_app.rekap_hold.outcome = 'unverified_hold' "
            "AND EXCLUDED.outcome <> 'unverified_hold' "
            "RETURNING 1",
            (
                str(run_id),
                number,
                operator_id,
                None if batch_id is None else str(batch_id),
                position,
                outcome,
            ),
        )
        if cursor.fetchone() is None:
            cursor.execute(
                "SELECT outcome FROM taskbot_app.rekap_hold "
                "WHERE run_id = %s AND customer_number = %s",
                (str(run_id), number),
            )
            (stored,) = cursor.fetchone()
            if stored != outcome and outcome != "unverified_hold":
                raise ValueError("This hold already has a different settlement")


def can_publish_hold(
    cursor: Cursor, operator_id: str, run_id: uuid.UUID, customer_number: str
) -> bool:
    """Whether a stopped run's uncertain sale has no hold although it should have one.

    `apply_settlement` then builds it. False while the run still executes, and for a sale
    whose batch item a later run already took.
    """
    cursor.execute(
        "SELECT 1 FROM taskbot_app.run r WHERE r.run_id = %(run)s "
        "AND r.operator_id = %(operator)s AND r.status NOT IN ('queued', 'running') "
        "AND NOT EXISTS (SELECT 1 FROM taskbot_app.rekap_hold h "
        "WHERE h.run_id = r.run_id AND h.customer_number = %(number)s) "
        "AND (r.source = 'database_queue' OR EXISTS (SELECT 1 FROM taskbot_app.batch_item i "
        "WHERE i.last_run_id = r.run_id AND i.customer_number = %(number)s "
        "AND i.state IN ('in_run', 'pending', 'held', 'done')))",
        {"run": str(run_id), "operator": operator_id, "number": customer_number},
    )
    return cursor.fetchone() is not None


def apply_settlement(
    cursor: Cursor,
    *,
    run_id: uuid.UUID,
    customer_number: str,
    event_id: str,
    outcome: str,
) -> bool:
    """Apply one settlement decision to the run's hold and batch item; True if changed.

    Also rebuilds a hold that a crash left unpublished: the run's item for this customer
    is found in `in_run`, `pending` (after recovery) or `held`. Sold and not sold record
    the item's outcome as `completed` or `no_sale` but keep it `held`, pending, until
    `acknowledge_settlement`. Until then the hold row fences the customer either way.
    """
    if outcome not in HOLD_TABLE_OUTCOMES:
        raise ValueError("Unknown settlement outcome")
    cursor.execute(
        "SELECT operator_id, outcome, event_id::text FROM taskbot_app.rekap_hold "
        "WHERE run_id = %s AND customer_number = %s FOR UPDATE",
        (str(run_id), customer_number),
    )
    hold = cursor.fetchone()
    cursor.execute(
        "SELECT i.batch_id, i.position, i.state, b.operator_id "
        "FROM taskbot_app.batch_item i JOIN taskbot_app.customer_batch b USING (batch_id) "
        "WHERE i.last_run_id = %s AND i.customer_number = %s "
        "AND i.state IN ('in_run', 'pending', 'held', 'done') FOR UPDATE OF i",
        (str(run_id), customer_number),
    )
    item = cursor.fetchone()
    if hold is not None:
        _, stored, stored_event = hold
        if stored_event not in (None, event_id):
            raise ValueError("This hold belongs to another event")
        if stored != "unverified_hold" and stored != outcome:
            raise ValueError("This hold already has a different settlement")
        if stored == outcome and stored_event == event_id:
            return False
        operator_id = hold[0]
    elif item is not None:
        operator_id = item[3]
    else:
        # A database-queue run has no batch item: its run row names the operator, so a
        # decision made before the run published its holds still records one (DEC-091).
        cursor.execute(
            "SELECT operator_id FROM taskbot_app.run WHERE run_id = %s "
            "AND source = 'database_queue'",
            (str(run_id),),
        )
        queue_run = cursor.fetchone()
        if queue_run is None:
            raise LookupError("The settled sale has no hold or batch item for this run")
        operator_id = queue_run[0]
    cursor.execute(
        "INSERT INTO taskbot_app.rekap_hold "
        "(run_id, customer_number, operator_id, batch_id, position, event_id, outcome) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s) "
        "ON CONFLICT (run_id, customer_number) DO UPDATE "
        "SET event_id = EXCLUDED.event_id, outcome = EXCLUDED.outcome, "
        "updated_at = now() "
        # A concurrent decision that committed first wins; a different one conflicts.
        "WHERE taskbot_app.rekap_hold.outcome IN ('unverified_hold', EXCLUDED.outcome) "
        "AND (taskbot_app.rekap_hold.event_id IS NULL "
        "OR taskbot_app.rekap_hold.event_id = EXCLUDED.event_id) "
        "RETURNING 1",
        (
            str(run_id),
            customer_number,
            operator_id,
            None if item is None else str(item[0]),
            None if item is None else item[1],
            event_id,
            outcome,
        ),
    )
    if cursor.fetchone() is None:
        raise ValueError("A concurrent decision already settled this hold")
    if item is not None and item[2] != "done":
        batch_id, position = uuid.UUID(str(item[0])), item[1]
        settled = _SETTLED_ITEM_OUTCOMES.get(outcome)
        cursor.execute(
            "UPDATE taskbot_app.batch_item SET state = 'held', outcome = %s, "
            "attempts = attempts + %s WHERE batch_id = %s AND position = %s",
            (
                UNVERIFIED_OUTCOME if settled is None else settled,
                0 if item[2] == "held" else 1,
                str(batch_id),
                position,
            ),
        )
        refresh_counts(cursor, batch_id)
    return True


def acknowledge_settlement(cursor: Cursor, *, event_id: str) -> bool:
    """Mark a published final decision final and release its batch item; True if changed.

    P1 calls it after W2's resolver. A sold item becomes `done` and its batch may finish;
    the hold row keeps fencing the customer. A not-sold item returns to `pending` for the
    batch's next run, unless the customer's status forbids it (DEC-083): then it is `done`
    too. Replays return False, and so does an event with no batch effect. A hold is never
    acknowledged (`ValueError`).
    """
    cursor.execute(
        "SELECT run_id, customer_number, outcome, acknowledged_at IS NOT NULL "
        "FROM taskbot_app.rekap_hold WHERE event_id = %s FOR UPDATE",
        (str(uuid.UUID(event_id)),),
    )
    hold = cursor.fetchone()
    if hold is None:
        return False
    run_id, customer_number, outcome, acknowledged = hold
    if outcome not in _SETTLED_ITEM_OUTCOMES:
        raise ValueError("A hold is never acknowledged")
    if acknowledged:
        return False
    cursor.execute(
        "UPDATE taskbot_app.rekap_hold SET acknowledged_at = now(), updated_at = now() "
        "WHERE event_id = %s",
        (str(uuid.UUID(event_id)),),
    )
    cursor.execute(
        "SELECT batch_id, position FROM taskbot_app.batch_item "
        "WHERE last_run_id = %s AND customer_number = %s AND state = 'held' "
        "AND outcome = %s FOR UPDATE",
        (str(run_id), customer_number, _SETTLED_ITEM_OUTCOMES[outcome]),
    )
    for item_batch, position in cursor.fetchall():
        _release_settled_item(
            cursor, uuid.UUID(str(item_batch)), position, customer_number, outcome
        )
    return True


def open_holds(cursor: Cursor) -> list[tuple[uuid.UUID, str, str, datetime]]:
    """Open holds: Unverified and not settled, as (run, operator, customer, held-at) rows.

    Read-only, for the needing-action view (Operator API Q25). `created_at` is the hold time.
    A database without migration 007 has no holds.
    """
    cursor.execute("SELECT to_regclass('taskbot_app.rekap_hold') IS NOT NULL")
    (exists,) = cursor.fetchone()
    if not exists:
        return []
    cursor.execute(
        "SELECT run_id, operator_id, customer_number, created_at "
        "FROM taskbot_app.rekap_hold "
        "WHERE outcome = 'unverified_hold' AND acknowledged_at IS NULL "
        "ORDER BY created_at, run_id, customer_number"
    )
    return [
        (uuid.UUID(str(run_id)), operator_id, number, held_at)
        for run_id, operator_id, number, held_at in cursor.fetchall()
    ]
