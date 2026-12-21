"""Live summary HTTP contract and compatibility with the in-place report writer."""

import hashlib
import json
import os
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from playwright.sync_api import Playwright
from test_api_http import TOKEN, _Server, number

from src.api import run_summary as summary
from src.api.run_totals import report_directory
from src.controllers import ConflictError, ControllerContext
from src.controllers import runs as run_cases
from src.controllers.run_execution import PreparedRun, finish_run
from src.database.app_store import run_store, settings_store
from src.database.app_store.connection import AppDatabase
from src.database.app_store.run_store import RunRecord
from src.reporting.report_files.file_writer import FileWriter
from src.shared.privacy import sanitize_text

REPORT_ID = "20261202_110000_fade"
NOW = datetime(2026, 12, 2, tzinfo=UTC)
RUN = RunRecord(
    run_id=uuid.UUID(int=1),
    operator_id="operator_01",
    source="batch",
    batch_id=None,
    max_items=None,
    first_processing_day=False,
    status="running",
    status_reason=None,
    settings_version=1,
    report_run_id=REPORT_ID,
    execution_status=None,
    persistence_status=None,
    counts=None,
    submitted_at=NOW,
    started_at=NOW,
    ended_at=None,
)


def report_path(root: Path) -> Path:
    path = (
        report_directory(root, REPORT_ID)
        / "operators"
        / RUN.operator_id
        / "summary.json"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def test_finished_dashboard_stop_surfaces_in_summary_http(
    tmp_path, monkeypatch, playwright: Playwright
):
    database = Mock(spec=AppDatabase)
    database.transaction = Mock(side_effect=nullcontext)
    save_status = Mock()
    monkeypatch.setattr(run_store, "finish_run", save_status)
    monkeypatch.setattr(settings_store, "read_settings", Mock())
    prepared = PreparedRun(RUN, 1, "Operator", "OPERATOR_1", "", "", (number(1),))
    assert (
        finish_run(
            database,
            prepared,
            outcome={
                "status": "completed_with_errors",
                "execution_status": "completed",
                "status_reason": "dashboard_unusable",
            },
            customer_outcomes={},
            report_run_id=None,
        )
        == "completed_with_errors"
    )
    assert save_status.call_args.kwargs["status_reason"] == "dashboard_unusable"

    run = replace(
        RUN,
        status=save_status.call_args.kwargs["status"],
        status_reason=save_status.call_args.kwargs["status_reason"],
    )
    monkeypatch.setattr(run_cases, "get_run", lambda *_: run)
    report_path(tmp_path).write_text('{"counts": {}}', encoding="utf-8")
    context = ControllerContext(database=database, reports_root=tmp_path)
    with _Server(context) as origin:
        request = playwright.request.new_context(
            base_url=origin, extra_http_headers={"Authorization": f"Bearer {TOKEN}"}
        )
        try:
            response = request.get(f"/v1/runs/{run.run_id}/summary")
            assert response.status == 200
            assert response.json()["status"] == "completed_with_errors"
            assert response.json()["status_reason"] == "dashboard_unusable"
        finally:
            request.dispose()


def test_summary_counts_unconfirmed_sales_apart_from_other_errors():
    # N3: both labels were added up as "other" before.
    snapshot = {
        "analytics": {
            "error_analysis": {
                "error_labels": {"sale_unconfirmed": 2, "a private reason": 1}
            }
        },
        "nik_lists": {"errors_by_label": {"sale_unconfirmed": [number(1), number(2)]}},
    }

    payload = summary.project_summary(RUN, snapshot)

    assert payload["error_labels"] == {"sale_unconfirmed": 2, "other": 1}
    assert payload["customer_groups"]["error_label:sale_unconfirmed"] == 2


def test_mode_1_summary_and_record_expose_hold_count_without_changing_legacy_bytes(
    tmp_path, monkeypatch, playwright: Playwright
):
    review = {
        "hold_count": 3,
        "stop_cause": "total_holds_limit",
        "recovery_path": "/v1/recovery",
    }
    run = replace(
        RUN,
        status="needs_review",
        status_reason="sale_unconfirmed",
        counts={"error": 3},
    )
    monkeypatch.setattr(run_cases, "get_run", lambda *_: run)
    report_path(tmp_path).write_text('{"counts": {"error": 3}}', encoding="utf-8")
    context = ControllerContext(database=Mock(spec=AppDatabase), reports_root=tmp_path)
    path = f"/v1/runs/{run.run_id}"
    with _Server(context) as origin:
        request = playwright.request.new_context(
            base_url=origin, extra_http_headers={"Authorization": f"Bearer {TOKEN}"}
        )
        try:
            before = request.get(f"{path}/summary")
            assert before.ok and "review" not in before.json()
            run = replace(run, counts={"error": 3, "review": review})
            assert request.get(path).json()["counts"]["review"] == review
            after = request.get(f"{path}/summary")
            assert after.ok and after.json().pop("review") == review
            assert after.json() == {**before.json(), "review": review}
            assert after.headers["etag"] != before.headers["etag"]
            run = replace(run, counts={"error": 3})
            assert request.get(f"{path}/summary").body() == before.body()
        finally:
            request.dispose()


def test_partial_prefix_never_passes_and_retry_closes_before_parse(
    tmp_path, monkeypatch
):
    path = report_path(tmp_path)
    payload = {"counts": {"completed": 1}, "unknown": "µ"}
    content = json.dumps(payload, ensure_ascii=False, indent=2).encode()
    monkeypatch.setattr(time, "sleep", lambda _: None)
    for length in range(len(content)):
        path.write_bytes(content[:length])
        with pytest.raises(ConflictError, match="not ready"):
            summary.load_snapshot(tmp_path, RUN)

    original = json.loads
    attempts = 0
    renamed = path.with_suffix(".hold")
    if sys.platform == "win32":
        with path.open("rb"), pytest.raises(PermissionError):
            path.rename(renamed)

    def rewrite_after_read(raw):
        nonlocal attempts
        attempts += 1
        # Windows denies the rename if Path.read_bytes left its CRT handle open.
        path.rename(renamed)
        renamed.rename(path)
        if attempts == 1:
            path.write_bytes(content)
        return original(raw)

    monkeypatch.setattr(json, "loads", rewrite_after_read)
    assert summary.load_snapshot(tmp_path, RUN) == payload
    assert attempts == 2


def test_snapshot_rejects_wrong_identity_external_path_and_oversize(
    tmp_path, monkeypatch
):
    root = tmp_path / "synthetic"
    path = report_path(root)
    for key, value in (
        ("operator_id", "operator_02"),
        ("run_id", "20261202_110000_dead"),
    ):
        path.write_text(json.dumps({"counts": {}, key: value}), encoding="utf-8")
        with pytest.raises(ConflictError) as mismatch:
            summary.load_snapshot(root, RUN)
        assert mismatch.value.code == "run_summary_not_ready"
    path.write_text('{"counts": {}}', encoding="utf-8")
    original = Path.resolve
    with monkeypatch.context() as patch:
        patch.setattr(
            Path,
            "resolve",
            lambda self, *args, **kwargs: (
                tmp_path / "outside.json"
                if self == path
                else original(self, *args, **kwargs)
            ),
        )
        with pytest.raises(ConflictError) as outside:
            summary.load_snapshot(root, RUN)
        assert outside.value.code == "run_summary_not_ready"
    cap = 8 * 1024 * 1024
    complete = b'{"counts": {}}'
    path.write_bytes(complete.ljust(cap, b" "))
    assert summary.load_snapshot(root, RUN) == {"counts": {}}
    with path.open("ab") as stream:
        stream.write(b" ")
    with pytest.raises(ConflictError) as too_large:
        summary.load_snapshot(root, RUN)
    assert too_large.value.code == "run_summary_too_large"


def test_snapshot_rejects_file_that_outgrows_limit_during_read(tmp_path, monkeypatch):
    path = report_path(tmp_path)
    path.write_bytes(b'{"counts": {}}')
    fstat = os.fstat

    def grow_after_measurement(descriptor: int):
        measured = fstat(descriptor)
        with path.open("ab") as stream:
            stream.write(b" " * (8 * 1024 * 1024 + 1 - measured.st_size))
        return measured

    with monkeypatch.context() as patch:
        patch.setattr(os, "fstat", grow_after_measurement)
        with pytest.raises(ConflictError) as too_large:
            summary.load_snapshot(tmp_path, RUN)
    assert too_large.value.code == "run_summary_too_large"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows sharing contract")
def test_summary_readers_do_not_break_in_place_windows_writer(tmp_path):
    path = report_path(tmp_path)
    writer = FileWriter(path, path)
    payload = {"counts": {"completed": 5000}, "rows": ["synthetic"] * 5000}
    writer.write_json(path, payload)
    with path.open("rb") as handle:
        # Deterministic overlap. This raises on Windows if reading denies write sharing.
        writer.write_json(path, payload)
        assert handle.read()
    ready = Barrier(4, timeout=10)

    def read():
        ready.wait()
        for _ in range(100):
            try:
                result = summary.load_snapshot(tmp_path, RUN)
            except ConflictError:
                continue
            assert result == payload

    with ThreadPoolExecutor(3) as pool:
        readers = [pool.submit(read) for _ in range(3)]
        ready.wait()
        for _ in range(100):
            writer.write_json(path, payload)
        for reader in readers:
            reader.result()
    assert summary.load_snapshot(tmp_path, RUN) == payload


def test_summary_http_lifecycle_redaction_and_conditionals(
    tmp_path, monkeypatch, playwright: Playwright
):
    run = replace(RUN, report_run_id=None)
    mask = True
    version = 1

    def lookup(_context, run_id):
        assert run.run_id == run_id
        return run

    monkeypatch.setattr(run_cases, "get_run", lookup)
    monkeypatch.setattr(
        settings_store,
        "read_settings",
        lambda _: SimpleNamespace(mask_nik=mask, version=version),
    )
    database = Mock(spec=AppDatabase)
    database.transaction = Mock(side_effect=nullcontext)
    root = tmp_path / "synthetic"
    context = ControllerContext(database=database, reports_root=root)
    endpoint = f"/v1/runs/{RUN.run_id}/summary"
    with _Server(context) as origin:
        request = playwright.request.new_context(base_url=origin)
        assert request.get(endpoint).status == 401
        request.dispose()
        request = playwright.request.new_context(
            base_url=origin, extra_http_headers={"Authorization": f"Bearer {TOKEN}"}
        )
        response = request.get(endpoint, headers={"If-None-Match": "*"})
        assert response.status == 409
        assert response.json()["error"]["code"] == "run_summary_not_ready"
        run = RUN
        path = report_path(root)
        path.write_text('{"counts":', encoding="utf-8")
        assert request.get(endpoint).status == 409

        # The redactor handles the email but has no rule for arbitrary supplied names.
        monkeypatch.setattr("src.shared.privacy._mask_nik", True)
        private_name = "Name: Fictional Gearbox"
        email = "summary-fixture@example.invalid"
        private = number(8)
        reason = f"{private_name} {email} {private}"
        assert private_name in sanitize_text(reason)
        assert email not in sanitize_text(reason)
        assert private not in sanitize_text(reason)
        masked = "999900****000007"
        snapshot = {
            "counts": {"total": 3, "completed": 2, "error": 1, reason: 1},
            "total_niks": 3,
            "analytics": {
                "skip_reasons": {reason: 1},
                "error_analysis": {
                    "error_frequency": {reason: 1},
                    "total_errors": 1,
                    "error_labels": {reason: 1},
                },
                "performance": {"throughput_per_minute": 1.7, reason: 1},
            },
            "retry_report": {
                "by_process": {reason: [masked]},
                "by_trigger": {reason: [masked]},
            },
            "nik_lists": {"successful": [private, masked, reason]},
            "paths": {"ignored": "c:/private/"},
        }
        path.write_text(json.dumps(snapshot), encoding="utf-8")
        meta = path.parents[2] / "run_meta.json"
        meta.write_text(
            json.dumps(
                {
                    "run_id": REPORT_ID,
                    "status": "completed",
                    "operators": [RUN.operator_id],
                    "ended_at": NOW.isoformat(),
                }
            ),
            encoding="utf-8",
        )
        totals_path = f"/v1/runs/{RUN.run_id}/totals"
        partial = request.get(totals_path).json()
        assert partial["status"] == "running"
        assert not partial["finished"]
        assert partial["ended_at"] is None
        path.write_text('{"counts":', encoding="utf-8")
        assert request.get(totals_path).json()["error"]["code"] == "report_not_ready"
        path.write_text(json.dumps(snapshot), encoding="utf-8")
        response = request.get(endpoint)
        assert response.ok
        document = response.json()
        assert document["running"]
        assert document["last_updated_at"] is None
        assert document["counts"]["completed"] == 2
        assert document["counts"]["other"] == 1
        assert document["error_labels"] == {"other": 1}
        assert document["retry_by_process"] == {"other": 1}
        assert document["retry_by_trigger"] == {"other": 1}
        assert document["skip_reasons"] == {"other": 1}
        assert document["error_frequency"] == {"application_level_error": 1}
        assert document["performance"] == {"throughput_per_minute": 1.7}
        assert all(
            value not in response.text()
            for value in (private, email, private_name, "c:/private/")
        )
        etag = response.headers["etag"]
        assert etag == f'"{hashlib.sha256(response.body()).hexdigest()}"'
        unchanged = request.get(
            endpoint, headers={"If-None-Match": f'"unused", W/{etag}'}
        )
        assert unchanged.status == 304
        assert unchanged.body() == b""

        customer_path = endpoint + "/customers"
        assert request.get(customer_path + "?group=successful&limit=101").status == 422
        assert request.get(customer_path + "?group=unknown").status == 404
        page = request.get(customer_path + "?group=successful&limit=1")
        assert page.json()["customers"] == ["999900****000008"]
        assert page.json()["total"] == 2
        assert page.json()["run_id"] == str(RUN.run_id)
        assert not page.json()["allows_reveal"]
        assert page.json()["settings_version"] == 1
        etag_page = page.headers["etag"]
        assert (
            request.get(
                customer_path + "?group=successful&limit=1",
                headers={"If-None-Match": etag_page},
            ).status
            == 304
        )
        version = 2
        revised = request.get(
            customer_path + "?group=successful&limit=1",
            headers={"If-None-Match": etag_page},
        )
        assert revised.status == 200
        assert revised.json()["settings_version"] == 2
        assert revised.json()["customers"] == page.json()["customers"]
        run = replace(RUN, run_id=uuid.UUID(int=2))
        other = request.get(
            f"/v1/runs/{run.run_id}/summary/customers?group=successful&limit=1",
            headers={"If-None-Match": revised.headers["etag"]},
        )
        assert other.status == 200
        assert other.json()["run_id"] == str(run.run_id)
        run = RUN
        mask = False
        page = request.get(
            customer_path + "?group=successful&limit=1",
            headers={"If-None-Match": etag_page},
        )
        assert page.status == 200
        assert page.json()["allows_reveal"]
        assert page.json()["customers"] == [private]
        assert request.get(customer_path + "?group=successful&offset=1").json()[
            "customers"
        ] == [masked]

        run = replace(
            RUN,
            status="needs_review",
            status_reason="worker_stopped_during_run",
            ended_at=NOW,
        )
        interrupted = request.get(totals_path).json()
        assert interrupted["status"] == "needs_review"
        assert not interrupted["finished"]
        run = replace(RUN, status="completed", ended_at=NOW)
        final = request.get(endpoint, headers={"If-None-Match": etag})
        assert final.status == 200
        assert not final.json()["running"]
        assert final.json()["status"] == "completed"
        assert request.get(totals_path).json()["finished"]
        request.dispose()
