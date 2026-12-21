"""Inject the archived file and transaction failures in the isolated CLI."""

import csv
import json
from collections.abc import Callable, Iterator, Mapping
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any
from unittest.mock import patch

from psycopg2.extensions import connection


@contextmanager
def interrupt_persistence(
    mode: str, reports: Path, nik: int, read_connection: Callable[[], connection]
) -> Iterator[None]:
    if not mode:
        yield
        return

    from src.database.operator_quota_store.operator_store import OperatorDatabaseManager
    from src.reporting.report_files.file_writer import FileWriter
    from src.reporting.report_files.models import TransactionRow

    fired = 0

    def observe(stage: str, writer_quota: int | None = None) -> None:
        (folder,) = reports.rglob("operators/operator_01")
        with (folder / "items.csv").open(encoding="utf-8", newline="") as stream:
            csv_statuses = [row["status"] for row in csv.DictReader(stream)]
        jsonl_statuses = [
            json.loads(line)["status"]
            for line in (folder / "items.jsonl")
            .read_text(encoding="utf-8")
            .splitlines()
        ]
        with closing(read_connection()) as db, db.cursor() as cur:
            cur.execute(
                'SELECT "KUOTA" FROM public."OPERATOR_1" WHERE "NIK"=%s', (nik,)
            )
            (committed_quota,) = cur.fetchone()
        snapshot = {
            "stage": stage,
            "csv": csv_statuses,
            "jsonl": jsonl_statuses,
            "committed_quota": committed_quota,
            "writer_quota": writer_quota,
        }
        with (reports / "fault-observations.jsonl").open("a", encoding="utf-8") as log:
            log.write(json.dumps(snapshot) + "\n")

    if mode in {"jsonl", "permanent"}:
        append = FileWriter._append_to_jsonl

        def interrupted_append(writer: FileWriter, row: TransactionRow) -> None:
            nonlocal fired
            if (fired == 0 or mode == "permanent") and row.status == "completed":
                fired += 1
                observe("after_csv_before_jsonl")
                raise OSError("dummy fixture: first JSONL append interrupted")
            append(writer, row)

        with patch.object(FileWriter, "_append_to_jsonl", interrupted_append):
            yield
        return

    if mode not in {"db_once", "db_always"}:
        raise ValueError("Unknown persistence fixture")
    upsert = OperatorDatabaseManager.upsert_report_payload
    sync = OperatorDatabaseManager.sync_report_payloads

    def interrupted_upsert(
        manager: OperatorDatabaseManager, payload: Mapping[str, Any], **kwargs: Any
    ) -> Any:
        nonlocal fired
        previous = upsert(manager, payload, **kwargs)
        if (fired == 0 or mode == "db_always") and payload.get("status") == "completed":
            fired += 1
            cur = kwargs["cursor"]
            cur.execute(
                'SELECT "KUOTA" FROM public."OPERATOR_1" WHERE "NIK"=%s', (nik,)
            )
            (writer_quota,) = cur.fetchone()
            observe("after_upsert_before_commit", writer_quota)
            raise RuntimeError("dummy fixture: interrupted write before commit")
        return previous

    def observed_sync(
        manager: OperatorDatabaseManager, *args: Any, **kwargs: Any
    ) -> Any:
        try:
            return sync(manager, *args, **kwargs)
        except RuntimeError:
            observe("after_rollback")
            raise

    with (
        patch.object(
            OperatorDatabaseManager, "upsert_report_payload", interrupted_upsert
        ),
        patch.object(OperatorDatabaseManager, "sync_report_payloads", observed_sync),
    ):
        yield
