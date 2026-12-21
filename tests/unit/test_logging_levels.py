"""The logging-level resolver matches what a run's `configure_logging` applies (LG1)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

import api_worker
from src.shared import logging_levels
from src.shared.logging_levels import effective_run_levels
from src.shared.logging_utils import configure_logging, logger

_KEYS = ("LOG_LEVEL", "LOG_FILE_LEVEL")
_VALID = ("TRACE", "DEBUG", "INFO", "SUCCESS", "WARNING", "ERROR", "CRITICAL")

# (environment, console level, file level); None means the run refuses to start.
_CASES: list[tuple[dict[str, str], str | None, str | None]] = [
    ({}, "INFO", "DEBUG"),
    ({"LOG_LEVEL": ""}, "INFO", "DEBUG"),
    ({"LOG_LEVEL": "   "}, "INFO", "DEBUG"),
    ({"LOG_LEVEL": "warning"}, "WARNING", "DEBUG"),
    ({"LOG_FILE_LEVEL": "error"}, "INFO", "ERROR"),
    ({"LOG_LEVEL": "Trace", "LOG_FILE_LEVEL": "Critical"}, "TRACE", "CRITICAL"),
    *[({"LOG_LEVEL": name}, name, "DEBUG") for name in _VALID],
    *[({"LOG_FILE_LEVEL": name}, "INFO", name) for name in _VALID],
    ({"LOG_LEVEL": "VERBOSE"}, None, "DEBUG"),
    ({"LOG_LEVEL": "10"}, None, "DEBUG"),
    ({"LOG_FILE_LEVEL": "10"}, "INFO", None),
    ({"LOG_LEVEL": " info"}, None, "DEBUG"),
]


def _run_configure_logging(
    environment: dict[str, str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[str, str] | None:
    """What a run child gets from `bootstrap_environment`, then `configure_logging`."""
    for key in _KEYS:
        monkeypatch.delenv(key, raising=False)
    for key, value in api_worker.bootstrap_environment(environment).items():
        if key in _KEYS:
            monkeypatch.setenv(key, value)
    levels: list[str] = []
    real_add = logger.add

    def spy(*args: Any, **kwargs: Any) -> int:
        levels.append(kwargs["level"])
        return real_add(*args, **kwargs)

    monkeypatch.setattr(logger, "add", spy)
    try:
        configure_logging(run_dir=tmp_path / "run")
    except ValueError:
        return None
    finally:
        logger.remove()
    # The sinks are added console first, then the three file sinks at one level.
    assert levels[1:] == [levels[1]] * 3
    return levels[0], levels[1]


@pytest.mark.parametrize(("environment", "console", "files"), _CASES)
def test_resolver_matches_configure_logging(
    environment: dict[str, str],
    console: str | None,
    files: str | None,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    levels = effective_run_levels(environment)
    assert levels.console.level == console
    assert levels.files.level == files
    applied = _run_configure_logging(environment, tmp_path, monkeypatch)
    if console is None or files is None:
        # configure_logging refuses an invalid name when it adds the sink.
        assert applied is None
    else:
        assert applied == (console, files)


def test_origin_names_where_the_level_came_from() -> None:
    absent = effective_run_levels({})
    assert (absent.console.origin, absent.files.origin) == ("default", "default")
    blank = effective_run_levels({"LOG_LEVEL": "  "})
    assert blank.console.origin == "default"
    configured = effective_run_levels({"LOG_LEVEL": "warning"})
    assert configured.console.origin == "configured"
    assert configured.files.origin == "default"
    bad = effective_run_levels({"LOG_LEVEL": "VERBOSE"})
    assert (bad.console.level, bad.console.origin) == (None, "unrecognized")


@pytest.mark.parametrize(
    "secret", ["C:\\Users\\someone\\secret.txt", "tok-" + "z" * 40, "p@ss word"]
)
def test_unrecognized_value_is_never_echoed(secret: str) -> None:
    levels = effective_run_levels({"LOG_LEVEL": secret, "LOG_FILE_LEVEL": secret})
    assert repr(levels).count(secret) == 0
    assert levels.console.level is None
    assert levels.files.level is None


def test_other_logging_settings_are_not_read() -> None:
    class Spy(dict[str, str]):
        def __init__(self) -> None:
            super().__init__(LOG_ROTATION="1 KB", LOG_RETENTION="1 day")
            self.read: list[str] = []

        def get(self, key: str, default: object = None) -> str | None:  # type: ignore[override]
            self.read.append(key)
            return super().get(key, default)  # type: ignore[arg-type]

        def __getitem__(self, key: str) -> str:
            self.read.append(key)
            return super().__getitem__(key)

    spy = Spy()
    effective_run_levels(spy)
    assert set(spy.read) <= set(_KEYS)


def test_the_resolver_ignores_the_process_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LOG_LEVEL", "ERROR")
    monkeypatch.setenv("LOG_FILE_LEVEL", "ERROR")
    levels = effective_run_levels({})
    assert (levels.console.level, levels.files.level) == ("INFO", "DEBUG")
    assert os.environ["LOG_LEVEL"] == "ERROR"


def test_fixed_levels_match_the_servers_that_set_them() -> None:
    assert logging_levels.API_SERVER_LEVEL == "INFO"
    assert logging_levels.LAUNCHER_OUTPUT_LEVEL == "INFO"


def test_fixed_levels_are_what_the_source_files_set() -> None:
    root = Path(__file__).resolve().parents[2]
    server = (root / "api_server.py").read_text(encoding="utf-8")
    assert server.count('log_level="info"') == 2
    launcher = (root / "taskbot_serve.py").read_text(encoding="utf-8")
    assert "setLevel(logging.INFO)" in launcher
