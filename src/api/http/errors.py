"""Error responses: one shape for every failure, and no request values in it.

FastAPI's default 422 handler returns Pydantic's `input` for each error, which would echo a
customer number or PIN back (plan finding F270). `validation_error` replaces it and keeps
only the field path and the error type.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, MutableMapping
from collections.abc import Set as AbstractSet
from typing import Any
from urllib.parse import unquote

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from src.api.http.models import (
    AnomalyReturnIn,
    CorrectionIn,
    CustomerSearchIn,
    DedupeApprovalIn,
    DedupeConfirmIn,
    DedupePlanIn,
    ErrorItem,
    ErrorResponse,
    MaintenanceConfirmIn,
    OwnerChallengeIn,
    OwnerConfirmationIn,
    RekapCaptureIn,
)
from src.controllers import (
    ConflictError,
    ControllerError,
    ForbiddenError,
    InvalidInputError,
    LockedError,
    NotFoundError,
    PreconditionFailedError,
    UnavailableError,
)

MAX_BODY_BYTES = 1024 * 1024
_STATUS = (
    (ForbiddenError, 403),
    (NotFoundError, 404),
    (ConflictError, 409),
    (PreconditionFailedError, 412),
    (InvalidInputError, 422),
    (LockedError, 429),
    (UnavailableError, 503),
)

ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    401: {"model": ErrorResponse, "description": "Missing or wrong bearer token."},
    422: {"model": ErrorResponse, "description": "The request is malformed."},
    503: {"model": ErrorResponse, "description": "The database is unavailable."},
}


def error_json(
    status: int,
    code: str,
    message: str,
    items: list[dict[str, Any]] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    shaped = [ErrorItem.model_validate(item).model_dump() for item in items or []]
    body = {"error": {"code": code, "message": message, "items": shaped}}
    return JSONResponse(status_code=status, content=body, headers=headers)


def install_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(ControllerError, _controller_error)  # type: ignore[arg-type]  # Starlette types handlers loosely
    app.add_exception_handler(RequestValidationError, validation_error)  # type: ignore[arg-type]  # Starlette types handlers loosely
    app.add_exception_handler(StarletteHTTPException, _http_error)  # type: ignore[arg-type]  # Starlette types handlers loosely


async def _controller_error(_: Request, exc: ControllerError) -> JSONResponse:
    status = next((code for kind, code in _STATUS if isinstance(exc, kind)), 500)
    headers = (
        {"Retry-After": str(exc.retry_after)} if isinstance(exc, LockedError) else None
    )
    return error_json(status, exc.code, exc.message, exc.items, headers)


_OWNER_ACTIONS = frozenset({"owner-actions", "session-exports", "rekap-captures"})


def is_owner_action_path(path: str) -> bool:
    """A route of the owner's confirmation, whose body may hold the passphrase."""
    return not _OWNER_ACTIONS.isdisjoint(unquote(path.split("?", 1)[0]).split("/"))


async def validation_error(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    items = []
    for error in exc.errors():
        parts = error.get("loc", ())
        fields: AbstractSet[str] | None = None
        if request.url.path == "/v1/customers/search":
            fields = CustomerSearchIn.model_fields.keys()
        elif request.url.path == "/v1/deduplication/plans":
            fields = (
                DedupePlanIn.model_fields.keys() | DedupeApprovalIn.model_fields.keys()
            )
        elif request.url.path.startswith("/v1/deduplication/plans/"):
            fields = DedupeConfirmIn.model_fields.keys()
        elif "/anomalies/" in request.url.path:
            fields = AnomalyReturnIn.model_fields.keys()
        elif request.url.path.startswith("/v1/recovery/"):
            fields = CorrectionIn.model_fields.keys()
        elif request.url.path.endswith(("/database/init", "/sync-report")):
            fields = MaintenanceConfirmIn.model_fields.keys()
        elif is_owner_action_path(request.url.path):
            fields = (
                OwnerChallengeIn.model_fields.keys()
                | OwnerConfirmationIn.model_fields.keys()
                | RekapCaptureIn.model_fields.keys()
            )
        if fields is not None and parts[:1] == ("body",):
            # Extra JSON keys are request data too. Keep known fields and list indexes.
            parts = (
                parts[1:2]
                + tuple(
                    part
                    for part in parts[2:]
                    if isinstance(part, int) or part in fields
                )
                if len(parts) > 1 and parts[1] in fields
                else ()
            )
        location = [str(part) for part in parts if part != "body"]
        if (
            request.url.path == "/v1/runs"
            and len(location) > 1
            and location[0] in {"batch_ids", "customer_numbers", "outside_sales"}
        ):
            del location[1]  # The operator map key is request data.
        items.append(
            {
                "field": ".".join(location) or None,
                "reason": error.get("type", "invalid"),
            }
        )
    return error_json(
        422, "invalid_request", f"{len(items)} request fields are invalid.", items
    )


async def _http_error(_: Request, exc: StarletteHTTPException) -> JSONResponse:
    codes = {
        401: "unauthorized",
        404: "not_found",
        405: "method_not_allowed",
        413: "too_large",
    }
    message = exc.detail if isinstance(exc.detail, str) else "Request failed."
    return error_json(
        exc.status_code,
        codes.get(exc.status_code, "http_error"),
        message,
        headers=dict(exc.headers) if exc.headers else None,
    )


Receive = Callable[[], Awaitable[MutableMapping[str, Any]]]
Send = Callable[[MutableMapping[str, Any]], Awaitable[None]]
ASGIApp = Callable[[MutableMapping[str, Any], Receive, Send], Awaitable[None]]


class BodyLimitMiddleware:
    """Answer 413 before a body over `MAX_BODY_BYTES` is read into memory."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(
        self, scope: MutableMapping[str, Any], receive: Receive, send: Send
    ) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = dict(scope.get("headers") or [])
        declared = headers.get(b"content-length")
        if declared is not None and (
            not declared.isdigit() or int(declared) > MAX_BODY_BYTES
        ):
            await _too_large(scope, receive, send)
            return
        received = 0

        async def limited_receive() -> MutableMapping[str, Any]:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > MAX_BODY_BYTES:
                    raise _BodyTooLargeError
            return message

        try:
            await self.app(scope, limited_receive, send)
        except _BodyTooLargeError:
            await _too_large(scope, receive, send)


class _BodyTooLargeError(Exception):
    pass


async def _too_large(
    scope: MutableMapping[str, Any], receive: Receive, send: Send
) -> None:
    response = error_json(413, "too_large", "The request body is larger than 1 MiB.")
    await response(scope, receive, send)
