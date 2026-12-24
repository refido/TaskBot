"""Serve the product ASGI app on a harness-owned socket and make direct HTTP calls."""

import json
import os
import sys
from http.client import HTTPConnection
from pathlib import Path
from typing import Any
from unittest.mock import patch
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))

import psycopg2
import uvicorn
from entry import block_dotenv
from isolation import (
    API_ROLE,
    HOST,
    PG_CONNECT,
    PORT,
    PREVIEW_ROLE,
    PROJECT,
    check_dotenv,
    database_name,
    verify_role_cluster,
)
from loopback import bind_loopback, isolated_port
from psycopg2.extensions import connection


def request(
    origin: str,
    token: str,
    method: str,
    path: str,
    *,
    body: dict[str, Any] | None = None,
    status: int = 200,
    **headers: str,
) -> Any:
    port = isolated_port(origin)
    if not path.startswith("/v1/") or urlsplit(path).netloc:
        raise ValueError("Expected a relative API route")
    conn = HTTPConnection(HOST, port, timeout=5)
    try:
        conn.request(
            method,
            path,
            None if body is None else json.dumps(body),
            {
                "Authorization": "Bearer " + token,
                "Content-Type": "application/json",
                **headers,
            },
        )
        reply = conn.getresponse()
        result = json.loads(reply.read())
        if reply.status != status:
            raise AssertionError(
                f"{method} {path}: expected {status}, got {reply.status}: {result}"
            )
        return result
    finally:
        conn.close()


def serve(cluster: Path) -> None:
    check_dotenv(PROJECT)
    scratch = Path.cwd().resolve()
    api_role = os.environ["DB_API_USER"]
    reader = os.environ.get("DB_PREVIEW_USER", "")
    database = database_name(os.environ["DB_NAME"])
    if (
        not scratch.is_relative_to(cluster / "verification")
        or os.environ["PYTHON_DOTENV_DISABLED"] != "1"
        or os.environ["DB_HOST"] != HOST
        or os.environ["DB_PORT"] != str(PORT)
        or not API_ROLE.fullmatch(api_role)
        or (reader and not PREVIEW_ROLE.fullmatch(reader))
        or any(
            Path(os.environ[key]) != scratch / "local"
            for key in ("APPDATA", "LOCALAPPDATA")
        )
        or Path(os.environ["PGPASSFILE"]) != scratch / "api-pgpass"
    ):
        raise RuntimeError("API isolation was not configured")
    sys.addaudithook(block_dotenv)
    sys.path.insert(0, str(PROJECT))

    from src.api.http import create_app
    from src.controllers import ControllerContext
    from src.database.app_store.connection import AppDatabase
    from src.database.operator_customer_views import PreviewDatabase
    from src.database.quota_delivery.quota_journal import recovery_directory
    from src.database.quota_delivery.recovery_reader import JournalLocation
    from src.shared.credential_cipher import CredentialCipher

    def guarded_connect(*args: object, **kwargs: Any) -> connection:
        target = (kwargs.get("host"), kwargs.get("port"), kwargs.get("dbname"))
        login = kwargs.get("user")
        if (
            args
            or target != (HOST, PORT, database)
            or not login
            or login not in {api_role, reader}
        ):
            raise RuntimeError("Unexpected API PostgreSQL destination")
        conn = PG_CONNECT(**kwargs)
        try:
            verify_role_cluster(conn, database)
        except BaseException:
            conn.close()
            raise
        return conn

    if recovery_directory() != scratch / "local" / "TaskBot" / "quota-recovery":
        raise RuntimeError("Quota journal is outside API scratch state")
    app_db = AppDatabase.for_api(load_env_file=False)
    cipher = CredentialCipher.from_env(load_env_file=False)
    app = create_app(
        lambda: ControllerContext(
            database=app_db,
            cipher=cipher,
            reports_root=scratch / "reports",
            preview_database=PreviewDatabase.for_api(os.environ),
            recovery_journals=JournalLocation(
                recovery_directory(), HOST, PORT, database
            ),
        ),
        token=os.environ["TASKBOT_API_TOKEN"],
        docs_enabled=False,
        # As api_server.py: each optional feature reads only its own switch.
        environ=os.environ,
    )
    with bind_loopback(0) as listener:
        host, port = listener.getsockname()
        origin = f"http://{host}:{port}"
        isolated_port(origin)
        listener.listen()
        (scratch / "api-origin.txt").write_text(origin, encoding="ascii")
        server = uvicorn.Server(
            uvicorn.Config(app, host=host, port=port, access_log=False)
        )
        with patch.object(psycopg2, "connect", guarded_connect):
            server.run(sockets=[listener])


if __name__ == "__main__":
    serve(Path(sys.argv[1]).resolve(strict=True))
