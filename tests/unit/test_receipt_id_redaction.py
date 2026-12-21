"""Receipt `transactionId` query values never reach logs, report rows or events (F601-F603).

Every id here is a synthetic dummy UUID.
"""

import csv
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import src.reporting.transaction_report_coordinator as reporter_module
from src.business_workflow.customer_transaction.transaction_records import (
    TransactionRecords,
)
from src.shared import privacy
from src.shared.logging_utils import configure_logging, logger
from src.shared.transaction_outcome import TransactionOutcome

RECEIPT_ID = "00000000-aaaa-4bbb-8ccc-123456789abc"
BASE = "https://shop.invalid/receipt"


@pytest.fixture(autouse=True)
def _nik_masking_on():
    privacy.set_nik_masking(True)
    yield
    privacy.set_nik_masking(True)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (
            f"{BASE}?receipt=true&transactionId={RECEIPT_ID}",
            f"{BASE}?receipt=true&transactionId=<redacted>",
        ),
        (
            f"{BASE}?transactionId={RECEIPT_ID}&receipt=true",
            f"{BASE}?transactionId=<redacted>&receipt=true",
        ),
        (
            f"{BASE}?transactionid={RECEIPT_ID}",
            f"{BASE}?transactionid=<redacted>",
        ),
        (
            f"{BASE}?TRANSACTIONID={RECEIPT_ID}#top",
            f"{BASE}?TRANSACTIONID=<redacted>#top",
        ),
        (
            f"{BASE}?a=1;transactionId={RECEIPT_ID}",
            f"{BASE}?a=1;transactionId=<redacted>",
        ),
        (
            f"{BASE}%3FtransactionId%3D{RECEIPT_ID}%26receipt%3Dtrue",
            f"{BASE}%3FtransactionId%3D<redacted>%26receipt%3Dtrue",
        ),
        (
            f"{BASE}?receipt=true&transactionId%3D{RECEIPT_ID}",
            f"{BASE}?receipt=true&transactionId%3D<redacted>",
        ),
        (
            f"{BASE}?receipt=true%26transactionId={RECEIPT_ID}",
            f"{BASE}?receipt=true%26transactionId=<redacted>",
        ),
        (
            f"{BASE}?receipt=true&transactionId=",
            f"{BASE}?receipt=true&transactionId=",
        ),
        (
            f"went to {BASE}?transactionId={RECEIPT_ID} and failed",
            f"went to {BASE}?transactionId=<redacted> and failed",
        ),
        (
            f'"{BASE}?transactionId={RECEIPT_ID}"',
            f'"{BASE}?transactionId=<redacted>"',
        ),
        (
            f"{BASE}?transactionId={RECEIPT_ID}&transactionId={RECEIPT_ID}",
            f"{BASE}?transactionId=<redacted>&transactionId=<redacted>",
        ),
        # Encoded fragment prefix (kills a mutation that drops %23).
        (
            f"{BASE}%23transactionId%3D{RECEIPT_ID}",
            f"{BASE}%23transactionId%3D<redacted>",
        ),
        # Double-encoded forms.
        (
            f"{BASE}%253FtransactionId%253D{RECEIPT_ID}%2526receipt%253Dtrue",
            f"{BASE}%253FtransactionId%253D<redacted>%2526receipt%253Dtrue",
        ),
        (
            f"{BASE}?a=1%2526transactionId%253D{RECEIPT_ID}",
            f"{BASE}?a=1%2526transactionId%253D<redacted>",
        ),
        # JSON-escaped separators.
        (
            f"{BASE}?a=1\\u0026transactionId\\u003d{RECEIPT_ID}\\u0026b=2",
            f"{BASE}?a=1\\u0026transactionId\\u003d<redacted>\\u0026b=2",
        ),
        (
            f"{BASE}\\u003ftransactionId=" + RECEIPT_ID,
            f"{BASE}\\u003ftransactionId=<redacted>",
        ),
        # Bare parameter at the start of a string or of a line.
        (
            f"transactionId={RECEIPT_ID}&receipt=true",
            "transactionId=<redacted>&receipt=true",
        ),
        (
            f"first line\ntransactionId={RECEIPT_ID}",
            "first line\ntransactionId=<redacted>",
        ),
        # The value stops at characters that are not URL value characters.
        (
            f"{BASE}?transactionId={RECEIPT_ID};note=keep",
            f"{BASE}?transactionId=<redacted>;note=keep",
        ),
        (
            f"(url {BASE}?transactionId={RECEIPT_ID}), then",
            f"(url {BASE}?transactionId=<redacted>), then",
        ),
    ],
)
def test_sanitize_text_redacts_only_the_transaction_id_value(raw, expected):
    assert privacy.sanitize_text(raw) == expected
    assert RECEIPT_ID not in privacy.sanitize_text(raw)


