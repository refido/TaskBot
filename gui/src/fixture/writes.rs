use super::*;
use axum::extract::rejection::JsonRejection;
use axum::http::HeaderMap;
use std::collections::{BTreeMap, HashSet};
use zeroize::Zeroizing;

pub(super) struct Submitted {
    pub batch: Batch,
    pub rows: Vec<BatchItem>,
}

pub(super) fn seed_settings(scenario: Scenario, now: DateTime<Utc>) -> Settings {
    let database_queue_enabled = matches!(
        scenario,
        Scenario::RunQueue | Scenario::LostRunReply | Scenario::RunClaimRace
    );
    #[cfg(test)]
    let database_queue_enabled =
        database_queue_enabled || matches!(scenario, Scenario::RunServerError);
    // A database from before migration 013 has no place for the wait times.
    let installed = !matches!(scenario, Scenario::ReadOnly);
    Settings {
        url_application: "http://127.0.0.1:9100".into(),
        headless: true,
        mask_nik: !matches!(
            scenario,
            Scenario::CustomerRaw | Scenario::Deduplication(super::DedupeScenario::Reveal)
        ),
        max_concurrent_accounts: (!matches!(scenario, Scenario::ReadOnly)).then_some(4),
        customer_update_min_interval_seconds: 0.0,
        customer_update_jitter_seconds: 0.0,
        max_batch_size: if matches!(scenario, Scenario::ReadOnly) {
            25_000
        } else {
            MAX_BATCH_SIZE as u64
        },
        batch_retention_days: 7,
        max_attempts: 3,
        database_queue_enabled,
        wait_puzzle_result_seconds: installed.then_some(3.5),
        wait_puzzle_image_seconds: installed.then_some(5.0),
        wait_sale_result_seconds: installed.then_some(17.5),
        wait_login_stock_seconds: installed.then_some(5.0),
        // The numbers of `src/shared/wait_times.py`.
        wait_ranges: [
            ("wait_puzzle_result_seconds", 3.5, 6.0, 8.0, 10.0),
            ("wait_puzzle_image_seconds", 5.0, 10.0, 15.0, 20.0),
            ("wait_sale_result_seconds", 10.0, 15.0, 20.0, 30.0),
            ("wait_login_stock_seconds", 5.0, 10.0, 20.0, 30.0),
        ]
        .map(|(field, default, from, to, maximum)| WaitRange {
            field: field.into(),
            default_seconds: default,
            slow_from_seconds: from,
            slow_to_seconds: to,
            maximum_seconds: maximum,
        })
        .into(),
        warnings: vec![],
        version: 1,
        updated_at: now,
    }
}

pub(super) async fn create_operator(
    State(state): State<Fixture>,
    Json(body): Json<OperatorCreate>,
) -> Result<(StatusCode, Json<Operator>), ErrorResponse> {
    if find_operator(&state, &body.operator_id).is_some() {
        return Err(fixture_error(
            StatusCode::CONFLICT,
            "operator_exists",
            "This operator exists.",
        ));
    }
    let id = body.operator_id;
    let mut store = state.store.lock().unwrap();
    let row = Operator {
        operator_id: id.clone(),
        display_name: body.display_name,
        legacy_table: body
            .legacy_table
            .unwrap_or_else(|| format!("OPERATOR_{}", 500 + store.operators.len())),
        active: body.active.unwrap_or(true),
        has_credentials: false,
        credentials_updated_at: None,
        created_at: state.now,
        updated_at: state.now,
    };
    store.operators.insert(id, Some(row.clone()));
    Ok((StatusCode::CREATED, Json(row)))
}

pub(super) async fn patch_operator(
    State(state): State<Fixture>,
    Path(id): Path<String>,
    Json(body): Json<OperatorPatch>,
) -> Result<Json<Operator>, ErrorResponse> {
    let mut row = find_operator(&state, &id).ok_or_else(not_found)?;
    if let Some(name) = body.display_name {
        row.display_name = name;
    }
    if let Some(table) = body.legacy_table {
        row.legacy_table = table;
    }
    if let Some(active) = body.active {
        row.active = active;
    }
    state
        .store
        .lock()
        .unwrap()
        .operators
        .insert(id, Some(row.clone()));
    Ok(Json(row))
}

