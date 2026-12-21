"""Owner approval, plans and status for the worker's cross-table deduplication."""

import hashlib
import json
import secrets
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict
from typing import Any

import psycopg2

from src.controllers.batches import display_customer_number
from src.controllers.context import ControllerContext
from src.controllers.errors import (
    ConflictError,
    InvalidInputError,
    NotFoundError,
    UnavailableError,
)
from src.database.app_store import (
    dedupe_store,
    maintenance_lock,
    operator_registry,
    settings_store,
)
from src.database.app_store.connection import Cursor
from src.database.customer_selection_preview import PreviewAccessError, preview_snapshot
from src.database.deduplication_journals import JournalRefusal, pending_numbers
from src.database.deduplication_rows import (
    RULE_VERSION,
    TABLE_NAMES,
    Allocation,
    Pair,
    read_allocation,
    read_pairs,
    snapshot_id,
)
from src.database.operator_customer_views import PreviewDatabase
from src.database.quota_delivery.quota_journal import recovery_directory

_RELOAD_PREVIEW = "The preview changed or the API restarted. Load the deduplication preview again from the first page."


def _digest(value: object) -> bytes:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).digest()


def _check_replay(expected: bytes, recorded: bytes) -> None:
    if expected != recorded:
        raise ConflictError(
            "This key was used for another request.", code="idempotency_key_reused"
        )


def _require_installed(cursor: Cursor) -> None:
    if not dedupe_store.is_installed(cursor):
        raise UnavailableError(
            "Apply deduplication migration 006.", code="dedupe_unavailable"
        )


@contextmanager
def _transaction(context: ControllerContext) -> Iterator[Cursor]:
    try:
        with context.transaction() as cursor:
            yield cursor
    except psycopg2.Error as exc:
        raise UnavailableError(
            "The deduplication ledger is unavailable. Check migration 006 and its grants.",
            code="dedupe_unavailable",
        ) from exc


def _require_preview(context: ControllerContext) -> PreviewDatabase:
    if context.preview_database is None:
        raise UnavailableError(
            "The read-only preview login is unavailable.", code="preview_unavailable"
        )
    return context.preview_database


@contextmanager
def _preview(database: PreviewDatabase) -> Iterator[Cursor]:
    try:
        with preview_snapshot(
            host=database.host,
            port=database.port,
            database=database.name,
            user=database.user,
            statement_timeout_ms=5000,
        ) as (cursor, _):
            yield cursor
    except (PreviewAccessError, psycopg2.Error, OSError) as exc:
        raise UnavailableError(
            "The read-only preview login is unavailable.", code="preview_unavailable"
        ) from exc


def registry_ids(cursor: Cursor) -> dict[str, str]:
    return {
        record.legacy_table: record.operator_id
        for record in operator_registry.list_operators(cursor)
        if record.legacy_table in TABLE_NAMES
    }


def _destination(
    database: PreviewDatabase, operators: dict[str, str]
) -> dict[str, Any]:
    return {
        "host": database.host.casefold(),
        "port": database.port,
        "database": database.name,
        "operators": operators,
    }


def _snapshot(
    database: PreviewDatabase,
    operators: dict[str, str],
) -> tuple[str, list[Pair], Allocation, set[int] | None]:
    try:
        pending: set[int] | None = pending_numbers(recovery_directory())
    except JournalRefusal, KeyError:
        pending = None
    with _preview(database) as cursor:
        pairs = read_pairs(cursor)
        allocation = read_allocation(cursor)
    digest = _digest(
        [snapshot_id(pairs, pending, allocation), _destination(database, operators)]
    )
    return digest.hex(), pairs, allocation, pending


def _display_pair(pair: Pair, pending: set[int] | None, mask: bool) -> dict[str, Any]:
    number = str(pair.number)
    reason = pair.held_reason(pending)
    return {
        "pair_id": pair.pair_id,
        "nik": "****"
        if mask and (len(number) != 16 or not number.isdigit())
        else display_customer_number(number, mask=mask),
        "area": pair.area,
        "keep_table": None if pair.keep_slot is None else TABLE_NAMES[pair.keep_slot],
        "held_reason": reason,
        "safe": reason is None,
        "operator_1": asdict(pair.first),
        "operator_2": asdict(pair.second),
    }


