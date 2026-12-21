"""The bearer-token check: `require_token`. It also declares the OpenAPI security scheme,
so Swagger UI shows the Authorize button."""

from __future__ import annotations

import secrets
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

bearer = HTTPBearer(
    auto_error=False,
    scheme_name="BearerToken",
    description="The value of TASKBOT_API_TOKEN.",
)


def require_token(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> None:
    expected: str = request.app.state.api_token
    if credentials is None or not secrets.compare_digest(
        credentials.credentials.encode("utf-8"), expected.encode("utf-8")
    ):
        raise HTTPException(
            status_code=401,
            detail="Send Authorization: Bearer <TASKBOT_API_TOKEN>.",
            headers={"WWW-Authenticate": "Bearer"},
        )
