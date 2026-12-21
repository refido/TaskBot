"""Run only the GUI controller rehearsal against the verified synthetic harness."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from contextlib import ExitStack, closing
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import uuid4

if TYPE_CHECKING:
    from typing import TypedDict

    class RehearsalEvidence(TypedDict, total=False):
        harness: str
        source: str
        dotenvAncestorCheck: str
        databaseHost: str
        databasePort: int
        databaseCluster: str
        workerStarted: bool
        runMutations: bool
        checks: dict[str, bool]
        files: str
        database: str
        databaseIdentityVerified: bool
        databaseRole: str
        apiPort: int
        rustCommand: list[str]
        rustTestExit: int
        apiProcessExited: bool
        runRows: int
        batchRowsAfterDelete: int
        cleanup: dict[str, bool]
        errorType: str | None


project, cluster, rust_exe, result_path = (Path(x).resolve() for x in sys.argv[1:])
sys.path.insert(0, str(project / "tests" / "harness"))
from api_http import request
from api_roles import install_schema, test_role
from api_runner import process, wait_for
from entry import block_dotenv
from isolation import (
    API_ROLE,
    HOST,
    MAINTENANCE,
    PORT,
    PROJECT,
    check_dotenv,
    connect,
    database_name,
    disposable_database,
    system_environment,
)
from loopback import isolated_port

assert project == PROJECT
check_dotenv(project)
sys.addaudithook(block_dotenv)
sys.path.insert(0, str(project))
from src.shared.credential_cipher import generate_key

assert rust_exe.is_relative_to(project / "gui" / "target"), (
    "Unexpected Rust test executable"
)
admin = os.environ.pop("PILOT_DB_PASSWORD")
if HOST != "127.0.0.1" or PORT != 55432:
    raise RuntimeError("Unexpected loopback test database target")
# Validate the template identity before the harness creates a dedicated database.
with closing(connect(cluster, MAINTENANCE, admin)) as probe, probe.cursor() as cur:
    cur.execute("SELECT 1 FROM pg_database WHERE datname = 'taskbot_phase1_seed'")
    if cur.fetchone() != (1,):
        raise RuntimeError("Expected a synthetic seed template")
root = cluster / "verification" / ("gui-rehearsal-" + uuid4().hex)
root.mkdir(parents=True)
for name in ("local", "tmp", "reports"):
    (root / name).mkdir()
local, tmp = root / "local", root / "tmp"
sandbox = {
    **system_environment(),
    "APPDATA": str(local),
    "LOCALAPPDATA": str(local),
    "USERPROFILE": str(local),
    "TEMP": str(tmp),
    "TMP": str(tmp),
    "PYTHON_DOTENV_DISABLED": "1",
}
token = "taskbot-synthetic-fixture-bearer-v1"
passfile = root / "api-pgpass"
expected_steps = (
    "ifMatchPatch",
    "forced412",
    "explicitReapply",
    "operatorCreated",
    "operatorPatched",
    "credentialsUpdated",
    "batch201AndSkipCounts",
    "sameKeyReplay200",
    "delete204",
    "get404",
)
evidence: RehearsalEvidence = {
    "harness": "tests/harness/api_http.py serve",
    "source": sys.argv[1],
    "dotenvAncestorCheck": "passed",
    "databaseHost": HOST,
    "databasePort": PORT,
    "databaseCluster": "taskbot_phase1 PG18",
    "workerStarted": False,
    "runMutations": False,
    "checks": dict.fromkeys(expected_steps, False),
    "files": str(root),
}
database = role = None
try:
    with (
        ExitStack() as roles,
        disposable_database(
            cluster, admin, "direct", clear_operator_tables=True
        ) as database,
    ):
        evidence["database"] = database_name(database)
        with closing(connect(cluster, database, admin)):
            evidence["databaseIdentityVerified"] = True
        role, password = roles.enter_context(test_role(cluster, admin, "api"))
        assert API_ROLE.fullmatch(role)
        evidence["databaseRole"] = role
        install_schema(cluster, database, admin, role)
        try:
            with passfile.open("x", encoding="ascii") as secret_file:
                secret_file.write(f"{HOST}:{PORT}:{database}:{role}:{password}\n")
            server_env = {
                **sandbox,
                "DB_HOST": HOST,
                "DB_PORT": str(PORT),
                "DB_NAME": database,
                "DB_API_USER": role,
                "PGPASSFILE": str(passfile),
                "TASKBOT_API_TOKEN": token,
                "TASKBOT_SECRET_KEY": generate_key(),
            }
            with process(
                "api_http.py", root, server_env, cluster, log="api.log"
            ) as server:
                marker = root / "api-origin.txt"

                def get_origin() -> str:
                    if server.poll() is not None:
                        raise RuntimeError("The isolated API exited early")
                    return (
                        marker.read_text(encoding="ascii") if marker.is_file() else ""
                    )

                origin = wait_for(get_origin, bool, "API-only socket")
                evidence["apiPort"] = isolated_port(origin)

                def health() -> bool:
                    try:
                        return request(origin, token, "GET", "/v1/health") == {
                            "status": "ok"
                        }
                    except ConnectionError, TimeoutError:
                        return False

                wait_for(health, bool, "database-backed API health")
                command = [
                    str(rust_exe),
                    "write_tests::isolated_gui_api_rehearsal",
                    "--ignored",
                    "--exact",
                    "--nocapture",
                ]
                log_path = root / "gui-rehearsal.log"
                evidence["rustCommand"] = command
                try:
                    with log_path.open("wb") as log:
                        result = subprocess.run(
                            command,
                            check=False,
                            env={
                                **sandbox,
                                "TASKBOT_GUI_REHEARSAL_ORIGIN": origin,
                                "TASKBOT_GUI_REHEARSAL_DB_NAME": database,
                            },
                            cwd=root,
                            stdout=log,
                            stderr=subprocess.STDOUT,
                            timeout=150,
                        )
                    evidence["rustTestExit"] = result.returncode
                    result.check_returncode()
                finally:
                    passed = re.findall(
                        r"(?:^|\s)GUI_REHEARSAL_STEP ([A-Za-z0-9]+) pass$",
                        log_path.read_text(encoding="utf-8", errors="replace"),
                        re.MULTILINE,
                    )
                    evidence["checks"] = {
                        step: step in passed for step in expected_steps
                    }
                if not all(evidence["checks"].values()):
                    raise RuntimeError("Missing explicit Rust rehearsal step")
            evidence["apiProcessExited"] = server.poll() is not None
        finally:
            passfile.unlink(missing_ok=True)
        with (
            closing(connect(cluster, database, admin)) as inspection,
            inspection.cursor() as cur,
        ):
            cur.execute(
                "SELECT (SELECT count(*) FROM taskbot_app.run), (SELECT count(*) FROM taskbot_app.customer_batch)"
            )
            assert cur.fetchone() == (0, 0)
            evidence["runRows"] = 0
            evidence["batchRowsAfterDelete"] = 0
finally:
    failure = sys.exception()
    with closing(connect(cluster, MAINTENANCE, admin)) as audit, audit.cursor() as cur:
        cur.execute(
            "SELECT EXISTS (SELECT 1 FROM pg_database WHERE datname=%s), EXISTS (SELECT 1 FROM pg_roles WHERE rolname=%s)",
            (database, role),
        )
        still_db, still_role = cur.fetchone()
    evidence["cleanup"] = {
        "databaseAbsent": not still_db,
        "roleAbsent": not still_role,
        "passfileAbsent": not passfile.exists(),
    }
    evidence["checks"]["cleanup"] = (
        all(evidence["cleanup"].values()) and evidence.get("apiProcessExited") is True
    )
    evidence["errorType"] = type(failure).__name__ if failure is not None else None
    result_path.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
    print(result_path)
    if failure is not None or not all(evidence["checks"].values()):
        raise SystemExit(1)
