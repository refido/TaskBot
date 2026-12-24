"""The `/v1` routes. Each one checks the token, calls one controller and shapes the reply."""

from __future__ import annotations

import dataclasses
import hashlib
import uuid
from datetime import date, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Body, Depends, Header, Path, Query, Request, Response
from pydantic import BaseModel, BeforeValidator

from src.api.http.auth import require_token
from src.api.http.errors import ERROR_RESPONSES
from src.api.http.models import (
    BatchCreate,
    BatchItemOut,
    BatchOut,
    CredentialsIn,
    CustomerSearchIn,
    CustomerSearchOut,
    CustomerStatusCountsOut,
    DailyCustomerListOut,
    DedupeConfirmIn,
    DedupeJobOut,
    DedupePlanIn,
    DedupePlanOut,
    DedupePreviewOut,
    ErrorResponse,
    Health,
    OperatorCreate,
    OperatorDeleted,
    OperatorOut,
    OperatorPatch,
    QueuePreviewOut,
    RekapHoldsOut,
    RekapSettlementOut,
    RunAllCreate,
    RunAllOut,
    RunCreate,
    RunDiagnosisOut,
    RunEvidenceOut,
    RunItemOut,
    RunOut,
    RunSummaryOut,
    RunSummaryWithReview,
    RunTotalsOut,
    SettingsChange,
    SettingsOut,
    SettingsPatch,
    SettingWarning,
    SummaryCustomersOut,
    WorkerStatusOut,
    parse_wib_day,
)
from src.api.run_diagnosis import diagnose
from src.api.run_evidence import run_evidence
from src.api.run_settlement_items import project_items
from src.api.run_summary import (
    load_projected_summary,
    run_settlement,
    summary_customer_page,
)
from src.api.run_totals import (
    RunNotFoundError,
    RunNotReadableError,
    read_run_totals,
)
from src.controllers import (
    ConflictError,
    ControllerContext,
    NotFoundError,
    customer_views,
    recovery_review,
)
from src.controllers import batches as batch_cases
from src.controllers import deduplication as dedupe_cases
from src.controllers import operators as operator_cases
from src.controllers import rekap_holds as hold_cases
from src.controllers import runs as run_cases
from src.controllers import settings as setting_cases
from src.controllers import worker_status as worker_cases
from src.controllers.rekap_holds import WIB
from src.database.operator_customer_views import (
    DAILY_LIMIT,
    QUEUE_LIMIT,
    CustomerSearch,
)
from src.shared.rekap_settlement_projection import corrections_visible
from src.shared.report_snapshot import SnapshotTooLargeError

ACTS_ON_REAL_SHOP = (
    "**Warning: Execute acts on the configured shop and database.** "
    "Use Try it out only against the local dummy shop."
)


def get_context(request: Request) -> ControllerContext:
    context: ControllerContext | None = request.app.state.context
    if context is None:
        context = request.app.state.context_factory()
        request.app.state.context = context
    return context


