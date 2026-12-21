use super::*;
use axum::http::HeaderMap;
use serde_json::Value;
use std::collections::HashSet;

const TOTAL: usize = 126;
const SNAPSHOT: &str = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa";
const PLAN: Uuid = Uuid::from_u128(0x1000);
const JOB: Uuid = Uuid::from_u128(0x2000);
pub const REFUSALS: &[&str] = &[
    "active_runs",
    "pending_batch_items",
    "journal_busy",
    "journal_changed",
    "journal_unavailable",
    "journal_events_outstanding",
    "plan_expired",
    "plan_obsolete",
    "maintenance_busy",
    "database_lock_timeout",
    "database_statement_timeout",
    "transaction_deadline",
    "database_connection_lost",
    "unsupported_postgresql_version",
    "unsupported_table_schema",
    "writer_permissions",
    "operator_registry_changed",
    "destination_changed",
    "invalid_selection",
    "selected_pair_changed",
    "selected_pair_approval_changed",
    "selected_pair_is_held",
    "selected_pair_missing",
    "unselected_or_held_pair_changed",
    "keeper_changed",
    "archive_count_mismatch",
    "delete_count_mismatch",
    "allocation_count_mismatch",
    "database_error",
    "dedupe_error",
];

#[derive(Clone, Copy)]
pub enum Kind {
    Succeeded,
    Queued,
    Refused(&'static str),
    NotInstalled,
    PlainNotFound,
    PlanAllocationMismatch,
    PlanTooLong,
    ConfirmationRefused,
    Expired,
    Stale,
    Reveal,
    RawDespiteMask,
    LostConfirmation,
}

#[cfg(feature = "fixture")]
impl Kind {
    pub fn parse(raw: &str) -> Option<Self> {
        Some(match raw {
            "dedupe_succeeded" => Self::Succeeded,
            "dedupe_queued" => Self::Queued,
            "dedupe_not_installed" => Self::NotInstalled,
            "dedupe_plain_not_found" => Self::PlainNotFound,
            "dedupe_plan_allocation_mismatch" => Self::PlanAllocationMismatch,
            "dedupe_plan_too_long" => Self::PlanTooLong,
            "dedupe_confirmation_refused" => Self::ConfirmationRefused,
            "dedupe_expired" => Self::Expired,
            "dedupe_stale" => Self::Stale,
            "dedupe_reveal" => Self::Reveal,
            "dedupe_raw_despite_mask" => Self::RawDespiteMask,
            "dedupe_lost_confirmation" => Self::LostConfirmation,
            _ => {
                let code = raw.strip_prefix("dedupe_refused_")?;
                Self::Refused(REFUSALS.iter().copied().find(|reason| *reason == code)?)
            }
        })
    }
}

#[derive(Default)]
pub(super) struct Ledger {
    plan: Option<(Uuid, Value)>,
    confirm_key: Option<Uuid>,
    cancelled: bool,
}

fn variant(state: &Fixture) -> Result<Kind, ErrorResponse> {
    match state.scenario {
        Scenario::Deduplication(kind) if !matches!(kind, Kind::NotInstalled) => Ok(kind),
        _ => Err(fixture_error(
            StatusCode::SERVICE_UNAVAILABLE,
            "dedupe_unavailable",
            "Install migration 006.",
        )),
    }
}

fn job_missing() -> ErrorResponse {
    fixture_error(
        StatusCode::NOT_FOUND,
        "dedupe_job_not_found",
        "No job has this ID.",
    )
}

fn invalid() -> ErrorResponse {
    fixture_error(
        StatusCode::UNPROCESSABLE_ENTITY,
        "validation_error",
        "Invalid fixture request.",
    )
}

fn stale() -> ErrorResponse {
    fixture_error(
        StatusCode::CONFLICT,
        "preview_changed",
        "Load a fresh preview.",
    )
}

fn key(headers: &HeaderMap) -> Result<Uuid, ErrorResponse> {
    headers
        .get("Idempotency-Key")
        .and_then(|key| key.to_str().ok())
        .and_then(|key| Uuid::parse_str(key).ok())
        .filter(|key| !key.is_nil())
        .ok_or_else(invalid)
}

fn held(index: usize) -> Option<&'static str> {
    match index {
        1 => Some("tied_update_time"),
        2 => Some("newer_sale_on_older_row"),
        3 => Some("journal_event_outstanding"),
        4 => Some("missing_update_time"),
        5 => Some("journal_unavailable"),
        _ => None,
    }
}

