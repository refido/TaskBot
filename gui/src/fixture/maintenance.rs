//! Database maintenance. A job is running at its first read and has ended at the second.

use super::*;
use axum::http::HeaderMap;
use serde_json::Value;

/// How the four routes answer, for the GUI tests and the screenshots.
#[derive(Clone, Copy, PartialEq, Eq)]
pub enum MaintenanceEdge {
    /// The switch is off, or the backend is older than the GUI.
    Off,
    /// Migration 011 is missing (503).
    NotInstalled,
    /// The request is stored but its first reply is lost (503).
    LostReply,
    /// No worker takes the job.
    Queued,
    /// Both tables are already there.
    NothingToDo,
    /// The API refuses the request.
    Rejected(&'static str),
    /// The worker ends the job with this state and code.
    Ended(&'static str, &'static str),
    /// The answer is about another run.
    #[cfg(test)]
    Foreign,
}

#[derive(Clone)]
struct Entry {
    id: Uuid,
    key: String,
    run: Option<Uuid>,
    reads: usize,
    cancelled: bool,
}

#[derive(Default)]
pub(super) struct Ledger {
    jobs: Vec<Entry>,
    lost: bool,
    submits: Vec<(String, String)>,
}

fn edge(state: &Fixture) -> Option<MaintenanceEdge> {
    match state.scenario {
        Scenario::Maintenance(edge) => Some(edge),
        _ => None,
    }
}

fn available(state: &Fixture) -> Result<(), ErrorResponse> {
    match edge(state) {
        Some(MaintenanceEdge::Off) => Err(not_found()),
        Some(MaintenanceEdge::NotInstalled) => Err(fixture_error(
            StatusCode::SERVICE_UNAVAILABLE,
            "maintenance_unavailable",
            "The maintenance queue is unavailable.",
        )),
        _ => Ok(()),
    }
}

fn shown(state: &Fixture, job: &Entry) -> Value {
    let edge = edge(state);
    let (status, mut code) = match (job.reads, edge) {
        _ if job.cancelled => ("cancelled", Some("cancelled")),
        (0, _) | (_, Some(MaintenanceEdge::Queued)) => ("queued", None),
        (1, _) => ("running", None),
        (_, Some(MaintenanceEdge::Ended(status, code))) => (status, Some(code)),
        _ => ("succeeded", None),
    };
    let done = status == "succeeded";
    if done {
        code = Some(if job.run.is_some() {
            "report_synced"
        } else {
            "tables_ready"
        });
    }
    let created = u8::from(edge != Some(MaintenanceEdge::NothingToDo));
    let run = job.run;
    #[cfg(test)]
    let run = run.map(|run| {
        if edge == Some(MaintenanceEdge::Foreign) {
            Uuid::from_u128(1)
        } else {
            run
        }
    });
    json!({
        "job_id": job.id,
        "kind": if job.run.is_some() { "report_sync" } else { "database_init" },
        "status": status,
        "run_id": run,
        "operator_id": job.run.map(|_| "operator_01"),
        "report_run_id": job.run.map(|_| "20261201_090000_beef"),
        "operator_table": job.run.map(|_| "OPERATOR_1"),
        "result_code": code,
        "tables": (done && job.run.is_none())
            .then(|| json!({"created": created, "existing": 2 - created})),
        "report": (done && job.run.is_some()).then(|| json!({
            "rows": 100, "updated": 6, "sales_added": 2, "unchanged": 91, "held": 1
        })),
        "waits": if edge == Some(MaintenanceEdge::Queued) { job.reads.min(3) } else { 0 },
        "queued_at": state.now,
        "expires_at": state.now + TimeDelta::hours(12),
        "started_at": null,
        "finished_at": null,
    })
}

fn submit(
    state: &Fixture,
    headers: &HeaderMap,
    body: &Value,
    run: Option<Uuid>,
) -> Result<Response, ErrorResponse> {
    available(state)?;
    let key = headers
        .get("Idempotency-Key")
        .and_then(|value| value.to_str().ok())
        .unwrap_or_default();
    if *body != json!({"owner_confirmed": true}) || !(8..=128).contains(&key.len()) {
        return Err(fixture_error(
            StatusCode::UNPROCESSABLE_ENTITY,
            "invalid_request",
            "The request is malformed.",
        ));
    }
    if let Some(MaintenanceEdge::Rejected(code)) = edge(state) {
        return Err(fixture_error(StatusCode::CONFLICT, code, "Refused."));
    }
    let mut store = state.store.lock().unwrap();
    let ledger = &mut store.maintenance;
    let target = run.map_or_else(|| "init".into(), |run| run.to_string());
    ledger.submits.push((target, key.into()));
    let known = ledger.jobs.iter().find(|job| job.key == key).cloned();
    let created = known.is_none();
    let job = known.unwrap_or_else(|| {
        let job = Entry {
            id: Uuid::from_u128(0x6011_0000 + ledger.jobs.len() as u128),
            key: key.into(),
            run,
            reads: 0,
            cancelled: false,
        };
        ledger.jobs.push(job.clone());
        job
    });
    if edge(state) == Some(MaintenanceEdge::LostReply) && !std::mem::replace(&mut ledger.lost, true)
    {
        return Err(fixture_error(
            StatusCode::SERVICE_UNAVAILABLE,
            "database_unavailable",
            "The database is unavailable.",
        ));
    }
    let status = if created {
        StatusCode::ACCEPTED
    } else {
        StatusCode::OK
    };
    Ok((status, Json(shown(state, &job))).into_response())
}

pub(super) async fn initialize(
    State(state): State<Fixture>,
    headers: HeaderMap,
    Json(body): Json<Value>,
) -> Result<Response, ErrorResponse> {
    submit(&state, &headers, &body, None)
}

pub(super) async fn synchronize(
    State(state): State<Fixture>,
    Path(run): Path<Uuid>,
    headers: HeaderMap,
    Json(body): Json<Value>,
) -> Result<Response, ErrorResponse> {
    submit(&state, &headers, &body, Some(run))
}

fn change(
    state: &Fixture,
    id: Uuid,
    change: impl FnOnce(&mut Entry),
) -> Result<Json<Value>, ErrorResponse> {
    available(state)?;
    let mut store = state.store.lock().unwrap();
    let job = store
        .maintenance
        .jobs
        .iter_mut()
        .find(|job| job.id == id)
        .ok_or_else(|| {
            fixture_error(
                StatusCode::NOT_FOUND,
                "maintenance_job_not_found",
                "No maintenance job has this ID.",
            )
        })?;
    change(job);
    Ok(Json(shown(state, job)))
}

pub(super) async fn job(
    State(state): State<Fixture>,
    Path(id): Path<Uuid>,
) -> Result<Json<Value>, ErrorResponse> {
    change(&state, id, |job| job.reads += 1)
}

pub(super) async fn cancel(
    State(state): State<Fixture>,
    Path(id): Path<Uuid>,
) -> Result<Json<Value>, ErrorResponse> {
    if let Some(MaintenanceEdge::Ended(..)) = edge(&state) {
        return Err(fixture_error(
            StatusCode::CONFLICT,
            "maintenance_job_not_queued",
            "Only a queued maintenance job can be cancelled.",
        ));
    }
    change(&state, id, |job| job.cancelled = true)
}

#[cfg(test)]
pub(super) async fn submits(State(state): State<Fixture>) -> Json<Vec<(String, String)>> {
    Json(state.store.lock().unwrap().maintenance.submits.clone())
}
