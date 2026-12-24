//! Shop tools. `owner_action::export` queues the job. It is running at its first read and
//! has ended at the second, and a success adds an export to the list.

use super::*;
use serde_json::Value;

#[derive(Clone, Copy, PartialEq, Eq)]
pub enum SessionExportEdge {
    /// The switch is off, there is no passphrase, or the backend is older than the GUI.
    Off,
    /// Migration 011 is missing (503).
    #[cfg(test)]
    NotInstalled,
    /// No worker takes the job.
    Queued,
    /// The worker ends the job with this state and code.
    Ended(&'static str, &'static str),
    /// Another program has a file of an export open (409).
    InUse,
    /// The private folder cannot be used (503).
    #[cfg(test)]
    Unavailable,
    /// The list has an export with a name that is a path.
    #[cfg(test)]
    Hostile,
    /// Every answer is about the job of another operator.
    #[cfg(test)]
    Foreign,
}

struct Job {
    id: Uuid,
    operator: String,
    reads: usize,
}

#[derive(Default)]
pub(super) struct Ledger {
    jobs: Vec<Job>,
    deleted: Vec<String>,
}

fn edge(state: &Fixture) -> Option<SessionExportEdge> {
    match state.scenario {
        Scenario::SessionExport(edge) => Some(edge),
        _ => None,
    }
}

fn refused(status: StatusCode, code: &'static str) -> Response {
    fixture_error(status, code, "Refused.").into_response()
}

fn unavailable(state: &Fixture) -> Option<Response> {
    match edge(state)? {
        SessionExportEdge::Off => Some(not_found().into_response()),
        #[cfg(test)]
        SessionExportEdge::NotInstalled => Some(refused(
            StatusCode::SERVICE_UNAVAILABLE,
            "maintenance_unavailable",
        )),
        _ => None,
    }
}

fn name(operator: &str, made: DateTime<Utc>) -> String {
    let made = crate::model::wib(made).format("%Y%m%d-%H%M%S");
    format!("{operator}.{made}")
}

fn shown(state: &Fixture, job: &Job) -> Value {
    #[cfg(test)]
    let job = match edge(state) {
        Some(SessionExportEdge::Foreign) => &Job {
            id: Uuid::nil(),
            operator: "operator_04".into(),
            reads: job.reads,
        },
        _ => job,
    };
    let (status, code) = match (job.reads, edge(state)) {
        (0, _) | (_, Some(SessionExportEdge::Queued)) => ("queued", None),
        (1, _) => ("running", None),
        (_, Some(SessionExportEdge::Ended(status, code))) => (status, Some(code)),
        _ => ("succeeded", Some("exported")),
    };
    json!({
        "job_id": job.id,
        "operator_id": job.operator,
        "state": status,
        "result_code": code,
        "export_name": (status == "succeeded").then(|| name(&job.operator, state.now)),
        "queued_at": state.now,
        "expires_at": state.now + TimeDelta::minutes(5),
        "started_at": (status != "queued").then_some(state.now),
        "finished_at": code.map(|_| state.now),
    })
}

/// A new job, or the known one of a repeated request.
pub(super) fn queued(state: &Fixture, id: Uuid, operator: &str) -> Value {
    shown(
        state,
        &Job {
            id,
            operator: operator.into(),
            reads: 0,
        },
    )
}

pub(super) fn add(ledger: &mut Ledger, id: Uuid, operator: &str) {
    ledger.jobs.push(Job {
        id,
        operator: operator.into(),
        reads: 0,
    });
}

pub(super) async fn job(State(state): State<Fixture>, Path(id): Path<Uuid>) -> Response {
    if let Some(answer) = unavailable(&state) {
        return answer;
    }
    let mut store = state.store.lock().unwrap();
    let jobs = &mut store.session_export.jobs;
    let Some(job) = jobs.iter_mut().find(|job| job.id == id) else {
        return refused(StatusCode::NOT_FOUND, "maintenance_job_not_found");
    };
    job.reads += 1;
    Json(shown(&state, job)).into_response()
}

fn exports(state: &Fixture, ledger: &Ledger) -> Vec<(String, String, DateTime<Utc>)> {
    let done = |job: &&Job| shown(state, job)["state"] == "succeeded";
    let mut exports: Vec<_> = ledger
        .jobs
        .iter()
        .filter(done)
        .map(|job| (job.operator.clone(), state.now))
        .collect();
    if !matches!(state.scenario, Scenario::Empty) {
        let earlier = state.now - TimeDelta::hours(3);
        // A new export of the operator replaces the older one.
        if exports
            .iter()
            .all(|(operator, _)| operator != "operator_04")
        {
            exports.push(("operator_04".into(), earlier));
        }
    }
    exports
        .into_iter()
        .map(|(operator, made)| (name(&operator, made), operator, made))
        .filter(|(name, ..)| !ledger.deleted.contains(name))
        .collect()
}

pub(super) async fn list(State(state): State<Fixture>) -> Response {
    if let Some(answer) = unavailable(&state) {
        return answer;
    }
    #[cfg(test)]
    if edge(&state) == Some(SessionExportEdge::Unavailable) {
        return refused(
            StatusCode::SERVICE_UNAVAILABLE,
            "session_exports_unavailable",
        );
    }
    let store = state.store.lock().unwrap();
    let rows: Vec<_> = exports(&state, &store.session_export)
        .into_iter()
        .map(|(name, operator, made)| {
            #[cfg(test)]
            let name = if edge(&state) == Some(SessionExportEdge::Hostile) {
                format!(r"{operator}\..\..\Windows.20261223-030000")
            } else {
                name
            };
            json!({
                "export_name": name,
                "operator_id": operator,
                "created_at": made,
                "expires_at": made + TimeDelta::hours(24),
                "files": [
                    "cookies_enriched.json", "cookies_playwright.json", "cookies_cdp.json",
                    "cookies_sqlite.json", "storage_state.json", "web_storage.json",
                    "network_xhr.json", "session_summary.json",
                ],
                "counts": {
                    "cookie_count": 14, "xhr_count": 25, "local_storage_items": 3,
                    "session_storage_items": 1, "storage_origins": 2,
                },
            })
        })
        .collect();
    Json(json!({"exports": rows})).into_response()
}

pub(super) async fn delete(State(state): State<Fixture>, Path(name): Path<String>) -> Response {
    if let Some(answer) = unavailable(&state) {
        return answer;
    }
    if edge(&state) == Some(SessionExportEdge::InUse) {
        return refused(StatusCode::CONFLICT, "session_export_in_use");
    }
    let mut store = state.store.lock().unwrap();
    let known = exports(&state, &store.session_export);
    if !known.iter().any(|(known, ..)| *known == name) {
        return refused(StatusCode::NOT_FOUND, "session_export_not_found");
    }
    store.session_export.deleted.push(name);
    StatusCode::NO_CONTENT.into_response()
}