pub(super) async fn delete_operator(
    State(state): State<Fixture>,
    Path(id): Path<String>,
) -> Result<Json<OperatorDeleted>, ErrorResponse> {
    let mut row = find_operator(&state, &id).ok_or_else(not_found)?;
    let historical =
        fixture_batches(&state).any(|batch| batch.operator_id == id) || id == operator_id(0);
    row.active = false;
    state
        .store
        .lock()
        .unwrap()
        .operators
        .insert(id.clone(), historical.then_some(row));
    Ok(Json(OperatorDeleted {
        operator_id: id,
        result: if historical {
            OperatorDeleteResult::Deactivated
        } else {
            OperatorDeleteResult::Deleted
        },
    }))
}

pub(super) async fn credentials(
    State(state): State<Fixture>,
    Path(id): Path<String>,
    Json(body): Json<Credentials>,
) -> Result<StatusCode, ErrorResponse> {
    let mut row = find_operator(&state, &id).ok_or_else(not_found)?;
    if body.email.is_empty() || body.pin.is_empty() {
        return Err(fixture_error(
            StatusCode::UNPROCESSABLE_ENTITY,
            "invalid_credentials",
            "Both fields are required.",
        ));
    }
    row.credentials_updated_at = Some(state.now);
    row.has_credentials = true;
    state.store.lock().unwrap().operators.insert(id, Some(row));
    Ok(StatusCode::NO_CONTENT)
}

pub(super) async fn delete_batch(
    State(state): State<Fixture>,
    Path(id): Path<Uuid>,
) -> Result<StatusCode, ErrorResponse> {
    find_batch(&state, id).ok_or_else(not_found)?;
    if matches!(state.scenario, Scenario::BatchInUse) {
        return Err(fixture_error(
            StatusCode::CONFLICT,
            "batch_in_use",
            "A run uses this batch.",
        ));
    }
    let mut store = state.store.lock().unwrap();
    store.deleted_batches.insert(id);
    store.batch_keys.retain(|_, stored| stored.1 != id);
    Ok(StatusCode::NO_CONTENT)
}

#[derive(Deserialize)]
pub(super) struct Intake {
    customer_numbers: String,
}