fn row(index: usize, now: DateTime<Utc>, masked: bool) -> Value {
    let nik = synthetic_number(index + 1);
    let nik = if masked {
        "••••••••••••••••".into()
    } else {
        nik
    };
    let newer_second = index.is_multiple_of(2);
    let updated = |second: bool| -> Option<_> {
        if index == 4 && second {
            None
        } else if index == 1 || second == newer_second {
            Some(now)
        } else {
            Some(now - TimeDelta::days(2))
        }
    };
    let side = |second: bool| {
        json!({
            "updated_at": updated(second), "last_transaction_at": now - TimeDelta::days(if index == 2 && !second { 0 } else { 1 }),
            "previous_transaction_at": null, "quota": if second { 4 } else { 2 },
            "status_code": 409, "status_description": "Synthetic stock",
        })
    };
    json!({
        "pair_id": format!("{index:064x}"), "nik": nik,
        "area": if newer_second { "inside" } else { "outside" },
        "keep_table": if matches!(index, 1 | 4) { None } else if newer_second { Some("OPERATOR_2") } else { Some("OPERATOR_1") },
        "safe": held(index).is_none(), "held_reason": held(index),
        "operator_1": side(false), "operator_2": side(true),
    })
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Page {
    limit: usize,
    offset: usize,
    snapshot_id: Option<String>,
}

pub(super) async fn preview(
    State(state): State<Fixture>,
    Query(page): Query<Page>,
) -> Result<Json<Value>, ErrorResponse> {
    let kind = variant(&state)?;
    if page.limit == 0 || page.limit > 100 || page.offset >= TOTAL {
        return Err(invalid());
    }
    if (page.offset != 0 && page.snapshot_id.as_deref() != Some(SNAPSHOT))
        || (page.snapshot_id.is_some() && matches!(kind, Kind::Stale))
    {
        return Err(stale());
    }
    let masked =
        state.store.lock().unwrap().settings.mask_nik && !matches!(kind, Kind::RawDespiteMask);
    let rows: Vec<_> = (page.offset..(page.offset + page.limit).min(TOTAL))
        .map(|index| row(index, state.now, masked))
        .collect();
    Ok(Json(json!({
        "snapshot_id": SNAPSHOT, "total": TOTAL, "limit": page.limit, "offset": page.offset,
        "allocation": {"inside": [200, 200], "outside": [200, 200]}, "rows": rows,
    })))
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct PlanBody {
    snapshot_id: String,
    selections: Vec<crate::dedupe::Approval>,
}

pub(super) async fn plan(
    State(state): State<Fixture>,
    headers: HeaderMap,
    Json(body): Json<PlanBody>,
) -> Result<(StatusCode, Json<Value>), ErrorResponse> {
    let kind = variant(&state)?;
    let key = key(&headers)?;
    if body.snapshot_id != SNAPSHOT || matches!(kind, Kind::Stale) {
        return Err(stale());
    }
    if !(1..=100).contains(&body.selections.len()) {
        return Err(invalid());
    }
    let mut seen = HashSet::new();
    let mut inside = 200;
    let mut outside = 200;
    for approval in &body.selections {
        let index = usize::from_str_radix(&approval.pair_id, 16).map_err(|_| invalid())?;
        if index >= TOTAL
            || held(index).is_some()
            || !approval.operator_approved
            || !seen.insert(index)
        {
            return Err(invalid());
        }
        if index.is_multiple_of(2) {
            inside -= 1;
        } else {
            outside -= 1;
        }
    }
    let expires = if matches!(kind, Kind::Expired) {
        state.now
    } else {
        state.now + TimeDelta::minutes(10)
    };
    let created = expires
        - TimeDelta::minutes(if matches!(kind, Kind::PlanTooLong) {
            11
        } else {
            10
        });
    if matches!(kind, Kind::PlanAllocationMismatch) {
        inside += 1;
    }
    let reply = json!({
        "plan_id": PLAN,
        "created_at": created,
        "expires_at": expires,
        "selected_count": body.selections.len(),
        "allocation_before": {"inside": [200, 200], "outside": [200, 200]},
        "allocation_after": {"inside": [inside, 200], "outside": [200, outside]},
    });
    let mut store = state.store.lock().unwrap();
    let status = if store
        .dedupe
        .plan
        .as_ref()
        .is_some_and(|(previous, _)| *previous == key)
    {
        StatusCode::OK
    } else {
        store.dedupe.plan = Some((key, reply.clone()));
        store.dedupe.confirm_key = None;
        store.dedupe.cancelled = false;
        StatusCode::CREATED
    };
    Ok((status, Json(reply)))
}

pub(super) async fn confirm(
    State(state): State<Fixture>,
    Path(plan_id): Path<Uuid>,
    headers: HeaderMap,
    Json(body): Json<Value>,
) -> Result<(StatusCode, Json<Value>), ErrorResponse> {
    let kind = variant(&state)?;
    let key = key(&headers)?;
    if plan_id != PLAN || body != json!({"owner_confirmed": true, "no_cli_active": true}) {
        return Err(invalid());
    }
    if matches!(kind, Kind::ConfirmationRefused) {
        return Err(fixture_error(
            StatusCode::CONFLICT,
            "dedupe_active_runs",
            "Wait for sales.",
        ));
    }
    let mut store = state.store.lock().unwrap();
    if store.dedupe.plan.is_none() || matches!(kind, Kind::Expired) {
        return Err(fixture_error(
            StatusCode::CONFLICT,
            "dedupe_plan_expired",
            "Plan expired.",
        ));
    }
    let status = match store.dedupe.confirm_key {
        Some(previous) if previous == key => StatusCode::OK,
        Some(_) => {
            return Err(fixture_error(
                StatusCode::CONFLICT,
                "dedupe_plan_used",
                "Plan used.",
            ));
        }
        None => {
            store.dedupe.confirm_key = Some(key);
            if matches!(kind, Kind::LostConfirmation) {
                return Err(fixture_error(
                    StatusCode::SERVICE_UNAVAILABLE,
                    "database_unavailable",
                    "Simulated lost reply.",
                ));
            }
            StatusCode::ACCEPTED
        }
    };
    Ok((
        status,
        Json(job_reply(&state, "queued", Value::Null, Value::Null)),
    ))
}

fn job_reply(state: &Fixture, status: &str, result: Value, reappeared: Value) -> Value {
    json!({
        "job_id": JOB, "plan_id": PLAN, "status": status, "queued_at": state.now,
        "finished_at": (status != "queued").then_some(state.now), "admission_wait_polls": 1,
        "result": result, "reappeared_pairs": reappeared,
    })
}

pub(super) async fn job(
    State(state): State<Fixture>,
    Path(job_id): Path<Uuid>,
) -> Result<Response, ErrorResponse> {
    let kind = variant(&state)?;
    if matches!(kind, Kind::PlainNotFound) {
        return Ok((StatusCode::NOT_FOUND, "Not Found").into_response());
    }
    let store = state.store.lock().unwrap();
    let ledger = &store.dedupe;
    if job_id != JOB || ledger.confirm_key.is_none() {
        return Err(job_missing());
    }
    if ledger.cancelled {
        return Ok(Json(job_reply(&state, "cancelled", Value::Null, Value::Null)).into_response());
    }
    let reply = match kind {
        Kind::Refused(code) => job_reply(
            &state,
            "refused",
            json!({
                "code": code, "outstanding_folders": (code == "journal_events_outstanding").then_some(2),
            }),
            Value::Null,
        ),
        Kind::Succeeded => {
            let (_, plan) = ledger.plan.as_ref().ok_or_else(job_missing)?;
            let before = &plan["allocation_before"];
            let after = &plan["allocation_after"];
            let input =
                |value: &Value, area: &str, column: usize| value[area][column].as_u64().unwrap();
            job_reply(
                &state,
                "succeeded",
                json!({
                    "deleted": { "OPERATOR_1": input(before,"inside",0)-input(after,"inside",0),
                                 "OPERATOR_2": input(before,"outside",1)-input(after,"outside",1) },
                    "allocation_before": before, "allocation_after": after,
                    "lock_held_ms_before_commit": 5.0,
                }),
                json!([{"pair_id":format!("{:064x}",0), "nik":synthetic_number(1), "area":"inside"}]),
            )
        }
        _ => job_reply(&state, "queued", Value::Null, Value::Null),
    };
    Ok(Json(reply).into_response())
}

pub(super) async fn cancel(
    State(state): State<Fixture>,
    Path(job_id): Path<Uuid>,
) -> Result<Json<Value>, ErrorResponse> {
    let kind = variant(&state)?;
    let mut store = state.store.lock().unwrap();
    if job_id != JOB || store.dedupe.confirm_key.is_none() {
        return Err(job_missing());
    }
    if matches!(kind, Kind::Succeeded | Kind::Refused(_)) {
        return Err(fixture_error(
            StatusCode::CONFLICT,
            "dedupe_job_not_queued",
            "Job is not queued.",
        ));
    }
    store.dedupe.cancelled = true;
    Ok(Json(job_reply(
        &state,
        "cancelled",
        json!({"code": "cancelled_by_owner"}),
        Value::Null,
    )))
}
