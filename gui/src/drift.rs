use std::{
    collections::{BTreeMap, BTreeSet},
    fs,
    path::PathBuf,
};

use serde_json::{Value, json};

// The phase scope is explicit. Future additions should add a typed client method
// and a projection entry in the same change.
// The projection is built from `docs/api/openapi-all-switches.json`, the document with
// every optional API switch on (`scripts/export_openapi.py` writes it).
const OPERATIONS: &[(&str, &str)] = &[
    ("/v1/health", "get"),
    ("/v1/settings", "get"),
    ("/v1/settings", "patch"),
    ("/v1/settings/history", "get"),
    ("/v1/operators", "get"),
    ("/v1/operators", "post"),
    ("/v1/operators/{operator_id}", "get"),
    ("/v1/operators/{operator_id}", "patch"),
    ("/v1/operators/{operator_id}", "delete"),
    ("/v1/operators/{operator_id}/credentials", "put"),
    ("/v1/operators/{operator_id}/queue-preview", "get"),
    ("/v1/operators/{operator_id}/daily", "get"),
    ("/v1/operators/{operator_id}/anomalies", "get"),
    (
        "/v1/operators/{operator_id}/anomalies/{review_id}/return",
        "post",
    ),
    ("/v1/customers/search", "post"),
    ("/v1/customers/status-counts", "get"),
    ("/v1/deduplication/preview", "get"),
    ("/v1/deduplication/plans", "post"),
    ("/v1/deduplication/plans/{plan_id}/confirm", "post"),
    ("/v1/deduplication/jobs/{job_id}", "get"),
    ("/v1/deduplication/jobs/{job_id}/cancel", "post"),
    ("/v1/operators/{operator_id}/batches", "post"),
    ("/v1/batches", "get"),
    ("/v1/batches/{batch_id}", "get"),
    ("/v1/batches/{batch_id}", "delete"),
    ("/v1/batches/{batch_id}/items", "get"),
    ("/v1/operators/{operator_id}/runs", "post"),
    ("/v1/rekap-holds", "get"),
    ("/v1/worker", "get"),
    ("/v1/run-evidence", "get"),
    ("/v1/runs", "get"),
    ("/v1/runs", "post"),
    ("/v1/runs/{run_id}/cancel", "post"),
    ("/v1/runs/{run_id}", "get"),
    ("/v1/runs/{run_id}/items", "get"),
    ("/v1/runs/{run_id}/totals", "get"),
    ("/v1/runs/{run_id}/summary", "get"),
    ("/v1/runs/{run_id}/summary/customers", "get"),
    ("/v1/recovery/events", "get"),
    ("/v1/recovery/events/{event_id}", "get"),
    ("/v1/recovery/events/{event_id}/customer-number", "get"),
    // Optional routes: present in the all-switches document only.
    ("/v1/recovery/events/{event_id}/confirmed", "post"),
    ("/v1/recovery/events/{event_id}/no-sale", "post"),
    ("/v1/recovery/events/{event_id}/drain", "post"),
    ("/v1/recovery/jobs/{job_id}", "get"),
    // TASKBOT_REKAP_MANUAL_CORRECTION (needs TASKBOT_API_RECOVERY_ACTIONS).
    ("/v1/recovery/corrections", "get"),
    ("/v1/recovery/events/{event_id}/correction-preview", "get"),
    ("/v1/recovery/events/{event_id}/corrections", "post"),
    ("/v1/recovery/corrections/jobs", "get"),
    ("/v1/recovery/corrections/jobs/{job_id}", "get"),
    ("/v1/recovery/corrections/jobs/{job_id}/cancel", "post"),
    ("/v1/standalone-runs", "get"),
    ("/v1/standalone-runs/{report_run_id}", "get"),
    ("/v1/diagnostics/logging", "get"),
    ("/v1/operators/{operator_id}/db2-preview", "get"),
    (
        "/v1/operators/{operator_id}/db2-preview/manual-comparison",
        "post",
    ),
    (
        "/v1/operators/{operator_id}/db2-preview/day-comparisons",
        "post",
    ),
    (
        "/v1/db2-preview/day-comparisons/{comparison_id}/close",
        "post",
    ),
    ("/v1/db2-preview/day-comparisons/{comparison_id}", "delete"),
    // TASKBOT_API_DB_MAINTENANCE.
    ("/v1/database/init", "post"),
    ("/v1/runs/{run_id}/sync-report", "post"),
    ("/v1/maintenance/jobs/{job_id}", "get"),
    ("/v1/maintenance/jobs/{job_id}/cancel", "post"),
    // TASKBOT_OWNER_ACTION_VERIFIER.
    ("/v1/owner-actions/challenges", "post"),
    ("/v1/owner-actions/challenges/{challenge_id}/close", "post"),
    // TASKBOT_API_SESSION_EXPORT (needs TASKBOT_OWNER_ACTION_VERIFIER).
    ("/v1/operators/{operator_id}/session-exports", "post"),
    ("/v1/session-exports", "get"),
    ("/v1/session-exports/jobs/{job_id}", "get"),
    ("/v1/session-exports/{export_name}", "delete"),
    // TASKBOT_API_REKAP_CAPTURE (needs TASKBOT_OWNER_ACTION_VERIFIER).
    ("/v1/operators/{operator_id}/rekap-captures", "post"),
    ("/v1/rekap-captures/jobs/{job_id}", "get"),
];

