"""Start the operator API: `uv run --locked api_server.py`.

Reads only the bootstrap values from `.env`: `TASKBOT_API_HOST` (loopback only),
`TASKBOT_API_PORT`, `TASKBOT_API_TOKEN`, `TASKBOT_API_DOCS`, `TASKBOT_SECRET_KEY`,
`DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_API_USER` and optional `DB_PREVIEW_USER`
(passwords from the PostgreSQL passfile).
Settings, operators and customer lists live in the database (`db_query/migrations/004-taskbot-app.sql`).
This process never opens a browser; the worker (`api_worker.py`) executes queued runs.
Swagger UI: http://127.0.0.1:8765/v1/docs with the default port.
"""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path
from threading import Event, Thread

import uvicorn

from src.api.http import ApiSettings, create_app
from src.api.http.recovery_routes import HideRecoveryAccess
from src.controllers import ControllerContext
from src.database.app_store.connection import AppDatabase
from src.database.operator_customer_views import PreviewDatabase
from src.database.quota_delivery.quota_journal import recovery_directory
from src.database.quota_delivery.recovery_reader import JournalLocation
from src.shared.credential_cipher import CredentialCipher
from src.shared.environment import load_environment

ROOT = Path(__file__).resolve().parent


def main(stop_file: Path | None = None) -> None:
    source = load_environment(dotenv_path=ROOT / ".env")
    settings = ApiSettings.from_env(source, load_env_file=False)
    database = AppDatabase.for_api(source, load_env_file=False)
    preview_database = PreviewDatabase.for_api(source)
    recovery_journals = (
        JournalLocation(
            recovery_directory(),
            source["DB_HOST"].strip(),
            int(source["DB_PORT"]),
            source["DB_NAME"].strip(),
        )
        if os.name != "nt" or os.environ.get("LOCALAPPDATA")
        else None
    )
    if preview_database is None:
        logging.getLogger("uvicorn.error").warning(
            "Customer views are disabled because DB_PREVIEW_USER is unset or is not a separate login."
        )
    cipher = (
        CredentialCipher.from_env(source, load_env_file=False)
        if source.get("TASKBOT_SECRET_KEY", "").strip()
        else None
    )

    def context() -> ControllerContext:
        return ControllerContext(
            database=database,
            cipher=cipher,
            reports_root=ROOT / "reports",
            preview_database=preview_database,
            recovery_journals=recovery_journals,
        )

    app = create_app(
        context,
        token=settings.token,
        docs_enabled=settings.docs_enabled,
        environ=source,
    )
    logging.getLogger("uvicorn.access").addFilter(HideRecoveryAccess())
    if stop_file is None:
        uvicorn.run(app, host=settings.host, port=settings.port, log_level="info")
        return

    # The authenticated runs response binds a local control directory to this API.
    app.state.launcher_id = stop_file.parent.name
    server = uvicorn.Server(
        uvicorn.Config(app, host=settings.host, port=settings.port, log_level="info")
    )
    finished = Event()

    def watch_stop() -> None:
        while not finished.wait(0.2):
            if stop_file.exists():
                server.should_exit = True
                return

    Thread(target=watch_stop, daemon=True).start()
    try:
        server.run()
    finally:
        finished.set()


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--stop-file":
        main(Path(sys.argv[2]))
    else:
        main()
