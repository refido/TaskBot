//! The manual no-sale correction (TASKBOT_REKAP_MANUAL_CORRECTION=1). Only the
//! `RecoveryCorrection` scenarios have these routes; the others answer 404.

use super::*;
use recovery::FIRST;

pub(super) const LATER: Uuid = Uuid::from_u128(0x114);
pub(super) const AUDIT: Uuid = Uuid::from_u128(0x115);
const FINGERPRINT: &str = "a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1";
const CHANGED: &str = "b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2";
const CHECKS: [&str; 3] = [
    "rekap_day_checked",
    "full_number_searched",
    "no_row_in_window",
];

/// How the submit answers, for the GUI tests.
#[derive(Clone, Copy, PartialEq, Eq)]
pub enum CorrectionEdge {
    Plain,
    /// The first submit finds changed evidence (412).
    Stale,
    /// The first submit is stored but its reply is lost (503).
    LostReply,
    /// The submit is refused with `too_recent` (409).
    Refused,
    /// The event is settled before the first submit arrives (404 `recovery_event_not_found`).
    Gone,
    /// The first submit finds changed evidence (412); the event is settled before the new preview.
    StaleThenGone,
    /// The switch goes off before the submit arrives (404 `not_found`).
    SwitchedOff,
}

#[derive(Default)]
pub(super) struct Ledger {
    changed: bool,
    gone: bool,
    lost: bool,
    jobs: HashMap<Uuid, (String, Vec<String>)>,
    job_reads: usize,
    submits: Vec<(Uuid, String)>,
}

fn edge(scenario: Scenario) -> Option<CorrectionEdge> {
    match scenario {
        Scenario::RecoveryCorrection(edge) => Some(edge),
        _ => None,
    }
}

fn event_not_found() -> ErrorResponse {
    fixture_error(
        StatusCode::NOT_FOUND,
        "recovery_event_not_found",
        "No outstanding event has this ID.",
    )
}

fn candidate(id: Uuid) -> serde_json::Value {
    let first = id == FIRST;
    let audit = id == AUDIT;
    json!({
        "event_id": id,
        "operator_id": if first { "operator_01" } else { "operator_02" },
        "state": if audit { "audit_hold" } else { "needs_receipt_check" },
        "journal_kind": if audit { None } else { Some("deferred") },
        "attempt_started_at": "2026-12-02T01:05:06Z",
        "attempt_finished_at": "2026-12-02T01:06:22Z",
        "overdue": !first,
        "last_four_digits": if first { "0001" } else { "0002" },
        "run": {
            "application_run_id": run_id(0), "report_run_reference": "20261202_010500_0001",
            "status": "needs_review", "stop_reason": "sale_unconfirmed"
        },
        "rekap": {
            "source": "settlement", "verdict": "unverified_hold",
            "reason": "insufficient_evidence", "row": 3, "rule_version": "p1/1",
            "checked_at": "2026-12-02T02:00:00Z"
        },
        "batch": {"batch_id": run_id(1), "position": 1, "state": "held", "attempts": 1, "outcome": null},
        "hold": {"outcome": "unverified_hold", "acknowledged": false, "created_at": "2026-12-02T01:06:22Z"},
        "report_row": "found",
        "pending_job": null,
        "actions": {"no_sale": {
            "allowed": first,
            "refusal": if first { None } else if audit { Some("already_settled") } else { Some("too_recent") },
            "not_before": "2026-12-02T02:06:22Z"
        }}
    })
}

pub(super) async fn list(
    State(state): State<Fixture>,
) -> Result<Json<serde_json::Value>, ErrorResponse> {
    edge(state.scenario).ok_or_else(not_found)?;
    let gone = state.store.lock().unwrap().correction.gone;
    let items: Vec<_> = [FIRST, LATER, AUDIT]
        .into_iter()
        .filter(|id| !gone || *id != FIRST)
        .map(candidate)
        .collect();
    Ok(Json(json!({
        "enabled": true, "checked_at": state.now, "total": items.len(), "limit": 100,
        "offset": 0, "items": items
    })))
}