pub(super) async fn create_batch(
    State(state): State<Fixture>,
    Path(id): Path<String>,
    headers: HeaderMap,
    body: Result<Json<Intake>, JsonRejection>,
) -> Result<Response, ErrorResponse> {
    let operator = find_operator(&state, &id).ok_or_else(not_found)?;
    if !operator.active {
        return Err(fixture_error(
            StatusCode::CONFLICT,
            "operator_inactive",
            "The operator is inactive.",
        ));
    }
    let key = headers
        .get("idempotency-key")
        .and_then(|v| v.to_str().ok())
        .filter(|v| (8..=128).contains(&v.len()))
        .ok_or_else(|| {
            fixture_error(
                StatusCode::UNPROCESSABLE_ENTITY,
                "invalid_request",
                "An idempotency key is required.",
            )
        })?;
    let body = match body {
        Ok(Json(body)) => Zeroizing::new(body.customer_numbers),
        Err(reason) if reason.status() == StatusCode::PAYLOAD_TOO_LARGE => {
            return Err(fixture_error(
                StatusCode::PAYLOAD_TOO_LARGE,
                "too_large",
                "The request is too large.",
            ));
        }
        Err(_) => return Ok(invalid("customer_numbers", None, "invalid_format")),
    };
    if matches!(state.scenario, Scenario::BatchValidation) {
        return Ok(invalid("customer_numbers", Some(2), "invalid_format"));
    }
    if matches!(state.scenario, Scenario::BatchBodyLimit) {
        return Err(fixture_error(
            StatusCode::PAYLOAD_TOO_LARGE,
            "too_large",
            "The fixture rejected the body size.",
        ));
    }

    let mut store = state.store.lock().unwrap();
    let composite = (id.clone(), key.to_owned());
    let (status, batch_id) = if let Some((old, batch_id)) = store.batch_keys.get(&composite) {
        if static_body(old) != static_body(&body) {
            return Err(fixture_error(
                StatusCode::CONFLICT,
                "idempotency_key_reused",
                "The fixture key has a different payload.",
            ));
        }
        (StatusCode::OK, *batch_id)
    } else {
        if body.is_empty()
            || body.chars().count() > 900_000
            || body.split(',').count() > store.settings.max_batch_size as usize
        {
            return Ok(invalid("customer_numbers", None, "out_of_range"));
        }
        let batch_id = Uuid::new_v4();
        let submitted = classify(state.now, batch_id, &id, &body);
        store.submitted.insert(batch_id, submitted);
        store.batch_keys.insert(composite, (body, batch_id));
        (StatusCode::CREATED, batch_id)
    };
    if status == StatusCode::CREATED && matches!(state.scenario, Scenario::LostBatchReply) {
        // Commit first, then break the streaming response. The client must
        // reconcile with the retained exact request and key.
        let stream = futures_util::stream::once(async {
            Err::<&'static str, _>(std::io::Error::other("synthetic dropped response"))
        });
        return Ok((status, axum::body::Body::from_stream(stream)).into_response());
    }
    let batch = store.submitted[&batch_id].batch.clone();
    let location = if matches!(state.scenario, Scenario::WrongLocation) {
        format!("/v1/batches/{}", Uuid::nil())
    } else {
        format!("/v1/batches/{batch_id}")
    };
    Ok((status, [(header::LOCATION, location)], Json(batch)).into_response())
}

fn static_body(value: &Zeroizing<String>) -> &str {
    value.as_str()
}

fn classify(now: DateTime<Utc>, batch_id: Uuid, id: &str, body: &str) -> Submitted {
    let mut reasons = BTreeMap::new();
    let mut seen = HashSet::new();
    let mut rows = Vec::new();
    for (index, value) in body.split(',').enumerate() {
        let reason = if value.is_empty() {
            Some("empty")
        } else if value.len() != 16 || !value.bytes().all(|byte| byte.is_ascii_digit()) {
            Some("invalid_format")
        } else if !seen.insert(value) {
            Some("duplicate_in_batch")
        } else {
            None
        };
        if let Some(reason) = reason {
            *reasons.entry(reason.into()).or_insert(0) += 1;
        }
        rows.push(BatchItem {
            position: index as u64 + 1,
            customer_number: (value.len() == 16 && value.bytes().all(|byte| byte.is_ascii_digit()))
                .then(|| value.into()),
            state: if reason.is_some() {
                BatchItemState::Skipped
            } else {
                BatchItemState::Pending
            },
            skip_reason: reason.map(str::to_owned),
            outcome: None,
            attempts: 0,
        });
    }
    let skipped = reasons.values().copied().sum();
    let total = rows.len() as u64;
    let pending = total - skipped;
    let batch = Batch {
        batch_id,
        operator_id: id.into(),
        status: if pending == 0 {
            BatchStatus::Finished
        } else {
            BatchStatus::Open
        },
        total_count: total,
        pending_count: pending,
        counts: BatchCounts {
            pending,
            skipped,
            skip_reasons: reasons,
            ..Default::default()
        },
        submitted_at: now,
        last_activity_at: now,
        finished_at: (pending == 0).then_some(now),
    };
    if pending == 0 {
        rows.clear();
    }
    Submitted { batch, rows }
}

fn invalid(field: &'static str, position: Option<u64>, reason: &'static str) -> Response {
    (
        StatusCode::UNPROCESSABLE_ENTITY,
        Json(json!({"error":{
            "code":"invalid_request","message":"A fixture input is invalid.",
            "items":[{"field":field,"position":position,"reason":reason}]
        }})),
    )
        .into_response()
}

