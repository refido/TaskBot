"""The owner's review of unverified sales and the manual no-sale correction (W16).

Behind `TASKBOT_REKAP_MANUAL_CORRECTION` (exactly `1` or `0`, default 0). It needs
`TASKBOT_API_RECOVERY_ACTIONS` on, because the recovery worker applies each correction
(manual correction plan, re-baseline RB2 and RB10). With the switch on, the plain
`POST /v1/recovery/events/{event_id}/no-sale` answers 409 `correction_required`.

Every path is under `/v1/recovery`, so responses carry `Cache-Control: no-store` and the
access log hides their URLs (`recovery_routes.is_recovery_path`).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, Header, Query, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from src.api.http.auth import require_token
from src.api.http.errors import ERROR_RESPONSES, error_json
from src.api.http.models import CorrectionIn, ErrorBody, ErrorResponse
from src.api.http.routes import Context, Responses
from src.controllers import rekap_correction
from src.controllers.recovery_actions import SWITCH as RECOVERY_SWITCH
from src.controllers.rekap_correction import (
    MAX_LIMIT,
    ChecksIncomplete,
    CorrectionJob,
    CorrectionList,
    CorrectionPreview,
    CorrectionRequest,
    StaleEvidence,
)

SWITCH = rekap_correction.SWITCH
PREFIX = "/v1/recovery"
_FINGERPRINT = r'^"?[0-9a-f]{64}"?$'
_REFUSALS = ", ".join(f"`{code}`" for code in rekap_correction.REFUSALS)
_ETAG: Responses = {
    200: {
        "headers": {
            "ETag": {
                "description": "The preview fingerprint. Send it back in If-Match.",
                "schema": {"type": "string"},
            }
        }
    }
}


class StaleResponse(BaseModel):
    """412: the evidence changed since the owner's review. Review the new preview."""

    error: ErrorBody
    preview: CorrectionPreview


router = APIRouter(
    prefix=PREFIX,
    tags=["recovery"],
    dependencies=[Depends(require_token)],
    responses=ERROR_RESPONSES,
)


@router.get(
    "/corrections",
    summary="List quota events that need the owner",
    description="Overdue first, then by attempt time. Audit holds are listed for "
    "information without an action. Responses show the last four digits only.",
)
def list_corrections(
    context: Context,
    operator_id: Annotated[str | None, Query(min_length=1, max_length=128)] = None,
    overdue_only: bool = False,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = rekap_correction.DEFAULT_LIMIT,
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
) -> CorrectionList:
    return rekap_correction.list_candidates(
        context,
        operator_id=operator_id,
        overdue_only=overdue_only,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/events/{event_id}/correction-preview",
    summary="Preview what recording no sale would change",
    description="Read-only. Lists what will change and what will not, the warnings and "
    "the checks to tick. Send the ETag back in If-Match when you confirm.",
    responses={
        **_ETAG,
        404: {
            "model": ErrorResponse,
            "description": "No outstanding event has this ID.",
        },
        409: {"model": ErrorResponse, "description": "Ambiguous event ID."},
    },
)
def preview_correction(
    event_id: UUID,
    context: Context,
    response: Response,
    decision: Literal["no_sale"] = "no_sale",
) -> CorrectionPreview:
    result = rekap_correction.preview(context, event_id)
    response.headers["ETag"] = f'"{result.fingerprint}"'
    return result


@router.post(
    "/events/{event_id}/corrections",
    status_code=202,
    response_model=CorrectionJob,
    summary="Record no sale for one reviewed event",
    description="Queues the correction for the recovery worker. Needs Idempotency-Key "
    "and If-Match (the preview's ETag). The same key and body return the same job. "
    f"Refusal codes (409): {_REFUSALS}, `idempotency_key_reused`.",
    responses={
        200: {"model": CorrectionJob, "description": "The same request again."},
        409: {"model": ErrorResponse, "description": "Refused; see the code."},
        412: {"model": StaleResponse, "description": "The evidence changed."},
        422: {"model": ErrorResponse, "description": "A required check is missing."},
        428: {"model": ErrorResponse, "description": "If-Match is missing."},
    },
)
def request_correction(
    event_id: UUID,
    body: CorrectionIn,
    context: Context,
    response: Response,
    key: Annotated[UUID, Header(alias="Idempotency-Key")],
    if_match: Annotated[
        str | None, Header(alias="If-Match", pattern=_FINGERPRINT)
    ] = None,
) -> Any:
    if if_match is None:
        return error_json(
            428,
            "precondition_required",
            "Send the preview's ETag in If-Match.",
        )
    request = CorrectionRequest(
        event_id,
        dict.fromkeys(body.checks, True),
        body.source,
        if_match.strip('"'),
    )
    try:
        job, created = rekap_correction.enqueue(context, key, request)
    except StaleEvidence as exc:
        fresh = exc.fresh
        return JSONResponse(
            status_code=412,
            content=StaleResponse(
                error=ErrorBody(code=exc.code, message=exc.message, items=[]),
                preview=fresh,
            ).model_dump(mode="json"),
            headers={"ETag": f'"{fresh.fingerprint}"'},
        )
    except ChecksIncomplete as exc:
        return error_json(422, "checks_incomplete", str(exc))
    response.status_code = 202 if created else 200
    return job


@router.get(
    "/corrections/jobs",
    summary="List the correction jobs of one event",
    description="Newest first, at most 20, from the correction audit.",
)
def list_correction_jobs(
    context: Context, event_id: Annotated[UUID, Query()]
) -> list[CorrectionJob]:
    return rekap_correction.list_jobs(context, event_id)


@router.get(
    "/corrections/jobs/{job_id}",
    summary="Read one correction job",
    responses={404: {"model": ErrorResponse, "description": "Unknown job."}},
)
def read_correction_job(job_id: UUID, context: Context) -> CorrectionJob:
    return rekap_correction.read_job(context, job_id)


@router.post(
    "/corrections/jobs/{job_id}/cancel",
    summary="Cancel a queued correction",
    description="Only a queued job can be cancelled (409 `not_cancellable`).",
    responses={
        404: {"model": ErrorResponse, "description": "Unknown job."},
        409: {"model": ErrorResponse, "description": "The job is not queued."},
    },
)
def cancel_correction_job(job_id: UUID, context: Context) -> CorrectionJob:
    return rekap_correction.cancel(context, job_id)


def install(app: FastAPI, environ: Mapping[str, str]) -> bool:
    value = environ.get(SWITCH, "").strip()
    if value in {"", "0"}:
        return False
    if value != "1":
        raise ValueError(f"{SWITCH} must be 1 or 0.")
    recovery = environ.get(RECOVERY_SWITCH, "").strip().casefold()
    if recovery not in {"1", "true"}:
        raise ValueError(f"{SWITCH}=1 needs {RECOVERY_SWITCH}=1.")
    app.state.manual_correction = True
    app.include_router(router)
    return True
