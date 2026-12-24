"""The committed OpenAPI documents equal the ones the code generates (API Q8).

`docs/api/openapi.json` is the document with every optional API switch off;
`docs/api/openapi-all-switches.json` has every switch in `src.api.http.switches` on and
feeds the GUI contract projection. Regenerate both with
`uv run --locked python scripts/export_openapi.py` after an intended contract change, so
the change shows in review.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from src.api.http import create_app
from src.api.http.switches import all_switches_on
from src.controllers import ControllerContext

COMMITTED = Path(__file__).resolve().parents[2] / "docs" / "api" / "openapi.json"
ALL_SWITCHES = COMMITTED.with_name("openapi-all-switches.json")


def _generated() -> dict[str, object]:
    def no_database() -> ControllerContext:
        raise AssertionError("Building the document must not touch the database.")

    return create_app(no_database, token="t" * 32).openapi()


def test_committed_document_is_current() -> None:
    assert json.loads(COMMITTED.read_text(encoding="utf-8")) == _generated()


def test_document_uses_the_project_error_shape_and_bearer_token() -> None:
    document = _generated()
    text = json.dumps(document)
    assert "HTTPValidationError" not in text
    paths = document["paths"]
    assert isinstance(paths, dict)
    for path, operations in paths.items():
        for method, operation in operations.items():
            if path == "/v1/health":
                assert "security" not in operation
                continue
            assert operation["security"] == [{"BearerToken": []}], (method, path)
            if "422" in operation["responses"]:
                schema = operation["responses"]["422"]["content"]["application/json"][
                    "schema"
                ]
                assert schema == {"$ref": "#/components/schemas/ErrorResponse"}, (
                    method,
                    path,
                )


def test_named_batches_are_optional_but_never_null_or_empty() -> None:
    components = _generated()["components"]
    assert isinstance(components, dict)
    schema = components["schemas"]["RunAllCreate"]
    field = schema["properties"]["batch_ids"]
    assert (field["type"], field["minProperties"]) == ("object", 1)
    assert "anyOf" not in field and "batch_ids" not in schema.get("required", [])


def test_examples_are_synthetic() -> None:
    text = json.dumps(_generated())
    numbers = set(re.findall(r"(?<![0-9])[0-9]{16}(?![0-9])", text))
    assert numbers <= {"0000000000000001", "0000000000000002", "0000000000000003"}
    emails = set(re.findall(r"[\w.+-]+@[\w.-]+", text))
    assert emails <= {"first.operator@example.com"}


def test_customer_view_parameters_and_response_models_are_documented() -> None:
    document = _generated()
    paths = document["paths"]
    assert isinstance(paths, dict)
    base = "/v1/operators/{operator_id}"
    queue = paths[base + "/queue-preview"]["get"]
    daily = paths[base + "/daily"]["get"]
    for operation, model in (
        (queue, "QueuePreviewOut"),
        (daily, "DailyCustomerListOut"),
    ):
        assert "requestBody" not in operation
        assert set(operation["responses"]) == {"200", "401", "404", "422", "503"}
        assert (
            "unsupported_operator_table" in operation["responses"]["422"]["description"]
        )
        schema = operation["responses"]["200"]["content"]["application/json"]["schema"]
        assert schema == {"$ref": f"#/components/schemas/{model}"}
    queue_params = {p["name"]: p["schema"] for p in queue["parameters"]}
    assert queue_params["limit"]["maximum"] == queue_params["limit"]["default"] == 100
    assert queue_params["limit"]["minimum"] == 1
    assert queue_params["first_processing_day"]["default"] is False
    daily_parameters = {p["name"]: p for p in daily["parameters"]}
    assert daily_parameters["day"]["description"] == (
        "WIB date (YYYY-MM-DD). Defaults to today in Asia/Jakarta."
    )
    daily_params = {name: p["schema"] for name, p in daily_parameters.items()}
    assert any(
        choice.get("type") == "string" and choice.get("format") == "date"
        for choice in daily_params["day"]["anyOf"]
    )
    assert daily_params["limit"]["maximum"] == 500
    assert daily_params["offset"]["default"] == 0
    components = document["components"]
    assert isinstance(components, dict)
    queue_schema = components["schemas"]["QueuePreviewOut"]
    assert {"eligible_count", "total_count"} <= set(queue_schema["required"])


def test_a_customer_return_documents_its_guards_without_a_customer_number() -> None:
    paths = _generated()["paths"]
    assert isinstance(paths, dict)
    base = "/v1/operators/{operator_id}/anomalies"
    listing = paths[base]["get"]
    assert set(listing["responses"]) == {"200", "401", "404", "422", "503"}
    decision = paths[base + "/{review_id}/return"]["post"]
    assert set(decision["responses"]) == {
        *("200", "401", "404", "412", "422", "428", "503")
    }
    names = {p["name"] for p in listing["parameters"] + decision["parameters"]}
    assert names == {"operator_id", "review_id", "If-Match", "limit", "offset"}


def test_customer_search_documents_lookup_only_in_body() -> None:
    paths = _generated()["paths"]
    assert isinstance(paths, dict)
    search = paths["/v1/customers/search"]["post"]
    assert "parameters" not in search
    assert set(search["responses"]) == {"200", "401", "404", "422", "503"}
    body = search["requestBody"]["content"]["application/json"]
    assert body["schema"] == {"$ref": "#/components/schemas/CustomerSearchIn"}
    assert body["examples"]["lookup"]["value"] == {
        "customer_numbers": ["0000000000000001"]
    }
    counts = paths["/v1/customers/status-counts"]["get"]
    assert "requestBody" not in counts
    assert set(counts["responses"]) == {"200", "401", "503"}
    assert counts["responses"]["200"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/CustomerStatusCountsOut"
    }


# --- The all-switches document ----------------------------------------------------------


def _generated_all_switches() -> dict[str, object]:
    def no_database() -> ControllerContext:
        raise AssertionError("Building the document must not touch the database.")

    return create_app(no_database, token="t" * 32, environ=all_switches_on()).openapi()


def _operations(document: dict[str, object]) -> dict[tuple[str, str], object]:
    paths = document["paths"]
    assert isinstance(paths, dict)
    return {
        (path, method): operation
        for path, item in paths.items()
        for method, operation in item.items()
    }


def test_committed_all_switches_document_is_current() -> None:
    assert json.loads(ALL_SWITCHES.read_text(encoding="utf-8")) == (
        _generated_all_switches()
    )


def test_all_off_document_has_no_switched_routes() -> None:
    all_off = json.loads(COMMITTED.read_text(encoding="utf-8"))
    every = json.loads(ALL_SWITCHES.read_text(encoding="utf-8"))
    switched = set(_operations(every)) - set(_operations(all_off))
    assert switched == {
        ("/v1/recovery/events/{event_id}/confirmed", "post"),
        ("/v1/recovery/events/{event_id}/no-sale", "post"),
        ("/v1/recovery/events/{event_id}/drain", "post"),
        ("/v1/recovery/jobs/{job_id}", "get"),
        ("/v1/standalone-runs", "get"),
        ("/v1/standalone-runs/{report_run_id}", "get"),
        ("/v1/diagnostics/logging", "get"),
        ("/v1/operators/{operator_id}/db2-preview", "get"),
        ("/v1/operators/{operator_id}/db2-preview/manual-comparison", "post"),
        ("/v1/operators/{operator_id}/db2-preview/day-comparisons", "post"),
        ("/v1/db2-preview/day-comparisons/{comparison_id}/close", "post"),
        ("/v1/db2-preview/day-comparisons/{comparison_id}", "delete"),
        ("/v1/recovery/corrections", "get"),
        ("/v1/recovery/events/{event_id}/correction-preview", "get"),
        ("/v1/recovery/events/{event_id}/corrections", "post"),
        ("/v1/recovery/corrections/jobs", "get"),
        ("/v1/recovery/corrections/jobs/{job_id}", "get"),
        ("/v1/recovery/corrections/jobs/{job_id}/cancel", "post"),
        ("/v1/database/init", "post"),
        ("/v1/runs/{run_id}/sync-report", "post"),
        ("/v1/maintenance/jobs/{job_id}", "get"),
        ("/v1/maintenance/jobs/{job_id}/cancel", "post"),
        ("/v1/owner-actions/challenges", "post"),
        ("/v1/owner-actions/challenges/{challenge_id}/close", "post"),
        ("/v1/operators/{operator_id}/session-exports", "post"),
        ("/v1/session-exports/jobs/{job_id}", "get"),
        ("/v1/session-exports", "get"),
        ("/v1/session-exports/{export_name}", "delete"),
        ("/v1/operators/{operator_id}/rekap-captures", "post"),
        ("/v1/rekap-captures/jobs/{job_id}", "get"),
    }
    paths = all_off["paths"]
    assert not any(
        path.startswith(("/v1/standalone-runs", "/v1/diagnostics"))
        or "db2-preview" in path
        or "correction" in path
        for path in paths
    )


def test_all_switches_document_only_adds_to_the_all_off_document() -> None:
    all_off = _generated()
    every = _generated_all_switches()
    all_off_operations = _operations(all_off)
    every_operations = _operations(every)
    for key, operation in all_off_operations.items():
        assert every_operations[key] == operation, key
    components = all_off["components"]
    every_components = every["components"]
    assert isinstance(components, dict) and isinstance(every_components, dict)
    for name, schema in components["schemas"].items():
        assert every_components["schemas"][name] == schema, name
    assert every["info"] == all_off["info"]


def test_all_switches_document_uses_the_project_error_shape_and_bearer_token() -> None:
    document = _generated_all_switches()
    assert "HTTPValidationError" not in json.dumps(document)
    for (path, method), operation in _operations(document).items():
        assert isinstance(operation, dict)
        if path == "/v1/health":
            assert "security" not in operation
            continue
        assert operation["security"] == [{"BearerToken": []}], (method, path)
        if "422" in operation["responses"]:
            schema = operation["responses"]["422"]["content"]["application/json"][
                "schema"
            ]
            assert schema == {"$ref": "#/components/schemas/ErrorResponse"}, (
                method,
                path,
            )


def test_all_switches_examples_are_synthetic() -> None:
    text = json.dumps(_generated_all_switches())
    numbers = set(re.findall(r"(?<![0-9])[0-9]{16}(?![0-9])", text))
    assert numbers <= {"0000000000000001", "0000000000000002", "0000000000000003"}
    emails = set(re.findall(r"[\w.+-]+@[\w.-]+", text))
    assert emails <= {"first.operator@example.com"}