/// Like the backend: an invalid wait becomes its default, with a warning.
fn patch_waits(settings: &mut Settings, body: &SettingsPatch) -> Vec<SettingWarning> {
    let mut warnings = vec![];
    for (range, sent, saved) in settings
        .wait_ranges
        .iter()
        .zip([
            (
                body.wait_puzzle_result_seconds,
                &mut settings.wait_puzzle_result_seconds,
            ),
            (
                body.wait_puzzle_image_seconds,
                &mut settings.wait_puzzle_image_seconds,
            ),
            (
                body.wait_sale_result_seconds,
                &mut settings.wait_sale_result_seconds,
            ),
            (
                body.wait_login_stock_seconds,
                &mut settings.wait_login_stock_seconds,
            ),
        ])
        .map(|(range, (sent, saved))| (range, sent, saved))
    {
        let Some(sent) = sent else { continue };
        let allowed = range.default_seconds..=range.maximum_seconds;
        *saved = Some(match sent {
            Some(seconds) if allowed.contains(&seconds) => seconds,
            _ => {
                warnings.push(SettingWarning {
                    field: range.field.clone(),
                    reason: if sent.is_some() {
                        "out_of_range"
                    } else {
                        "not_a_number"
                    }
                    .into(),
                    used_seconds: range.default_seconds,
                });
                range.default_seconds
            }
        });
    }
    warnings
}

fn settings_response(settings: &Settings) -> Response {
    (
        [(header::ETAG, format!("\"{}\"", settings.version))],
        Json(settings),
    )
        .into_response()
}

pub(super) async fn settings(State(state): State<Fixture>) -> Response {
    settings_response(&state.store.lock().unwrap().settings)
}

pub(super) async fn patch_settings(
    State(state): State<Fixture>,
    headers: HeaderMap,
    body: Result<Json<SettingsPatch>, JsonRejection>,
) -> Response {
    let Ok(Json(body)) = body else {
        return invalid("mask_nik", None, "invalid_format");
    };
    let mut store = state.store.lock().unwrap();
    let settings = &mut store.settings;
    if headers
        .get(header::IF_MATCH)
        .and_then(|value| value.to_str().ok())
        != Some(&format!("\"{}\"", settings.version))
    {
        return fixture_error(
            StatusCode::PRECONDITION_FAILED,
            "settings_version_conflict",
            "The settings changed meantime.",
        )
        .into_response();
    }
    if body
        .url_application
        .as_ref()
        .is_some_and(|url| reqwest::Url::parse(url).is_err())
    {
        return invalid("url_application", None, "not_a_url");
    }
    if settings.wait_sale_result_seconds.is_none()
        && [
            body.wait_puzzle_result_seconds,
            body.wait_puzzle_image_seconds,
            body.wait_sale_result_seconds,
            body.wait_login_stock_seconds,
        ]
        .iter()
        .any(Option::is_some)
    {
        return fixture_error(
            StatusCode::CONFLICT,
            "wait_settings_not_installed",
            "The database has no wait time settings yet.",
        )
        .into_response();
    }
    let warnings = patch_waits(settings, &body);
    if let Some(url) = body.url_application {
        settings.url_application = url;
    }
    macro_rules! apply {
        ($($field:ident),+) => { $(if let Some(value) = body.$field { settings.$field = value; })+ };
    }
    apply!(
        headless,
        mask_nik,
        max_concurrent_accounts,
        customer_update_min_interval_seconds,
        customer_update_jitter_seconds,
        max_batch_size,
        batch_retention_days,
        max_attempts,
        database_queue_enabled
    );
    let turned_off = body.database_queue_enabled == Some(false);
    settings.version += 1;
    let response = settings_response(&Settings {
        warnings,
        ..settings.clone()
    });
    if turned_off {
        // Like the backend: queued database runs are cancelled with
        // `database_queue_disabled` when the queue is switched off.
        for run in store.queue.rows.values_mut() {
            if run.status == RunStatus::Queued && matches!(run.source, RunSource::DatabaseQueue) {
                run.status = RunStatus::Cancelled;
                run.status_reason = Some("database_queue_disabled".into());
                run.ended_at = Some(state.now);
            }
        }
    }
    response
}
