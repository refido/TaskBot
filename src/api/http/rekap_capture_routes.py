"""Rekap captures that the owner starts (parity P11).

Behind `TASKBOT_API_REKAP_CAPTURE` (default 0), and only with an owner passphrase
(`owner_action_routes`). The API checks and queues; the worker signs in to the shop, when the
same switch is on there. No answer has a customer number, an address, a title or a path, and
no route sends a captured file.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping

from fastapi import APIRouter, Depends, FastAPI, Response

from src.api.http.auth import require_token
from src.api.http.errors import ERROR_RESPONSES
from src.api.http.models import RekapCaptureIn, RekapCaptureJobOut
from src.api.http.owner_action_routes import (
    OWNER_CHECK,
    ClientLabel,
    Owner,
    confirmation,
)
from src.api.http.routes import (
    ACTS_ON_REAL_SHOP,
    CONFLICT,
    NOT_FOUND,
    Context,
    IdempotencyKey,
    OperatorPath,
    Responses,
)
from src.controllers import rekap_capture_job
from src.controllers.owner_action import Target
from src.database.app_store.maintenance_store import Job

SWITCH = rekap_capture_job.SWITCH
_REPEATED: Responses = {
    200: {"model": RekapCaptureJobOut, "description": "The same request again."}
}

router = APIRouter(
    prefix="/v1",
    tags=["Rekap captures"],
    dependencies=[Depends(require_token)],
    responses=ERROR_RESPONSES,
)


def _shown(job: Job) -> RekapCaptureJobOut:
    return RekapCaptureJobOut.model_validate(
        {
            "job_id": job.job_id,
            "operator_id": job.operator_id,
            "day": Target.of(job).day,
            "search": job.request["search"],
            "state": job.state,
            "result_code": job.result_code,
            "counts": job.result.get("counts"),
            "leak_hits": job.result.get("leak_hits") or None,
            "capture_name": rekap_capture_job.job_capture_name(job),
            "queued_at": job.queued_at,
            "expires_at": job.expires_at,
            "started_at": job.started_at,
            "finished_at": job.finished_at,
        }
    )


@router.post(
    "/operators/{operator_id}/rekap-captures",
    status_code=202,
    summary="Capture the structure of one day's Rekap pages, read-only",
    description="Queues one sign-in to the shop as this operator. It ends any other "
    "session of that account, also a manual sale in a browser. After the login only GET "
    "requests of the known report pages leave. The body is the owner's answer to a "
    "challenge for `rekap_capture` and the same day. The files stay on the PC of the "
    "worker, and the owner reviews them before sharing. A capture that finds customer data "
    "in its own output stores nothing. A job that no worker starts within five minutes "
    "expires, and none is ever repeated by itself. A searched number goes to the worker's "
    "memory only: without a worker the request is refused (503 "
    "`rekap_search_unavailable`), and a job whose number got lost ends as `search_lost` "
    "without a sign-in. A running run of the operator refuses the request (409 "
    "`operator_busy`), and so does another job that signs in to the shop (409 "
    "`shop_login_busy`). " + ACTS_ON_REAL_SHOP,
    responses={**NOT_FOUND, **CONFLICT, **OWNER_CHECK, **_REPEATED},
)
def request_rekap_capture(
    operator_id: OperatorPath,
    body: RekapCaptureIn,
    context: Context,
    owner: Owner,
    client: ClientLabel,
    key: IdempotencyKey,
    response: Response,
) -> RekapCaptureJobOut:
    job, created = rekap_capture_job.request_capture(
        context,
        owner,
        operator_id,
        body.day,
        None if body.search is None else body.search.get_secret_value(),
        confirmation(body),
        key=key,
        client=client,
    )
    response.status_code = 202 if created else 200
    return _shown(job)


@router.get(
    "/rekap-captures/jobs/{job_id}",
    summary="Read one Rekap capture job",
    responses=NOT_FOUND,
)
def read_rekap_capture_job(job_id: uuid.UUID, context: Context) -> RekapCaptureJobOut:
    return _shown(rekap_capture_job.read_job(context, job_id))


def install(app: FastAPI, environ: Mapping[str, str]) -> bool:
    value = environ.get(SWITCH, "").strip().casefold()
    if value not in {"", "0", "false", "1", "true"}:
        raise ValueError(f"{SWITCH} must be 1, 0, TRUE or FALSE.")
    if value not in {"1", "true"} or app.state.owner_actions is None:
        return False
    app.include_router(router)
    return True
