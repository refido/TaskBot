//! A synthetic loopback API for the DB2 preview screen: settings, operators and the five
//! preview routes. Every number is synthetic. Merge `routes` into a fixture app that already
//! serves settings and operators, or serve `router` alone with `serve`.
#![cfg_attr(
    not(test),
    allow(
        dead_code,
        reason = "the scenarios and request records are read by the tests"
    )
)]

use std::sync::{Arc, Mutex};

use axum::{
    Json, Router,
    extract::{Path, Query, State},
    http::{HeaderMap, Method, StatusCode, Uri, header},
    response::{IntoResponse, Response},
    routing::{delete, get, post},
};
use serde_json::{Value, json};

use crate::synthetic::TOKEN;

#[derive(Clone, Copy, PartialEq, Eq)]
pub enum Scenario {
    Masked,
    Unmasked,
    /// The API sends full numbers although Settings masks them.
    RawDespiteMask,
    /// The ordered list changes after the first read.
    Moving,
    PreviewUnavailable,
    /// Closing a comparison answers 409 `wib_day_changed`.
    DayChanged,
    /// Closing a comparison answers 404 `comparison_not_found`.
    Restarted,
    /// Opening a comparison answers 409 `comparison_open`.
    AlreadyOpen,
    /// After the first read the order changes but every count stays the same.
    Reordered,
    /// The reply is for another offset than the one asked for.
    WrongOffset,
    /// The API switch is off: no preview route exists.
    SwitchOff,
    /// Every preview read answers 503 `preview_timeout`.
    TimedOut,
}

pub const TOTAL: usize = 430;
pub const ELIGIBLE: usize = 400;
pub const COMPARISON: &str = "3fa85f64-5717-4562-b3fc-2c963f66afa6";

pub struct Db2Fixture {
    pub scenario: Scenario,
    pub requests: Mutex<Vec<String>>,
    pub bodies: Mutex<Vec<Value>>,
    reads: Mutex<usize>,
}

pub type Shared = Arc<Db2Fixture>;

pub fn state(scenario: Scenario) -> Shared {
    Arc::new(Db2Fixture {
        scenario,
        requests: Mutex::default(),
        bodies: Mutex::default(),
        reads: Mutex::default(),
    })
}

fn error(status: StatusCode, code: &str) -> Response {
    (
        status,
        Json(json!({"error": {"code": code, "message": "Synthetic.", "items": []}})),
    )
        .into_response()
}

fn authorized(headers: &HeaderMap) -> bool {
    headers
        .get(header::AUTHORIZATION)
        .and_then(|value| value.to_str().ok())
        .and_then(|value| value.strip_prefix("Bearer "))
        == Some(TOKEN)
}

fn record(state: &Db2Fixture, method: &str, path: &str, query: &str) {
    let line = if query.is_empty() {
        format!("{method} {path}")
    } else {
        format!("{method} {path}?{query}")
    };
    state.requests.lock().unwrap().push(line);
}

fn number(state: &Db2Fixture, index: usize) -> String {
    if matches!(
        state.scenario,
        Scenario::Unmasked | Scenario::RawDespiteMask
    ) {
        format!("9999999900{index:06}")
    } else {
        format!("999999****{index:06}")
    }
}

async fn settings(State(state): State<Shared>, headers: HeaderMap) -> Response {
    if !authorized(&headers) {
        return error(StatusCode::UNAUTHORIZED, "unauthorized");
    }
    let body = json!({
        "url_application": "http://127.0.0.1:1/", "headless": true,
        "mask_nik": state.scenario != Scenario::Unmasked,
        "max_concurrent_accounts": null,
        "customer_update_min_interval_seconds": 1.0,
        "customer_update_jitter_seconds": 0.0, "max_batch_size": 100,
        "batch_retention_days": 30, "max_attempts": 3,
        "database_queue_enabled": false, "version": 7,
        "updated_at": "2026-12-01T00:00:00Z",
    });
    ([(header::ETAG, "\"7\"")], Json(body)).into_response()
}

async fn operators(headers: HeaderMap) -> Response {
    if !authorized(&headers) {
        return error(StatusCode::UNAUTHORIZED, "unauthorized");
    }
    let one = |id: &str, table: &str| {
        json!({
            "operator_id": id, "display_name": id, "legacy_table": table,
            "active": true, "has_credentials": true, "credentials_updated_at": null,
            "created_at": "2026-12-01T00:00:00Z", "updated_at": "2026-12-01T00:00:00Z",
        })
    };
    Json(json!([
        one("operator_01", "OPERATOR_1"),
        one("operator_02", "OPERATOR_2")
    ]))
    .into_response()
}

