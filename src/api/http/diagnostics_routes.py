"""Read-only diagnostics: `GET /v1/diagnostics/logging` (Parity Q10a, LG1).

The route exists only when `TASKBOT_API_DIAGNOSTICS` is 1 or TRUE in the mapping the API
process loaded at start; otherwise it is not registered at all, so the response is the
same 404 as for any unknown path and the OpenAPI document is unchanged. It shows level
names and where each came from, never a raw value, path or secret.
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import Literal

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from src.api.http.auth import require_token
from src.api.http.errors import ERROR_RESPONSES
from src.shared.logging_levels import (
    API_SERVER_LEVEL,
    LAUNCHER_OUTPUT_LEVEL,
    LevelSetting,
    effective_run_levels,
)

PREFIX = "/v1/diagnostics"
SWITCH = "TASKBOT_API_DIAGNOSTICS"
# The only keys the route reads. Nothing else from the start mapping is kept.
_KEYS = (SWITCH, "LOG_LEVEL", "LOG_FILE_LEVEL")

LevelName = Literal["TRACE", "DEBUG", "INFO", "SUCCESS", "WARNING", "ERROR", "CRITICAL"]
LevelOrigin = Literal["default", "configured", "fixed", "unrecognized"]


class LevelView(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)

    level: LevelName | None = Field(
        description="The level name, or null when the configured value is not a level."
    )
    origin: LevelOrigin = Field(
        description="default: nothing set; configured: set in the configuration; "
        "fixed: not configurable; unrecognized: set to something that is not a level."
    )


class RunLogLevels(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)

    console: LevelView
    files: LevelView


class LoggingLevels(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)

    source: Literal["api_process_configuration"] = Field(
        description="The levels come from the configuration the API process read at "
        "start, not from a run that is already going."
    )
    run_logs: RunLogLevels
    api_server: LevelView
    launcher_output: LevelView


def diagnostics_enabled(environ: Mapping[str, str]) -> bool:
    return environ.get(SWITCH, "").strip().casefold() in {"1", "true"}


def check_switch(environ: Mapping[str, str]) -> None:
    """Refuse a switch value other than 0, 1, TRUE or FALSE (blank is 0), naming the variable."""
    value = environ.get(SWITCH, "").strip().casefold() or "0"
    if value not in {"0", "1", "true", "false"}:
        raise ValueError(f"{SWITCH} must be 1, 0, TRUE or FALSE.")


def _view(setting: LevelSetting) -> LevelView:
    return LevelView.model_validate({"level": setting.level, "origin": setting.origin})


router = APIRouter(
    prefix=PREFIX,
    tags=["diagnostics"],
    dependencies=[Depends(require_token)],
    responses=ERROR_RESPONSES,
)


@router.get(
    "/logging",
    summary="Show the effective logging levels",
    description=(
        "Read-only. Shows the levels from the configuration the API process read at "
        "start (the worker reads the same one when both are started together). To "
        "change a level, edit the configuration on this PC and restart the backend."
    ),
    responses={
        200: {
            "headers": {
                "Cache-Control": {
                    "description": "Diagnostics cannot be stored in a cache.",
                    "schema": {"type": "string", "example": "no-store"},
                }
            }
        }
    },
)
def read_logging_levels(request: Request, response: Response) -> LoggingLevels:
    environ: Mapping[str, str] | None = getattr(
        request.app.state, "diagnostics_environ", None
    )
    if environ is None or not diagnostics_enabled(environ):
        raise HTTPException(404, "Not Found")
    response.headers["Cache-Control"] = "no-store"
    run = effective_run_levels(environ)
    return LoggingLevels(
        source="api_process_configuration",
        run_logs=RunLogLevels(console=_view(run.console), files=_view(run.files)),
        api_server=_view(LevelSetting(API_SERVER_LEVEL, "fixed")),
        launcher_output=_view(LevelSetting(LAUNCHER_OUTPUT_LEVEL, "fixed")),
    )


def register_diagnostics(app: FastAPI, environ: Mapping[str, str]) -> bool:
    """Register the router when the switch is on; return whether it was.

    `environ` is the mapping the API process loaded at start. A read-only snapshot of
    the three keys the route reads is kept, never the rest of the mapping, so a later
    change to the caller's mapping or to `os.environ` is not reflected.
    """
    if not diagnostics_enabled(environ):
        return False
    app.state.diagnostics_environ = MappingProxyType(
        {key: environ[key] for key in _KEYS if key in environ}
    )
    app.include_router(router)
    return True


def install_diagnostics(app: FastAPI, environ: Mapping[str, str]) -> bool:
    """Install from the start mapping: validate the switch, then `register_diagnostics`.

    This is how `create_app` installs the route. An invalid value raises `ValueError` naming
    `TASKBOT_API_DIAGNOSTICS`; `register_diagnostics` alone treats it as off.
    """
    check_switch(environ)
    return register_diagnostics(app, environ)
