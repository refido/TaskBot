"""Exports of an operator's shop session for the owner (parity P10).

Behind `TASKBOT_API_SESSION_EXPORT` (default 0), and only with an owner passphrase
(`owner_action_routes`). The API checks, queues, lists and deletes; the worker signs in to
the shop, when the same switch is on there. No answer has a cookie, a storage value, an
address, a title or a path, and no route sends an exported file.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, Path, Response

from src.api.http.auth import require_token
from src.api.http.errors import ERROR_RESPONSES
from src.api.http.models import (
    OwnerConfirmationIn,
    SessionExportCountsOut,
    SessionExportJobOut,
    SessionExportOut,
    SessionExportsOut,
)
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
from src.controllers import session_export_job
from src.database.app_store.maintenance_store import Job

SWITCH = session_export_job.SWITCH
_REPEATED: Responses = {
    200: {"model": SessionExportJobOut, "description": "The same request again."}
}
ExportName = Annotated[
    str, Path(pattern=r"^[A-Za-z][A-Za-z0-9_-]{0,63}\.[0-9]{8}-[0-9]{6}$")
]

router = APIRouter(
    prefix="/v1",
    tags=["session exports"],
    dependencies=[Depends(require_token)],
    responses=ERROR_RESPONSES,
)


def _shown(job: Job) -> SessionExportJobOut:
    return SessionExportJobOut.model_validate(
        {
            "job_id": job.job_id,
            "operator_id": job.operator_id,
            "state": job.state,
            "result_code": job.result_code,
            "export_name": session_export_job.job_export_name(job),
            "queued_at": job.queued_at,
            "expires_at": job.expires_at,
            "started_at": job.started_at,
            "finished_at": job.finished_at,
        }
    )


@router.post(
    "/operators/{operator_id}/session-exports",
    status_code=202,
    summary="Export the operator's shop session to a private folder on this PC",
    description="Queues one sign-in to the shop as this operator. It ends any other "
    "session of that account, also a manual sale in a browser. The body is the owner's "
    "answer to a challenge for `session_export`. The files stay on the PC of the worker, "
    "for 24 hours at most, and replace the operator's older export. A job that no worker "
    "starts within five minutes expires, and none is ever repeated by itself. A running "
    "run of the operator refuses the request (409 `operator_busy`), and so does another "
    "job that signs in to the shop (409 `shop_login_busy`). " + ACTS_ON_REAL_SHOP,
    responses={**NOT_FOUND, **CONFLICT, **OWNER_CHECK, **_REPEATED},
)
def request_session_export(
    operator_id: OperatorPath,
    body: OwnerConfirmationIn,
    context: Context,
    owner: Owner,
    client: ClientLabel,
    key: IdempotencyKey,
    response: Response,
) -> SessionExportJobOut:
    job, created = session_export_job.request_export(
        context, owner, operator_id, confirmation(body), key=key, client=client
    )
    response.status_code = 202 if created else 200
    return _shown(job)


@router.get(
    "/session-exports/jobs/{job_id}",
    summary="Read one session export job",
    responses=NOT_FOUND,
)
def read_session_export_job(job_id: uuid.UUID, context: Context) -> SessionExportJobOut:
    return _shown(session_export_job.read_job(context, job_id))


@router.get(
    "/session-exports",
    summary="List the session exports on this PC",
    description="Names, fixed file names and counts only. An export that is still being "
    "made is not listed.",
)
def list_session_exports() -> SessionExportsOut:
    return SessionExportsOut(
        exports=[
            SessionExportOut.model_validate(
                {
                    "export_name": export.name,
                    "operator_id": export.operator_id,
                    "created_at": export.created_at,
                    "expires_at": export.expires_at,
                    "files": list(export.files),
                    "counts": SessionExportCountsOut(**export.counts),
                }
            )
            for export in session_export_job.list_exports()
        ]
    )


@router.delete(
    "/session-exports/{export_name}",
    status_code=204,
    summary="Delete a session export now",
    description="It needs no confirmation, because it only removes files that sign in to "
    "the shop. While another program has one of them open, nothing is promised and the "
    "answer is 409 `session_export_in_use`; the worker deletes the rest later.",
    responses={**NOT_FOUND, **CONFLICT},
)
def delete_session_export(export_name: ExportName) -> None:
    session_export_job.delete_export(export_name)


def install(app: FastAPI, environ: Mapping[str, str]) -> bool:
    value = environ.get(SWITCH, "").strip().casefold()
    if value not in {"", "0", "false", "1", "true"}:
        raise ValueError(f"{SWITCH} must be 1, 0, TRUE or FALSE.")
    if value not in {"1", "true"} or app.state.owner_actions is None:
        return False
    app.include_router(router)
    return True
