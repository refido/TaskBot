"""The private Rekap artifact is projected only as aggregate run evidence."""

import json
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from test_api_run_summary import NOW, REPORT_ID, RUN, TOKEN, _Server, report_path

from src.controllers import ControllerContext
from src.controllers import runs as run_cases
from src.database.app_store.connection import AppDatabase
from src.reporting import transaction_report_coordinator as reporting


@pytest.fixture
def shadow_artifact():
    private = (
        "synthetic_person",
        "0" * 15 + "7",
        "000000****000007",
        "fixture-receipt",
    )
    name, number, mask, receipt = private
    return (
        {
            "counts": {
                "match": 2,
                "no_match_yet": 1,
                "ambiguous": 0,
                "error": 0,
                name: 5,
            },
            "reasons": [
                "confirmed_matched",
                "confirmed_missing",
                "session_lost",
                number,
            ],
            "days": [{"rereads": 2, "day": "2026-12-02"}, {"rereads": 1}],
            "attempts": [
                {
                    "reason": "confirmed_matched",
                    "visible_after_seconds": 3.25,
                    "masked_number": mask,
                    "receipt_id": receipt,
                },
                {"reason": "confirmed_matched", "visible_after_seconds": 1},
                {"reason": "confirmed_missing", "visible_after_seconds": None},
                {"reason": name, "visible_after_seconds": "999"},
            ],
            "pilot_evidence": {"name": name, "number": number, "unconsumed": 99},
        },
        private,
    )


EXPECTED = {
    "counts": {"match": 2, "no_match_yet": 1, "ambiguous": 0, "error": 0},
    "reason_counts": {
        "confirmed_matched": 2,
        "confirmed_missing": 1,
        "session_lost": 1,
    },
    "rereads": 3,
    "max_visible_after_seconds": 3.25,
}


def test_rekap_summary_file_is_optional_and_aggregate_only(
    tmp_path, monkeypatch, shadow_artifact
):
    payload, private = shadow_artifact
    monkeypatch.setenv("TASKBOT_REKAP_SHADOW", "1")
    monkeypatch.setattr(reporting, "now_iso", NOW.isoformat)
    reporter = reporting.TransactionReporter(
        operator_id=RUN.operator_id,
        run_context=SimpleNamespace(
            run_id=REPORT_ID, started_at=NOW.isoformat(), run_dir=tmp_path
        ),
    )
    reporter.write_files()
    baseline = reporter.meta_path.read_bytes()
    assert "rekap_shadow" not in json.loads(baseline)
    (reporter.run_dir / "rekap-shadow.json").write_text(
        json.dumps(payload), encoding="utf-8"
    )
    reporter.write_files()
    enriched = reporter.meta_path.read_text(encoding="utf-8")
    assert json.loads(enriched)["rekap_shadow"] == EXPECTED
    assert all(value not in enriched for value in private)
    monkeypatch.setenv("TASKBOT_REKAP_SHADOW", "0")
    reporter.write_files()
    assert reporter.meta_path.read_bytes() == baseline


def test_rekap_summary_http_preserves_legacy_bytes_and_etag(
    tmp_path, monkeypatch, playwright, shadow_artifact
):
    payload, private = shadow_artifact
    run = replace(RUN, status="completed", ended_at=NOW)
    monkeypatch.setattr(run_cases, "get_run", lambda *_: run)
    monkeypatch.delenv("TASKBOT_REKAP_SHADOW", raising=False)
    summary = report_path(tmp_path)
    # An embedded block cannot substitute for the private artifact.
    summary.write_text(
        '{"counts": {}, "rekap_shadow": {"raw": true}}', encoding="utf-8"
    )
    artifact = summary.with_name("rekap-shadow.json")
    context = ControllerContext(database=Mock(spec=AppDatabase), reports_root=tmp_path)
    endpoint = f"/v1/runs/{run.run_id}/summary"
    with _Server(context) as origin:
        request = playwright.request.new_context(
            base_url=origin, extra_http_headers={"Authorization": f"Bearer {TOKEN}"}
        )
        try:
            baseline = request.get(endpoint)
            assert baseline.status == 200
            assert "rekap_shadow" not in baseline.json()
            monkeypatch.setenv("TASKBOT_REKAP_SHADOW", "1")
            absent = request.get(endpoint)
            assert absent.body() == baseline.body()
            artifact.write_text(json.dumps(payload), encoding="utf-8")
            response = request.get(
                endpoint, headers={"If-None-Match": baseline.headers["etag"]}
            )
            assert response.status == 200
            assert response.json()["rekap_shadow"] == EXPECTED
            assert all(value not in response.text() for value in private)
            assert response.headers["etag"] != baseline.headers["etag"]
            artifact.write_text("{", encoding="utf-8")
            assert request.get(endpoint).body() == baseline.body()
            artifact.write_text(
                '{"counts": {}, "reasons": ["stopped_by_owner"], "attempts": [], "days": []}',
                encoding="utf-8",
            )
            skipped = request.get(endpoint).json()["rekap_shadow"]
            assert skipped == {
                "counts": dict.fromkeys(EXPECTED["counts"], 0),
                "reason_counts": {"stopped_by_owner": 1},
                "rereads": 0,
                "max_visible_after_seconds": None,
            }
            artifact.write_text(json.dumps(payload), encoding="utf-8")
            monkeypatch.setenv("TASKBOT_REKAP_SHADOW", "0")
            disabled = request.get(endpoint)
            assert disabled.body() == baseline.body()
            assert disabled.headers["etag"] == baseline.headers["etag"]
        finally:
            request.dispose()


@pytest.mark.parametrize("failure", ["corrupt", "directory", "reader_raises"])
def test_rekap_reader_failure_still_writes_summary(tmp_path, monkeypatch, failure):
    monkeypatch.setenv("TASKBOT_REKAP_SHADOW", "1")
    monkeypatch.setattr(reporting, "now_iso", NOW.isoformat)
    reporter = reporting.TransactionReporter(
        operator_id=RUN.operator_id,
        run_context=SimpleNamespace(
            run_id=REPORT_ID, started_at=NOW.isoformat(), run_dir=tmp_path
        ),
    )
    reporter.write_files()
    baseline = reporter.meta_path.read_bytes()
    reporter.meta_path.unlink()
    artifact = reporter.run_dir / "rekap-shadow.json"
    if failure == "corrupt":
        artifact.write_bytes(b'{"counts": {"match": 1}')
    elif failure == "directory":
        artifact.mkdir()
    else:

        def broken(_folder):
            raise RuntimeError("synthetic reader failure")

        monkeypatch.setattr(reporting, "read_shadow_summary", broken)
    reporter.write_files()
    assert reporter.meta_path.read_bytes() == baseline
