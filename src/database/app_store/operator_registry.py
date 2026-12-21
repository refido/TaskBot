"""The operator registry: `OperatorRecord` and its rows, plus the encrypted credentials.

Replaces `OPERATOR_n_ID`, `NAME_OPERATORS_n`, `EMAIL_n` and `PIN_n`. `legacy_table` is the
operator's quota table (`OPERATOR_n`); its number `n` is the credential slot the worker
uses when it builds the run's in-memory settings.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.database.app_store.connection import Cursor

LEGACY_TABLE_PATTERN = re.compile(r"OPERATOR_([1-9][0-9]{0,5})")


@dataclass(frozen=True, slots=True)
class OperatorRecord:
    operator_id: str
    display_name: str
    legacy_table: str
    active: bool
    has_credentials: bool
    credentials_updated_at: datetime | None
    created_at: datetime
    updated_at: datetime

    @property
    def slot(self) -> int:
        match = LEGACY_TABLE_PATTERN.fullmatch(self.legacy_table)
        if match is None:
            raise ValueError(f"Unexpected operator table {self.legacy_table!r}")
        return int(match.group(1))


@dataclass(frozen=True, slots=True)
class StoredCredentials:
    email_ciphertext: bytes
    pin_ciphertext: bytes
    key_version: int


_SELECT = """
    SELECT o.operator_id, o.display_name, o.legacy_table, o.active,
           c.operator_id IS NOT NULL, c.updated_at, o.created_at, o.updated_at
    FROM taskbot_app.operator AS o
    LEFT JOIN taskbot_app.operator_credential AS c USING (operator_id)
"""


def _record(row: tuple[object, ...]) -> OperatorRecord:
    return OperatorRecord(*row)  # type: ignore[arg-type]  # columns follow the field order


def list_operators(
    cursor: Cursor, *, include_inactive: bool = True
) -> list[OperatorRecord]:
    where = "" if include_inactive else " WHERE o.active"
    cursor.execute(_SELECT + where + " ORDER BY o.legacy_table, o.operator_id")
    rows = cursor.fetchall()
    return sorted(
        (_record(row) for row in rows),
        key=lambda record: (record.slot, record.operator_id),
    )


def get_operator(
    cursor: Cursor, operator_id: str, *, for_update: bool = False
) -> OperatorRecord | None:
    query = _SELECT + " WHERE lower(o.operator_id) = lower(%s)"
    if for_update:
        query += " FOR UPDATE OF o"
    cursor.execute(query, (operator_id,))
    row = cursor.fetchone()
    return None if row is None else _record(row)


def next_legacy_table(cursor: Cursor) -> str:
    cursor.execute("SELECT legacy_table FROM taskbot_app.operator")
    used = {
        int(match.group(1))
        for (table,) in cursor.fetchall()
        if (match := LEGACY_TABLE_PATTERN.fullmatch(table)) is not None
    }
    slot = 1
    while slot in used:
        slot += 1
    return f"OPERATOR_{slot}"


def insert_operator(
    cursor: Cursor,
    *,
    operator_id: str,
    display_name: str,
    legacy_table: str,
    active: bool,
) -> None:
    cursor.execute(
        "INSERT INTO taskbot_app.operator (operator_id, display_name, legacy_table, active) "
        "VALUES (%s, %s, %s, %s)",
        (operator_id, display_name, legacy_table, active),
    )


def update_operator(
    cursor: Cursor, operator_id: str, changes: dict[str, object]
) -> None:
    allowed = {"display_name", "legacy_table", "active"}
    if not changes or set(changes) - allowed:
        raise ValueError("Only display_name, legacy_table and active can change.")
    columns = sorted(changes)
    # The column names come from the fixed allow-list above, never from the request.
    assignments = ", ".join(f"{column} = %s" for column in columns)
    cursor.execute(
        f"UPDATE taskbot_app.operator SET {assignments}, updated_at = now() "
        "WHERE operator_id = %s",
        [*(changes[column] for column in columns), operator_id],
    )


def operator_has_history(cursor: Cursor, operator_id: str) -> bool:
    cursor.execute(
        "SELECT EXISTS (SELECT 1 FROM taskbot_app.run WHERE operator_id = %s) "
        "OR EXISTS (SELECT 1 FROM taskbot_app.customer_batch WHERE operator_id = %s)",
        (operator_id, operator_id),
    )
    (exists,) = cursor.fetchone()
    return bool(exists)


def delete_operator(cursor: Cursor, operator_id: str) -> None:
    cursor.execute(
        "DELETE FROM taskbot_app.operator WHERE operator_id = %s", (operator_id,)
    )


def upsert_credentials(
    cursor: Cursor,
    operator_id: str,
    *,
    email_ciphertext: bytes,
    pin_ciphertext: bytes,
    key_version: int,
) -> None:
    """Write the credentials without reading them back.

    Not `INSERT ... ON CONFLICT DO UPDATE`: reading `EXCLUDED` needs SELECT on the
    ciphertext columns, which the API login must not have. Callers hold the operator row
    lock (`FOR UPDATE`) or insert the operator in the same transaction, so UPDATE-then-
    INSERT cannot race.
    """
    cursor.execute(
        "UPDATE taskbot_app.operator_credential SET email_ciphertext = %s, "
        "pin_ciphertext = %s, key_version = %s, updated_at = now() WHERE operator_id = %s",
        (email_ciphertext, pin_ciphertext, key_version, operator_id),
    )
    if cursor.rowcount == 0:
        cursor.execute(
            "INSERT INTO taskbot_app.operator_credential "
            "(operator_id, email_ciphertext, pin_ciphertext, key_version) "
            "VALUES (%s, %s, %s, %s)",
            (operator_id, email_ciphertext, pin_ciphertext, key_version),
        )


def read_credentials(cursor: Cursor, operator_id: str) -> StoredCredentials | None:
    """Worker only: the API login has no SELECT right on the ciphertext columns."""
    cursor.execute(
        "SELECT email_ciphertext, pin_ciphertext, key_version "
        "FROM taskbot_app.operator_credential WHERE operator_id = %s",
        (operator_id,),
    )
    row = cursor.fetchone()
    if row is None:
        return None
    email, pin, key_version = row
    return StoredCredentials(bytes(email), bytes(pin), int(key_version))
