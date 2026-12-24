"""Use-case errors, mapped to HTTP status codes by `src/api/http/errors.py`.

Messages never contain a customer number, email, PIN, token or file path.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any


class ControllerError(Exception):
    code = "error"

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        items: Sequence[dict[str, Any]] = (),
    ) -> None:
        super().__init__(message)
        self.message = message
        if code is not None:
            self.code = code
        self.items = list(items)


class ForbiddenError(ControllerError):
    code = "forbidden"


class NotFoundError(ControllerError):
    code = "not_found"


class ConflictError(ControllerError):
    code = "conflict"


class PreconditionFailedError(ControllerError):
    code = "version_mismatch"


class InvalidInputError(ControllerError):
    code = "invalid_input"


class UnavailableError(ControllerError):
    code = "database_unavailable"


class LockedError(ControllerError):
    """Too many wrong tries. `retry_after` is the number of seconds until the next one."""

    code = "locked"

    def __init__(self, message: str, *, code: str, retry_after: int) -> None:
        super().__init__(message, code=code)
        self.retry_after = retry_after
