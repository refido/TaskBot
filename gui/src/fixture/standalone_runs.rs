//! Synthetic standalone run history for the fixture backend and the P12 tests.
use super::*;
use std::collections::HashMap;

use axum::extract::Query;
use serde_json::Value;

pub const FIRST: &str = "20261206_090000_beef";
pub const FAILED: &str = "20261206_080000_cafe";
pub const UNREADABLE: &str = "20261205_231500_0001";
pub const HOSTILE: &str = "20261205_100000_dead";
const OLDER: usize = 25;

fn generated(index: usize) -> String {
    format!(
        "202611{:02}_1200{:02}_a{:03x}",
        1 + index % 28,
        index,
        index
    )
}

fn row(name: &str, status: &str, counts: Option<(u64, u64, u64)>, operators: &[&str]) -> Value {
    json!({
        "report_run_id": name,
        "started_at": "2026-12-06T09:00:00+07:00",
        "ended_at": (status != "running").then_some("2026-12-06T09:30:00+07:00"),
        "status": status,
        "finished": status != "running",
        "operators": operators,
        "completed": counts.map(|c| c.0),
        "skipped": counts.map(|c| c.1),
        "failed": counts.map(|c| c.2),
    })
}

fn rows(days: u32) -> Vec<Value> {
    let mut rows = vec![
        row(FIRST, "completed", Some((3, 2, 2)), &["operator_01"]),
        row(
            FAILED,
            "failed",
            Some((0, 1, 4)),
            &["operator_01", "operator_02"],
        ),
        row(
            "20261206_070000_0abc",
            "running",
            Some((1, 0, 0)),
            &["operator_01"],
        ),
        row(UNREADABLE, "unreadable", None, &[]),
        row(
            HOSTILE,
            "future_state",
            Some((1, 0, 0)),
            &["alice@example.invalid"],
        ),
    ];
    if days >= 30 {
        rows.extend((0..OLDER).map(|index| {
            row(
                &generated(index),
                "completed",
                Some((1, 0, 0)),
                &["operator_01"],
            )
        }));
    }
    rows
}

pub(super) async fn list(Query(query): Query<HashMap<String, String>>) -> Json<Value> {
    let number = |key: &str, default: usize| {
        query
            .get(key)
            .and_then(|value| value.parse::<usize>().ok())
            .unwrap_or(default)
    };
    let days = number("days", 7) as u32;
    let (limit, offset) = (number("limit", 50), number("offset", 0));
    let status = query.get("status").map(String::as_str).unwrap_or("");
    let matching: Vec<Value> = rows(days)
        .into_iter()
        .filter(|row| status.is_empty() || row["status"] == status)
        .collect();
    let total = matching.len();
    let page: Vec<Value> = matching.into_iter().skip(offset).take(limit).collect();
    let examined = if days == 92 {
        1000
    } else {
        rows(days).len() + 2
    };
    Json(json!({
        "window_days": days,
        "folders_examined": examined,
        "truncated": days == 92,
        "total": total,
        "rows": page,
    }))
}

pub(super) async fn detail(
    axum::extract::Path(name): axum::extract::Path<String>,
) -> Result<Json<Value>, ErrorResponse> {
    let known = rows(92).into_iter().any(|row| row["report_run_id"] == name);
    if !known {
        return Err(not_found());
    }
    if name == UNREADABLE {
        return Err(fixture_error(
            StatusCode::CONFLICT,
            "report_unreadable",
            "The standalone run's report cannot be read.",
        ));
    }
    let hostile = name == HOSTILE;
    Ok(Json(json!({
        "run_id": name,
        "status": if hostile { "unknown" } else if name == FAILED { "failed" } else { "completed" },
        "started_at": "2026-12-06T09:00:00+07:00",
        "ended_at": "2026-12-06T09:30:00+07:00",
        "finished": true,
        "completed": 3, "skipped": 2, "failed": 2,
        "operators": [{
            "operator_id": if hostile { "9999000000000001" } else { "operator_01" },
            "status": "completed",
            "completed": 3, "skipped": 2, "failed": 2,
            "requested": 9, "processed": 7, "remaining": 2,
            "results_found": true
        }]
    })))
}

/// A backend whose standalone history switch is off: the routes do not exist. The counter
/// holds how many requests for them arrived. Only `GET /v1/runs` is served besides.
#[cfg(test)]
pub async fn serve_off() -> (String, std::sync::Arc<std::sync::atomic::AtomicUsize>) {
    use std::sync::atomic::{AtomicUsize, Ordering};
    let counter = std::sync::Arc::new(AtomicUsize::new(0));
    let seen = counter.clone();
    let router = Router::new()
        .route("/v1/runs", get(|| async { Json(json!([])) }))
        .fallback(move |request: Request| {
            let seen = seen.clone();
            async move {
                if request.uri().path().starts_with("/v1/standalone-runs") {
                    seen.fetch_add(1, Ordering::SeqCst);
                }
                not_found().into_response()
            }
        });
    let listener = bind(0).await.unwrap();
    let address = listener.local_addr().unwrap();
    tokio::spawn(async move {
        axum::serve(listener, router).await.unwrap();
    });
    (format!("http://localhost:{}", address.port()), counter)
}
