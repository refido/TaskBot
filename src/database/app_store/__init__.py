"""SQL for the operator API schema `taskbot_app` (settings, operators, batches, runs).

The schema itself is `db_query/migrations/004-taskbot-app.sql`. Each function takes an open cursor and
leaves the transaction to its caller, so a controller can combine several in one commit.
Used by `src/controllers/` and the worker. Customer numbers are stored only in
`batch_item.customer_number`; every count and summary here is number-free.
"""

from src.database.app_store.connection import AppDatabase, Cursor
from src.database.app_store.settings_store import (
    SETTING_FIELDS,
    RuntimeSettings,
    read_settings,
    update_settings,
)

__all__ = [
    "SETTING_FIELDS",
    "AppDatabase",
    "Cursor",
    "RuntimeSettings",
    "read_settings",
    "update_settings",
]
