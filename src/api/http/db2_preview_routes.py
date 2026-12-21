"""DB2 customer-selection preview routes, behind `TASKBOT_API_DB2_PREVIEW=0` (Parity P9).

Read-only: every read uses the preview login, so the queue never changes. All routes are
bearer-only and answer `Cache-Control: no-store`. Rows follow `mask_nik`; the comparison
routes return counts only. `register_db2_preview` adds the routes only when the switch is
on, so with the switch off the routes answer 404 and the OpenAPI document is unchanged.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Coroutine, Mapping
from datetime import date, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Body, Depends, FastAPI, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.base import RequestResponseEndpoint

from src.api.http.auth import require_token
from src.api.http.errors import ERROR_RESPONSES
from src.api.http.models import ErrorResponse, QueuePreviewRowOut
from src.api.http.routes import CUSTOMER_VIEW_ERRORS, Context, OperatorPath, Responses
from src.controllers import db2_preview
from src.controllers.db2_preview import (
    MAX_MANUAL_ENTRIES,
    MAX_SALES,
    Area,
    Db2PreviewState,
    OutsideState,
)
from src.database.db2_preview_views import MAX_OFFSET, PAGE_LIMIT

SWITCH = "TASKBOT_API_DB2_PREVIEW"
_OFF = {"", "0", "false"}
_ON = {"1", "true"}
_STRICT = ConfigDict(extra="forbid", strict=True)

_COMPARISON_ERRORS: Responses = {
    **CUSTOMER_VIEW_ERRORS,
    409: {
        "model": ErrorResponse,
        "description": (
            "`comparison_open` (this operator already has one) or `wib_day_changed`."
        ),
    },
}
_NO_COMPARISON: Responses = {
    404: {
        "model": ErrorResponse,
        "description": "`comparison_not_found`: unknown, expired or lost on a restart.",
    },
    503: CUSTOMER_VIEW_ERRORS[503],
}


def db2_preview_enabled(environ: Mapping[str, str] | None) -> bool:
    """The capability switch: off unless `TASKBOT_API_DB2_PREVIEW` is 1 or true.

    Only the given mapping is read, never the process environment or `.env`; `None`
    means off.
    """
    value = (environ or {}).get(SWITCH, "").strip().casefold()
    if value not in _OFF | _ON:
        raise ValueError(f"{SWITCH} must be 1, 0, TRUE or FALSE.")
    return value in _ON


# --- Models -------------------------------------------------------------------------------


class Db2PreviewOut(BaseModel):
    business_day: date = Field(
        description="WIB date used by DB2.", examples=["2026-12-01"]
    )
    area: Area
    first_processing_day: bool
    eligible_count: int = Field(description="Eligible rows in the whole list.")
    review_count: int = Field(description="Rows held for review in the whole list.")
    total_count: int = Field(description="All rows of the selected area.")
    outside_gate: str | None = Field(
        description="The CLI's gate text for the outside area, otherwise null.",
        examples=["Next outside sale would exceed 50%"],
    )
    outside_target_reached: bool | None = Field(
        description="Whether current or projected outside sales reach the 30% monthly "
        "target. Null for the inside area."
    )
    limit: int
    offset: int
    order_token: str = Field(
        description=(
            "An opaque token of the whole ordered list. A different token on another "
            "page means the list changed between pages."
        ),
        examples=["3f9c1a5b7d2e4f60a8b1c3d5e7f90214"],
    )
    rows: list[QueuePreviewRowOut] = Field(
        description="Up to 200 rows in DB2 order, eligible first. Numbers follow mask_nik."
    )


class _OutsideInputs(BaseModel):
    model_config = _STRICT
    area: Area = "inside"
    first_processing_day: bool = False
    inside_sales: int | None = Field(
        default=None,
        ge=0,
        le=MAX_SALES,
        description="Outside area only, then required: confirmed inside sales this WIB month.",
    )
    outside_sales: int | None = Field(
        default=None,
        ge=0,
        le=MAX_SALES,
        description="Outside area only, then required: confirmed outside sales this WIB month.",
    )
    outside_state: OutsideState | None = Field(
        default=None,
        description="Outside area only, then required: whether outside selection closed.",
    )


class Db2ManualComparisonIn(_OutsideInputs):
    customer_numbers: str = Field(
        max_length=1_000_000,
        description=(
            f"One comma-separated string of at most {MAX_MANUAL_ENTRIES} decimal "
            "customer numbers. It is never stored, logged or returned."
        ),
        examples=["0000000000000001,0000000000000002"],
    )


class ReasonCountOut(BaseModel):
    reason: str
    count: int


class Db2ManualComparisonOut(BaseModel):
    business_day: date
    area: Area
    manual_entries: int
    duplicate_entries: int
    eligible_preview: int
    compared_prefix: int
    shared: int
    manual_only: int
    preview_only: int
    manual_only_reasons: list[ReasonCountOut]
    relative_order: Literal["matches", "differs"]
    exact_match: bool


class Db2DayComparisonIn(_OutsideInputs):
    pass


class Db2DayComparisonOpenedOut(BaseModel):
    comparison_id: uuid.UUID
    business_day: date
    eligible_count: int
    expires_at: datetime = Field(
        description="The end of the WIB day or 12 hours after opening, whichever is first."
    )


class Db2DayComparisonCloseIn(BaseModel):
    model_config = _STRICT
    inside_sales: int | None = Field(default=None, ge=0, le=MAX_SALES)
    outside_sales: int | None = Field(default=None, ge=0, le=MAX_SALES)
    outside_state: OutsideState | None = None


class Db2DayComparisonOut(BaseModel):
    business_day: date
    area: Area
    eligible_before: int
    eligible_after: int
    added: int
    removed: int
    removal_reasons: list[ReasonCountOut]
    reason_changed: int = Field(
        description="Retained customers whose eligibility reason changed."
    )
    retained_same_reason: int
    relative_order: Literal["unchanged", "changed"]


# --- Validation errors without request data ----------------------------------------------

_BODY_FIELDS = (
    set(Db2ManualComparisonIn.model_fields)
    | set(Db2DayComparisonIn.model_fields)
    | set(Db2DayComparisonCloseIn.model_fields)
)


def _scrub(errors: list[Any]) -> list[dict[str, Any]]:
    """Keep each error's type and a location of known fields; drop input values and keys."""
    scrubbed = []
    for error in errors:
        loc = tuple(error.get("loc", ()))
        if loc[:1] == ("body",) and (len(loc) < 2 or loc[1] not in _BODY_FIELDS):
            loc = loc[:1]
        scrubbed.append({"loc": loc[:2], "type": error.get("type", "invalid")})
    return scrubbed


