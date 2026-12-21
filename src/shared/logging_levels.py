"""Read-only view of the logging levels a run applies: `effective_run_levels`.

It mirrors what `configure_logging` does with `LOG_LEVEL` and `LOG_FILE_LEVEL`, applied to
the environment that the worker passes to a run (`api_worker.bootstrap_environment` keeps
a key only when its value is not blank). Only level names leave this module: a value that
is not a level name is reported as unrecognized and is never echoed. Rotation, retention,
compression and paths are storage settings and are never read here (Parity Q10c).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

LEVEL_NAMES = frozenset(
    {"TRACE", "DEBUG", "INFO", "SUCCESS", "WARNING", "ERROR", "CRITICAL"}
)
# `api_server.py` passes `log_level="info"` to Uvicorn; `taskbot_serve.py` sets the
# launcher-output logger to `logging.INFO`. A test pins both names.
API_SERVER_LEVEL = "INFO"
LAUNCHER_OUTPUT_LEVEL = "INFO"

DEFAULT_CONSOLE_LEVEL = "INFO"
DEFAULT_FILE_LEVEL = "DEBUG"

Origin = Literal["default", "configured", "fixed", "unrecognized"]


@dataclass(frozen=True, slots=True)
class LevelSetting:
    """`level` is a level name, or None when the configured value is not one."""

    level: str | None
    origin: Origin


@dataclass(frozen=True, slots=True)
class RunLevels:
    console: LevelSetting
    files: LevelSetting


def _resolve(environ: Mapping[str, str], key: str, default: str) -> LevelSetting:
    raw = environ.get(key, "")
    if not raw.strip():
        # A blank value never reaches the run child, so the run's default applies.
        return LevelSetting(default, "default")
    # configure_logging upper-cases the value as it is, without stripping it.
    name = raw.upper()
    if name in LEVEL_NAMES:
        return LevelSetting(name, "configured")
    return LevelSetting(None, "unrecognized")


def effective_run_levels(environ: Mapping[str, str]) -> RunLevels:
    """The console and file levels a run would apply for this environment mapping."""
    return RunLevels(
        console=_resolve(environ, "LOG_LEVEL", DEFAULT_CONSOLE_LEVEL),
        files=_resolve(environ, "LOG_FILE_LEVEL", DEFAULT_FILE_LEVEL),
    )