fn normalize_schema(value: &Value, refs: &mut BTreeSet<String>) -> Value {
    match value {
        Value::Object(map) => {
            if let Some(reference) = map.get("$ref").and_then(Value::as_str) {
                refs.insert(reference.to_owned());
            }
            map.iter()
                .filter(|(key, _)| {
                    !matches!(
                        key.as_str(),
                        "description" | "title" | "example" | "examples"
                    )
                })
                .map(|(key, value)| {
                    // Property names are part of the contract, even if one is called "title".
                    let value = if matches!(key.as_str(), "properties" | "patternProperties") {
                        value
                            .as_object()
                            .unwrap()
                            .iter()
                            .map(|(name, schema)| (name.clone(), normalize_schema(schema, refs)))
                            .collect()
                    } else if matches!(
                        key.as_str(),
                        "enum" | "required" | "anyOf" | "oneOf" | "allOf" | "type"
                    ) && value.is_array()
                    {
                        let mut normalized: Vec<_> = value
                            .as_array()
                            .unwrap()
                            .iter()
                            .map(|item| normalize_schema(item, refs))
                            .collect();
                        normalized.sort_by_cached_key(Value::to_string);
                        Value::Array(normalized)
                    } else {
                        normalize_schema(value, refs)
                    };
                    (key.clone(), value)
                })
                .collect()
        }
        Value::Array(items) => Value::Array(
            items
                .iter()
                .map(|item| normalize_schema(item, refs))
                .collect(),
        ),
        _ => value.clone(),
    }
}

fn content(value: &Value, refs: &mut BTreeSet<String>) -> BTreeMap<String, Value> {
    value
        .as_object()
        .into_iter()
        .flatten()
        .map(|(kind, media)| (kind.clone(), normalize_schema(&media["schema"], refs)))
        .collect()
}

