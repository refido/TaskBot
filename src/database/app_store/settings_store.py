"""The single row of runtime settings: `RuntimeSettings`, `read_settings`, `update_settings`.

These replace six `.env` values (`URL_APPLICATION`, `HEADLESS`, `MASK`,
`MAX_CONCURRENT_ACCOUNTS` and the two pacing values) plus the API's own limits. A change
raises `version` and writes its old and new values to `runtime_setting_history`.

The four wait times are columns of migration 013. Without it they read as None, runs keep
the default waits and only a change of a wait is refused (`WaitSettingsNotInstalledError`).
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from src.database.app_store.run_store import cancel_disabled_database_runs
from src.shared.wait_times import WAIT_FIELDS

if TYPE_CHECKING:
    from src.database.app_store.connection import Cursor

_BASE_FIELDS = (
    "url_application",
    "headless",
    "mask_nik",
    "max_concurrent_accounts",
    "customer_update_min_interval_seconds",
    "customer_update_jitter_seconds",
    "max_batch_size",
    "batch_retention_days",
    "max_attempts",
    "database_queue_enabled",
)
SETTING_FIELDS = (*_BASE_FIELDS, *WAIT_FIELDS)


class WaitSettingsNotInstalledError(RuntimeError):
    """The wait time columns of migration 013 are not in this database."""


@dataclass(frozen=True, slots=True)
class RuntimeSettings:
    url_application: str
    headless: bool
    mask_nik: bool
    max_concurrent_accounts: int | None
    customer_update_min_interval_seconds: float
    customer_update_jitter_seconds: float
    max_batch_size: int
    batch_retention_days: int
    max_attempts: int
    database_queue_enabled: bool
    version: int
    updated_at: datetime
    # None until migration 013 is installed. The page code then keeps its defaults.
    wait_puzzle_result_seconds: float | None = None
    wait_puzzle_image_seconds: float | None = None
    wait_sale_result_seconds: float | None = None
    wait_login_stock_seconds: float | None = None

    def values(self) -> dict[str, object]:
        return {field: getattr(self, field) for field in SETTING_FIELDS}


# Column names come from the fixed SETTING_FIELDS, never from a request. The waits are read
# from the row as a document, so one statement works with and without migration 013.
_SELECT = (
    f"SELECT {', '.join(_BASE_FIELDS)}, version, updated_at, "
    + ", ".join(
        f"(to_jsonb(runtime_setting) ->> '{field}')::double precision"
        for field in WAIT_FIELDS
    )
    + " FROM taskbot_app.runtime_setting"
)


def _from_row(row: tuple[object, ...]) -> RuntimeSettings:
    fields = (*_BASE_FIELDS, "version", "updated_at", *WAIT_FIELDS)
    values = dict(zip(fields, row, strict=True))
    for key in (
        "customer_update_min_interval_seconds",
        "customer_update_jitter_seconds",
    ):
        value = values[key]
        if isinstance(value, Decimal):
            values[key] = float(value)
    return RuntimeSettings(**values)  # type: ignore[arg-type]  # column types match the fields


def read_settings(cursor: Cursor, *, for_update: bool = False) -> RuntimeSettings:
    query = f"{_SELECT} FOR UPDATE" if for_update else _SELECT
    cursor.execute(query)
    row = cursor.fetchone()
    if row is None:
        raise LookupError(
            "taskbot_app.runtime_setting has no row; apply db_query/migrations/004-taskbot-app.sql."
        )
    return _from_row(row)


def update_settings(
    cursor: Cursor, changes: Mapping[str, object], *, expected_version: int
) -> RuntimeSettings | None:
    """Apply validated `changes`; return None when `expected_version` is not current."""
    unknown = set(changes) - set(SETTING_FIELDS)
    if unknown:
        raise ValueError(f"Unknown settings: {', '.join(sorted(unknown))}")
    current = read_settings(cursor, for_update=True)
    if current.version != expected_version:
        return None
    before = current.values()
    if any(before[field] is None for field in WAIT_FIELDS if field in changes):
        raise WaitSettingsNotInstalledError(
            "Apply db_query/migrations/013-wait-times.sql to change a wait time."
        )
    effective = {key: value for key, value in changes.items() if before[key] != value}
    if not effective:
        return current
    # Keys were checked against SETTING_FIELDS above.
    assignments = ", ".join(f"{key} = %s" for key in effective)
    cursor.execute(
        f"UPDATE taskbot_app.runtime_setting SET {assignments}, "
        "version = version + 1, updated_at = now() RETURNING version",
        list(effective.values()),
    )
    (version,) = cursor.fetchone()
    history = {
        key: {"old": before[key], "new": value} for key, value in effective.items()
    }
    cursor.execute(
        "INSERT INTO taskbot_app.runtime_setting_history (version, changes) VALUES (%s, %s)",
        (version, json.dumps(history)),
    )
    if effective.get("database_queue_enabled") is False:
        cancel_disabled_database_runs(cursor)
    return read_settings(cursor)


def settings_history(cursor: Cursor, *, limit: int) -> list[dict[str, object]]:
    cursor.execute(
        "SELECT version, changed_at, changes FROM taskbot_app.runtime_setting_history "
        "ORDER BY version DESC LIMIT %s",
        (limit,),
    )
    return [
        {"version": version, "changed_at": changed_at, "changes": changes}
        for version, changed_at, changes in cursor.fetchall()
    ]
