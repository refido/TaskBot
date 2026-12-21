"""What every use case needs: `ControllerContext` (database, credential cipher, reports)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import psycopg2

from src.controllers.errors import UnavailableError
from src.database.app_store.connection import AppDatabase, Cursor
from src.database.operator_customer_views import PreviewDatabase
from src.database.quota_delivery.recovery_reader import JournalLocation
from src.shared.credential_cipher import CredentialCipher

PROJECT_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True, slots=True)
class ControllerContext:
    database: AppDatabase
    cipher: CredentialCipher | None = None
    reports_root: Path = PROJECT_ROOT / "reports"
    preview_database: PreviewDatabase | None = None
    recovery_journals: JournalLocation | None = None

    @contextmanager
    def transaction(self, *, readonly: bool = False) -> Iterator[Cursor]:
        """One database transaction; a lost connection becomes `UnavailableError`."""
        try:
            transaction = (
                self.database.transaction(readonly=True)
                if readonly
                else self.database.transaction()
            )
            with transaction as cursor:
                yield cursor
        except psycopg2.Error as exc:
            if exc.pgcode is not None and not exc.pgcode.startswith("08"):
                raise
            raise UnavailableError(
                "The database is unavailable; nothing was stored."
            ) from exc

    def require_cipher(self) -> CredentialCipher:
        if self.cipher is None:
            raise UnavailableError(
                "TASKBOT_SECRET_KEY is not set, so credentials cannot be stored.",
                code="secret_key_missing",
            )
        return self.cipher
