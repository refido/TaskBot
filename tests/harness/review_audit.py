"""Audit the T5 review artifacts and test-cluster catalog after the runs finish."""

import argparse
import json
import os
from contextlib import closing
from pathlib import Path
from typing import Any

from evidence import dump, read_json
from isolation import MAINTENANCE, PROJECT, check_dotenv, connect, disposable_database
from loopback import isolated_port
from psycopg2 import OperationalError


def audit(cluster: Path, review: Path, password: str) -> None:
    verification = cluster / "verification"
    path = verification / "t5-run-manifest.json"
    manifest: dict[str, Any] = json.loads(path.read_text(encoding="utf-8-sig"))
    previous = {
        row["artifact"] for group in manifest["run_groups"].values() for row in group
    }
    review_runs = []
    failed_or_development = []
    for folder in sorted(verification.glob("t5-*")):
        if (
            not folder.is_dir()
            or folder.name in previous
            or folder.name.startswith("t5-review-legacy-")
        ):
            continue
        if folder.name in {
            "t5-external-golden",
            "t5-review-external-golden",
            review.name,
        }:
            continue
        cleanup = folder / "cleanup.json"
        if folder.name.startswith("t5-review-") and cleanup.is_file():
            origin = (folder / "api-origin.txt").read_text(encoding="ascii")
            isolated_port(origin)
            destinations = read_json(folder / "destinations.json")
            cleaned = read_json(cleanup)
            for target, key in (
                ("database", "database_dropped"),
                ("api_role", "role_dropped"),
                ("preview_role", "preview_role_dropped"),
            ):
                if (destinations[target] or None) != cleaned[key]:
                    raise AssertionError(f"Cleanup mismatch for {folder.name}")
            if any((folder / name).exists() for name in ("pgpass", "api-pgpass")):
                raise AssertionError(f"Test credentials still exist for {folder.name}")
            review_runs.append(folder.name)
        else:
            failed_or_development.append(
                {
                    "artifact": folder.name,
                    "cleanup_marker": cleanup.is_file(),
                }
            )
    if len(review_runs) != 60:
        raise AssertionError("Expected 60 completed T5 review runs")

    # Hold an actual fixture connection open through cleanup to exercise FORCE.
    with closing(connect(cluster, MAINTENANCE, password)) as admin:
        held = None
        try:
            with disposable_database(cluster, password, "direct", accounts=((),)) as db:
                held = connect(cluster, db, password)
            try:
                with held.cursor() as cur:
                    cur.execute("SELECT 1")
            except OperationalError:
                pass
            else:
                raise AssertionError("The disposable connection survived FORCE cleanup")
        finally:
            if held is not None:
                held.close()
        with admin.cursor() as cur:
            cur.execute(
                "SELECT rolname FROM pg_roles WHERE starts_with(rolname, 'taskbot_test_')"
            )
            roles = [row[0] for row in cur.fetchall()]
            cur.execute(
                "SELECT datname FROM pg_database WHERE datname ~ '^taskbot_quota_test_[0-9a-f]{12}$'"
            )
            databases = [row[0] for row in cur.fetchall()]
    review.mkdir()
    dump(
        review / "catalog.json",
        {"test_roles": roles, "test_databases": databases, "force_cleanup": True},
    )
    if roles or databases:
        raise AssertionError("Test roles or databases remain on the verified cluster")
    manifest["review_runs"] = review_runs
    manifest["failed_or_development"] = failed_or_development
    manifest["review_catalog"] = str(
        (review / "catalog.json").relative_to(verification)
    )
    temporary = path.with_suffix(".tmp")
    dump(temporary, manifest)
    temporary.replace(path)
    print(
        f"PASS catalog cleanup, {len(review_runs)} review runs and {len(failed_or_development)} development folders"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("review", type=Path)
    args = parser.parse_args()
    check_dotenv(PROJECT)
    if os.name != "nt" or os.environ.get("PYTHON_DOTENV_DISABLED") != "1":
        parser.error("Run via the isolated Windows harness launcher")
    cluster = (Path(os.environ["LOCALAPPDATA"]) / "TaskBot/phase1-pg18").resolve(
        strict=True
    )
    review = args.review.resolve()
    if review.parent != cluster / "verification" or not review.name.startswith(
        "t5-review-audit"
    ):
        parser.error("Choose a fresh t5-review-audit path under verification")
    if review.exists():
        parser.error("The audit path already exists")
    audit(cluster, review, os.environ.pop("PILOT_DB_PASSWORD"))


if __name__ == "__main__":
    main()
