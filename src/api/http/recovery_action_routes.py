"""Authenticated, event-scoped requests for the recovery worker."""

import re
from collections.abc import Mapping
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, Header, Request, Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

from src.api.http.auth import require_token
from src.api.http.errors import ERROR_RESPONSES
from src.api.http.routes import Context
from src.controllers.errors import ConflictError
from src.controllers.recovery_actions import (
    SWITCH,
    Decision,
    Job,
    enqueue,
    read_job,
)

router = APIRouter(
    prefix="/v1/recovery",
    tags=["recovery"],
    dependencies=[Depends(require_token)],
    responses=ERROR_RESPONSES,
)
Key = Annotated[UUID, Header(alias="Idempotency-Key")]


class RecoveryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operator_id: str = Field(min_length=1, max_length=128)


class VerifiedSale(RecoveryRequest):
    expected_state: Literal["needs_receipt_check"]
    receipt_time: AwareDatetime

    @field_validator("receipt_time", mode="before")
    @classmethod
    def require_receipt_seconds(cls, value: object) -> str:
        # AwareDatetime also accepts numeric Unix times without a stated zone.
        if not isinstance(value, str) or not re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:Z|[+-][0-9]{2}:[0-9]{2})",
            value,
        ):
            raise ValueError("Use the receipt time with seconds and an offset.")
        return value


class NoSale(RecoveryRequest):
    expected_state: Literal["needs_receipt_check"]
    decision: Literal["no_sale"]


class Drain(RecoveryRequest):
    expected_state: Literal["pending_delivery", "confirmed"]


def submit(context: Context, key: UUID, request: Decision, response: Response) -> Job:
    job, created = enqueue(context, key, request)
    response.status_code = 202 if created else 200
    return job


@router.post(
    "/events/{event_id}/confirmed", status_code=202, responses={200: {"model": Job}}
)
def confirm_sale(
    event_id: UUID, body: VerifiedSale, context: Context, key: Key, response: Response
) -> Job:
    return submit(
        context,
        key,
        Decision(
            event_id,
            body.operator_id,
            "confirmed",
            body.expected_state,
            body.receipt_time,
        ),
        response,
    )


@router.post(
    "/events/{event_id}/no-sale",
    status_code=202,
    responses={200: {"model": Job}},
    description="With TASKBOT_REKAP_MANUAL_CORRECTION=1 this answers 409 "
    "`correction_required`: review the event and use its corrections route instead.",
)
def no_sale(
    event_id: UUID,
    body: NoSale,
    context: Context,
    key: Key,
    response: Response,
    request: Request,
) -> Job:
    if getattr(request.app.state, "manual_correction", False):
        raise ConflictError(
            "Review the event and record no sale through its correction preview.",
            code="correction_required",
        )
    return submit(
        context,
        key,
        Decision(event_id, body.operator_id, "no-sale", body.expected_state, None),
        response,
    )


@router.post(
    "/events/{event_id}/drain", status_code=202, responses={200: {"model": Job}}
)
def deliver_recorded_outcomes(
    event_id: UUID, body: Drain, context: Context, key: Key, response: Response
) -> Job:
    """Deliver all recorded outcomes for the selected event's operator."""
    return submit(
        context,
        key,
        Decision(event_id, body.operator_id, "drain", body.expected_state, None),
        response,
    )


@router.get("/jobs/{job_id}")
def get_recovery_job(job_id: UUID, context: Context) -> Job:
    return read_job(context, job_id)


def install(app: FastAPI, environ: Mapping[str, str]) -> bool:
    value = environ.get(SWITCH, "").strip().casefold()
    if value in {"", "0", "false"}:
        return False
    if value not in {"1", "true"}:
        raise ValueError(f"{SWITCH} must be 1, 0, TRUE or FALSE.")
    app.state.recovery_actions = True
    app.include_router(router)
    return True
