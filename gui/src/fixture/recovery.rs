use super::*;

pub(super) const FIRST: Uuid = Uuid::from_u128(0x111);
pub(super) const SECOND: Uuid = Uuid::from_u128(0x112);
pub(super) const THIRD: Uuid = Uuid::from_u128(0x113);

fn evidence(value: serde_json::Value) -> serde_json::Value {
    json!({"available": !value.is_null(), "value": value})
}

fn event(id: Uuid) -> serde_json::Value {
    let first = id == FIRST;
    json!({
        "event_id": id,
        "state": if first { "needs_receipt_check" } else if id == SECOND { "confirmed" } else { "pending_delivery" },
        "attempt_started_at": first.then_some("2026-12-03T01:05:06Z"),
        "attempt_finished_at": first.then_some("2026-12-03T01:06:22Z"),
        "run_reference": first.then_some("20261203_010500_0001"),
        "last_four_digits": "0001",
        "name": evidence(json!(first.then_some("Synthetic customer"))),
        "customer_type": evidence(json!(first.then_some("Household"))),
        "hold_reason": first.then_some("detail_pagination_unverified")
    })
}

pub(super) async fn inventory(State(state): State<Fixture>) -> Json<serde_json::Value> {
    let (directory, journal, complete, outstanding, other) = match state.scenario {
        Scenario::RecoveryEmpty => ("present", "empty", true, Some(false), Some(0)),
        Scenario::RecoveryBusy => ("present", "busy", false, None, Some(0)),
        Scenario::RecoveryUnreadable => ("present", "unreadable", false, None, None),
        Scenario::RecoveryMissing => ("directory_missing", "directory_missing", false, None, None),
        Scenario::RecoveryIdentity => ("identity_mismatch", "identity_mismatch", false, None, None),
        #[cfg(test)]
        Scenario::RecoveryEdge(RecoveryEdge::OtherFolders) => {
            ("present", "empty", true, Some(false), Some(2))
        }
        #[cfg(test)]
        Scenario::RecoveryEdge(RecoveryEdge::Incomplete) => {
            ("present", "empty", false, Some(false), Some(0))
        }
        #[cfg(test)]
        Scenario::RecoveryEdge(RecoveryEdge::Outstanding) => {
            ("present", "empty", true, Some(true), Some(0))
        }
        #[cfg(test)]
        Scenario::RecoveryEdge(RecoveryEdge::DirectoryBusy) => {
            ("busy", "empty", true, Some(false), Some(0))
        }
        #[cfg(test)]
        Scenario::RecoveryEdge(RecoveryEdge::OperatorBusy) => {
            ("present", "busy", true, Some(false), Some(0))
        }
        #[cfg(test)]
        Scenario::RecoveryEdge(RecoveryEdge::UnknownJournal) => {
            ("present", "future_state", true, Some(false), Some(0))
        }
        #[cfg(test)]
        Scenario::RecoveryEdge(RecoveryEdge::CountUnavailable) => {
            ("present", "empty", true, Some(false), None)
        }
        _ => ("present", "outstanding", true, Some(true), Some(2)),
    };
    let (events, runs) = if journal == "outstanding" {
        (
            vec![event(FIRST), event(SECOND), event(THIRD)],
            json!([{
                "run_id": run_id(0), "operator_id": "operator_01",
                "reason": "Interrupted worker", "link": format!("/v1/runs/{}", run_id(0))
            }]),
        )
    } else {
        (vec![], json!([]))
    };
    Json(json!({
        "directory_state": directory, "complete": complete, "has_outstanding": outstanding,
        "other_journal_count": other, "interrupted_runs": runs,
        "correction_enabled": matches!(state.scenario, Scenario::RecoveryCorrection(_)),
        "operators": [
            {"operator_id": "operator_01", "journal_state": journal, "events": events},
            {"operator_id": "operator_02", "journal_state": "empty", "events": []}
        ]
    }))
}

pub(super) async fn detail(
    State(state): State<Fixture>,
    Path(id): Path<Uuid>,
) -> Result<Json<serde_json::Value>, ErrorResponse> {
    if ![FIRST, SECOND, THIRD].contains(&id) {
        return Err(not_found());
    }
    let full = id == FIRST;
    let mut event = event(id);
    if hostile_data(state.scenario) {
        event["name"] = json!({"available": false, "value": "Unverified fixture name"});
        event["customer_type"] = evidence(json!(format!("Fixture type {}", synthetic_number(1))));
    }
    Ok(Json(json!({
        "event": event, "operator_id": "operator_01",
        "attempt_window": evidence(json!(full.then_some(json!({
            "started_at": "2026-12-03T01:05:06Z", "finished_at": "2026-12-03T01:06:22Z"
        })))),
        "run": evidence(json!(full.then_some(json!({
            "reference": "20261203_010500_0001", "status": evidence(json!("needs_review")),
            "link": format!("/v1/runs/{}", run_id(0))
        })))),
        "report_row": evidence(json!(full.then_some(json!({
            "status": "confirmed", "started_at": "2026-12-03T01:05:06Z", "finished_at": "2026-12-03T01:06:22Z"
        })))),
        "customer_row": evidence(json!(full.then_some(json!({
            "name": "Synthetic customer", "customer_type": "Household",
            "updated_at": "2026-12-03T01:07:00Z", "last_transaction_at": "2026-12-03T01:06:30Z",
            "status_description": "Synthetic status", "status_code": 200, "quota": 3
        })))),
        "operator_has_active_run": evidence(json!(false)),
        "receipt_window": evidence(json!(full.then_some(json!({
            "earliest": "2026-12-03T01:05:06Z", "latest": "2026-12-03T01:11:02Z",
            "inclusive": true, "precision": "seconds"
        })))),
        "delivery_receipt": {"available": false, "value": null, "policy": "checked_when_worker_acts"},
        "shop_check": "Check the correct operator's Rekap Penjualan."
    })))
}

pub(super) async fn number(
    State(state): State<Fixture>,
    Path(id): Path<Uuid>,
) -> Result<Response, ErrorResponse> {
    if ![FIRST, SECOND, THIRD].contains(&id) {
        return Err(not_found());
    }
    let available = !matches!(state.scenario, Scenario::RecoveryNumberUnavailable);
    Ok((
        [(header::CACHE_CONTROL, "no-store")],
        Json(json!({
            "available": available,
            "customer_number": available.then(|| if hostile_data(state.scenario) {
                format!("{}x", &synthetic_number(1)[..15])
            } else {
                synthetic_number(1)
            }),
        })),
    )
        .into_response())
}

fn hostile_data(scenario: Scenario) -> bool {
    #[cfg(test)]
    {
        matches!(scenario, Scenario::RecoveryEdge(RecoveryEdge::HostileData))
    }
    #[cfg(not(test))]
    {
        let _ = scenario;
        false
    }
}

#[cfg(test)]
pub(super) async fn requests(State(state): State<Fixture>) -> Json<Vec<(String, String)>> {
    Json(state.store.lock().unwrap().recovery_requests.clone())
}
