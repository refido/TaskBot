"""Exercise the owner's psql workflow only on the isolated Phase 1 cluster."""

import os
import shutil
import subprocess
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import FastAPI
from playwright.sync_api import Playwright
from psycopg2 import sql
from test_api_http import _client, _Server, number
from test_deduplication_postgres import (
    MIGRATIONS,
    ROOT,
    Fixture,
    database,  # noqa: F401 - pytest fixture
)

from src.api.http.recovery_action_routes import install
from src.controllers.recovery_actions import SWITCH, process_next_recovery
from src.database.quota_delivery.quota_journal import QuotaJournal
from src.database.quota_delivery.recovery_reader import JournalLocation


@pytest.mark.parametrize("existing_007", [False, True])
def test_owner_activation(
    database: Fixture,  # noqa: F811 - pytest fixture
    tmp_path: Path,
    existing_007: bool,
    playwright: Playwright,
) -> None:
    config = database.config
    psql = shutil.which("psql")
    assert psql, "Add the PostgreSQL client directory to PATH for this rehearsal"
    with database.api.transaction() as cursor:
        cursor.execute("SELECT current_user")
        api_role = cursor.fetchone()[0]
    with database.admin.transaction() as cursor:
        cursor.execute("SELECT current_user")
        owner = cursor.fetchone()[0]
        # The normal quota writer creates its receipt ledger in public.
        cursor.execute(
            sql.SQL("GRANT CREATE ON SCHEMA public TO {}").format(  # type: ignore[no-untyped-call]  # psycopg2 has no annotations
                sql.Identifier(config.user)  # type: ignore[no-untyped-call]  # psycopg2 has no annotations
            )
        )
    host, port, name = config.host, str(config.port), config.name
    connection = ["-h", host, "-p", port, "-d", name, "-U", owner, "-w"]
    env = {k: v for k, v in os.environ.items() if not k.startswith("PG")}
    env["PGPASSWORD"] = env.pop("PILOT_DB_PASSWORD")
    inputs = {
        "expected_address": host,
        "expected_port": port,
        "expected_db": name,
        "api_role": api_role,
        "writer_role": config.user,
    }

    def run(*, refused: bool = False, **override: str) -> None:
        values = {**inputs, **override}
        args = [arg for k, v in values.items() for arg in ("-v", f"{k}={v}")]
        result = subprocess.run(
            [
                psql,
                "-X",
                *connection,
                *args,
                "-f",
                str(ROOT / "db_query/maintenance/activate-recovery.sql"),
            ],
            env=env,
            capture_output=True,
            timeout=30,
            check=False,
        )
        if refused:
            assert result.returncode == 3 and b"Stop." in result.stderr.splitlines()[0]
        else:
            if result.returncode:
                pytest.fail(f"psql failed with exit {result.returncode}")
            assert b"Preflight OK" in result.stdout
            if "apply_after_backup" in values:
                assert b"Recovery schema and grants OK" in result.stdout

    run()
    for wrong in (
        {"expected_db": name + "_other"},
        {"expected_address": "127.0.0.2"},
        {"expected_port": "1"},
        {"api_role": config.user, "writer_role": api_role},
    ):
        run(refused=True, apply_after_backup="yes", **wrong)
    with database.admin.transaction() as cursor:
        cursor.execute(
            "SELECT to_regclass('taskbot_app.rekap_hold'), to_regclass('taskbot_app.recovery_job')"
        )
        assert cursor.fetchone() == (None, None)
        cursor.execute(
            "INSERT INTO taskbot_app.run "
            "(run_id,operator_id,source,idempotency_key,request_digest,status) "
            "VALUES (%s,'operator_01','database_queue','activation-test',%s,'queued')",
            (str(uuid4()), b"synthetic"),
        )
    run(refused=True, apply_after_backup="yes")
    with database.admin.transaction() as cursor:
        cursor.execute(
            "UPDATE taskbot_app.run SET status='cancelled' WHERE status='queued'"
        )
        if existing_007:
            cursor.execute(
                (MIGRATIONS / "007-rekap-settlement.sql").read_text(encoding="utf-8")
            )

    backup = tmp_path / "synthetic.dump"
    subprocess.run(
        [str(Path(psql).with_name("pg_dump")), *connection, "-Fc", "-f", str(backup)],
        check=True,
        env=env,
        capture_output=True,
        timeout=60,
    )
    subprocess.run(
        [str(Path(psql).with_name("pg_restore")), "--list", str(backup)],
        check=True,
        env=env,
        capture_output=True,
        timeout=30,
    )
    run(apply_after_backup="yes")
    run(apply_after_backup="yes")
    operator = "operator_01"
    target = (host, config.port, name, "OPERATOR_1", operator)
    with closing(QuotaJournal(database.journal, target, operator)) as journal:
        journal.begin(number(1), datetime.now(UTC).isoformat(), "legacy")
        event = journal.active_id
        assert event
    context = replace(
        database.api,
        reports_root=tmp_path / "reports",
        recovery_journals=JournalLocation(database.journal, host, config.port, name),
    )
    server = _Server(context)
    app = server.server.config.app
    assert isinstance(app, FastAPI)
    assert install(app, {SWITCH: "1"})
    job = str(uuid4())
    with server as origin, _client(playwright, origin) as client:
        detail = f"/v1/recovery/events/{event}"
        assert client.get(detail).json()["actions_enabled"] is True
        answer = {
            "operator_id": operator,
            "decision": "no_sale",
            "expected_state": "needs_receipt_check",
        }
        headers = {"Idempotency-Key": job}
        response = client.post(detail + "/no-sale", data=answer, headers=headers)
        assert response.status == 202
        assert response.json() == {"job_id": job, "status": "queued"}
        run(refused=True, apply_after_backup="yes")
        process_next_recovery(database.worker, config)
        status = client.get(f"/v1/recovery/jobs/{job}")
        assert status.json() == {"job_id": job, "status": "succeeded"}
        replay = client.post(detail + "/no-sale", data=answer, headers=headers)
        assert replay.status == 200 and replay.json() == status.json()
        assert client.get("/v1/recovery/events").json()["has_outstanding"] is False
    run(apply_after_backup="yes")
    with database.api.transaction() as cursor:
        cursor.execute(
            "SELECT status FROM taskbot_app.recovery_job WHERE job_id=%s", (job,)
        )
        assert cursor.fetchone() == ("succeeded",)
