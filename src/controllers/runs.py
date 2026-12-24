"""Run use cases: queue a run, read it, list it, cancel it, read its report rows.

Queueing stores a row only. The worker (`api_worker.py`) executes the run later through the
existing account runner, so an HTTP request never opens a browser or starts a sale.
"""

from __future__ import annotations

import base64
import hashlib
import json
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from src.controllers.batches import create_batch_in_transaction
from src.controllers.context import ControllerContext
from src.controllers.errors import ConflictError, NotFoundError
from src.controllers.operators import require_operator
from src.database.app_store import (
    batch_store,
    maintenance_lock,
    operator_registry,
    run_store,
    settings_store,
)
from src.database.app_store.connection import Cursor
from src.database.app_store.operator_registry import OperatorRecord
from src.database.app_store.run_store import RunRecord

# The report files' columns (src/reporting/report_files/file_writer.py), API Q6.
REPORT_FIELDS = (
    "run_id",
    "operator_id",
    "operator",
    "nik",
    "nama_pengguna",
    "jenis_pengguna",
    "status",
    "started_at",
    "finished_at",
    "duration_seconds",
    "puzzle_solved",
    "puzzle_attempts",
    "puzzle_retry_count",
    "puzzle_retry_process",
    "url",
    "error",
    "error_label",
    "reason",
)


RunMode = Literal["input", "database_queue"]


@dataclass(frozen=True, slots=True)
class RunAllResult:
    mode: RunMode
    runs: list[RunRecord]
    skipped: list[dict[str, str]]
    created: bool


def _digest(request: Mapping[str, object]) -> bytes:
    return hashlib.sha256(json.dumps(request, sort_keys=True).encode("utf-8")).digest()


def create_run(
    context: ControllerContext,
    operator_id: str,
    *,
    source: str,
    batch_id: uuid.UUID | None,
    max_items: int | None,
    first_processing_day: bool,
    idempotency_key: str,
    area: str | None = None,
    outside_sales: dict[str, int | bool] | None = None,
) -> tuple[RunRecord, bool]:
    request: dict[str, object] = {
        "source": source,
        "batch_id": None if batch_id is None else str(batch_id),
        "max_items": max_items,
        "first_processing_day": first_processing_day,
    }
    if area is not None:
        request["area"] = area
    if outside_sales is not None:
        request["outside_sales"] = outside_sales
    digest = _digest(request)
    with context.transaction() as cursor:
        maintenance_lock.join(cursor)
        database_enabled = (
            source == "database_queue"
            and settings_store.read_settings(
                cursor, for_update=True
            ).database_queue_enabled
        )
        operator = require_operator(cursor, operator_id, for_update=True)
        found = run_store.find_by_key(cursor, operator.operator_id, idempotency_key)
        if found is not None:
            run, stored_digest = found
            _check_replay(digest, stored_digest)
            return run, False
        if source == "database_queue" and not database_enabled:
            raise ConflictError(
                "Database-queue runs are switched off.", code="database_queue_disabled"
            )
        return _queue_run(
            cursor,
            operator,
            source=source,
            batch_id=batch_id,
            max_items=max_items,
            first_processing_day=first_processing_day,
            idempotency_key=idempotency_key,
            digest=digest,
            area=area,
            outside_sales=outside_sales,
        ), True


def _check_replay(digest: bytes, stored_digest: bytes) -> None:
    if digest != stored_digest:
        raise ConflictError(
            "This Idempotency-Key was used with a different request.",
            code="idempotency_key_reused",
        )


def _operator_problem(operator: OperatorRecord) -> str | None:
    if not operator.active:
        return "operator_inactive"
    if not operator.has_credentials:
        return "operator_without_credentials"
    return None


