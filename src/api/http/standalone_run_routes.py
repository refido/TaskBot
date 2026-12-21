"""Read-only history of runs started with `main.py` (parity P12, G02).

Both routes exist only when `TASKBOT_API_STANDALONE_RUNS` is 1 at start-up:
`install_standalone_runs` reads the switch from the start mapping and `install` registers the
router, and with the switch at 0 it adds nothing, so the routes answer 404 and
the OpenAPI document is unchanged. The folder root is the API's own `reports_root`; no
request value can point elsewhere. Responses hold counts, statuses, times and operator
labels only and carry `Cache-Control: no-store`.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, FastAPI, Path, Query, Response
from pydantic import BaseModel, Field

from src.api import standalone_runs
from src.api.http.auth import require_token
from src.api.http.errors import ERROR_RESPONSES
from src.api.http.models import ErrorResponse, RunTotalsOut
from src.api.http.routes import Context, Responses
from src.api.run_totals import OperatorTotals, RunTotals

PREFIX = "/v1/standalone-runs"
Status = Literal[
    "running",
    "completed",
    "completed_with_errors",
    "failed",
    "unknown",
    "unreadable",
]
_NO_STORE = {
    "headers": {
        "Cache-Control": {
            "description": "Standalone history responses cannot be stored in a cache.",
            "schema": {"type": "string", "example": "no-store"},
        }
    }
}
_ERRORS: Responses = {
    404: {
        "model": ErrorResponse,
        "description": "No such folder in the window, or it belongs to an API run.",
    },
    409: {"model": ErrorResponse, "description": "The folder's report cannot be read."},
}


class StandaloneRunOut(BaseModel):
    """A run folder that no API run is linked to ("started outside the API")."""

    report_run_id: str = Field(
        description="The folder name, YYYYMMDD_HHMMSS_xxxx.",
        examples=["20261206_090000_beef"],
    )
    started_at: str | None
    ended_at: str | None = Field(description="Null while the folder says `running`.")
    status: Status = Field(
        description="`unreadable` when the folder's metadata is missing, oversized or corrupt."
    )
    finished: bool
    operators: list[str] = Field(
        description="Operator labels; a label that is not an operator id shows as `operator_<n>`."
    )
    completed: int | None = Field(description="Sum over operators; null if unreadable.")
    skipped: int | None
    failed: int | None


class StandaloneRunListOut(BaseModel):
    window_days: int
    folders_examined: int = Field(
        description="Run folders looked at, at most 1,000 per request, linked ones included."
    )
    truncated: bool = Field(
        description="True when more folders existed than were examined."
    )
    total: int = Field(description="Matching folders before paging.")
    rows: list[StandaloneRunOut]


def no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


def today() -> date:
    """The local date the window counts back from; tests override this dependency."""
    return date.today()


Today = Annotated[date, Depends(today)]

router = APIRouter(
    prefix=PREFIX,
    tags=["standalone-runs"],
    dependencies=[Depends(require_token), Depends(no_store)],
    responses=ERROR_RESPONSES,
)


@router.get(
    "",
    response_model=StandaloneRunListOut,
    summary="Runs started outside the API (main.py), counts only",
    description=(
        "Read-only list of the run folders in this checkout's `reports/` folder that no API "
        "run is linked to, newest first. Shows the last `days` days (default 7, at most 92) "
        "and at most 1,000 folders per request. Counts, statuses and operator labels only. "
        "TaskBot never deletes these folders. A `main.py` run from another checkout is not "
        "shown."
    ),
    responses={200: _NO_STORE},
)
def list_standalone_runs(
    context: Context,
    current_day: Today,
    days: Annotated[
        int,
        Query(
            ge=1, le=standalone_runs.MAX_DAYS, description="Window in calendar days."
        ),
    ] = standalone_runs.DEFAULT_DAYS,
    status: Annotated[Status | None, Query(description="Only this status.")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> StandaloneRunListOut:
    result = standalone_runs.list_runs(
        context, days=days, status=status, limit=limit, offset=offset, today=current_day
    )
    return StandaloneRunListOut(
        window_days=result.window_days,
        folders_examined=result.folders_examined,
        truncated=result.truncated,
        total=result.total,
        rows=[
            StandaloneRunOut(
                report_run_id=row.report_run_id,
                started_at=row.started_at,
                ended_at=row.ended_at,
                status=row.status,  # type: ignore[arg-type]  # allow-listed in standalone_runs
                finished=row.finished,
                operators=list(row.operators),
                completed=row.completed,
                skipped=row.skipped,
                failed=row.failed,
            )
            for row in result.rows
        ],
    )


@router.get(
    "/{report_run_id}",
    response_model=RunTotalsOut,
    summary="One run started outside the API: totals per operator",
    description=(
        "The same shape as a managed run's totals, from the folder's own files. 404 for a "
        "folder linked to an API run (those keep their own routes), outside the 92-day "
        "window, or missing."
    ),
    responses={200: _NO_STORE, **_ERRORS},
)
def read_standalone_run(
    context: Context,
    current_day: Today,
    report_run_id: Annotated[
        str, Path(description="Folder name, YYYYMMDD_HHMMSS_xxxx.", max_length=40)
    ],
) -> RunTotalsOut:
    return _totals_out(
        standalone_runs.get_run(context, report_run_id, today=current_day)
    )


def _operator_out(operator: OperatorTotals) -> dict[str, object]:
    return {
        "operator_id": operator.operator_id,
        "status": operator.status,
        "completed": operator.completed,
        "skipped": operator.skipped,
        "failed": operator.failed,
        "requested": operator.requested,
        "processed": operator.processed,
        "remaining": operator.remaining,
        "results_found": operator.results_found,
    }


def _totals_out(totals: RunTotals) -> RunTotalsOut:
    return RunTotalsOut.model_validate(
        {
            "run_id": totals.run_id,
            "status": totals.status,
            "started_at": totals.started_at,
            "ended_at": totals.ended_at,
            "finished": totals.finished,
            "completed": totals.completed,
            "skipped": totals.skipped,
            "failed": totals.failed,
            "operators": [_operator_out(operator) for operator in totals.operators],
        }
    )


def install(app: FastAPI, *, enabled: bool) -> bool:
    """Register the router only when the start-up switch is on; returns whether it did."""
    if enabled:
        app.include_router(router)
    return enabled


def install_standalone_runs(app: FastAPI, environ: Mapping[str, str]) -> bool:
    """Install from the start mapping: read and validate `TASKBOT_API_STANDALONE_RUNS`.

    An invalid value raises `ValueError` naming the variable. Returns whether the routes were
    registered.
    """
    return install(app, enabled=standalone_runs.switch_enabled(environ))
