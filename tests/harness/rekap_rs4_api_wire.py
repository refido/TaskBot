"""Save switch-off API responses for deterministic direct, crash and DB runs.

Compare a baseline and candidate with the same fixture, including the raw
OpenAPI response and summary ETags. Only the ASGI interface is exercised.
"""

import asyncio
import json
import os
import sys
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING
from unittest.mock import Mock, patch
from uuid import UUID

from starlette.types import Message, Scope

if TYPE_CHECKING:
    from fastapi import FastAPI


async def get(
    app: FastAPI, route: str, *, etag: bytes | None = None
) -> tuple[int, dict[bytes, bytes], bytes]:
    headers = [(b"authorization", b"Bearer local-synthetic")]
    if etag is not None:
        headers.append((b"if-none-match", etag))
    scope: Scope = {
        "type": "http",
        "method": "GET",
        "http_version": "1.1",
        "scheme": "http",
        "path": route,
        "raw_path": route.encode(),
        "root_path": "",
        "query_string": b"",
        "headers": headers,
        "server": ("127.0.0.1", 49152),
        "client": ("127.0.0.1", 49153),
    }
    sent: list[Message] = []
    received = False

    async def receive() -> Message:
        nonlocal received
        if received:
            await asyncio.Event().wait()
        received = True
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: Message) -> None:
        sent.append(message)

    await app(scope, receive, send)
    start, *body = sent
    return (
        int(start["status"]),
        dict(start["headers"]),
        b"".join(part["body"] for part in body),
    )


async def capture(project: Path, output: Path) -> None:
    sys.path.insert(0, str(project))
    from src.api.http import create_app
    from src.api.run_totals import report_directory
    from src.controllers import ControllerContext, runs
    from src.database.app_store.connection import AppDatabase
    from src.database.app_store.run_store import RunRecord

    now = datetime(2026, 12, 10, 12, tzinfo=UTC)
    report_id = "20261210_120000_ab01"
    fixed = RunRecord(
        run_id=UUID(int=1),
        operator_id="operator_01",
        source="batch",
        batch_id=UUID(int=2),
        max_items=None,
        first_processing_day=False,
        status="completed",
        status_reason=None,
        settings_version=1,
        report_run_id=report_id,
        execution_status="completed",
        persistence_status="successful",
        counts={"completed": 1},
        submitted_at=now,
        started_at=now,
        ended_at=now,
    )
    context = ControllerContext(
        database=Mock(spec=AppDatabase), reports_root=output / "fixture"
    )
    app = create_app(lambda: context, token="local-synthetic", environ={})
    status, _, raw = await get(app, "/v1/openapi.json")
    assert status == 200
    (output / "openapi.json").write_bytes(raw)

    folder = (
        report_directory(context.reports_root, report_id) / "operators" / "operator_01"
    )
    folder.mkdir(parents=True)
    (folder / "rekap-shadow.json").write_text(
        '{"counts":{"match":1}}', encoding="utf-8"
    )
    fixtures = {
        "direct": fixed,
        "crash": replace(
            fixed,
            status="needs_review",
            status_reason="worker_stopped_during_run",
            counts=None,
        ),
        "db_inside": replace(
            fixed, source="database_queue", batch_id=None, area="inside"
        ),
    }
    for case, run in fixtures.items():
        snapshot = {
            "counts": run.counts or {},
            "run_id": report_id,
            "operator_id": run.operator_id,
        }
        (folder / "summary.json").write_text(json.dumps(snapshot), encoding="utf-8")
        with patch.object(runs, "get_run", return_value=run):
            endpoint = f"/v1/runs/{run.run_id}"
            for name, suffix in (("run", ""), ("summary", "/summary")):
                status, headers, raw = await get(app, endpoint + suffix)
                assert status == 200 and "rekap_shadow" not in json.loads(raw)
                (output / f"{case}-{name}.json").write_bytes(raw)
                if suffix:
                    tag = headers[b"etag"]
                    status, _, body = await get(app, endpoint + suffix, etag=tag)
                    assert status == 304 and body == b""
                    (output / f"{case}-summary.etag").write_bytes(tag)


if __name__ == "__main__":
    if os.environ.get("PYTHON_DOTENV_DISABLED") != "1":
        raise SystemExit("Set PYTHON_DOTENV_DISABLED=1 before running this probe")
    os.environ.pop("TASKBOT_REKAP_SHADOW", None)
    tree, target = map(Path, sys.argv[1:])
    target.mkdir()
    asyncio.run(capture(tree.resolve(), target.resolve()))
