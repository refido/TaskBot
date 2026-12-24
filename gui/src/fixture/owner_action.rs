//! The owner's confirmation, and the request that it is for. Like the backend: a challenge
//! allows one try, and an equal request returns its job unchecked.

use super::*;
use axum::http::HeaderMap;
use serde_json::Value;

pub const PASSPHRASE: &str = "synthetic owner phrase";
/// The first job. The next ones count up.
pub const JOB: Uuid = Uuid::from_u128(0x0b00_0000);

#[derive(Clone, Copy, PartialEq, Eq)]
pub enum OwnerActionEdge {
    /// No verifier is set, or the backend is older than the GUI.
    Off,
    /// Migration 012 is missing (503).
    NotInstalled,
    /// Five wrong passphrases before this one.
    Locked,
    /// The action is stored but its first reply is lost (503).
    LostReply,
    /// The first request never reaches the API's store (503).
    LostRequest,
    /// Like `LostReply`, and the backend is gone when the GUI asks what happened (503).
    CheckFails,
    /// The challenge is about another operator.
    Foreign,
    /// Another shop-login job is open.
    Busy,
}

#[derive(Default)]
pub(super) struct Ledger {
    /// The open challenge with its text.
    open: Option<(Uuid, String)>,
    asked: usize,
    /// The key of each job, with its action.
    jobs: Vec<(&'static str, String)>,
    lost: bool,
    #[cfg(test)]
    pub(super) sent: Vec<Value>,
}

fn job_id(number: usize) -> Uuid {
    Uuid::from_u128(JOB.as_u128() + number as u128)
}

fn edge(state: &Fixture) -> Option<OwnerActionEdge> {
    match state.scenario {
        Scenario::OwnerAction(edge) => Some(edge),
        _ => None,
    }
}

fn refused(status: StatusCode, code: &'static str) -> Response {
    fixture_error(status, code, "Refused.").into_response()
}

fn unavailable(state: &Fixture) -> Option<Response> {
    match edge(state)? {
        OwnerActionEdge::Off => Some(not_found().into_response()),
        OwnerActionEdge::NotInstalled => Some(refused(
            StatusCode::SERVICE_UNAVAILABLE,
            "owner_actions_unavailable",
        )),
        OwnerActionEdge::Locked => {
            let error = refused(StatusCode::TOO_MANY_REQUESTS, "owner_actions_locked");
            Some(([(header::RETRY_AFTER, "541")], error).into_response())
        }
        _ => None,
    }
}

pub(super) async fn challenge(State(state): State<Fixture>, Json(body): Json<Value>) -> Response {
    if let Some(answer) = unavailable(&state) {
        return answer;
    }
    let operator = body["operator_id"].as_str().unwrap_or_default();
    let words = match (body["action"].as_str(), body["day"].as_str()) {
        (Some("session_export"), None) => format!("export {operator}"),
        (Some("rekap_capture"), Some(day)) => format!("capture {operator} {day}"),
        _ => return refused(StatusCode::UNPROCESSABLE_ENTITY, "invalid_day"),
    };
    if operator == "operator_99" {
        return refused(StatusCode::NOT_FOUND, "operator_not_found");
    }
    let text = if edge(&state) == Some(OwnerActionEdge::Foreign) {
        "export operator_02".into()
    } else {
        words
    };
    let mut store = state.store.lock().unwrap();
    let ledger = &mut store.owner_action;
    ledger.asked += 1;
    let id = Uuid::from_u128(0x0a00_0000 + ledger.asked as u128);
    ledger.open = Some((id, text.clone()));
    let body = json!({
        "challenge_id": id,
        "confirmation_text": text,
        "expires_at": state.now + TimeDelta::seconds(120),
    });
    (StatusCode::CREATED, Json(body)).into_response()
}

const EXPORT: &str = "session_export";
const CAPTURE: &str = "rekap_capture";

pub(super) async fn export(
    State(state): State<Fixture>,
    Path(operator): Path<String>,
    headers: HeaderMap,
    Json(body): Json<Value>,
) -> Response {
    start(&state, EXPORT, &operator, &headers, body)
}

pub(super) async fn capture(
    State(state): State<Fixture>,
    Path(operator): Path<String>,
    headers: HeaderMap,
    Json(body): Json<Value>,
) -> Response {
    start(&state, CAPTURE, &operator, &headers, body)
}

fn start(
    state: &Fixture,
    action: &'static str,
    operator: &str,
    headers: &HeaderMap,
    body: Value,
) -> Response {
    let named = |name| headers.get(name).and_then(|value| value.to_str().ok());
    let key = named("idempotency-key").unwrap_or_default().to_owned();
    let mut store = state.store.lock().unwrap();
    let store = &mut *store;
    let ledger = &mut store.owner_action;
    #[cfg(test)]
    ledger.sent.push(json!({
        "action": action, "path": operator, "key": key, "client": named("x-taskbot-client"),
        "body": body,
    }));
    let same = |job: &(&str, String)| *job == (action, key.clone());
    let number = ledger.jobs.iter().position(same);
    let id = job_id(number.unwrap_or(ledger.jobs.len()));
    let answer = |status| {
        let job = if action == CAPTURE {
            super::rekap_capture::queued(state, id, operator, &body)
        } else {
            super::session_export::queued(state, id, operator)
        };
        (status, Json(job)).into_response()
    };
    let first = !std::mem::replace(&mut ledger.lost, true);
    if first && edge(state) == Some(OwnerActionEdge::LostRequest) {
        return refused(StatusCode::SERVICE_UNAVAILABLE, "database_unavailable");
    }
    if number.is_some() {
        return answer(StatusCode::OK);
    }
    if action == CAPTURE && super::rekap_capture::no_worker(state, &body) {
        return refused(StatusCode::SERVICE_UNAVAILABLE, "rekap_search_unavailable");
    }
    if edge(state) == Some(OwnerActionEdge::Busy) {
        return refused(StatusCode::CONFLICT, "shop_login_busy");
    }
    let Some((open, text)) = ledger.open.take() else {
        return refused(StatusCode::FORBIDDEN, "challenge_reused");
    };
    if body["challenge_id"] != json!(open) {
        return refused(StatusCode::FORBIDDEN, "challenge_unknown");
    }
    if body["confirmation_text"] != json!(text) {
        return refused(StatusCode::FORBIDDEN, "wrong_text");
    }
    if body["owner_passphrase"] != PASSPHRASE {
        return refused(StatusCode::FORBIDDEN, "wrong_passphrase");
    }
    ledger.jobs.push((action, key));
    if action == CAPTURE {
        super::rekap_capture::add(&mut store.rekap_capture, id, operator, &body);
    } else {
        super::session_export::add(&mut store.session_export, id, operator);
    }
    if first
        && matches!(
            edge(state),
            Some(OwnerActionEdge::LostReply | OwnerActionEdge::CheckFails)
        )
    {
        return refused(StatusCode::SERVICE_UNAVAILABLE, "database_unavailable");
    }
    answer(StatusCode::ACCEPTED)
}

pub(super) async fn close(
    State(state): State<Fixture>,
    Path(id): Path<Uuid>,
    headers: HeaderMap,
    Json(body): Json<Value>,
) -> Response {
    if edge(&state) == Some(OwnerActionEdge::CheckFails) {
        return refused(StatusCode::SERVICE_UNAVAILABLE, "database_unavailable");
    }
    let actions = [EXPORT, CAPTURE];
    let Some(action) = actions
        .into_iter()
        .find(|action| body == json!({"action": action}))
    else {
        return refused(StatusCode::UNPROCESSABLE_ENTITY, "invalid_request");
    };
    let key = headers.get("idempotency-key").and_then(|v| v.to_str().ok());
    let mut store = state.store.lock().unwrap();
    let ledger = &mut store.owner_action;
    if ledger.open.as_ref().is_some_and(|(open, _)| *open == id) {
        ledger.open = None;
    }
    let same = |job: &(&str, String)| job.0 == action && Some(job.1.as_str()) == key;
    let found = ledger.jobs.iter().position(same);
    Json(json!({"job_id": found.map(job_id)})).into_response()
}

#[cfg(test)]
pub(super) async fn sent(State(state): State<Fixture>) -> Json<Vec<Value>> {
    Json(state.store.lock().unwrap().owner_action.sent.clone())
}