@pytest.mark.parametrize(
    "unchanged",
    [
        f"{BASE}?receipt=true",
        "https://shop.invalid/home",
        "https://shop.invalid/x?other=transactionId",
        f"{BASE}?mytransactionId={RECEIPT_ID}",
        f"{BASE}?transactionIdUnique={RECEIPT_ID}",
        "plain text with transactionId mentioned",
        "transactionId=",
    ],
)
def test_sanitize_text_leaves_other_urls_and_parameters_unchanged(unchanged):
    assert privacy.sanitize_text(unchanged) == unchanged


def test_redaction_is_idempotent_and_nested_values_are_covered():
    once = privacy.sanitize_text(f"{BASE}?transactionId={RECEIPT_ID}")
    assert privacy.sanitize_text(once) == once
    nested = privacy.sanitize_public_value(
        {"rows": [{"url": f"{BASE}?transactionId={RECEIPT_ID}"}]}
    )
    assert nested == {"rows": [{"url": f"{BASE}?transactionId=<redacted>"}]}
    assert privacy.sanitize_log_value("url", f"{BASE}?transactionId={RECEIPT_ID}") == (
        f"{BASE}?transactionId=<redacted>"
    )


def test_redaction_keeps_json_around_the_url_parseable():
    url = f"{BASE}?receipt=true&transactionId={RECEIPT_ID}"
    once = json.dumps({"url": url, "n": 1})
    twice = json.dumps(once)
    for text in (once, twice):
        cleaned = privacy.sanitize_text(text)
        assert RECEIPT_ID not in cleaned
        json.loads(cleaned)
    assert json.loads(json.loads(privacy.sanitize_text(twice))) == {
        "url": f"{BASE}?receipt=true&transactionId=<redacted>",
        "n": 1,
    }


def test_transaction_outcome_log_record_carries_no_receipt_id(tmp_path):
    metadata = configure_logging(log_dir=str(tmp_path), app_name="rid", run_id="r1")
    records = SimpleNamespace(
        operator_id="operator_01",
        page=SimpleNamespace(url=f"{BASE}?receipt=true&transactionId={RECEIPT_ID}"),
    )
    TransactionRecords._log_transaction_outcome(
        records,
        "3573051412869999",
        TransactionOutcome(status="completed", reason="ok", evidence="receipt"),
    )
    logger.complete()
    text = Path(metadata["json_log_path"]).read_text(encoding="utf-8")
    assert RECEIPT_ID not in text
    record = next(
        json.loads(line)["record"]
        for line in text.splitlines()
        if "transaction.outcome" in line
    )
    assert record["extra"]["url"] == f"{BASE}?receipt=true&transactionId=<redacted>"


def test_csv_jsonl_and_workflow_event_rows_carry_no_receipt_id(tmp_path):
    reporter = reporter_module.TransactionReporter(
        out_dir=str(tmp_path), operator_id="operator_01"
    )
    receipt_url = f"{BASE}?receipt=true&transactionId={RECEIPT_ID}"
    nik = "3573051412869999"
    reporter.complete(nik, reporter.start_item(nik), url=receipt_url)
    reporter.error(
        nik,
        reporter.start_item(nik),
        exc=RuntimeError(f"moved to {receipt_url}"),
        url=receipt_url,
    )
    reporter.record_retry(
        nik,
        process="process_single_nik",
        trigger="general_error",
        attempt_number=1,
        retry_number=1,
        max_retries=2,
        exc=RuntimeError("x"),
        url=receipt_url,
    )
    reporter.record_workflow_event(nik, event="e", stage="s", url=receipt_url)
    reporter.write_files()

    files = [path for path in reporter.run_dir.rglob("*") if path.is_file()]
    persisted = "\n".join(
        path.read_text(encoding="utf-8", errors="replace") for path in files
    )
    assert RECEIPT_ID not in persisted
    expected = f"{BASE}?receipt=true&transactionId=<redacted>"
    csv_urls = [
        row["url"]
        for path in files
        if path.suffix == ".csv"
        for row in csv.DictReader(path.read_text(encoding="utf-8").splitlines())
        if "url" in row
    ]
    assert expected in csv_urls
    jsonl_urls = [
        json.loads(line).get("url")
        for path in files
        if path.suffix == ".jsonl"
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert jsonl_urls.count(expected) >= 2  # row stream and the workflow event
    event_lines = reporter.workflow_events_path.read_text(encoding="utf-8").splitlines()
    assert json.loads(event_lines[0])["url"] == expected