type Params = std::collections::HashMap<String, String>;

async fn preview(
    State(state): State<Shared>,
    Path(id): Path<String>,
    headers: HeaderMap,
    Query(query): Query<Params>,
) -> Response {
    let mut pairs: Vec<_> = query.iter().map(|(k, v)| format!("{k}={v}")).collect();
    pairs.sort();
    record(
        &state,
        "GET",
        &format!("/v1/operators/{id}/db2-preview"),
        &pairs.join("&"),
    );
    if !authorized(&headers) {
        return error(StatusCode::UNAUTHORIZED, "unauthorized");
    }
    if state.scenario == Scenario::PreviewUnavailable {
        return error(StatusCode::SERVICE_UNAVAILABLE, "preview_unavailable");
    }
    if state.scenario == Scenario::TimedOut {
        return error(StatusCode::SERVICE_UNAVAILABLE, "preview_timeout");
    }
    if query.get("limit").is_some_and(|limit| limit == "0") {
        return error(StatusCode::UNPROCESSABLE_ENTITY, "invalid_request");
    }
    let area = query.get("area").map_or("inside", String::as_str);
    let outside = area == "outside";
    let required = ["inside_sales", "outside_sales", "outside_state"];
    if outside != required.iter().all(|name| query.contains_key(*name))
        || (!outside && required.iter().any(|name| query.contains_key(*name)))
    {
        return error(StatusCode::UNPROCESSABLE_ENTITY, "outside_inputs_required");
    }
    let limit: usize = query
        .get("limit")
        .and_then(|v| v.parse().ok())
        .unwrap_or(100);
    let offset: usize = query
        .get("offset")
        .and_then(|v| v.parse().ok())
        .unwrap_or(0);
    let read = {
        let mut reads = state.reads.lock().unwrap();
        *reads += 1;
        *reads
    };
    let moving = state.scenario == Scenario::Moving && read > 1;
    let total = if moving { TOTAL + 1 } else { TOTAL };
    let rows: Vec<_> = (offset..total.min(offset + limit))
        .map(|index| {
            json!({
                "nik": number(&state, index),
                "name": format!("Synthetic customer {index}"),
                "updated_at": "2026-12-01T17:01:00Z",
                "status_description": if index < ELIGIBLE { "Ready" } else { "Hold" },
                "status_code": if index < ELIGIBLE { 1 } else { 0 },
                "last_transaction_at": null, "quota": 1,
                "position": if index < ELIGIBLE { json!(index + 1) } else { Value::Null },
                "reason": if index < ELIGIBLE { "New customer" } else { "Missing update time" },
            })
        })
        .collect();
    let sales = query
        .get("outside_sales")
        .and_then(|v| v.parse::<u32>().ok());
    Json(json!({
        "business_day": "2026-12-02", "area": area,
        "first_processing_day": query.get("first_processing_day").is_some_and(|v| v == "true"),
        "eligible_count": ELIGIBLE, "review_count": total - ELIGIBLE, "total_count": total,
        "outside_gate": if outside { json!("Next outside sale would exceed 50%") } else { Value::Null },
        "outside_target_reached": if outside { json!(sales.is_some_and(|v| v > 100)) } else { Value::Null },
        "limit": limit,
        "offset": if state.scenario == Scenario::WrongOffset { offset + limit } else { offset },
        "order_token": if moving || (state.scenario == Scenario::Reordered && read > 1) { "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb" } else { "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa" },
        "rows": rows,
    }))
    .into_response()
}

async fn manual(
    State(state): State<Shared>,
    Path(id): Path<String>,
    headers: HeaderMap,
    Json(body): Json<Value>,
) -> Response {
    record(
        &state,
        "POST",
        &format!("/v1/operators/{id}/db2-preview/manual-comparison"),
        "",
    );
    state.bodies.lock().unwrap().push(body);
    if !authorized(&headers) {
        return error(StatusCode::UNAUTHORIZED, "unauthorized");
    }
    Json(json!({
        "business_day": "2026-12-02", "area": "inside", "manual_entries": 3,
        "duplicate_entries": 1, "eligible_preview": 400, "compared_prefix": 3,
        "shared": 2, "manual_only": 1, "preview_only": 0,
        "manual_only_reasons": [{"reason": "Absent from selected area", "count": 1}],
        "relative_order": "matches", "exact_match": false,
    }))
    .into_response()
}