class _SafeValidationRoute(APIRoute):
    """Rebuild a validation error so an unknown body key or a value never reaches the reply."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        original = super().get_route_handler()

        async def handler(request: Request) -> Response:
            try:
                return await original(request)
            except RequestValidationError as exc:
                raise RequestValidationError(_scrub(list(exc.errors()))) from None

        return handler


router = APIRouter(
    prefix="/v1",
    tags=["db2-preview"],
    dependencies=[Depends(require_token)],
    responses=ERROR_RESPONSES,
    route_class=_SafeValidationRoute,
)
_NO_STORE = {
    "headers": {
        "Cache-Control": {
            "description": "These responses are never stored in a cache.",
            "schema": {"type": "string", "example": "no-store"},
        }
    }
}


def _state(request: Request) -> Db2PreviewState:
    state: Db2PreviewState = request.app.state.db2_preview
    return state


@router.get(
    "/operators/{operator_id}/db2-preview",
    response_model=Db2PreviewOut,
    summary="Preview the DB2 customer selection for either area",
    description=(
        "Read-only, like the terminal preview. The outside area requires the monthly "
        "sales and the outside state; the inside area refuses them. Each page is a fresh "
        "snapshot: a changed `order_token` or count shows the list moved between pages."
    ),
    responses={**CUSTOMER_VIEW_ERRORS, 200: _NO_STORE},
)
def read_db2_preview(
    context: Context,
    request: Request,
    operator_id: OperatorPath,
    response: Response,
    area: Annotated[Area, Query(description="The area to preview.")] = "inside",
    first_processing_day: Annotated[
        bool, Query(description="Today is the operator's first processing day.")
    ] = False,
    inside_sales: Annotated[int | None, Query(ge=0, le=MAX_SALES)] = None,
    outside_sales: Annotated[int | None, Query(ge=0, le=MAX_SALES)] = None,
    outside_state: Annotated[OutsideState | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=PAGE_LIMIT)] = 100,
    offset: Annotated[int, Query(ge=0, le=MAX_OFFSET)] = 0,
) -> Db2PreviewOut:
    result = db2_preview.preview_page(
        context,
        _state(request),
        operator_id,
        area=area,
        first_processing_day=first_processing_day,
        inside_sales=inside_sales,
        outside_sales=outside_sales,
        outside_state=outside_state,
        limit=limit,
        offset=offset,
    )
    response.headers["Cache-Control"] = "no-store"
    return Db2PreviewOut.model_validate(result, from_attributes=True)


@router.post(
    "/operators/{operator_id}/db2-preview/manual-comparison",
    response_model=Db2ManualComparisonOut,
    summary="Compare a manual list with the DB2 preview (counts only)",
    description=(
        "The list is sent in the body so it never appears in a URL or an access log. "
        "It is never stored, logged or returned, and the answer holds counts only."
    ),
    responses={**CUSTOMER_VIEW_ERRORS, 200: _NO_STORE},
)
def compare_manual_list(
    context: Context,
    operator_id: OperatorPath,
    body: Db2ManualComparisonIn,
    response: Response,
) -> Db2ManualComparisonOut:
    result = db2_preview.manual_comparison(
        context,
        operator_id,
        area=body.area,
        first_processing_day=body.first_processing_day,
        inside_sales=body.inside_sales,
        outside_sales=body.outside_sales,
        outside_state=body.outside_state,
        customer_numbers=body.customer_numbers,
    )
    response.headers["Cache-Control"] = "no-store"
    return Db2ManualComparisonOut.model_validate(result, from_attributes=True)


@router.post(
    "/operators/{operator_id}/db2-preview/day-comparisons",
    response_model=Db2DayComparisonOpenedOut,
    status_code=201,
    summary="Open a same-day comparison (keeps keyed fingerprints in API memory)",
    description=(
        "Reads the opening snapshot. One comparison per operator; it expires at the end "
        "of the WIB day or after 12 hours, and an API restart discards it."
    ),
    responses={**_COMPARISON_ERRORS, 201: _NO_STORE},
)
def open_day_comparison(
    context: Context,
    request: Request,
    operator_id: OperatorPath,
    body: Db2DayComparisonIn,
    response: Response,
) -> Db2DayComparisonOpenedOut:
    result = db2_preview.open_day_comparison(
        context,
        _state(request),
        operator_id,
        area=body.area,
        first_processing_day=body.first_processing_day,
        inside_sales=body.inside_sales,
        outside_sales=body.outside_sales,
        outside_state=body.outside_state,
    )
    response.headers["Cache-Control"] = "no-store"
    return Db2DayComparisonOpenedOut.model_validate(result, from_attributes=True)


@router.post(
    "/db2-preview/day-comparisons/{comparison_id}/close",
    response_model=Db2DayComparisonOut,
    summary="Close a same-day comparison and show the aggregate changes",
    description=(
        "Run the final database sync first. The outside area needs the closing sales "
        "and state. A closing read on another WIB day answers 409 `wib_day_changed` and "
        "discards the comparison."
    ),
    responses={**_COMPARISON_ERRORS, **_NO_COMPARISON, 200: _NO_STORE},
)
def close_day_comparison(
    context: Context,
    request: Request,
    comparison_id: uuid.UUID,
    response: Response,
    body: Annotated[Db2DayComparisonCloseIn | None, Body()] = None,
) -> Db2DayComparisonOut:
    closing = body or Db2DayComparisonCloseIn()
    result = db2_preview.close_day_comparison(
        context,
        _state(request),
        comparison_id,
        inside_sales=closing.inside_sales,
        outside_sales=closing.outside_sales,
        outside_state=closing.outside_state,
    )
    response.headers["Cache-Control"] = "no-store"
    return Db2DayComparisonOut.model_validate(result, from_attributes=True)


@router.delete(
    "/db2-preview/day-comparisons/{comparison_id}",
    status_code=204,
    summary="Discard an open same-day comparison",
    responses={204: _NO_STORE, **_NO_COMPARISON},
)
def discard_day_comparison(
    request: Request, comparison_id: uuid.UUID, response: Response
) -> Response:
    db2_preview.discard_day_comparison(_state(request), comparison_id)
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


# --- Registration -------------------------------------------------------------------------


def is_db2_preview_path(path: str) -> bool:
    return path.startswith("/v1/db2-preview/") or (
        path.startswith("/v1/operators/") and "/db2-preview" in path
    )


def register_db2_preview(app: FastAPI, environ: Mapping[str, str] | None) -> bool:
    """Add the routes, the state and the no-store guard when the switch is on.

    `environ` is the mapping the API read its settings from; `None` leaves the
    feature off. An unknown switch value raises `ValueError` naming the variable.
    """
    if not db2_preview_enabled(environ):
        return False
    app.state.db2_preview = Db2PreviewState()

    @app.middleware("http")
    async def no_store_db2_preview(
        request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        response = await call_next(request)
        if is_db2_preview_path(request.url.path):
            response.headers["Cache-Control"] = "no-store"
        return response

    app.include_router(router)
    return True