def _queue_run(
    cursor: Cursor,
    operator: OperatorRecord,
    *,
    source: str,
    batch_id: uuid.UUID | None,
    max_items: int | None,
    first_processing_day: bool,
    idempotency_key: str,
    digest: bytes,
    area: str | None,
    outside_sales: dict[str, int | bool] | None,
) -> RunRecord:
    problem = _operator_problem(operator)
    if problem is not None:
        raise ConflictError(
            "The operator must be active with credentials.", code=problem
        )
    if source == "database_queue":
        if batch_id is not None:
            raise ConflictError(
                "A database-queue run takes no batch.", code="batch_not_allowed"
            )
        if area == "outside" and outside_sales is None:
            raise ConflictError(
                "Outside runs require confirmed monthly sales.",
                code="outside_sales_required",
            )
        if area != "outside" and outside_sales is not None:
            raise ConflictError(
                "Confirmed monthly sales are only for outside runs.",
                code="outside_sales_not_allowed",
            )
    elif source == "batch":
        if area is not None or outside_sales is not None:
            raise ConflictError(
                "Batch runs take no area or outside sales.",
                code="field_not_allowed_in_mode",
            )
        _check_batch(cursor, batch_id, operator.operator_id)
    else:
        raise ConflictError(f"Unknown source {source!r}.", code="unknown_source")
    run_id = run_store.insert_run(
        cursor,
        operator_id=operator.operator_id,
        source=source,
        batch_id=batch_id,
        max_items=max_items,
        first_processing_day=first_processing_day,
        idempotency_key=idempotency_key,
        request_digest=digest,
        area=(area or "inside") if source == "database_queue" else None,
        outside_sales=outside_sales,
    )
    inserted = run_store.get_run(cursor, run_id)
    assert inserted is not None  # inserted in this transaction
    return inserted


def create_run_all(
    context: ControllerContext,
    *,
    idempotency_key: str,
    request: Mapping[str, object],
    area: str | None,
    first_processing_day: bool,
    max_items: int | None,
    outside_sales: Mapping[str, dict[str, int | bool]],
    customer_numbers: Mapping[str, str],
    operator_ids: Sequence[str] | None,
    batch_ids: Mapping[str, uuid.UUID] | None = None,
) -> RunAllResult:
    """Queue one run per operator in one transaction, so the worker can claim them together.

    `batch_ids` names one open batch per operator. It works with the database switch on or
    off, like a single batch run, and never falls back to another batch.
    """
    # The prefix is discoverable without today's operator list. Its newline cannot
    # occur in a client HTTP header, reserving the namespace for internal keys.
    prefix = (
        "\nall:"
        + base64.urlsafe_b64encode(
            hashlib.sha256(idempotency_key.encode("utf-8")).digest()
        ).decode("ascii")
        + ":"
    )
    normalized_request = dict(request)
    for field, values in (
        ("customer_numbers", customer_numbers),
        ("outside_sales", outside_sales),
    ):
        if not values:
            normalized_request.pop(field, None)
    digest = _digest(normalized_request)
    with context.transaction() as cursor:
        maintenance_lock.join(cursor)
        settings = settings_store.read_settings(cursor, for_update=True)
        children = run_store.find_run_all_children(cursor, prefix)
        if children:
            runs = [run for run, _ in children]
            previous_mode: RunMode = (
                "input" if runs[0].source == "batch" else "database_queue"
            )
            # Older input runs could store an explicitly empty customer map.
            legacy_digest = (
                _digest({**normalized_request, "customer_numbers": {}})
                if previous_mode == "input" and not customer_numbers
                else digest
            )
            for _, stored_digest in children:
                if stored_digest != legacy_digest:
                    _check_replay(digest, stored_digest)
            return RunAllResult(previous_mode, runs, [], created=False)

        mode: RunMode = (
            "database_queue"
            if settings.database_queue_enabled and batch_ids is None
            else "input"
        )
        disallowed = (
            {"area", "first_processing_day", "outside_sales"}
            if mode == "input"
            else {"customer_numbers"}
            | ({"outside_sales"} if area != "outside" else set())
        )
        shown_mode: str = mode
        if batch_ids is not None:
            # The map already names the operators, each with its only allowed source.
            shown_mode = "batch"
            disallowed |= {"customer_numbers", "operator_ids"}
        invalid_fields = sorted(disallowed.intersection(normalized_request))
        if invalid_fields:
            raise ConflictError(
                f"Fields {', '.join(invalid_fields)} are unavailable in {shown_mode} mode.",
                code="field_not_allowed_in_mode",
                items=[
                    {"field": field, "reason": shown_mode} for field in invalid_fields
                ],
            )
        if customer_numbers:
            batch_store.lock_intake(cursor)
        return _queue_run_all(
            cursor,
            mode=mode,
            prefix=prefix,
            digest=digest,
            area=area,
            first_processing_day=first_processing_day,
            max_items=max_items,
            outside_sales=outside_sales,
            customer_numbers=customer_numbers,
            operator_ids=operator_ids if batch_ids is None else list(batch_ids),
            batch_ids=batch_ids or {},
        )


