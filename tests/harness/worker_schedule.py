"""Hold both real account threads at their first completed report append."""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from threading import Barrier, Event, Lock, current_thread
from types import ModuleType
from typing import Any
from unittest.mock import patch


@contextmanager
def schedule_workers(main: ModuleType, first: str, output: Path) -> Iterator[None]:
    from src.reporting.report_files.file_writer import FileWriter
    from src.reporting.report_files.models import TransactionRow

    both_ready = Barrier(2, timeout=90)
    first_collected = Event()
    lock = Lock()

    def record(kind: str, operator: str = "", **fields: Any) -> None:
        with lock, output.open("a", encoding="utf-8") as stream:
            stream.write(
                json.dumps(
                    dict(
                        kind=kind,
                        operator=operator,
                        thread=current_thread().name,
                        **fields,
                    )
                )
                + "\n"
            )

    def sink(message: Any) -> None:
        extra = message.record["extra"]
        event = extra.get("event")
        operator = extra.get("operator_id", "")
        if event == "app.concurrent_start":
            record("pool", workers=extra["max_workers"])
        elif event in {"account.thread.finished", "account.thread.crashed"}:
            record(
                event,
                operator,
                status=extra.get("status"),
                success=extra.get("success"),
            )
            if event == "account.thread.finished" and operator == first:
                first_collected.set()

    original_process = main.process_accounts

    def collect(*args: Any, **kwargs: Any) -> list[tuple[str, bool]]:
        handle = main.logger.add(sink, level=0, enqueue=False, catch=False)
        try:
            results: list[tuple[str, bool]] = original_process(*args, **kwargs)
            record("returned", results=results)
            return results
        finally:
            main.logger.remove(handle)

    append = FileWriter.append_row

    def gated_append(writer: FileWriter, row: TransactionRow) -> None:
        if row.status != "completed":
            append(writer, row)
            return
        operator = row.operator_id
        record("arrived_before_sale_append", operator)
        both_ready.wait()
        if operator != first and not first_collected.wait(100):
            raise TimeoutError("First account was not collected")
        record("release_sale_append", operator)
        append(writer, row)
        record("sale_appended", operator)

    with (
        patch.object(main, "process_accounts", collect),
        patch.object(FileWriter, "append_row", gated_append),
    ):
        yield