pub(super) async fn preview(
    State(state): State<Fixture>,
    Path(id): Path<Uuid>,
) -> Result<Response, ErrorResponse> {
    edge(state.scenario).ok_or_else(not_found)?;
    let (changed, gone) = {
        let ledger = &state.store.lock().unwrap().correction;
        (ledger.changed, ledger.gone)
    };
    if ![FIRST, LATER].contains(&id) || (gone && id == FIRST) {
        return Err(event_not_found());
    }
    let fingerprint = if changed { CHANGED } else { FINGERPRINT };
    let mut warnings = vec![];
    if changed {
        warnings.push("rekap_found_match");
    }
    let mut checks = CHECKS.to_vec();
    if changed {
        checks.push("matching_row_explained");
    }
    Ok((
        [(header::ETAG, format!("\"{fingerprint}\""))],
        Json(json!({
            "candidate": candidate(id),
            "decision": "no_sale",
            "changes": [
                {"target": "journal", "before": "needs_receipt_check", "after": "removed", "detail": null},
                {"target": "report", "before": "error/sale_unconfirmed", "after": "no_sale/owner_no_sale", "detail": null},
                {"target": "batch_item", "before": "held/1", "after": "returns_to_batch", "detail": null},
                {"target": "operator_block", "before": "blocked", "after": "free", "detail": null}
            ],
            "unchanged": ["quota", "customer_status", "other_events"],
            "warnings": warnings,
            "required_checks": checks,
            "fingerprint": fingerprint
        })),
    )
        .into_response())
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Submit {
    decision: String,
    checks: Vec<String>,
    source: String,
}

fn job(id: Uuid, event: Uuid, status: &str, code: Option<&str>) -> serde_json::Value {
    json!({
        "job_id": id, "event_id": event, "operator_id": "operator_01", "status": status,
        "result_code": code,
        "changes": if status == "succeeded" { json!(["journal_removed", "report_corrected", "batch_settled"]) } else { json!([]) },
        "requested_at": "2026-12-03T01:11:02Z", "finished_at": null
    })
}

pub(super) async fn submit(
    State(state): State<Fixture>,
    Path(id): Path<Uuid>,
    headers: axum::http::HeaderMap,
    Json(body): Json<Submit>,
) -> Result<Response, ErrorResponse> {
    let edge = edge(state.scenario).ok_or_else(not_found)?;
    let key = headers
        .get("Idempotency-Key")
        .and_then(|value| value.to_str().ok())
        .and_then(|value| Uuid::parse_str(value).ok())
        .ok_or_else(|| {
            fixture_error(
                StatusCode::UNPROCESSABLE_ENTITY,
                "invalid_request",
                "Idempotency-Key",
            )
        })?;
    let Some(fingerprint) = headers
        .get(header::IF_MATCH)
        .and_then(|value| value.to_str().ok())
        .map(|value| value.trim_matches('"').to_owned())
    else {
        return Err(fixture_error(
            StatusCode::PRECONDITION_REQUIRED,
            "precondition_required",
            "If-Match",
        ));
    };
    let mut store = state.store.lock().unwrap();
    let ledger = &mut store.correction;
    ledger.submits.push((key, fingerprint.clone()));
    if edge == CorrectionEdge::Gone {
        ledger.gone = true;
        return Err(event_not_found());
    }
    if edge == CorrectionEdge::SwitchedOff {
        return Err(not_found());
    }
    if body.decision != "no_sale" || body.source != "gui" || id != FIRST {
        return Err(fixture_error(
            StatusCode::CONFLICT,
            "already_settled",
            "Refused.",
        ));
    }
    let mut checks = body.checks.clone();
    checks.sort();
    if let Some((stored, stored_checks)) = ledger.jobs.get(&key) {
        if *stored != fingerprint || *stored_checks != checks {
            return Err(fixture_error(
                StatusCode::CONFLICT,
                "idempotency_key_reused",
                "Reused.",
            ));
        }
        return Ok((StatusCode::OK, Json(job(key, id, "queued", None))).into_response());
    }
    if !ledger.jobs.is_empty() {
        return Err(fixture_error(
            StatusCode::CONFLICT,
            "correction_in_progress",
            "Busy.",
        ));
    }
    let current = if ledger.changed { CHANGED } else { FINGERPRINT };
    let settled = edge == CorrectionEdge::StaleThenGone;
    if (edge == CorrectionEdge::Stale || settled) && !ledger.changed {
        ledger.changed = true;
        ledger.gone = settled;
        return Err(fixture_error(
            StatusCode::PRECONDITION_FAILED,
            "evidence_changed",
            "Changed.",
        ));
    }
    if fingerprint != current {
        return Err(fixture_error(
            StatusCode::PRECONDITION_FAILED,
            "evidence_changed",
            "Changed.",
        ));
    }
    let required = if ledger.changed { 4 } else { 3 };
    if checks.len() != required
        || CHECKS
            .iter()
            .any(|check| !checks.iter().any(|c| c == check))
    {
        return Err(fixture_error(
            StatusCode::UNPROCESSABLE_ENTITY,
            "checks_incomplete",
            "Checks.",
        ));
    }
    if edge == CorrectionEdge::Refused {
        return Err(fixture_error(
            StatusCode::CONFLICT,
            "too_recent",
            "Too recent.",
        ));
    }
    ledger.jobs.insert(key, (fingerprint, checks));
    if edge == CorrectionEdge::LostReply && !ledger.lost {
        ledger.lost = true;
        return Err(fixture_error(
            StatusCode::SERVICE_UNAVAILABLE,
            "database_unavailable",
            "Lost.",
        ));
    }
    Ok((StatusCode::ACCEPTED, Json(job(key, id, "queued", None))).into_response())
}

pub(super) async fn read_job(
    State(state): State<Fixture>,
    Path(id): Path<Uuid>,
) -> Result<Json<serde_json::Value>, ErrorResponse> {
    edge(state.scenario).ok_or_else(not_found)?;
    let mut store = state.store.lock().unwrap();
    let ledger = &mut store.correction;
    if !ledger.jobs.contains_key(&id) {
        return Err(not_found());
    }
    ledger.job_reads += 1;
    let status = if ledger.job_reads == 1 {
        "running"
    } else {
        "succeeded"
    };
    Ok(Json(job(
        id,
        FIRST,
        status,
        (status == "succeeded").then_some("applied"),
    )))
}

#[cfg(test)]
pub(super) async fn submits(State(state): State<Fixture>) -> Json<Vec<(Uuid, String)>> {
    Json(state.store.lock().unwrap().correction.submits.clone())
}
