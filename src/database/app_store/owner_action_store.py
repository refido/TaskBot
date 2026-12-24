"""Rows of `taskbot_app.owner_action_attempt` (migration 012): the owner's confirmations.

`src/controllers/owner_action.py` owns the rules. The API login may add and read attempts
and call the function that forgets the old ones; it cannot change one.
"""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from src.database.app_store.connection import Cursor
    from src.database.app_store.maintenance_store import Client, Kind

type Refusal = Literal[
    "wrong_passphrase",
    "wrong_text",
    "challenge_expired",
    "challenge_reused",
    "challenge_unknown",
    "challenge_mismatch",
]
type Outcome = Refusal | Literal["accepted", "locked"]


def is_installed(cursor: Cursor) -> bool:
    cursor.execute("SELECT to_regclass('taskbot_app.owner_action_attempt') IS NOT NULL")
    return bool(cursor.fetchone()[0])


def locked_for(cursor: Cursor, failures: int, period: timedelta) -> timedelta | None:
    """How long passphrases stay locked, or None.

    The newest `failures` wrong passphrases lock when they came within `period`. The lock
    lasts one `period` from the newest one. While it lasts no passphrase is checked, so it
    cannot grow, and its failures are too old to count when it ends.
    """
    cursor.execute(
        "SELECT max(attempted_at) + %(period)s - clock_timestamp() FROM ("
        "SELECT attempted_at FROM taskbot_app.owner_action_attempt "
        "WHERE outcome = 'wrong_passphrase' ORDER BY attempted_at DESC LIMIT %(failures)s"
        ") AS newest HAVING count(*) = %(failures)s "
        "AND max(attempted_at) - min(attempted_at) < %(period)s "
        "AND max(attempted_at) + %(period)s > clock_timestamp()",
        {"period": period, "failures": failures},
    )
    row = cursor.fetchone()
    return None if row is None else row[0]


def record(
    cursor: Cursor,
    *,
    action: Kind,
    operator_id: str,
    outcome: Outcome,
    client: Client,
    windows_account: str,
) -> None:
    """Add one attempt, and forget those older than the 90 days of the migration."""
    cursor.execute(
        "INSERT INTO taskbot_app.owner_action_attempt "
        "(action, operator_id, outcome, client_label, windows_account) "
        "VALUES (%s, %s, %s, %s, %s)",
        (action, operator_id, outcome, client, windows_account),
    )
    cursor.execute("SELECT taskbot_app.purge_owner_action_attempts()")
