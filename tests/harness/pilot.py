"""Explicitly run one isolated CLI pilot and optionally compare external evidence."""

import argparse
import os
import sys
from pathlib import Path
from threading import Thread

from evidence import (
    checked_run,
    compare,
    database_snapshot,
    dump,
    journal_snapshot,
    read_json,
)
from isolation import (
    PROJECT,
    check_dotenv,
    child_environment,
    disposable_database,
    run_child,
)
from playwright.sync_api import sync_playwright
from shop import CASES, DummyShop


def exercise(
    cluster: Path, scratch: Path, reports: Path, case: str, port: int, password: str
) -> None:
    with (
        DummyShop(port) as shop,
        disposable_database(cluster, password, case) as database,
    ):
        thread = Thread(target=shop.serve_forever, daemon=True)
        thread.start()
        try:
            env = child_environment(
                scratch, cluster, shop.origin, database, case, password
            )
            dump(scratch / "origin.json", shop.origin)
            dump(
                scratch / "initial-db.json",
                database_snapshot(cluster, database, password),
            )
            # The golden master preserves absolute report paths. Reserve a fresh
            # directory at the same path, then save it under this run's artifacts.
            reports.mkdir()
            dump(scratch / "report-root.json", str(reports))
            try:
                exit_code = run_child(
                    [
                        sys.executable,
                        "-I",
                        "-B",
                        str(Path(__file__).with_name("entry.py")),
                        str(cluster),
                        str(reports),
                    ],
                    scratch,
                    env,
                    scratch / "process.log",
                )
            finally:
                if reports != scratch / "reports":
                    reports.rename(scratch / "reports")
            dump(scratch / "exit.json", exit_code)
            with sync_playwright() as playwright:
                request = playwright.request.new_context(
                    base_url=shop.origin,
                    proxy={"server": "http://127.0.0.1:1", "bypass": "127.0.0.1"},
                )
                try:
                    response = request.get(
                        "/ledger",
                        max_redirects=0,
                        timeout=5000,
                        fail_on_status_code=True,
                    )
                    dump(scratch / "ledger.json", response.json())
                finally:
                    request.dispose()
            dump(
                scratch / "final-db.json",
                database_snapshot(cluster, database, password),
            )
            dump(
                scratch / "journal.json",
                journal_snapshot(scratch / "local" / "TaskBot" / "quota-recovery"),
            )
        finally:
            shop.shutdown()
            thread.join()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=CASES)
    parser.add_argument("artifact", type=Path)
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--compare", type=Path)
    args = parser.parse_args()
    if os.name != "nt" or os.environ.get("PYTHON_DOTENV_DISABLED") != "1":
        parser.error("Run with dotenv disabled on the Windows Phase 1 test host")
    check_dotenv(PROJECT)
    cluster = (Path(os.environ["LOCALAPPDATA"]) / "TaskBot" / "phase1-pg18").resolve(
        strict=True
    )
    artifact = args.artifact.resolve()
    verification = cluster / "verification"
    if artifact == verification or not artifact.is_relative_to(verification):
        parser.error(
            "Choose a fresh artifact path inside the local verification folder"
        )
    reference = args.compare.resolve(strict=True) if args.compare is not None else None
    if reference is not None and not reference.is_relative_to(verification):
        parser.error("External artifacts must be inside the local verification folder")
    reports = artifact / "reports"
    if reference is not None:
        reports = reference.parent / "output"
        if Path(read_json(reference / "report-root.json")) != reports:
            parser.error(
                "External report staging path does not match its recorded root"
            )
        if read_json(reference / "origin.json") != f"http://127.0.0.1:{args.port}":
            parser.error(
                "--port must match the external run's recorded loopback origin"
            )
    artifact.mkdir()
    password = os.environ.pop("PILOT_DB_PASSWORD")
    exercise(cluster, artifact, reports, args.case, args.port, password)
    checked_run(artifact, args.case)
    if (artifact / "browser-isolation.log").read_text(
        encoding="utf-8"
    ).splitlines() != ["Firefox route aborted the non-loopback probe"]:
        raise RuntimeError("Expected one isolated Firefox context")
    if reference is not None:
        compare(reference, artifact, args.case)
    print(f"PASS {args.case}: {artifact}")


if __name__ == "__main__":
    main()
