"""Run each opt-in contract module in a fresh Phase 1 fixture database."""

import os
import subprocess
import sys
from pathlib import Path

import swagger_assets
from isolation import PROJECT, check_dotenv, disposable_database

MODULES = (
    "test_quota_receipts_postgres",
    "test_api_app_store_postgres",
    "test_operator_customer_views_postgres",
    "test_api_http",
    "test_db1_customer_queue_example",
)


def run(root: Path, cluster: Path) -> None:
    check_dotenv(PROJECT)
    if os.environ.get("PYTHON_DOTENV_DISABLED") != "1":
        raise RuntimeError("Run through the isolated replay launcher")
    password = os.environ.pop("PILOT_DB_PASSWORD")
    root.mkdir()
    exit_code = 0
    for module in MODULES:
        with disposable_database(
            cluster, password, "direct", accounts=((),), clear_operator_tables=True
        ) as database:
            profile = root / f"{module}-profile"
            profile.mkdir()
            env = {
                key: value
                for key, value in os.environ.items()
                if not key.startswith("PG")
            }
            env.update(
                PGUSER="postgres",
                PGPASSWORD=password,
                PILOT_DB_PASSWORD=password,
                TASKBOT_QUOTA_TEST_DB=database,
                LOCALAPPDATA=str(profile),
                PHASE1_CLUSTER=str(cluster),
                APPDATA=str(profile),
                USERPROFILE=str(profile),
            )
            # The scratch profile above has no test files of this PC.
            env[swagger_assets.FOLDER] = str(swagger_assets.folder())
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "pytest",
                    "--basetemp",
                    str(root / module),
                    "--junitxml",
                    str(root / f"{module}.xml"),
                    f"tests/contract/{module}.py",
                    "-q",
                    "--tb=short",
                ],
                cwd=PROJECT,
                env=env,
                check=False,
                timeout=180,
            )
        print(f"{module}: exit {result.returncode}", flush=True)
        if result.returncode:
            exit_code = result.returncode
    if exit_code:
        raise SystemExit(exit_code)