fn project(document: &Value) -> String {
    let mut refs = BTreeSet::new();
    let mut lines = BTreeSet::new();
    lines.insert(format!(
        "openapi {} schema dialect {}",
        document["openapi"], document["jsonSchemaDialect"]
    ));
    // These are independently checked against the HTTP implementation at
    // runtime. The OpenAPI snapshot omits them from the route declarations.
    for header in [
        "GET /v1/settings 200: quoted ETag",
        "PATCH /v1/settings 200: quoted ETag",
        "POST /v1/operators/{operator_id}/batches 200 and 201: relative Location matching batch_id",
        "POST /v1/operators/{operator_id}/batches 413: body limit error",
    ] {
        lines.insert(format!("phase 3 supplemental wire contract {header}"));
    }
    let mut security_schemes = BTreeSet::new();
    for (path, method) in OPERATIONS {
        let route = &document["paths"][path];
        let operation = &route[method];
        assert!(operation.is_object(), "missing {method} {path}");
        let id = format!("{} {path}", method.to_uppercase());
        let security = operation
            .get("security")
            .or_else(|| document.get("security"))
            .cloned()
            .unwrap_or(json!([]));
        for scheme in security
            .as_array()
            .into_iter()
            .flatten()
            .filter_map(Value::as_object)
            .flat_map(|requirement| requirement.keys())
        {
            security_schemes.insert(scheme.clone());
        }
        lines.insert(format!("{id} security {security}"));
        for parameter in [route, operation]
            .iter()
            .flat_map(|level| level["parameters"].as_array().into_iter().flatten())
        {
            let location = parameter["in"].as_str().unwrap();
            let name = parameter["name"].as_str().unwrap();
            let required = parameter["required"].as_bool().unwrap_or(false);
            let schema = normalize_schema(&parameter["schema"], &mut refs);
            lines.insert(format!(
                "{id} parameter {location} {name} required={required} {schema}"
            ));
        }
        if let Some(request) = operation.get("requestBody") {
            let required = request["required"].as_bool().unwrap_or(false);
            for (media, schema) in content(&request["content"], &mut refs) {
                lines.insert(format!("{id} request {media} required={required} {schema}"));
            }
        }
        for (status, response) in operation["responses"].as_object().unwrap() {
            let content = serde_json::to_string(&content(&response["content"], &mut refs)).unwrap();
            lines.insert(format!("{id} response {status} {content}"));
            for (name, header) in response["headers"].as_object().into_iter().flatten() {
                let schema = normalize_schema(&header["schema"], &mut refs);
                lines.insert(format!("{id} response {status} header {name} {schema}"));
            }
        }
    }

    for scheme in security_schemes {
        let value = &document["components"]["securitySchemes"][&scheme];
        lines.insert(format!(
            "security scheme {scheme} {}",
            normalize_schema(value, &mut refs)
        ));
    }

    let mut processed = BTreeSet::new();
    while let Some(reference) = refs.pop_first() {
        if !processed.insert(reference.clone()) {
            continue;
        }
        let pointer = reference
            .strip_prefix('#')
            .expect("expected a local schema reference");
        let schema = document.pointer(pointer).expect("schema reference missing");
        let name = pointer.rsplit('/').next().unwrap();
        if let Some(properties) = schema["properties"].as_object() {
            let mut object = schema.clone();
            object.as_object_mut().unwrap().remove("properties");
            object.as_object_mut().unwrap().remove("required");
            lines.insert(format!(
                "schema {name} {}",
                normalize_schema(&object, &mut refs)
            ));
            for (field, value) in properties {
                let required = schema["required"]
                    .as_array()
                    .is_some_and(|fields| fields.iter().any(|f| f.as_str() == Some(field)));
                lines.insert(format!(
                    "schema {name}.{field} required={required} {}",
                    normalize_schema(value, &mut refs)
                ));
            }
        } else {
            lines.insert(format!(
                "schema {name} {}",
                normalize_schema(schema, &mut refs)
            ));
        }
    }
    lines.into_iter().collect::<Vec<_>>().join("\n") + "\n"
}

fn current() -> (PathBuf, String) {
    let root = PathBuf::from(env!("CARGO_MANIFEST_DIR"));
    let document = fs::read(root.join("../docs/api/openapi-all-switches.json")).unwrap();
    (
        root.join("contract-projection.txt"),
        project(&serde_json::from_slice(&document).unwrap()),
    )
}

