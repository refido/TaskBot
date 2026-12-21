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
