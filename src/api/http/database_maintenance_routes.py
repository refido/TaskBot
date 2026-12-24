"""Database maintenance requests of the owner (parity P6, Parity Q11).

Behind `TASKBOT_API_DB_MAINTENANCE` (default 0). The API only checks and queues a request;
the worker does the work with its own login, when the same switch is on there. No route
takes a path, a table, a database or a file.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping

from fastapi import APIRouter, Depends, FastAPI, Response

from src.api.http.auth import require_token
from src.api.http.errors import ERROR_RESPONSES
from src.api.http.models import (
    MaintenanceConfirmIn,
    MaintenanceJobOut,
    SyncCountsOut,
    TableCountsOut,
)
from src.api.http.routes import (
    ACTS_ON_REAL_SHOP,
    CONFLICT,
    NOT_FOUND,
    Context,
    IdempotencyKey,
    Responses,
)
from src.controllers import database_maintenance
from src.database.app_store.maintenance_store import Job

SWITCH = database_maintenance.SWITCH
_REPEATED: Responses = {
    200: {"model": MaintenanceJobOut, "description": "The same request again."}
}

router = APIRouter(
    prefix="/v1",
    tags=["database maintenance"],
    dependencies=[Depends(require_token)],
    responses=ERROR_RESPONSES,
)


def _shown(job: Job, response: Response) -> MaintenanceJobOut:
    response.headers["Cache-Control"] = "no-store"
    done = job.state == "succeeded"
    initialized = job.kind == database_maintenance.INIT
    return MaintenanceJobOut.model_validate(
        {
            "job_id": job.job_id,
            "kind": job.kind,
            "status": job.state,
            "operator_id": job.operator_id,
            "run_id": job.run_id,
            "report_run_id": job.request.get("report_run_id"),
            "operator_table": job.request.get("table"),
            "result_code": job.result_code,
            "tables": TableCountsOut(**job.result) if done and initialized else None,
            "report": SyncCountsOut(**job.result) if done and not initialized else None,
            "waits": job.waits,
            "queued_at": job.queued_at,
            "expires_at": job.expires_at,
            "started_at": job.started_at,
            "finished_at": job.finished_at,
        }
    )


@router.post(
    "/database/init",
    status_code=202,
    summary="Create the missing operator tables",
    description="Queues the creation of `OPERATOR_1` and `OPERATOR_2` in the database that "
    "is in use, as far as they are missing. It never creates a database, changes an "
    "existing table or resets a quota. With both tables present it changes nothing. "
    "A new table still needs the login rights of migration 004. " + ACTS_ON_REAL_SHOP,
    responses={**CONFLICT, **_REPEATED},
)
def initialize_database(
    body: MaintenanceConfirmIn,
    context: Context,
    key: IdempotencyKey,
    response: Response,
) -> MaintenanceJobOut:
    job, created = database_maintenance.request_init(context, key)
    response.status_code = 202 if created else 200
    return _shown(job, response)


@router.post(
    "/runs/{run_id}/sync-report",
    status_code=202,
    summary="Synchronize a finished run's report with the database again",
    description="Queues the synchronization of the run's own report with the operator "
    "table that the operator uses now. A sale is added only when the database has no "
    "trace of it: a repeated request never counts a sale twice, and an uncertain row is "
    "held and left unchanged. Only a report with complete customer numbers can be "
    "synchronized (409 `report_masked`). The operator may have no queued or running run "
    "(409 `operator_busy`). " + ACTS_ON_REAL_SHOP,
    responses={**NOT_FOUND, **CONFLICT, **_REPEATED},
)
def synchronize_report(
    run_id: uuid.UUID,
    body: MaintenanceConfirmIn,
    context: Context,
    key: IdempotencyKey,
    response: Response,
) -> MaintenanceJobOut:
    job, created = database_maintenance.request_sync(context, run_id, key)
    response.status_code = 202 if created else 200
    return _shown(job, response)


@router.get(
    "/maintenance/jobs/{job_id}",
    summary="Read one maintenance job",
    responses=NOT_FOUND,
)
def read_maintenance_job(
    job_id: uuid.UUID, context: Context, response: Response
) -> MaintenanceJobOut:
    return _shown(database_maintenance.read_job(context, job_id), response)


@router.post(
    "/maintenance/jobs/{job_id}/cancel",
    summary="Cancel a queued maintenance job",
    description="A cancelled job changes nothing. A job that already started or ended "
    "cannot be cancelled (409 `maintenance_job_not_queued`).",
    responses={**NOT_FOUND, **CONFLICT},
)
def cancel_maintenance_job(
    job_id: uuid.UUID, context: Context, response: Response
) -> MaintenanceJobOut:
    return _shown(database_maintenance.cancel_job(context, job_id), response)


def install(app: FastAPI, environ: Mapping[str, str]) -> bool:
    value = environ.get(SWITCH, "").strip().casefold()
    if value in {"", "0", "false"}:
        return False
    if value not in {"1", "true"}:
        raise ValueError(f"{SWITCH} must be 1, 0, TRUE or FALSE.")
    app.include_router(router)
    return True