async fn open(
    State(state): State<Shared>,
    Path(id): Path<String>,
    headers: HeaderMap,
    Json(body): Json<Value>,
) -> Response {
    record(
        &state,
        "POST",
        &format!("/v1/operators/{id}/db2-preview/day-comparisons"),
        "",
    );
    state.bodies.lock().unwrap().push(body);
    if !authorized(&headers) {
        return error(StatusCode::UNAUTHORIZED, "unauthorized");
    }
    if state.scenario == Scenario::AlreadyOpen {
        return error(StatusCode::CONFLICT, "comparison_open");
    }
    (
        StatusCode::CREATED,
        Json(json!({
            "comparison_id": COMPARISON, "business_day": "2026-12-02",
            "eligible_count": ELIGIBLE, "expires_at": "2026-12-02T16:59:59Z",
        })),
    )
        .into_response()
}

async fn close(
    State(state): State<Shared>,
    Path(id): Path<String>,
    headers: HeaderMap,
    body: Option<Json<Value>>,
) -> Response {
    record(
        &state,
        "POST",
        &format!("/v1/db2-preview/day-comparisons/{id}/close"),
        "",
    );
    state
        .bodies
        .lock()
        .unwrap()
        .push(body.map_or(Value::Null, |Json(v)| v));
    if !authorized(&headers) {
        return error(StatusCode::UNAUTHORIZED, "unauthorized");
    }
    match state.scenario {
        Scenario::DayChanged => return error(StatusCode::CONFLICT, "wib_day_changed"),
        Scenario::Restarted => return error(StatusCode::NOT_FOUND, "comparison_not_found"),
        _ => {}
    }
    Json(json!({
        "business_day": "2026-12-02", "area": "inside", "eligible_before": 400,
        "eligible_after": 396, "added": 1, "removed": 5,
        "removal_reasons": [{"reason": "Consumer is under 17", "count": 5}],
        "reason_changed": 2, "retained_same_reason": 390, "relative_order": "changed",
    }))
    .into_response()
}

async fn discard(
    State(state): State<Shared>,
    Path(id): Path<String>,
    headers: HeaderMap,
) -> Response {
    record(
        &state,
        "DELETE",
        &format!("/v1/db2-preview/day-comparisons/{id}"),
        "",
    );
    if !authorized(&headers) {
        return error(StatusCode::UNAUTHORIZED, "unauthorized");
    }
    StatusCode::NO_CONTENT.into_response()
}

/// Only the preview routes, for a fixture app that has its own settings and operators.
pub fn routes(state: Shared) -> Router {
    if state.scenario == Scenario::SwitchOff {
        return Router::new();
    }
    Router::new()
        .route("/v1/operators/{id}/db2-preview", get(preview))
        .route(
            "/v1/operators/{id}/db2-preview/manual-comparison",
            post(manual),
        )
        .route("/v1/operators/{id}/db2-preview/day-comparisons", post(open))
        .route("/v1/db2-preview/day-comparisons/{id}/close", post(close))
        .route("/v1/db2-preview/day-comparisons/{id}", delete(discard))
        .with_state(state)
}

/// A route that does not exist, recorded when it is a preview route.
async fn missing(State(state): State<Shared>, method: Method, uri: Uri) -> Response {
    if uri.path().contains("db2-preview") {
        record(
            &state,
            method.as_str(),
            uri.path(),
            uri.query().unwrap_or_default(),
        );
    }
    error(StatusCode::NOT_FOUND, "not_found")
}

pub fn router(state: Shared) -> Router {
    Router::new()
        .route("/v1/settings", get(settings))
        .route("/v1/operators", get(operators))
        .fallback(missing)
        .with_state(state.clone())
        .merge(routes(state))
}

#[cfg(test)]
pub async fn serve(state: Shared) -> String {
    let listener = crate::fixture::bind(0).await.unwrap();
    let port = listener.local_addr().unwrap().port();
    tokio::spawn(async move { axum::serve(listener, router(state)).await.unwrap() });
    format!("http://localhost:{port}")
}
