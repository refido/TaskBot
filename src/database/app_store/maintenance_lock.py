"""Coordinate sale admission with deduplication without using the batch intake lock."""

from src.database.app_store.connection import Cursor

# PostgreSQL's two-integer advisory-lock space is separate from the bigint
# space used by the existing intake lock. Take this lock before legacy locks.
_KEY = ("taskbot_app.operator_maintenance", 1)
_LEDGER_KEY = ("taskbot_app.operator_maintenance", 2)
_REPORT_KEY = ("taskbot_app.operator_maintenance", 3)


def join(cursor: Cursor) -> None:
    cursor.execute("SELECT pg_advisory_xact_lock_shared(hashtext(%s), %s)", _KEY)


def try_join(cursor: Cursor) -> bool:
    cursor.execute("SELECT pg_try_advisory_xact_lock_shared(hashtext(%s), %s)", _KEY)
    return bool(cursor.fetchone()[0])


def try_exclusive(cursor: Cursor) -> bool:
    cursor.execute("SELECT pg_try_advisory_xact_lock(hashtext(%s), %s)", _KEY)
    return bool(cursor.fetchone()[0])


def lock_ledger(cursor: Cursor) -> None:
    """Serialize maintenance idempotency and cleanup independently of intake."""
    cursor.execute("SELECT pg_advisory_xact_lock(hashtext(%s), %s)", _LEDGER_KEY)


def lock_report_sync(cursor: Cursor) -> None:
    """Let one saved report at a time compare itself with the operator tables.

    Only report synchronizations take it, so runs and deliveries never wait for it.
    """
    cursor.execute("SELECT pg_advisory_xact_lock(hashtext(%s), %s)", _REPORT_KEY)
