//! The owner review of the three-month rule. operator_01 has customers waiting, and
//! operator_02 still collects months.

use super::*;
use chrono::{Datelike, Months, NaiveDate};

/// How the two routes answer, for the GUI tests.
#[derive(Clone, Copy, PartialEq, Eq)]
pub enum AnomalyEdge {
    /// More customers than one page holds.
    Many,
    /// The customer changes between the list and the return (412, then a new fingerprint).
    Stale,
    /// The return is stored but its reply is lost (503).
    LostReply,
    /// Someone else already returned the customer (404 `review_not_found`).
    Gone,
    /// The API login lacks the grants of migration 010 (503).
    NoGrant,
    /// The backend is older than the GUI.
    NoRoute,
    NotInstalled,
    Unreadable,
    Stopped,
    /// Stopped or still collecting, with a customer who came from the other operator.
    Moved,
    /// Both answers are about something else: another page, another review.
    Foreign,
}

#[derive(Default)]
pub(super) struct Ledger {
    returned: std::collections::HashSet<usize>,
    changed: bool,
    lost: bool,
    returns: Vec<(String, String, String)>,
}

#[derive(Deserialize)]
pub(super) struct Filter {
    limit: usize,
    offset: usize,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Decision {
    decision: String,
    source: String,
}

const FIRST: u128 = 0x3a01_0000_0000_4000_8000_0000_0000_0000;

fn review_id(index: usize) -> Uuid {
    Uuid::from_u128(FIRST + index as u128)
}

fn fingerprint(index: usize, changed: bool) -> String {
    format!("{:064x}", index + if changed { 0xb000 } else { 0xa000 })
}

fn edge(state: &Fixture) -> Option<AnomalyEdge> {
    match state.scenario {
        Scenario::OwnerReview(edge) => Some(edge),
        _ => None,
    }
}

fn month(state: &Fixture, back: u32) -> NaiveDate {
    let today = crate::model::wib(state.now).date_naive();
    today.with_day(1).unwrap() - Months::new(back)
}

/// The rows that wait for this operator, or the refusal of the customer views.
fn waiting(state: &Fixture, id: &str) -> Result<Vec<usize>, ErrorResponse> {
    let edge = edge(state);
    if edge == Some(AnomalyEdge::NoRoute) {
        return Err(not_found());
    }
    let row = find_operator(state, id).ok_or_else(|| {
        fixture_error(
            StatusCode::NOT_FOUND,
            "operator_not_found",
            "Unknown operator.",
        )
    })?;
    if !matches!(row.legacy_table.as_str(), "OPERATOR_1" | "OPERATOR_2") {
        return Err(fixture_error(
            StatusCode::UNPROCESSABLE_ENTITY,
            "unsupported_operator_table",
            "Unsupported operator table.",
        ));
    }
    if matches!(state.scenario, Scenario::PreviewUnavailable) {
        return Err(fixture_error(
            StatusCode::SERVICE_UNAVAILABLE,
            "preview_unavailable",
            "Preview login unavailable.",
        ));
    }
    let total = match (edge, id) {
        (Some(AnomalyEdge::Many), "operator_01") => 101,
        (Some(AnomalyEdge::Moved), _) => 1,
        (Some(AnomalyEdge::NotInstalled | AnomalyEdge::Unreadable | AnomalyEdge::Stopped), _) => 0,
        (_, "operator_01") if !matches!(state.scenario, Scenario::CustomerEmpty) => 3,
        _ => 0,
    };
    let store = state.store.lock().unwrap();
    Ok((0..total)
        .filter(|index| !store.anomalies.returned.contains(index))
        .collect())
}

pub(super) async fn list(
    State(state): State<Fixture>,
    Path(id): Path<String>,
    Query(filter): Query<Filter>,
) -> Result<Json<serde_json::Value>, ErrorResponse> {
    let waiting = waiting(&state, &id)?;
    let store = state.store.lock().unwrap();
    let masked = store.settings.mask_nik;
    #[cfg(test)]
    let masked = masked && !matches!(state.scenario, Scenario::CustomerRawDespiteMask);
    let rows: Vec<_> = waiting
        .iter()
        .skip(filter.offset)
        .take(filter.limit)
        .map(|index| {
            let months = if *index == 0 { 4 } else { 3 };
            json!({
                "nik": if masked { format!("999999****{index:06}") } else { format!("9999999900{index:06}") },
                "name": format!("Synthetic customer {index}"),
                "updated_at": state.now - TimeDelta::days(20),
                "status_description": "Max kuota reached",
                "status_code": 0,
                "last_transaction_at": (*index == 1).then(|| state.now - TimeDelta::days(190)),
                "quota": 0,
                "review_id": review_id(*index),
                "fingerprint": fingerprint(*index, store.anomalies.changed),
                "first_month": month(&state, months),
                "last_month": month(&state, 1),
                "month_count": months,
            })
        })
        .collect();
    let (recording, since) = match (edge(&state), id.as_str()) {
        (Some(AnomalyEdge::NotInstalled), _) => ("not_installed", None),
        (Some(AnomalyEdge::Unreadable), _) => ("unreadable", None),
        (Some(AnomalyEdge::Stopped), _) | (Some(AnomalyEdge::Moved), "operator_01") => {
            ("stopped", None)
        }
        (_, "operator_02") => ("collecting", Some(month(&state, 1))),
        _ => ("active", Some(month(&state, 6))),
    };
    Ok(Json(json!({
        "business_day": crate::model::wib(state.now).date_naive(),
        "recording": recording,
        "recording_since": since.map(|day| day.and_hms_opt(3, 0, 0).unwrap().and_utc()),
        "first_review_day": since.map(|day| day + Months::new(4)),
        "limit": filter.limit,
        "offset": filter.offset + usize::from(edge(&state) == Some(AnomalyEdge::Foreign)),
        "total": waiting.len(),
        "rows": rows,
    })))
}

pub(super) async fn give_back(
    State(state): State<Fixture>,
    Path((id, review)): Path<(String, Uuid)>,
    headers: axum::http::HeaderMap,
    Json(decision): Json<Decision>,
) -> Result<Json<serde_json::Value>, ErrorResponse> {
    let waiting = waiting(&state, &id)?;
    let sent = headers
        .get(header::IF_MATCH)
        .and_then(|value| value.to_str().ok())
        .unwrap_or_default()
        .to_owned();
    let mut store = state.store.lock().unwrap();
    let ledger = &mut store.anomalies;
    let decided = format!("{} {}", decision.decision, decision.source);
    ledger
        .returns
        .push((review.to_string(), sent.clone(), decided));
    let gone = || {
        fixture_error(
            StatusCode::NOT_FOUND,
            "review_not_found",
            "This review is not in the list.",
        )
    };
    let index = waiting
        .into_iter()
        .find(|index| review_id(*index) == review)
        .ok_or_else(gone)?;
    match edge(&state) {
        Some(AnomalyEdge::Stale) => ledger.changed = true,
        Some(AnomalyEdge::Gone) => {
            ledger.returned.insert(index);
            return Err(gone());
        }
        Some(AnomalyEdge::NoGrant) => {
            return Err(fixture_error(
                StatusCode::SERVICE_UNAVAILABLE,
                "month_history_unavailable",
                "The monthly history cannot store the decision.",
            ));
        }
        _ => {}
    }
    if sent != format!("\"{}\"", fingerprint(index, ledger.changed)) {
        return Err(fixture_error(
            StatusCode::PRECONDITION_FAILED,
            "stale_review",
            "The customer changed after the review.",
        ));
    }
    ledger.returned.insert(index);
    if edge(&state) == Some(AnomalyEdge::LostReply) && !std::mem::replace(&mut ledger.lost, true) {
        return Err(fixture_error(
            StatusCode::SERVICE_UNAVAILABLE,
            "database_unavailable",
            "The database is unavailable.",
        ));
    }
    Ok(Json(json!({
        "review_id": if edge(&state) == Some(AnomalyEdge::Foreign) { review_id(9) } else { review },
        "returned_at": state.now,
        "counts_again_from": month(&state, 0) + Months::new(1),
    })))
}

/// What the GUI sent: review, If-Match, and the decision with its source.
#[cfg(test)]
pub(super) async fn returns(State(state): State<Fixture>) -> Json<Vec<(String, String, String)>> {
    Json(state.store.lock().unwrap().anomalies.returns.clone())
}
