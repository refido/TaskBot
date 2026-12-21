"""Operator registry use cases: list, create, change, delete, and write credentials.

Replaces editing `OPERATOR_n_ID`, `NAME_OPERATORS_n`, `EMAIL_n` and `PIN_n` in `.env`.
Credentials are write-only: they are encrypted here and only the worker decrypts them.
"""

from __future__ import annotations

import re

import psycopg2

from src.controllers.context import ControllerContext
from src.controllers.errors import ConflictError, InvalidInputError, NotFoundError
from src.database.app_store import operator_registry
from src.database.app_store.connection import Cursor
from src.database.app_store.operator_registry import (
    LEGACY_TABLE_PATTERN,
    OperatorRecord,
)
from src.shared.credential_cipher import CredentialCipher

OPERATOR_ID_PATTERN = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,63}")
UNIQUE_VIOLATION = "23505"


def list_operators(context: ControllerContext) -> list[OperatorRecord]:
    with context.transaction() as cursor:
        return operator_registry.list_operators(cursor)


def get_operator(context: ControllerContext, operator_id: str) -> OperatorRecord:
    with context.transaction() as cursor:
        return require_operator(cursor, operator_id)


def require_operator(
    cursor: Cursor, operator_id: str, *, for_update: bool = False
) -> OperatorRecord:
    record = operator_registry.get_operator(cursor, operator_id, for_update=for_update)
    if record is None:
        raise NotFoundError("No operator has this ID.", code="operator_not_found")
    return record


def create_operator(
    context: ControllerContext,
    *,
    operator_id: str,
    display_name: str,
    legacy_table: str | None = None,
    active: bool = True,
    email: str | None = None,
    pin: str | None = None,
) -> OperatorRecord:
    _check_operator_id(operator_id, email=email, pin=pin)
    _check_display_name(display_name)
    if legacy_table is not None:
        _check_legacy_table(legacy_table)
    if (email is None) != (pin is None):
        raise InvalidInputError(
            "Give both email and PIN, or neither.", code="incomplete_credentials"
        )
    cipher = context.require_cipher() if email is not None else None
    try:
        with context.transaction() as cursor:
            if operator_registry.get_operator(cursor, operator_id) is not None:
                raise ConflictError(
                    "An operator with this ID exists.", code="operator_exists"
                )
            table = legacy_table or operator_registry.next_legacy_table(cursor)
            operator_registry.insert_operator(
                cursor,
                operator_id=operator_id,
                display_name=display_name.strip(),
                legacy_table=table,
                active=active,
            )
            if cipher is not None and email is not None and pin is not None:
                _store_credentials(cursor, cipher, operator_id, email, pin)
            return require_operator(cursor, operator_id)
    except psycopg2.Error as exc:
        if exc.pgcode != UNIQUE_VIOLATION:
            raise
        raise ConflictError(
            "Another operator already uses this operator table.",
            code="legacy_table_taken",
        ) from exc


def update_operator(
    context: ControllerContext,
    operator_id: str,
    *,
    display_name: str | None = None,
    legacy_table: str | None = None,
    active: bool | None = None,
) -> OperatorRecord:
    changes: dict[str, object] = {}
    if display_name is not None:
        _check_display_name(display_name)
        changes["display_name"] = display_name.strip()
    if legacy_table is not None:
        _check_legacy_table(legacy_table)
        changes["legacy_table"] = legacy_table
    if active is not None:
        changes["active"] = active
    if not changes:
        raise InvalidInputError("Nothing to change.", code="no_changes")
    try:
        with context.transaction() as cursor:
            record = require_operator(cursor, operator_id, for_update=True)
            if (
                "legacy_table" in changes
                and changes["legacy_table"] != record.legacy_table
                and operator_registry.operator_has_history(cursor, record.operator_id)
            ):
                raise ConflictError(
                    "The operator table cannot change once the operator has batches or "
                    "runs, because quota would go to another table.",
                    code="legacy_table_locked",
                )
            operator_registry.update_operator(cursor, record.operator_id, changes)
            return require_operator(cursor, record.operator_id)
    except psycopg2.Error as exc:
        if exc.pgcode != UNIQUE_VIOLATION:
            raise
        raise ConflictError(
            "Another operator already uses this operator table.",
            code="legacy_table_taken",
        ) from exc


def delete_operator(context: ControllerContext, operator_id: str) -> str:
    """Delete an unused operator; deactivate one with history. Return what happened."""
    with context.transaction() as cursor:
        record = require_operator(cursor, operator_id, for_update=True)
        if operator_registry.operator_has_history(cursor, record.operator_id):
            operator_registry.update_operator(
                cursor, record.operator_id, {"active": False}
            )
            return "deactivated"
        operator_registry.delete_operator(cursor, record.operator_id)
        return "deleted"


def set_credentials(
    context: ControllerContext, operator_id: str, *, email: str, pin: str
) -> None:
    cipher = context.require_cipher()
    with context.transaction() as cursor:
        record = require_operator(cursor, operator_id, for_update=True)
        _check_operator_id(record.operator_id, email=email, pin=pin)
        _store_credentials(cursor, cipher, record.operator_id, email, pin)


def _store_credentials(
    cursor: Cursor, cipher: CredentialCipher, operator_id: str, email: str, pin: str
) -> None:
    if not email.strip() or not pin.strip():
        raise InvalidInputError(
            "Email and PIN must not be empty.", code="empty_credentials"
        )
    operator_registry.upsert_credentials(
        cursor,
        operator_id,
        email_ciphertext=cipher.encrypt(email.strip()),
        pin_ciphertext=cipher.encrypt(pin.strip()),
        key_version=cipher.key_version,
    )


def _check_operator_id(operator_id: str, *, email: str | None, pin: str | None) -> None:
    if OPERATOR_ID_PATTERN.fullmatch(operator_id) is None:
        raise InvalidInputError(
            "An operator ID starts with a letter and has at most 64 letters, digits, "
            "underscores or hyphens.",
            code="invalid_operator_id",
        )
    private = {value.strip().casefold() for value in (email, pin) if value}
    if operator_id.casefold() in private:
        raise InvalidInputError(
            "An operator ID must not be a credential value.", code="invalid_operator_id"
        )


def _check_display_name(display_name: str) -> None:
    if not display_name.strip() or len(display_name) > 200:
        raise InvalidInputError(
            "The display name must have 1 to 200 characters.",
            code="invalid_display_name",
        )


def _check_legacy_table(legacy_table: str) -> None:
    if LEGACY_TABLE_PATTERN.fullmatch(legacy_table) is None:
        raise InvalidInputError(
            "The operator table is named OPERATOR_<n>, with n from 1.",
            code="invalid_legacy_table",
        )