def preview_pairs(
    context: ControllerContext, limit: int, offset: int, snapshot: str | None
) -> dict[str, Any]:
    database = _require_preview(context)
    with _transaction(context) as cursor:
        operators = registry_ids(cursor)
        mask = settings_store.read_settings(cursor).mask_nik
    digest, pairs, allocation, pending = _snapshot(database, operators)
    if snapshot is not None and snapshot != digest:
        raise ConflictError(_RELOAD_PREVIEW, code="preview_changed")
    return {
        "snapshot_id": digest,
        "allocation": allocation,
        "total": len(pairs),
        "limit": limit,
        "offset": offset,
        "rows": [
            _display_pair(pair, pending, mask)
            for pair in pairs[offset : offset + limit]
        ],
    }


def _plan_response(plan: dedupe_store.Plan) -> dict[str, Any]:
    return {
        "plan_id": plan.plan_id,
        "created_at": plan.created_at,
        "expires_at": plan.expires_at,
        "selected_count": plan.summary["selected_count"],
        "allocation_before": plan.summary["allocation_before"],
        "allocation_after": plan.summary["allocation_after"],
    }


def create_plan(
    context: ControllerContext,
    snapshot: str,
    pair_ids: list[str],
    idempotency_key: str,
) -> tuple[dict[str, Any], bool]:
    if not 1 <= len(pair_ids) <= 100 or len(set(pair_ids)) != len(pair_ids):
        raise InvalidInputError(
            "Select one to 100 distinct approved pairs.", code="invalid_pair_selection"
        )
    key = _digest(idempotency_key)
    digest = _digest([snapshot, sorted(pair_ids)])
    with _transaction(context) as cursor:
        _require_installed(cursor)
        operators = registry_ids(cursor)
        if replay := dedupe_store.plan_replay(cursor, key):
            _check_replay(digest, replay[1])
            return _plan_response(replay[0]), False
    database = _require_preview(context)
    if set(operators) != set(TABLE_NAMES):
        raise ConflictError(
            "Both operator tables need registry entries.",
            code="operator_registry_incomplete",
        )
    current, pairs, allocation, pending = _snapshot(database, operators)
    if snapshot != current:
        raise ConflictError(
            _RELOAD_PREVIEW,
            code="preview_changed",
        )
    by_id = {pair.pair_id: pair for pair in pairs}
    selected_ids = set(pair_ids)
    fingerprint_key = secrets.token_bytes(32)
    selected = []
    planned = {area: counts.copy() for area, counts in allocation.items()}
    for pair_id in sorted(pair_ids):
        pair = by_id.get(pair_id)
        if (
            pair is None
            or pair.held_reason(pending) is not None
            or pair.keep_slot is None
        ):
            raise ConflictError(
                "Select only safe pairs in this preview.", code="pair_held_or_missing"
            )
        remove = 1 - pair.keep_slot
        planned[pair.area][remove] -= 1
        selected.append(
            {
                "pair_id": pair_id,
                "number": pair.number,
                "fingerprint": pair.keyed_signature(fingerprint_key),
                "remove_slot": remove,
                "keeper_fingerprint": pair.first.fingerprint
                if pair.keep_slot == 0
                else pair.second.fingerprint,
                "approved": True,
                "source_operator": operators[TABLE_NAMES[remove]],
                "keeping_operator": operators[TABLE_NAMES[pair.keep_slot]],
            }
        )
    with _transaction(context) as cursor:
        cursor.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
        maintenance_lock.join(cursor)
        maintenance_lock.lock_ledger(cursor)
        if replay := dedupe_store.plan_replay(cursor, key):
            _check_replay(digest, replay[1])
            return _plan_response(replay[0]), False
        if registry_ids(cursor) != operators:
            raise ConflictError(
                "The operator registry changed. Refresh the preview.",
                code="operator_registry_changed",
            )
        plan = dedupe_store.insert_plan(
            cursor,
            key=key,
            digest=digest,
            destination=_destination(database, operators),
            rule_version=RULE_VERSION,
            baseline={
                "key": fingerprint_key.hex(),
                "unselected": [
                    pair.keyed_signature(fingerprint_key)
                    for pair_id, pair in by_id.items()
                    if pair_id not in selected_ids
                ],
            },
            selected=selected,
            summary={
                "selected_count": len(selected),
                "allocation_before": allocation,
                "allocation_after": planned,
            },
        )
    return _plan_response(plan), True