Context = Annotated[ControllerContext, Depends(get_context)]
IdempotencyKey = Annotated[
    str,
    Header(
        alias="Idempotency-Key",
        min_length=8,
        max_length=128,
        description=(
            "A name you choose for this request, 8-128 characters, for example "
            "`2026-12-01-run-1` (date + run number of the day). Use a new key for new "
            "work; the same key with the same body returns the first result instead of "
            "queuing again."
        ),
        examples=["2026-12-01-operator_01-a"],
    ),
]
OperatorPath = Annotated[str, Path(pattern=r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")]
Limit = Annotated[int, Query(ge=1, le=1000)]
Offset = Annotated[int, Query(ge=0)]


DailyDay = Annotated[
    date | None,
    BeforeValidator(parse_wib_day),
    Query(description="WIB date (YYYY-MM-DD). Defaults to today in Asia/Jakarta."),
]

Responses = dict[int | str, dict[str, Any]]
NOT_FOUND: Responses = {
    404: {"model": ErrorResponse, "description": "Unknown resource."}
}
CONFLICT: Responses = {
    409: {"model": ErrorResponse, "description": "Wrong state or a reused key."}
}
CUSTOMER_VIEW_ERRORS: Responses = {
    **NOT_FOUND,
    422: {
        "model": ErrorResponse,
        "description": (
            "Invalid query parameters or `unsupported_operator_table` "
            "for operators outside OPERATOR_1 and OPERATOR_2."
        ),
    },
    503: {
        "model": ErrorResponse,
        "description": "The read-only preview login or database is unavailable.",
    },
}

health_router = APIRouter(prefix="/v1", tags=["health"])
router = APIRouter(
    prefix="/v1", dependencies=[Depends(require_token)], responses=ERROR_RESPONSES
)
customer_counts_router = APIRouter(
    prefix="/v1",
    dependencies=[Depends(require_token)],
    responses={401: ERROR_RESPONSES[401]},
)


@health_router.get(
    "/health",
    response_model=Health,
    summary="Liveness and database reachability",
    responses={
        503: {"model": ErrorResponse, "description": "The database is unavailable."}
    },
)
def health(context: Context) -> Health:
    with context.transaction() as cursor:
        cursor.execute("SELECT 1")
        cursor.fetchone()
    return Health(status="ok")


# --- Settings ----------------------------------------------------------------------------


@router.get(
    "/settings", response_model=SettingsOut, tags=["settings"], summary="Read settings"
)
def read_settings(context: Context, response: Response) -> SettingsOut:
    current = setting_cases.get_settings(context)
    response.headers["ETag"] = f'"{current.version}"'
    return SettingsOut.model_validate(current, from_attributes=True)


@router.patch(
    "/settings",
    response_model=SettingsOut,
    tags=["settings"],
    summary="Change settings",
    description=ACTS_ON_REAL_SHOP
    + "\n\nSend the `version` you read in `If-Match`. A stale version returns 412."
    "\n\nRead `warnings` in the answer: it names each invalid wait time that was saved as "
    "its default.",
    responses={
        409: {
            "model": ErrorResponse,
            "description": "The change holds a wait time and migration 013 is not "
            "installed. Nothing was saved.",
        },
        412: {"model": ErrorResponse, "description": "The settings changed meanwhile."},
    },
)
def change_settings(
    context: Context,
    body: SettingsPatch,
    response: Response,
    if_match: Annotated[str, Header(alias="If-Match", pattern=r'^"?[0-9]{1,9}"?$')],
) -> SettingsOut:
    changes, warnings = setting_cases.with_default_waits(
        body.model_dump(exclude_unset=True)
    )
    updated = setting_cases.update_settings(
        context, changes, expected_version=int(if_match.strip('"'))
    )
    response.headers["ETag"] = f'"{updated.version}"'
    answer = SettingsOut.model_validate(updated, from_attributes=True)
    answer.warnings = [
        SettingWarning(
            field=warning.wait.field,
            reason=warning.reason,
            used_seconds=warning.wait.default_seconds,
        )
        for warning in warnings
    ]
    return answer


@router.get(
    "/settings/history",
    response_model=list[SettingsChange],
    tags=["settings"],
    summary="Recent settings changes",
)
def settings_history(context: Context, limit: Limit = 50) -> list[SettingsChange]:
    rows = setting_cases.settings_history(context, limit=limit)
    return [SettingsChange.model_validate(row) for row in rows]


# --- Operators ---------------------------------------------------------------------------


@router.get(
    "/operators",
    response_model=list[OperatorOut],
    tags=["operators"],
    summary="List operators",
)
def list_operators(context: Context) -> list[OperatorOut]:
    return [
        OperatorOut.model_validate(record, from_attributes=True)
        for record in operator_cases.list_operators(context)
    ]


@router.post(
    "/operators",
    response_model=OperatorOut,
    status_code=201,
    tags=["operators"],
    summary="Create an operator",
    description="Email and PIN are optional here and can be set later; they are stored "
    "encrypted and never returned.",
    responses=CONFLICT,
)
def create_operator(context: Context, body: OperatorCreate) -> OperatorOut:
    record = operator_cases.create_operator(
        context,
        operator_id=body.operator_id,
        display_name=body.display_name,
        legacy_table=body.legacy_table,
        active=body.active,
        email=None if body.email is None else body.email.get_secret_value(),
        pin=None if body.pin is None else body.pin.get_secret_value(),
    )
    return OperatorOut.model_validate(record, from_attributes=True)


@router.get(
    "/operators/{operator_id}",
    response_model=OperatorOut,
    tags=["operators"],
    summary="Read an operator",
    responses=NOT_FOUND,
)
def read_operator(context: Context, operator_id: OperatorPath) -> OperatorOut:
    record = operator_cases.get_operator(context, operator_id)
    return OperatorOut.model_validate(record, from_attributes=True)


@router.patch(
    "/operators/{operator_id}",
    response_model=OperatorOut,
    tags=["operators"],
    summary="Change an operator",
    description="The operator table cannot change once the operator has batches or runs.",
    responses={**NOT_FOUND, **CONFLICT},
)
def change_operator(
    context: Context, operator_id: OperatorPath, body: OperatorPatch
) -> OperatorOut:
    record = operator_cases.update_operator(
        context,
        operator_id,
        display_name=body.display_name,
        legacy_table=body.legacy_table,
        active=body.active,
    )
    return OperatorOut.model_validate(record, from_attributes=True)


@router.delete(
    "/operators/{operator_id}",
    response_model=OperatorDeleted,
    tags=["operators"],
    summary="Delete or deactivate an operator",
    responses=NOT_FOUND,
)
def delete_operator(context: Context, operator_id: OperatorPath) -> OperatorDeleted:
    result = operator_cases.delete_operator(context, operator_id)
    return OperatorDeleted(operator_id=operator_id, result=result)  # type: ignore[arg-type]  # the controller returns one of the two literals


@router.put(
    "/operators/{operator_id}/credentials",
    status_code=204,
    tags=["operators"],
    summary="Set the operator's email and PIN (write-only)",
    description=ACTS_ON_REAL_SHOP,
    responses={
        **NOT_FOUND,
        503: {"model": ErrorResponse, "description": "No secret key."},
    },
)
def set_credentials(
    context: Context, operator_id: OperatorPath, body: CredentialsIn
) -> Response:
    operator_cases.set_credentials(
        context,
        operator_id,
        email=body.email.get_secret_value(),
        pin=body.pin.get_secret_value(),
    )
    return Response(status_code=204)


@router.get(
    "/operators/{operator_id}/queue-preview",
    response_model=QueuePreviewOut,
    tags=["operators"],
    summary="Preview the inside-area customer queue",
    description="Shows eligible customers in database queue order, followed by rows held for review. Read-only.",
    responses=CUSTOMER_VIEW_ERRORS,
)
def operator_queue_preview(
    context: Context,
    operator_id: OperatorPath,
    response: Response,
    limit: Annotated[
        int, Query(ge=1, le=QUEUE_LIMIT, description="Maximum rows to return.")
    ] = QUEUE_LIMIT,
    first_processing_day: Annotated[
        bool, Query(description="Use the same value as the planned database-queue run.")
    ] = False,
) -> QueuePreviewOut:
    result = customer_views.queue_preview(
        context, operator_id, first_processing_day=first_processing_day, limit=limit
    )
    response.headers["Cache-Control"] = "no-store"
    return QueuePreviewOut.model_validate(result, from_attributes=True)


@router.get(
    "/operators/{operator_id}/daily",
    response_model=DailyCustomerListOut,
    tags=["operators"],
    summary="List inside-area records updated on a WIB day",
    description="Reads the current operator table using a WIB midnight-to-midnight window.",
    responses=CUSTOMER_VIEW_ERRORS,
)
def operator_daily_list(
    context: Context,
    operator_id: OperatorPath,
    response: Response,
    day: DailyDay = None,
    limit: Annotated[
        int, Query(ge=1, le=DAILY_LIMIT, description="Maximum rows per page.")
    ] = 100,
    offset: Annotated[
        int,
        Query(
            ge=0,
            le=2**63 - 1,
            description="Rows to skip in timestamp and customer number order.",
        ),
    ] = 0,
) -> DailyCustomerListOut:
    result = customer_views.daily_list(
        context, operator_id, day=day, limit=limit, offset=offset
    )
    response.headers["Cache-Control"] = "no-store"
    return DailyCustomerListOut.model_validate(result, from_attributes=True)


# --- Customer search ---------------------------------------------------------------------


@router.post(
    "/customers/search",
    response_model=CustomerSearchOut,
    tags=["customers"],
    summary="Search current customer records",
    description=(
        "Read-only. Put customer numbers in the JSON body. Filters across fields combine "
        "with AND. The search returns the matching total before paging and identifies the "
        "source table of every row. Use the same preview login as the daily list."
    ),
    responses=CUSTOMER_VIEW_ERRORS,
)
def search_customers(
    context: Context,
    response: Response,
    body: Annotated[
        CustomerSearchIn,
        Body(
            openapi_examples={
                "recent": {
                    "summary": "Updates since a WIB day",
                    "value": {
                        "operator_ids": ["operator_01"],
                        "updated_from": "2026-12-01",
                    },
                },
                "outside": {
                    "summary": "Outside Lowokwaru with the saved filters",
                    "value": {"area": "outside", "limit": 25},
                },
                "lookup": {
                    "summary": "Look up a synthetic number in both tables",
                    "value": {"customer_numbers": ["0000000000000001"]},
                },
            }
        ),
    ],
) -> CustomerSearchOut:
    filters = CustomerSearch(
        area=body.area,
        statuses=body.statuses,
        exclude_statuses=body.exclude_statuses,
        status_codes=body.status_codes,
        quota_min=body.quota_min,
        quota_max=body.quota_max,
        max_quota_min=body.max_quota_min,
        max_quota_max=body.max_quota_max,
        updated_from=body.updated_from,
        updated_to=body.updated_to,
        customer_numbers=(
            None
            if body.customer_numbers is None
            else [int(nik) for nik in body.customer_numbers]
        ),
        sort=body.sort,
        limit=body.limit,
        offset=body.offset,
    )
    result = customer_views.search_customers(context, body.operator_ids, filters)
    response.headers["Cache-Control"] = "no-store"
    return CustomerSearchOut.model_validate(result, from_attributes=True)


@customer_counts_router.get(
    "/customers/status-counts",
    response_model=CustomerStatusCountsOut,
    tags=["customers"],
    summary="Count current rows and statuses across operator tables",
    description="Read-only totals and grouped counts for OPERATOR_1 and OPERATOR_2 in one snapshot.",
    responses={503: CUSTOMER_VIEW_ERRORS[503]},
)
def customer_status_counts(
    context: Context, response: Response
) -> CustomerStatusCountsOut:
    result = customer_views.status_counts(context)
    response.headers["Cache-Control"] = "no-store"
    return CustomerStatusCountsOut.model_validate(result, from_attributes=True)


# --- Deduplication ----------------------------------------------------------------------


@router.get(
    "/deduplication/preview",
    response_model=DedupePreviewOut,
    tags=["deduplication"],
    summary="Preview duplicate customers across both operator tables",
    description="Read-only. Check the snapshot ID across pages and refresh if the snapshot changes.",
    responses=CONFLICT,
)
def preview_deduplication(
    context: Context,
    response: Response,
    limit: Annotated[
        int, Query(ge=1, le=100, description="Maximum pairs per page.")
    ] = 100,
    offset: Annotated[
        int, Query(ge=0, le=2**63 - 1, description="Matching pairs to skip.")
    ] = 0,
    snapshot_id: Annotated[
        str | None,
        Query(
            pattern=r"^[0-9a-f]{64}$", description="Snapshot ID from the first page."
        ),
    ] = None,
) -> DedupePreviewOut:
    result = dedupe_cases.preview_pairs(context, limit, offset, snapshot_id)
    response.headers["Cache-Control"] = "no-store"
    return DedupePreviewOut.model_validate(result)


@router.post(
    "/deduplication/plans",
    response_model=DedupePlanOut,
    status_code=201,
    tags=["deduplication"],
    summary="Plan approved deletions for one to 100 safe pairs",
    description="Provide opaque pair IDs and an operator approval for every pair. The plan expires after ten minutes. This step never deletes rows.",
    responses={
        **CONFLICT,
        200: {
            "model": DedupePlanOut,
            "description": "Existing plan for the same request.",
        },
    },
)
def create_deduplication_plan(
    context: Context,
    response: Response,
    body: DedupePlanIn,
    idempotency_key: IdempotencyKey,
) -> DedupePlanOut:
    result, created = dedupe_cases.create_plan(
        context,
        body.snapshot_id,
        [item.pair_id for item in body.selections],
        idempotency_key,
    )
    if not created:
        response.status_code = 200
    response.headers["Cache-Control"] = "no-store"
    return DedupePlanOut.model_validate(result)


@router.post(
    "/deduplication/plans/{plan_id}/confirm",
    response_model=DedupeJobOut,
    status_code=202,
    tags=["deduplication"],
    summary="Confirm and queue one deduplication plan",
    description="Confirm that no CLI run is active and keep the CLI stopped until the job finishes. The worker deletes only the selected rows after rechecking the plan and guards.",
    responses={
        **NOT_FOUND,
        **CONFLICT,
        200: {
            "model": DedupeJobOut,
            "description": "Existing job for the same confirmation.",
        },
    },
)
def confirm_deduplication_plan(
    context: Context,
    response: Response,
    plan_id: uuid.UUID,
    body: DedupeConfirmIn,
    idempotency_key: IdempotencyKey,
) -> DedupeJobOut:
    result, created = dedupe_cases.confirm_plan(context, plan_id, idempotency_key)
    if not created:
        response.status_code = 200
    response.headers["Cache-Control"] = "no-store"
    return DedupeJobOut.model_validate(result, from_attributes=True)


@router.get(
    "/deduplication/jobs/{job_id}",
    response_model=DedupeJobOut,
    tags=["deduplication"],
    summary="Read deduplication job status and check for overlaps that reappeared",
    responses=NOT_FOUND,
)
def deduplication_job_status(
    context: Context,
    response: Response,
    job_id: uuid.UUID,
) -> DedupeJobOut:
    result = dedupe_cases.job_status(context, job_id)
    response.headers["Cache-Control"] = "no-store"
    return DedupeJobOut.model_validate(result)


@router.post(
    "/deduplication/jobs/{job_id}/cancel",
    response_model=DedupeJobOut,
    tags=["deduplication"],
    summary="Cancel a queued deduplication job",
    description="A cancelled job cannot delete rows and its plan cannot be reused.",
    responses={**NOT_FOUND, **CONFLICT},
)
def cancel_deduplication_job(
    context: Context,
    response: Response,
    job_id: uuid.UUID,
) -> DedupeJobOut:
    result = dedupe_cases.cancel_job(context, job_id)
    response.headers["Cache-Control"] = "no-store"
    return DedupeJobOut.model_validate(result, from_attributes=True)


# --- Batches -----------------------------------------------------------------------------


@router.post(
    "/operators/{operator_id}/batches",
    response_model=BatchOut,
    status_code=201,
    tags=["batches"],
    summary="Submit a comma-separated customer list",
    description=(
        "Splits the list like `NIK_n`, without trimming. Entries that are empty, not "
        "exactly 16 ASCII digits, repeated, already queued in another batch or already in "
        "an operator table are skipped with a reason; the rest wait for a run. 201 for a "
        "new batch, 200 when the Idempotency-Key and list repeat an earlier request."
    ),
    responses={
        **NOT_FOUND,
        **CONFLICT,
        200: {"model": BatchOut, "description": "Replayed."},
    },
)
def create_batch(
    context: Context,
    operator_id: OperatorPath,
    body: BatchCreate,
    idempotency_key: IdempotencyKey,
    response: Response,
) -> BatchOut:
    result = batch_cases.create_batch(
        context, operator_id, body.customer_numbers, idempotency_key=idempotency_key
    )
    if not result.created:
        response.status_code = 200
    response.headers["Location"] = f"/v1/batches/{result.batch.batch_id}"
    return BatchOut.model_validate(result.batch, from_attributes=True)


@router.get(
    "/batches", response_model=list[BatchOut], tags=["batches"], summary="List batches"
)
def list_batches(
    context: Context,
    operator_id: str | None = None,
    status: Literal["open", "finished", "expired"] | None = None,
    limit: Limit = 100,
    offset: Offset = 0,
) -> list[BatchOut]:
    return [
        BatchOut.model_validate(batch, from_attributes=True)
        for batch in batch_cases.list_batches(
            context, operator_id=operator_id, status=status, limit=limit, offset=offset
        )
    ]


@router.get(
    "/batches/{batch_id}",
    response_model=BatchOut,
    tags=["batches"],
    summary="Read a batch and its counts",
    responses=NOT_FOUND,
)
def read_batch(context: Context, batch_id: uuid.UUID) -> BatchOut:
    return BatchOut.model_validate(
        batch_cases.get_batch(context, batch_id), from_attributes=True
    )


@router.get(
    "/batches/{batch_id}/items",
    response_model=list[BatchItemOut],
    tags=["batches"],
    summary="A batch's items by position",
    description="A finished batch has no items left: its numbers are deleted (API Q10).",
    responses=NOT_FOUND,
)
def batch_items(
    context: Context,
    batch_id: uuid.UUID,
    state: Literal["pending", "in_run", "done", "skipped", "held"] | None = None,
    skip_reason: Literal[
        "invalid_format",
        "empty",
        "duplicate_in_batch",
        "already_in_database",
        "already_queued",
        "rekap_hold",
    ]
    | None = None,
    limit: Limit = 500,
    offset: Offset = 0,
) -> list[BatchItemOut]:
    items = batch_cases.list_items(
        context,
        batch_id,
        state=state,
        skip_reason=skip_reason,
        limit=limit,
        offset=offset,
    )
    return [BatchItemOut.model_validate(item, from_attributes=True) for item in items]


@router.delete(
    "/batches/{batch_id}",
    status_code=204,
    tags=["batches"],
    summary="Delete a batch",
    responses={**NOT_FOUND, **CONFLICT},
)
def delete_batch(context: Context, batch_id: uuid.UUID) -> Response:
    batch_cases.delete_batch(context, batch_id)
    return Response(status_code=204)


# --- Runs --------------------------------------------------------------------------------


@router.post(
    "/operators/{operator_id}/runs",
    response_model=RunOut,
    status_code=202,
    tags=["runs"],
    summary="Queue a run",
    description=ACTS_ON_REAL_SHOP
    + "\n\nThe worker starts it; this request only stores it. 202 for a new run, 200 when "
    "the Idempotency-Key and body repeat an earlier request.",
    responses={
        **NOT_FOUND,
        **CONFLICT,
        200: {"model": RunOut, "description": "Replayed."},
    },
)
def create_run(
    context: Context,
    operator_id: OperatorPath,
    body: RunCreate,
    idempotency_key: IdempotencyKey,
    response: Response,
) -> RunOut:
    if body.source == "batch" and {"area", "outside_sales"} & body.model_fields_set:
        raise ConflictError(
            "Batch runs take no area or outside sales.",
            code="field_not_allowed_in_mode",
        )
    run, created = run_cases.create_run(
        context,
        operator_id,
        source=body.source,
        batch_id=body.batch_id,
        max_items=body.max_items,
        first_processing_day=body.first_processing_day,
        idempotency_key=idempotency_key,
        area=body.area if "area" in body.model_fields_set else None,
        outside_sales=None
        if body.outside_sales is None
        else body.outside_sales.model_dump(),
    )
    if not created:
        response.status_code = 200
    response.headers["Location"] = f"/v1/runs/{run.run_id}"
    return RunOut.model_validate(run, from_attributes=True)


@router.post(
    "/runs",
    response_model=RunAllOut,
    status_code=202,
    tags=["runs"],
    summary="Queue runs across operators",
    description=ACTS_ON_REAL_SHOP
    + "\n\nUses the global database switch to choose database or input mode. "
    "`batch_ids` instead names one open batch per operator. "
    "202 queues eligible operators in one transaction. 200 returns the existing runs.",
    responses={**CONFLICT, 200: {"model": RunAllOut, "description": "Replayed."}},
)
def create_run_all(
    context: Context,
    body: Annotated[
        RunAllCreate,
        Body(
            openapi_examples={
                "inside": {
                    "summary": "Queue an inside database run",
                    "value": {
                        "area": "inside",
                        "max_items": 1,
                        "operator_ids": ["operator_01"],
                    },
                },
                "batches": {
                    "summary": "Queue one named batch per operator",
                    "value": {
                        "batch_ids": {
                            "operator_01": "00000000-0000-4000-8000-000000000001",
                            "operator_02": "00000000-0000-4000-8000-000000000002",
                        }
                    },
                },
            }
        ),
    ],
    idempotency_key: IdempotencyKey,
    response: Response,
) -> RunAllOut:
    result = run_cases.create_run_all(
        context,
        idempotency_key=idempotency_key,
        # `batch_ids` only when sent, so earlier requests keep their stored digest.
        request=body.model_dump(exclude_unset=True, mode="json"),
        area=body.area,
        first_processing_day=body.first_processing_day,
        max_items=body.max_items,
        outside_sales={
            key: value.model_dump() for key, value in body.outside_sales.items()
        },
        customer_numbers=body.customer_numbers,
        operator_ids=body.operator_ids,
        batch_ids=body.batch_ids or None,
    )
    if not result.created:
        response.status_code = 200
    return RunAllOut.model_validate(result, from_attributes=True)


@router.get(
    "/rekap-holds",
    response_model=RekapHoldsOut,
    tags=["runs"],
    summary="Open Rekap holds that need action",
    description=(
        "Read-only. With `TASKBOT_REKAP_SETTLEMENT` on, lists each operator's open holds "
        "(an unverified sale, not settled): the count, the count from an earlier WIB day "
        "(needs action, H+1: a hold made on day D is overdue from 00:00 WIB on day D+1) "
        "and the oldest age. A hold never expires on its own. "
        "Only masked customer numbers are shown. With the switch off, `enabled` is false."
    ),
)
def rekap_holds(
    context: Context, limit: Annotated[int, Query(ge=1, le=1000)] = 200
) -> RekapHoldsOut:
    return RekapHoldsOut.model_validate(
        hold_cases.open_holds(context, limit=limit), from_attributes=True
    )


@router.get("/runs", response_model=list[RunOut], tags=["runs"], summary="List runs")
def list_runs(
    context: Context,
    request: Request,
    response: Response,
    operator_id: str | None = None,
    status: str | None = None,
    limit: Limit = 100,
    offset: Offset = 0,
) -> list[RunOut]:
    launcher = getattr(request.app.state, "launcher_id", None)
    if launcher and request.headers.get("X-TaskBot-Launcher") == "identify":
        try:
            session = uuid.UUID(launcher)
        except ValueError:
            pass
        else:
            if str(session) == launcher and session.version == 4:
                response.headers["X-TaskBot-Launcher"] = launcher
    return [
        RunOut.model_validate(run, from_attributes=True)
        for run in run_cases.list_runs(
            context, operator_id=operator_id, status=status, limit=limit, offset=offset
        )
    ]


@router.get(
    "/runs/{run_id}",
    response_model=RunOut,
    tags=["runs"],
    summary="Read a run",
    responses=NOT_FOUND,
)
def read_run(context: Context, run_id: uuid.UUID) -> RunOut:
    run = run_cases.get_run(context, run_id)
    if wait := recovery_review.queued_wait(context, run):
        run = dataclasses.replace(
            run,
            counts={
                **(run.counts or {}),
                "review": {
                    "hold_count": wait.count,
                    "stop_cause": wait.cause,
                    "recovery_path": "/v1/recovery",
                },
            },
        )
    out = RunOut.model_validate(run, from_attributes=True)
    settlement = run_settlement(context.reports_root, run)
    if settlement is not None:
        out.rekap_settlement = RekapSettlementOut.model_validate(settlement)
    if run.status not in {"queued", "running"}:
        # A queued or running run is explained by its status; the block stays out, so
        # those responses keep their earlier shape.
        out.diagnosis = RunDiagnosisOut.model_validate(
            diagnose(context.reports_root, run)
        )
    return out


@router.get(
    "/worker",
    response_model=WorkerStatusOut,
    tags=["runs"],
    summary="Whether a worker supervisor holds its lock",
    description=(
        "Read-only. `supervisor_lock` is `held` while a worker supervisor holds its "
        "database lock; the lock ends with the supervisor's session, however it stops. "
        "It shows a live supervisor, not that runs can be claimed or finished. Also "
        "counts running and queued runs."
    ),
)
def worker_status(context: Context, response: Response) -> WorkerStatusOut:
    response.headers["Cache-Control"] = "no-store"
    return WorkerStatusOut.model_validate(
        worker_cases.worker_status(context), from_attributes=True
    )


@router.get(
    "/run-evidence",
    response_model=RunEvidenceOut,
    tags=["runs"],
    summary="One WIB day's run evidence as aggregates",
    description=(
        "Read-only, from the run table and report files; the shop is never contacted. "
        "Runs submitted on the WIB day, at most 500 (`partial` says when more exist). "
        "Each run's status, cause and outcome split, its Rekap hold checks, settlement "
        "state and shadow verdicts, and sums per operator. A count that cannot be read "
        "is listed under `unreadable` and left out of the sums. No customer number."
    ),
)
def read_run_evidence(
    context: Context, response: Response, day: DailyDay = None
) -> RunEvidenceOut:
    response.headers["Cache-Control"] = "no-store"
    return RunEvidenceOut.model_validate(
        run_evidence(context, day or datetime.now(WIB).date())
    )


@router.get(
    "/runs/{run_id}/items",
    response_model=list[RunItemOut],
    tags=["runs"],
    summary="The run's report rows (items.jsonl)",
    responses={**NOT_FOUND, **CONFLICT},
)
def run_items(context: Context, run_id: uuid.UUID) -> list[RunItemOut]:
    rows = run_cases.run_items(context, run_id)
    if corrections_visible():
        run = run_cases.get_run(context, run_id)
        if run.report_run_id is not None:
            folder = run_cases.items_path(
                context.reports_root, run.report_run_id, run.operator_id
            ).parent
            rows = project_items(folder, rows)
    return [RunItemOut.model_validate(row) for row in rows]


@router.get(
    "/runs/{run_id}/totals",
    response_model=RunTotalsOut,
    tags=["runs"],
    summary="The run's totals for its operator (R9 read_run_totals)",
    responses={**NOT_FOUND, **CONFLICT},
)
def run_totals(context: Context, run_id: uuid.UUID) -> RunTotalsOut:
    run = run_cases.get_run(context, run_id)
    if run.report_run_id is None:
        raise ConflictError("The run has not started yet.", code="run_not_started")
    partial = run.status == "running" or (
        run.status == "needs_review"
        and run.status_reason == "worker_stopped_during_run"
    )
    try:
        totals = read_run_totals(
            run.report_run_id,
            reports_root=context.reports_root,
            live_operator_id=run.operator_id if partial else None,
        )
    except SnapshotTooLargeError as exc:
        raise ConflictError(
            "The live report exceeds the 8 MiB read limit.",
            code="run_summary_too_large",
        ) from exc
    except RunNotFoundError as exc:
        if partial:
            raise ConflictError(
                "The live report is not ready yet.", code="report_not_ready"
            ) from exc
        raise NotFoundError(
            "The run's report folder is missing.", code="report_missing"
        ) from exc
    except RunNotReadableError as exc:
        if partial:
            raise ConflictError(
                "The live report is not ready yet.", code="report_not_ready"
            ) from exc
        raise ConflictError(
            "The run's report cannot be read.", code="report_unreadable"
        ) from exc
    # One worker process may serve several operators' runs in one report folder; this
    # run's totals are its own operator's (sums recomputed like read_run_totals).
    own = [item for item in totals.operators if item.operator_id == run.operator_id]
    totals = dataclasses.replace(
        totals,
        status=run.status if partial else totals.status,
        finished=totals.finished and not partial,
        ended_at=None if run.status == "running" else totals.ended_at,
        operators=tuple(own),
        completed=sum(item.completed for item in own),
        skipped=sum(item.skipped for item in own),
        failed=sum(item.failed for item in own),
    )
    return RunTotalsOut.model_validate(dataclasses.asdict(totals))


SummaryCondition = Annotated[str | None, Header(alias="If-None-Match")]
SUMMARY_RESPONSES: Responses = {
    **NOT_FOUND,
    **CONFLICT,
    200: {"headers": {"ETag": {"schema": {"type": "string"}}}},
    304: {
        "description": "The current representation matches If-None-Match.",
        "headers": {"ETag": {"schema": {"type": "string"}}},
    },
}


def _conditional_summary(payload: BaseModel, condition: str | None) -> Response:
    content = payload.model_dump_json().encode("utf-8")
    etag = f'"{hashlib.sha256(content).hexdigest()}"'
    headers = {"ETag": etag, "Cache-Control": "private, no-cache"}
    validators = (
        part.strip().removeprefix("W/") for part in (condition or "").split(",")
    )
    if any(validator in {etag, "*"} for validator in validators):
        return Response(status_code=304, headers=headers)
    return Response(content, media_type="application/json", headers=headers)


@router.get(
    "/runs/{run_id}/summary",
    response_model=RunSummaryOut,
    tags=["runs"],
    summary="Read the latest run summary",
    responses=SUMMARY_RESPONSES,
)
def run_summary(
    context: Context, run_id: uuid.UUID, if_none_match: SummaryCondition = None
) -> Response:
    run = run_cases.get_run(context, run_id)
    summary = load_projected_summary(context.reports_root, run)
    if "review" in summary:
        return _conditional_summary(
            RunSummaryWithReview.model_validate(summary),
            if_none_match,
        )
    return _conditional_summary(RunSummaryOut.model_validate(summary), if_none_match)


@router.get(
    "/runs/{run_id}/summary/customers",
    response_model=SummaryCustomersOut,
    tags=["runs"],
    summary="Page through a run summary customer group",
    responses=SUMMARY_RESPONSES,
)
def run_summary_customers(
    context: Context,
    run_id: uuid.UUID,
    group: Annotated[str, Query(min_length=1, max_length=100)],
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Offset = 0,
    if_none_match: SummaryCondition = None,
) -> Response:
    run = run_cases.get_run(context, run_id)
    return _conditional_summary(
        SummaryCustomersOut.model_validate(
            summary_customer_page(context, run, group, limit, offset)
        ),
        if_none_match,
    )


@router.post(
    "/runs/{run_id}/cancel",
    response_model=RunOut,
    tags=["runs"],
    summary="Cancel a queued run",
    responses={**NOT_FOUND, **CONFLICT},
)
def cancel_run(context: Context, run_id: uuid.UUID) -> RunOut:
    return RunOut.model_validate(
        run_cases.cancel_run(context, run_id), from_attributes=True
    )