def _queue_run_all(
    cursor: Cursor,
    *,
    mode: RunMode,
    prefix: str,
    digest: bytes,
    area: str | None,
    first_processing_day: bool,
    max_items: int | None,
    outside_sales: Mapping[str, dict[str, int | bool]],
    customer_numbers: Mapping[str, str],
    operator_ids: Sequence[str] | None,
    batch_ids: Mapping[str, uuid.UUID],
) -> RunAllResult:
    operators = sorted(
        operator_registry.list_operators(cursor), key=lambda item: item.operator_id
    )
    known = {operator.operator_id for operator in operators}
    names = set(customer_numbers) | set(outside_sales)
    selected = known if operator_ids is None else set(operator_ids)
    explicitly_named = names | (set() if operator_ids is None else selected)
    if explicitly_named - known:
        raise _operator_conflict(min(explicitly_named - known), "operator_not_found")
    if names - selected:
        raise _operator_conflict(min(names - selected), "operator_not_selected")

    runs: list[RunRecord] = []
    skipped: list[dict[str, str]] = []
    for candidate in operators:
        operator_id = candidate.operator_id
        if operator_id not in selected:
            continue
        operator = operator_registry.get_operator(cursor, operator_id, for_update=True)
        key = f"{prefix}{operator_id}"
        sales = outside_sales.get(operator_id)
        reason = _run_all_problem(
            cursor, operator, mode=mode, area=area, has_sales=sales is not None
        )
        batch_id = None
        if reason is None and mode == "input" and operator is not None:
            if operator_id in batch_ids:
                batch_id = batch_ids[operator_id]
                reason = _batch_problem(cursor, batch_id, operator_id)
            elif operator_id in customer_numbers:
                batch = create_batch_in_transaction(
                    cursor,
                    operator,
                    customer_numbers[operator_id],
                    idempotency_key=key,
                ).batch
                reason = None if batch.pending_count else "batch_finished"
                batch_id = batch.batch_id
            else:
                batch_id, reason = _open_batch(cursor, operator_id)
        if reason is not None:
            if operator_id in explicitly_named:
                raise _operator_conflict(operator_id, reason)
            skipped.append({"operator_id": operator_id, "reason": reason})
            continue
        assert operator is not None
        runs.append(
            _queue_run(
                cursor,
                operator,
                source="batch" if mode == "input" else "database_queue",
                batch_id=batch_id,
                max_items=max_items,
                first_processing_day=first_processing_day,
                idempotency_key=key,
                digest=digest,
                area=(area or "inside") if mode == "database_queue" else None,
                outside_sales=sales,
            )
        )
    if not runs:
        raise ConflictError(
            "No operator has work that can be queued.",
            code="nothing_to_run",
            items=[
                {"field": item["operator_id"], "reason": item["reason"]}
                for item in skipped
            ],
        )
    return RunAllResult(mode, runs, skipped, created=True)


def _operator_conflict(operator_id: str, reason: str) -> ConflictError:
    return ConflictError(
        f"Operator {operator_id} cannot be queued ({reason}).",
        code=reason,
        items=[{"field": operator_id, "reason": reason}],
    )


def _run_all_problem(
    cursor: Cursor,
    operator: OperatorRecord | None,
    *,
    mode: RunMode,
    area: str | None,
    has_sales: bool,
) -> str | None:
    if operator is None:
        return "operator_not_found"
    problem = _operator_problem(operator)
    if problem is not None:
        return problem
    if run_store.has_open_run(cursor, operator.operator_id):
        return "operator_busy"
    if mode == "database_queue":
        if operator.legacy_table not in {"OPERATOR_1", "OPERATOR_2"}:
            return "unsupported_database_operator"
        if area == "outside" and not has_sales:
            return "outside_sales_required"
    return None


