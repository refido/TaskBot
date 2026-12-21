"""Runtime settings use cases: read, change with a version check, and history."""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import TypeIs
from urllib.parse import urlsplit

from src.controllers.context import ControllerContext
from src.controllers.errors import InvalidInputError, PreconditionFailedError
from src.database.app_store import settings_store
from src.database.app_store.settings_store import SETTING_FIELDS, RuntimeSettings

_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def get_settings(context: ControllerContext) -> RuntimeSettings:
    with context.transaction() as cursor:
        return settings_store.read_settings(cursor)


def update_settings(
    context: ControllerContext, changes: Mapping[str, object], *, expected_version: int
) -> RuntimeSettings:
    problems = [
        {"field": field, "reason": reason}
        for field, value in changes.items()
        if (reason := _problem(field, value)) is not None
    ]
    if problems:
        raise InvalidInputError(
            f"{len(problems)} settings are invalid.",
            code="invalid_settings",
            items=problems,
        )
    with context.transaction() as cursor:
        updated = settings_store.update_settings(
            cursor, changes, expected_version=expected_version
        )
    if updated is None:
        raise PreconditionFailedError(
            "The settings changed since they were read. Read them again and retry."
        )
    return updated


def settings_history(
    context: ControllerContext, *, limit: int
) -> list[dict[str, object]]:
    with context.transaction() as cursor:
        return settings_store.settings_history(cursor, limit=limit)


def validate_url(value: str) -> str | None:
    """`https://` required; plain `http://` only for a loopback host such as the dummy shop."""
    if any(character.isspace() for character in value):
        return "not_a_url"
    parts = urlsplit(value)
    if not parts.netloc or parts.hostname is None:
        return "not_a_url"
    if parts.scheme == "https":
        return None
    if parts.scheme == "http" and parts.hostname in _LOOPBACK_HOSTS:
        return None
    return "https_required"


def _problem(field: str, value: object) -> str | None:
    if field not in SETTING_FIELDS:
        return "unknown_setting"
    if field == "url_application":
        return "not_a_url" if not isinstance(value, str) else validate_url(value)
    if field in {"headless", "mask_nik", "database_queue_enabled"}:
        return None if isinstance(value, bool) else "not_a_boolean"
    if field == "max_concurrent_accounts":
        if value is None:
            return None
        return None if _is_int(value) and value > 0 else "must_be_positive"
    if field in {
        "customer_update_min_interval_seconds",
        "customer_update_jitter_seconds",
    }:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return "not_a_number"
        return None if math.isfinite(value) and value >= 0 else "must_be_non_negative"
    limits = {
        "max_batch_size": (1, 50_000),
        "batch_retention_days": (1, 3650),
        "max_attempts": (1, 10),
    }
    low, high = limits[field]
    if not _is_int(value):
        return "not_an_integer"
    return None if low <= value <= high else "out_of_range"


def _is_int(value: object) -> TypeIs[int]:
    return isinstance(value, int) and not isinstance(value, bool)