def confirm_plan(
    context: ControllerContext,
    plan_id: uuid.UUID,
    idempotency_key: str,
) -> tuple[dedupe_store.Job, bool]:
    key = _digest(idempotency_key)
    digest = _digest([str(plan_id), True])
    with _transaction(context) as cursor:
        cursor.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
        _require_installed(cursor)
        maintenance_lock.join(cursor)
        maintenance_lock.lock_ledger(cursor)
        if replay := dedupe_store.job_replay(cursor, key):
            _check_replay(digest, replay[1])
            return replay[0], False
        plan = dedupe_store.get_plan(cursor, plan_id)
        if plan is None:
            raise NotFoundError(
                "No deduplication plan has this ID.", code="dedupe_plan_not_found"
            )
        if dedupe_store.job_for_plan(cursor, plan_id) is not None:
            raise ConflictError("The plan was already used.", code="dedupe_plan_used")
        if plan.expired or plan.selected is None:
            raise ConflictError(
                "The plan expired. Refresh the preview.", code="dedupe_plan_expired"
            )
        if dedupe_store.has_active_runs(cursor):
            raise ConflictError(
                "Wait for queued and running jobs to finish.", code="dedupe_active_runs"
            )
        if dedupe_store.has_affected_batch_items(
            cursor, [item["number"] for item in plan.selected]
        ):
            raise ConflictError(
                "An affected customer still has a pending batch item.",
                code="dedupe_pending_batch",
            )
        return dedupe_store.queue_job(cursor, plan_id, key, digest), True


def cancel_job(context: ControllerContext, job_id: uuid.UUID) -> dedupe_store.Job:
    with _transaction(context) as cursor:
        _require_installed(cursor)
        maintenance_lock.join(cursor)
        maintenance_lock.lock_ledger(cursor)
        cancelled = dedupe_store.cancel_job(cursor, job_id)
        job = dedupe_store.get_job(cursor, job_id)
        if job is None:
            raise NotFoundError(
                "No deduplication job has this ID.", code="dedupe_job_not_found"
            )
        if not cancelled and job.status != "cancelled":
            raise ConflictError(
                "Only a queued deduplication job can be cancelled.",
                code="dedupe_job_not_queued",
            )
        return job


def job_status(context: ControllerContext, job_id: uuid.UUID) -> dict[str, Any]:
    with _transaction(context) as cursor:
        _require_installed(cursor)
        job = dedupe_store.get_job(cursor, job_id)
        if job is None:
            raise NotFoundError(
                "No deduplication job has this ID.", code="dedupe_job_not_found"
            )
        plan = (
            dedupe_store.get_plan(cursor, job.plan_id)
            if job.status == "succeeded"
            else None
        )
        selected = plan.selected if plan is not None else None
        mask = selected is not None and settings_store.read_settings(cursor).mask_nik
    result = asdict(job)
    result["reappeared_pairs"] = None
    if selected is not None:
        try:
            with _preview(_require_preview(context)) as cursor:
                pairs = read_pairs(cursor, [item["number"] for item in selected])
        except UnavailableError:
            return result
        result["reappeared_pairs"] = [
            {
                "pair_id": pair.pair_id,
                "nik": _display_pair(pair, None, mask)["nik"],
                "area": pair.area,
            }
            for pair in pairs
        ]
    return result