def _open_batch(
    cursor: Cursor, operator_id: str
) -> tuple[uuid.UUID | None, str | None]:
    batches = batch_store.lock_open_batches(cursor, operator_id)
    if len(batches) > 1:
        return None, "batch_ambiguous"
    if not batches or batches[0].pending_count == 0:
        return None, "no_open_batch"
    return batches[0].batch_id, None


_BATCH_PROBLEMS = {
    "batch_not_found": "This operator has no batch with this ID.",
    "batch_finished": "The batch has nothing left to process.",
    "batch_in_use": "A queued or running run already uses this batch.",
}


def _batch_problem(cursor: Cursor, batch_id: uuid.UUID, operator_id: str) -> str | None:
    """Lock the batch and say why this operator cannot run it, or None."""
    batch = batch_store.get_batch(cursor, batch_id, for_update=True)
    if batch is None or batch.operator_id != operator_id:
        return "batch_not_found"
    if batch.status != "open" or batch.pending_count == 0:
        return "batch_finished"
    if batch_store.has_active_run(cursor, batch_id):
        return "batch_in_use"
    return None


def _check_batch(cursor: Cursor, batch_id: uuid.UUID | None, operator_id: str) -> None:
    if batch_id is None:
        raise ConflictError("A batch run needs batch_id.", code="batch_required")
    problem = _batch_problem(cursor, batch_id, operator_id)
    if problem is not None:
        error = NotFoundError if problem == "batch_not_found" else ConflictError
        raise error(_BATCH_PROBLEMS[problem], code=problem)


def get_run(context: ControllerContext, run_id: uuid.UUID) -> RunRecord:
    with context.transaction() as cursor:
        run = run_store.get_run(cursor, run_id)
    if run is None:
        raise NotFoundError("No run has this ID.", code="run_not_found")
    return run


def list_runs(
    context: ControllerContext,
    *,
    operator_id: str | None,
    status: str | None,
    limit: int,
    offset: int,
) -> list[RunRecord]:
    with context.transaction() as cursor:
        return run_store.list_runs(
            cursor, operator_id=operator_id, status=status, limit=limit, offset=offset
        )


def cancel_run(context: ControllerContext, run_id: uuid.UUID) -> RunRecord:
    with context.transaction() as cursor:
        run = run_store.get_run(cursor, run_id, for_update=True)
        if run is None:
            raise NotFoundError("No run has this ID.", code="run_not_found")
        if not run_store.cancel_queued(cursor, run_id):
            raise ConflictError(
                "Only a queued run can be cancelled; a running run is never stopped mid-sale.",
                code="run_not_queued",
            )
        cancelled = run_store.get_run(cursor, run_id)
        assert cancelled is not None
        return cancelled


def run_items(context: ControllerContext, run_id: uuid.UUID) -> list[dict[str, Any]]:
    """The run's `items.jsonl` rows: the report folder's fields and masking (API Q6)."""
    run = get_run(context, run_id)
    if run.report_run_id is None:
        raise ConflictError("The run has not started yet.", code="run_not_started")
    path = items_path(context.reports_root, run.report_run_id, run.operator_id)
    if not path.is_file():
        return []
    rows: list[dict[str, Any]] = []
    with path.open("rb") as handle:
        for line in handle:
            if not line.strip():
                continue
            try:
                record = json.loads(line.decode("utf-8"))
            except UnicodeDecodeError, json.JSONDecodeError:
                continue  # a line cut off by a crash; the report keeps the rest
            if isinstance(record, dict):
                rows.append({field: record.get(field) for field in REPORT_FIELDS})
    return rows


def items_path(reports_root: Path, report_run_id: str, operator_id: str) -> Path:
    year, month, day = report_run_id[:4], report_run_id[4:6], report_run_id[6:8]
    return (
        reports_root / year / month / day / report_run_id / "operators" / operator_id
    ) / "items.jsonl"
