"""The three-month anomaly rule: the owner's review list and the return to the queue.

Database Q16 and Q23, DEC-097. A return names one review by its random ID and needs the
fingerprint of the row that the owner saw, so a customer number is never in a URL or a log
line, and an old list cannot return a customer who changed since.
"""

from __future__ import annotations

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Response

from src.api.http.auth import require_token
from src.api.http.errors import ERROR_RESPONSES, error_json
from src.api.http.models import (
    AnomalyListOut,
    AnomalyReturnIn,
    AnomalyReturnOut,
    ErrorResponse,
)
from src.api.http.routes import CUSTOMER_VIEW_ERRORS, Context, OperatorPath
from src.controllers import customer_anomalies
from src.database.customer_anomalies import REVIEW_REASON

PAGE_LIMIT = 200

router = APIRouter(
    prefix="/v1/operators/{operator_id}/anomalies",
    tags=["operators"],
    dependencies=[Depends(require_token)],
    responses=ERROR_RESPONSES,
)


@router.get(
    "",
    response_model=AnomalyListOut,
    summary="List customers held back by the three-month rule",
    description="Customers of this operator, inside and outside Lowokwaru, whose status "
    "was `Max kuota reached` in each of three consecutive complete WIB months without a "
    f"confirmed sale. The queue preview shows them as `{REVIEW_REASON}`. Read-only.",
    responses=CUSTOMER_VIEW_ERRORS,
)
def list_anomalies(
    context: Context,
    operator_id: OperatorPath,
    response: Response,
    limit: Annotated[
        int, Query(ge=1, le=PAGE_LIMIT, description="Maximum rows to return.")
    ] = 100,
    offset: Annotated[
        int, Query(ge=0, le=100_000, description="Rows to skip, oldest streak first.")
    ] = 0,
) -> AnomalyListOut:
    result = customer_anomalies.list_anomalies(
        context, operator_id, limit=limit, offset=offset
    )
    response.headers["Cache-Control"] = "no-store"
    return AnomalyListOut.model_validate(result, from_attributes=True)


@router.post(
    "/{review_id}/return",
    response_model=AnomalyReturnOut,
    summary="Return one reviewed customer to the queue",
    description="The owner's decision for one row of the list. Needs If-Match with the "
    "row's fingerprint. TaskBot does not identify the person: like every data route, this "
    "one trusts the holder of the owner's token. Counting starts again with the next full "
    "WIB month. The same request again returns the first decision.",
    responses={
        **CUSTOMER_VIEW_ERRORS,
        404: {"model": ErrorResponse, "description": "Unknown operator or review."},
        412: {
            "model": ErrorResponse,
            "description": "The customer changed after the review.",
        },
        428: {"model": ErrorResponse, "description": "If-Match is missing."},
    },
)
def return_customer(
    context: Context,
    operator_id: OperatorPath,
    review_id: UUID,
    body: AnomalyReturnIn,
    response: Response,
    if_match: Annotated[
        str | None, Header(alias="If-Match", pattern=r'^"?[0-9a-f]{64}"?$')
    ] = None,
) -> Any:
    if if_match is None:
        return error_json(
            428, "precondition_required", "Send the row's fingerprint in If-Match."
        )
    result = customer_anomalies.return_customer(
        context,
        operator_id,
        review_id,
        fingerprint=if_match.strip('"'),
        source=body.source,
    )
    response.headers["Cache-Control"] = "no-store"
    return result
