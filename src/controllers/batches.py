"""Customer batch use cases: intake of a comma-separated list, reading and deleting.

Intake follows API Q5: the list is split like `NIK_n` but without trimming; only entries of
exactly 16 ASCII digits, not repeated, not queued elsewhere and not yet in any operator
table wait for processing. Everything else is skipped with a reason, and the response
counts both. Repeating a request with the same `Idempotency-Key` and the same list returns
the first batch.
"""

from __future__ import annotations

import hashlib
import re
import uuid
from dataclasses import dataclass

from src.controllers.context import ControllerContext
from src.controllers.errors import ConflictError, InvalidInputError, NotFoundError
from src.controllers.operators import require_operator
from src.database.app_store import batch_store, maintenance_lock, settings_store
from src.database.app_store.batch_store import BatchEntry, BatchItem, BatchRecord
from src.database.app_store.connection import Cursor
from src.database.app_store.operator_registry import OperatorRecord
from src.shared.rekap_settlement_projection import settlement_enabled

_NUMBER_DISPLAY = re.compile(r"([0-9]{6})[0-9]{4}([0-9]{6})")


@dataclass(frozen=True, slots=True)
class BatchCreated:
    batch: BatchRecord
    created: bool


def create_batch(
    context: ControllerContext,
    operator_id: str,
    customer_numbers: str,
    *,
    idempotency_key: str,
) -> BatchCreated:
    if customer_numbers == "":
        raise InvalidInputError("The list is empty.", code="empty_list")
    with context.transaction() as cursor:
        maintenance_lock.join(cursor)
        batch_store.lock_intake(cursor)
        operator = require_operator(cursor, operator_id)
        return create_batch_in_transaction(
            cursor, operator, customer_numbers, idempotency_key=idempotency_key
        )


def create_batch_in_transaction(
    cursor: Cursor,
    operator: OperatorRecord,
    customer_numbers: str,
    *,
    idempotency_key: str,
) -> BatchCreated:
    """Apply the existing intake rules while the caller holds the intake lock."""
    if customer_numbers == "":
        raise InvalidInputError("The list is empty.", code="empty_list")
    digest = hashlib.sha256(customer_numbers.encode("utf-8")).digest()
    found = batch_store.find_by_key(cursor, operator.operator_id, idempotency_key)
    if found is not None:
        batch, stored_digest = found
        if stored_digest != digest:
            raise ConflictError(
                "This Idempotency-Key was used with a different list.",
                code="idempotency_key_reused",
            )
        return BatchCreated(batch, created=False)
    if not operator.active:
        raise ConflictError("The operator is inactive.", code="operator_inactive")
    limit = settings_store.read_settings(cursor).max_batch_size
    entries = batch_store.classify_entries(customer_numbers)
    if len(entries) > limit:
        raise InvalidInputError(
            f"The list has more than {limit} entries.", code="too_many_entries"
        )
    candidates = [
        entry.customer_number
        for entry in entries
        if entry.skip_reason is None and entry.customer_number is not None
    ]
    tables = batch_store.operator_tables(cursor)
    in_database = batch_store.existing_in_operator_tables(cursor, tables, candidates)
    queued = batch_store.queued_elsewhere(cursor, candidates)
    held: set[str] = set()
    if settlement_enabled():
        batch_store.require_settlement_schema(cursor)
        # A blocked status needs an operator row, and `in_database` has every such row.
        held = batch_store.held_customer_numbers(cursor, candidates, read_status=False)
    classified = [
        _with_database_checks(entry, in_database, queued, held) for entry in entries
    ]
    batch_id = batch_store.insert_batch(
        cursor,
        operator_id=operator.operator_id,
        idempotency_key=idempotency_key,
        request_digest=digest,
        entries=classified,
    )
    inserted = batch_store.get_batch(cursor, batch_id)
    assert inserted is not None  # inserted in this transaction
    if inserted.pending_count == 0:
        batch_store.finish_if_done(cursor, batch_id)
        inserted = batch_store.get_batch(cursor, batch_id)
        assert inserted is not None
    return BatchCreated(inserted, created=True)


def get_batch(context: ControllerContext, batch_id: uuid.UUID) -> BatchRecord:
    with context.transaction() as cursor:
        batch = batch_store.get_batch(cursor, batch_id)
    if batch is None:
        raise NotFoundError("No batch has this ID.", code="batch_not_found")
    return batch


def list_batches(
    context: ControllerContext,
    *,
    operator_id: str | None,
    status: str | None,
    limit: int,
    offset: int,
) -> list[BatchRecord]:
    with context.transaction() as cursor:
        return batch_store.list_batches(
            cursor, operator_id=operator_id, status=status, limit=limit, offset=offset
        )


def list_items(
    context: ControllerContext,
    batch_id: uuid.UUID,
    *,
    state: str | None,
    skip_reason: str | None,
    limit: int,
    offset: int,
) -> list[BatchItem]:
    """Items in position order, with numbers shown the way the report files show them."""
    with context.transaction() as cursor:
        if batch_store.get_batch(cursor, batch_id) is None:
            raise NotFoundError("No batch has this ID.", code="batch_not_found")
        mask = settings_store.read_settings(cursor).mask_nik
        items = batch_store.list_items(
            cursor,
            batch_id,
            state=state,
            skip_reason=skip_reason,
            limit=limit,
            offset=offset,
        )
    return [
        BatchItem(
            item.position,
            display_customer_number(item.customer_number, mask=mask),
            item.state,
            item.skip_reason,
            item.outcome,
            item.attempts,
        )
        for item in items
    ]


def delete_batch(context: ControllerContext, batch_id: uuid.UUID) -> None:
    with context.transaction() as cursor:
        if batch_store.get_batch(cursor, batch_id, for_update=True) is None:
            raise NotFoundError("No batch has this ID.", code="batch_not_found")
        if batch_store.has_active_run(cursor, batch_id):
            raise ConflictError(
                "A queued or running run uses this batch.", code="batch_in_use"
            )
        if batch_store.has_held_item(cursor, batch_id):
            raise ConflictError(
                "The batch has an unsettled sale. Run recover_quota list for the batch operator before deleting it.",
                code="batch_has_held_sale",
            )
        if batch_store.has_held_items(
            cursor, batch_id, settlement=settlement_enabled()
        ):
            raise ConflictError(
                "The batch holds a customer whose Rekap settlement is not finished.",
                code="batch_held",
            )
        batch_store.delete_batch(cursor, batch_id)


def display_customer_number(value: str | None, *, mask: bool) -> str | None:
    """The report files' rule (`display_nik`): keep 6 + 6 digits, hide the middle four."""
    if value is None or not mask:
        return value
    return _NUMBER_DISPLAY.sub(r"\1****\2", value)


def _with_database_checks(
    entry: BatchEntry, in_database: set[str], queued: set[str], held: set[str]
) -> BatchEntry:
    if entry.skip_reason is not None or entry.customer_number is None:
        return entry
    if entry.customer_number in held:
        return BatchEntry(entry.position, entry.customer_number, "rekap_hold")
    if entry.customer_number in in_database:
        return BatchEntry(entry.position, entry.customer_number, "already_in_database")
    if entry.customer_number in queued:
        return BatchEntry(entry.position, entry.customer_number, "already_queued")
    return entry
