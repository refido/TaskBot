"""Authenticated recovery evidence and the per-event customer number reveal."""

from __future__ import annotations

import logging
import uuid
from collections import deque
from dataclasses import replace
from threading import Lock
from time import monotonic
from typing import Annotated
from urllib.parse import unquote

from fastapi import APIRouter, Depends, HTTPException, Path, Request

from src.api.http.auth import require_token
from src.api.http.errors import ERROR_RESPONSES, is_owner_action_path
from src.api.http.models import ErrorResponse
from src.api.http.routes import Context, Responses
from src.controllers import recovery_review
from src.controllers.recovery_review import (
    CustomerNumber,
    RecoveryDetail,
    RecoveryInventory,
)

PREFIX = "/v1/recovery"
_LOG = logging.getLogger("uvicorn.error")
_EVENT = Annotated[uuid.UUID, Path(description="Event ID from the recovery inventory.")]
_NOT_FOUND: Responses = {
    404: {"model": ErrorResponse, "description": "No outstanding event has this ID."}
}
_NO_STORE = {
    "headers": {
        "Cache-Control": {
            "description": "Recovery responses cannot be stored in a cache.",
            "schema": {"type": "string", "example": "no-store"},
        }
    }
}


def is_recovery_path(path: str) -> bool:
    decoded = unquote(path.split("?", 1)[0])
    return decoded == PREFIX or decoded.startswith(f"{PREFIX}/")


class HideRecoveryAccess(logging.Filter):
    """Avoid logging raw URL data, including invalid IDs and arbitrary query strings.

    The same for owner actions: a client may put the passphrase in the URL by mistake.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        return not (
            isinstance(args, tuple)
            and len(args) == 5
            and isinstance(args[2], str)
            and (is_recovery_path(args[2]) or is_owner_action_path(args[2]))
        )


class RevealLimiter:
    """One limit per API process and bearer token, even across multiple GUI windows."""

    limit = 10
    window = 60

    def __init__(self) -> None:
        self._lock = Lock()
        self._requests: deque[float] = deque()
        self._reveals = 0

    def check(self) -> None:
        with self._lock:
            now = monotonic()
            while self._requests and now - self._requests[0] >= self.window:
                self._requests.popleft()
            if len(self._requests) >= self.limit:
                remaining = max(1, int(self.window - (now - self._requests[0])) + 1)
                raise HTTPException(
                    429,
                    "Too many customer number reveals. Try again later.",
                    headers={"Retry-After": str(remaining)},
                )
            self._requests.append(now)

    def record_reveal(self) -> None:
        with self._lock:
            self._reveals += 1
            _LOG.info("Recovery customer number revealed (count=%d)", self._reveals)


router = APIRouter(
    prefix=PREFIX,
    tags=["recovery"],
    dependencies=[Depends(require_token)],
    responses=ERROR_RESPONSES,
)


@router.get(
    "/events",
    summary="List outstanding recovery events and interrupted runs",
    description="Read-only inventory. An incomplete journal scan can leave the outstanding state unknown.",
    responses={200: _NO_STORE},
)
def list_recovery_events(context: Context, request: Request) -> RecoveryInventory:
    return replace(
        recovery_review.list_events(context),
        correction_enabled=getattr(request.app.state, "manual_correction", False),
    )


@router.get(
    "/events/{event_id}",
    summary="Review one outstanding recovery event",
    description="Shows available local evidence. Check the correct operator's Rekap Penjualan before deciding what happened.",
    responses={
        200: _NO_STORE,
        **_NOT_FOUND,
        409: {"model": ErrorResponse, "description": "Ambiguous event ID."},
    },
)
def read_recovery_event(
    event_id: _EVENT, context: Context, request: Request
) -> RecoveryDetail:
    return replace(
        recovery_review.event_detail(context, event_id),
        actions_enabled=getattr(request.app.state, "recovery_actions", False),
        correction_enabled=getattr(request.app.state, "manual_correction", False),
    )


@router.get(
    "/events/{event_id}/customer-number",
    summary="Reveal one recovery customer number",
    description="Returns the number for this event even when masking is on. This endpoint is rate-limited and sends Cache-Control: no-store.",
    responses={
        200: _NO_STORE,
        **_NOT_FOUND,
        409: {"model": ErrorResponse, "description": "Ambiguous event ID."},
        429: {"model": ErrorResponse, "description": "Reveal limit reached."},
    },
)
def reveal_recovery_number(
    event_id: _EVENT, context: Context, request: Request
) -> CustomerNumber:
    limiter: RevealLimiter = request.app.state.recovery_reveal_limiter
    limiter.check()
    result = recovery_review.reveal_customer_number(context, event_id)
    if result.available:
        limiter.record_reveal()
    return result
