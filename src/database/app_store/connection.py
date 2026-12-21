"""Connections to the `taskbot_app` schema: `AppDatabase`.

The API process connects as `DB_API_USER` and takes the password from the PostgreSQL
passfile (`PGPASSFILE`), like the preview login (Database Q10). The worker connects with the
writer login of `DatabaseConfig` (`DB_USER`, `DB_PASSWORD`). Host, port and database name
always come from the bootstrap `DB_*` variables in `.env`.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Protocol

import psycopg2
from psycopg2.extras import register_uuid

from src.database.operator_quota_store.operator_targets import DatabaseConfig
from src.shared.environment import load_environment


class Cursor(Protocol):
    """The part of a psycopg2 cursor the store functions use."""

    rowcount: int

    def execute(self, query: Any, vars: Any = None) -> Any: ...

    def fetchone(self) -> Any: ...

    def fetchall(self) -> list[Any]: ...


@dataclass(frozen=True, slots=True)
class AppDatabase:
    """Open connections to the database that holds `taskbot_app`."""

    connect: Callable[[], Any]

    @contextmanager
    def transaction(self, *, readonly: bool = False) -> Iterator[Cursor]:
        """Yield a cursor inside one transaction; commit on success, roll back on error."""
        connection = self.connect()
        try:
            if readonly:
                connection.set_session(readonly=True)
            register_uuid(conn_or_curs=connection)  # type: ignore[no-untyped-call]  # psycopg2 ships no type annotations
            with connection, connection.cursor() as cursor:
                yield cursor
        finally:
            connection.close()

    @classmethod
    def for_api(
        cls, environ: Mapping[str, str] | None = None, *, load_env_file: bool = True
    ) -> AppDatabase:
        source = load_environment(environ, load_env_file=load_env_file)
        missing = [
            key
            for key in ("DB_HOST", "DB_PORT", "DB_NAME", "DB_API_USER")
            if not source.get(key, "").strip()
        ]
        if missing:
            raise ValueError(
                f"Missing API database environment variables: {', '.join(missing)}"
            )
        try:
            port = int(source["DB_PORT"])
        except ValueError as exc:
            raise ValueError("DB_PORT must be a number.") from exc
        host = source["DB_HOST"].strip()
        name = source["DB_NAME"].strip()
        user = source["DB_API_USER"].strip()
        if user == source.get("DB_USER", "").strip():
            raise ValueError("Set DB_API_USER to a login separate from DB_USER.")

        def connect() -> Any:
            return psycopg2.connect(  # type: ignore[no-untyped-call]  # psycopg2 ships no type annotations
                host=host,
                port=port,
                dbname=name,
                user=user,
                connect_timeout=5,
                application_name="taskbot-api",
            )

        return cls(connect)

    @classmethod
    def for_writer(
        cls, config: DatabaseConfig, *, connect_timeout: int = 5
    ) -> AppDatabase:
        def connect() -> Any:
            return psycopg2.connect(  # type: ignore[no-untyped-call]  # psycopg2 ships no type annotations
                host=config.host,
                port=config.port,
                dbname=config.name,
                user=config.user,
                password=config.password,
                connect_timeout=connect_timeout,
                application_name="taskbot-worker",
            )

        return cls(connect)