#[test]
fn api_contract_drift() {
    let document: Value =
        serde_json::from_str(include_str!("../../docs/api/openapi-all-switches.json")).unwrap();
    let expected_routes: BTreeSet<_> = document["paths"]
        .as_object()
        .unwrap()
        .iter()
        .flat_map(|(path, operations)| {
            operations
                .as_object()
                .unwrap()
                .keys()
                .filter(|method| {
                    matches!(
                        method.as_str(),
                        "get" | "post" | "put" | "patch" | "delete" | "head" | "options" | "trace"
                    )
                })
                .map(move |method| (path.as_str(), method.as_str()))
        })
        .collect();
    assert_eq!(
        OPERATIONS.iter().copied().collect::<BTreeSet<_>>(),
        expected_routes
    );
    let (file, actual) = current();
    let expected = fs::read_to_string(file).expect("checked-in projection is missing");
    if expected.replace("\r\n", "\n") != actual {
        let before: BTreeSet<_> = expected.lines().collect();
        let after: BTreeSet<_> = actual.lines().collect();
        let removed = before.difference(&after).map(|line| format!("- {line}"));
        let added = after.difference(&before).map(|line| format!("+ {line}"));
        panic!(
            "TaskBot OpenAPI contract changed:\n{}",
            removed.chain(added).collect::<Vec<_>>().join("\n")
        );
    }
}

#[test]
fn rekap_shadow_contract_is_optional_and_aggregate_only() {
    let document: Value =
        serde_json::from_str(include_str!("../../docs/api/openapi-all-switches.json")).unwrap();
    let schemas = &document["components"]["schemas"];
    let summary = &schemas["RunSummaryOut"];
    assert!(
        !summary["required"]
            .as_array()
            .unwrap()
            .contains(&json!("rekap_shadow"))
    );
    assert!(
        summary["properties"]["rekap_shadow"]["anyOf"]
            .as_array()
            .unwrap()
            .contains(&json!({"$ref": "#/components/schemas/RekapShadowOut"}))
    );
    for key in ["properties", "required"] {
        let shadow = &schemas["RekapShadowOut"][key];
        let fields: BTreeSet<&str> = if let Some(properties) = shadow.as_object() {
            properties.keys().map(String::as_str).collect()
        } else {
            shadow
                .as_array()
                .unwrap()
                .iter()
                .map(|field| field.as_str().unwrap())
                .collect()
        };
        assert_eq!(
            fields,
            BTreeSet::from([
                "counts",
                "reason_counts",
                "rereads",
                "max_visible_after_seconds"
            ])
        );
    }
}

#[test]
fn rekap_policy_contract_is_optional_and_holds_only_a_status_and_the_limits() {
    let document: Value =
        serde_json::from_str(include_str!("../../docs/api/openapi.json")).unwrap();
    let schemas = &document["components"]["schemas"];
    let names = |schema: &str| -> BTreeSet<String> {
        let fields = schemas[schema]["properties"].as_object().unwrap();
        fields.keys().cloned().collect()
    };
    let summary = schemas["RunSummaryOut"]["required"].as_array().unwrap();
    assert!(!summary.contains(&json!("rekap_policy")));
    assert!(names("RunSummaryOut").contains("rekap_policy"));
    assert_eq!(
        names("RekapPolicyOut"),
        ["status", "limits", "limits_used"].map(String::from).into()
    );
    assert_eq!(
        names("RekapLimitsOut"),
        [
            "seconds",
            "requests",
            "interval_ms",
            "rereads",
            "reread_seconds",
            "skew",
            "window_seconds"
        ]
        .map(String::from)
        .into()
    );
}

#[test]
#[ignore = "Run explicitly only after reviewing an accepted API contract change"]
fn regenerate_api_contract_projection() {
    let (file, projection) = current();
    fs::write(file, projection).unwrap();
}
