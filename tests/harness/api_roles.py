"""Provision narrowly scoped, disposable logins on the verified test cluster."""

from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from secrets import token_hex
from uuid import uuid4

from isolation import (
    API_ROLE,
    MAINTENANCE,
    PREVIEW_ROLE,
    PROJECT,
    connect,
    database_name,
)
from psycopg2 import sql


@contextmanager
def test_role(
    cluster: Path,
    admin_password: str,
    purpose: str,
) -> Iterator[tuple[str, str]]:
    pattern = {"api": API_ROLE, "preview": PREVIEW_ROLE}[purpose]
    name = f"taskbot_test_{purpose}_" + uuid4().hex[:12]
    if not pattern.fullmatch(name):
        raise RuntimeError("Database role is outside the test allow-list")
    password = token_hex(24)
    ident = sql.Identifier(name)  # type: ignore[no-untyped-call]  # psycopg2
    with closing(connect(cluster, MAINTENANCE, admin_password)) as admin:
        admin.autocommit = True
        with admin.cursor() as cur:
            cur.execute(
                sql.SQL("CREATE ROLE {} LOGIN PASSWORD %s").format(ident),  # type: ignore[no-untyped-call]  # psycopg2
                (password,),
            )
        try:
            yield name, password
        finally:
            with admin.cursor() as cur:
                cur.execute(sql.SQL("DROP ROLE {}").format(ident))  # type: ignore[no-untyped-call]  # psycopg2
                cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (name,))
                if cur.fetchone() is not None:
                    raise RuntimeError("Disposable role still exists")


def install_schema(cluster: Path, name: str, admin_password: str, login: str) -> None:
    if not API_ROLE.fullmatch(login):
        raise RuntimeError("Unexpected API grant target")
    with closing(connect(cluster, database_name(name), admin_password)) as conn:
        conn.autocommit = True
        with conn.cursor() as cur:
            for file in ("004-taskbot-app.sql", "004-taskbot-app-grants.sql"):
                cur.execute(
                    (PROJECT / "db_query" / "migrations" / file).read_text(
                        encoding="utf-8"
                    )
                )
            cur.execute("SELECT taskbot_app.grant_access(%s, %s)", (login, MAINTENANCE))


def migrate(
    cluster: Path, name: str, admin_password: str, login: str, file: str, grant: str
) -> None:
    """One later migration, then its own grant for the API login and the writer."""
    if not API_ROLE.fullmatch(login):
        raise RuntimeError("Unexpected API grant target")
    script = PROJECT / "db_query" / "migrations" / file
    with closing(connect(cluster, database_name(name), admin_password)) as conn:
        conn.autocommit = True
        with conn.cursor() as cur:
            cur.execute(script.read_text(encoding="utf-8"))
            cur.execute(
                sql.SQL("SELECT taskbot_app.{}(%s, %s)").format(sql.Identifier(grant)),  # type: ignore[no-untyped-call]  # psycopg2
                (login, MAINTENANCE),
            )


def install_month_rule(
    cluster: Path,
    name: str,
    admin_password: str,
    login: str,
    reader: str,
    customer: str,
) -> None:
    """Migration 010 and its grants, and three full months at the limit for one customer."""
    if not (API_ROLE.fullmatch(login) and PREVIEW_ROLE.fullmatch(reader)):
        raise RuntimeError("Unexpected month history grant target")
    script = PROJECT / "db_query" / "migrations" / "010-customer-month-history.sql"
    with closing(connect(cluster, database_name(name), admin_password)) as conn:
        conn.autocommit = True
        with conn.cursor() as cur:
            cur.execute(script.read_text(encoding="utf-8"))
            cur.execute(
                "SELECT public.taskbot_grant_month_history(%s, %s, %s)",
                (reader, login, MAINTENANCE),
            )
            cur.execute(
                # Before the worker's fixed clock and three full months before any run.
                "UPDATE public.taskbot_month_recording "
                "SET started_at = '2026-08-01 00:00+07'"
            )
            cur.execute(
                """
                INSERT INTO public.taskbot_customer_months
                    (customer_number, month_start, operator_table, limit_reached)
                SELECT %s, DATE_TRUNC('month', now() AT TIME ZONE 'Asia/Jakarta')
                           - make_interval(months => back), 'OPERATOR_1', true
                FROM generate_series(1, 3) AS back
                """,
                (customer,),
            )
            # The archived seed has a November sale, which would end the streak.
            cur.execute(
                'UPDATE public."OPERATOR_1" SET "LAST_TRANSACTION_TIME" = NULL, '
                '"PREVIOUS_TRANSACTION_TIME" = NULL WHERE "NIK" = %s',
                (customer,),
            )


def grant_preview(
    cluster: Path,
    name: str,
    admin_password: str,
    login: str,
    *,
    writable: bool,
) -> None:
    if not PREVIEW_ROLE.fullmatch(login):
        raise RuntimeError("Unexpected preview grant target")
    ident = sql.Identifier(login)  # type: ignore[no-untyped-call]  # psycopg2
    with (
        closing(connect(cluster, database_name(name), admin_password)) as conn,
        conn,
        conn.cursor() as cur,
    ):
        cur.execute(
            sql.SQL(
                'GRANT SELECT ON public."OPERATOR_1", public."OPERATOR_2" TO {}'
            ).format(ident)  # type: ignore[no-untyped-call]  # psycopg2
        )
        if writable:
            cur.execute(
                sql.SQL('GRANT UPDATE ON public."OPERATOR_1" TO {}').format(ident)  # type: ignore[no-untyped-call]  # psycopg2
            )
