//! The Rekap capture of Shop tools. `owner_action::capture` queues the job. It is running at
//! its first read and has ended at the second.

use super::*;
use serde_json::Value;

#[derive(Clone, Copy, PartialEq, Eq)]
pub enum RekapCaptureEdge {
    /// The switch is off, there is no passphrase, or the backend is older than the GUI.
    Off,
    /// Migration 011 is missing (503).
    #[cfg(test)]
    NotInstalled,
    /// No worker takes the job.
    Queued,
    /// The capture stopped early, and is stored.
    Incomplete,
    /// The check found customer data, so nothing is stored.
    Leak,
    /// The worker ends the job with this state and code.
    Ended(&'static str, &'static str),
    /// No worker takes a searched number (503).
    NoWorker,
    /// From this read on, the job says something else in this field.
    #[cfg(test)]
    Wrong(&'static str, usize),
}

struct Job {
    id: Uuid,
    operator: String,
    day: Value,
    search: bool,
    reads: usize,
}

#[derive(Default)]
pub(super) struct Ledger(Vec<Job>);

fn edge(state: &Fixture) -> Option<RekapCaptureEdge> {
    match state.scenario {
        Scenario::RekapCapture(edge) => Some(edge),
        _ => None,
    }
}

fn refused(status: StatusCode, code: &'static str) -> Response {
    fixture_error(status, code, "Refused.").into_response()
}

/// The API asks for a worker before it looks at the owner's confirmation.
pub(super) fn no_worker(state: &Fixture, body: &Value) -> bool {
    edge(state) == Some(RekapCaptureEdge::NoWorker) && !body["search"].is_null()
}

fn made(id: Uuid, operator: &str, body: &Value) -> Job {
    Job {
        id,
        operator: operator.into(),
        day: body["day"].clone(),
        search: !body["search"].is_null(),
        reads: 0,
    }
}

fn shown(state: &Fixture, job: &Job) -> Value {
    let (status, code) = match (job.reads, edge(state)) {
        (0, _) | (_, Some(RekapCaptureEdge::Queued)) => ("queued", None),
        (1, _) => ("running", None),
        (_, Some(RekapCaptureEdge::Ended(status, code))) => (status, Some(code)),
        (_, Some(RekapCaptureEdge::Leak)) => ("failed", Some("leak_refused")),
        (_, Some(RekapCaptureEdge::Incomplete)) => ("succeeded", Some("incomplete")),
        _ => ("succeeded", Some("completed")),
    };
    let early = code == Some("incomplete");
    let counted = status == "succeeded" || code == Some("leak_refused");
    let name = crate::model::wib(state.now).format("%Y%m%d_%H%M%S_%6f");
    let name = (status == "succeeded").then(|| name.to_string());
    let answer = json!({
        "job_id": job.id,
        "operator_id": job.operator,
        "day": job.day,
        "search": job.search,
        "state": status,
        "result_code": code,
        "counts": counted.then(|| json!({
            "pages": if early { 2 } else { 9 },
            "requests": 34,
            "blocked_non_get": 7,
            "incomplete": early,
            "stopped_reason": if early { "date_range_not_verified" } else { "none" },
            "click_failure_detail": null,
            "search_rows": (job.search && !early).then_some(1),
        })),
        "leak_hits": (code == Some("leak_refused"))
            .then(|| json!({"private_values": 1, "source_dom_text": 2})),
        "capture_name": name,
        "queued_at": state.now,
        "expires_at": state.now + TimeDelta::minutes(5),
        "started_at": (status != "queued").then_some(state.now),
        "finished_at": code.map(|_| state.now),
    });
    #[cfg(test)]
    let answer = match edge(state) {
        Some(RekapCaptureEdge::Wrong(field, from)) if job.reads >= from => {
            let mut wrong = answer;
            wrong[field] = match field {
                "job_id" => json!(Uuid::from_u128(1)),
                "operator_id" => json!("operator_02"),
                "day" => json!("2026-12-23"),
                "search" => json!(!job.search),
                "capture_name" => json!(r"..\..\Windows"),
                other => unreachable!("{other}"),
            };
            wrong
        }
        _ => answer,
    };
    answer
}

/// A new job, or the known one of a repeated request.
pub(super) fn queued(state: &Fixture, id: Uuid, operator: &str, body: &Value) -> Value {
    shown(state, &made(id, operator, body))
}

pub(super) fn add(ledger: &mut Ledger, id: Uuid, operator: &str, body: &Value) {
    ledger.0.push(made(id, operator, body));
}

pub(super) async fn job(State(state): State<Fixture>, Path(id): Path<Uuid>) -> Response {
    match edge(&state) {
        Some(RekapCaptureEdge::Off) => return not_found().into_response(),
        #[cfg(test)]
        Some(RekapCaptureEdge::NotInstalled) => {
            return refused(StatusCode::SERVICE_UNAVAILABLE, "maintenance_unavailable");
        }
        _ => {}
    }
    let mut store = state.store.lock().unwrap();
    let Some(job) = store.rekap_capture.0.iter_mut().find(|job| job.id == id) else {
        return refused(StatusCode::NOT_FOUND, "maintenance_job_not_found");
    };
    job.reads += 1;
    Json(shown(&state, job)).into_response()
}
