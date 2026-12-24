use super::*;
use axum::{
    body::{Body, Bytes},
    http::HeaderMap,
};
use serde_json::Value;
use zeroize::Zeroizing;

#[derive(Default)]
pub(super) struct Ledger {
    pub rows: std::collections::BTreeMap<Uuid, Run>,
    keys: HashMap<String, Confirmed>,
    lost: bool,
}

struct Confirmed {
    operator: Option<String>,
    bytes: Zeroizing<Vec<u8>>,
    ids: Vec<Uuid>,
}

pub(super) async fn all(
    State(state): State<Fixture>,
    headers: HeaderMap,
    bytes: Bytes,
) -> Response {
    queue(&state, None, headers, bytes)
}

pub(super) async fn one(
    State(state): State<Fixture>,
    Path(id): Path<String>,
    headers: HeaderMap,
    bytes: Bytes,
) -> Response {
    queue(&state, Some(id), headers, bytes)
}

fn queue(state: &Fixture, operator: Option<String>, headers: HeaderMap, bytes: Bytes) -> Response {
    let Some(key) = headers
        .get("Idempotency-Key")
        .and_then(|value| value.to_str().ok())
        .filter(|value| (8..=128).contains(&value.len()))
    else {
        return fixture_error(
            StatusCode::UNPROCESSABLE_ENTITY,
            "invalid_key",
            "Invalid key",
        )
        .into_response();
    };
    let Ok(body) = serde_json::from_slice::<Value>(&bytes) else {
        return fixture_error(
            StatusCode::UNPROCESSABLE_ENTITY,
            "invalid_body",
            "Invalid body",
        )
        .into_response();
    };
    let batches = super::visible_batches(state);
    let mut store = state.store.lock().unwrap();
    let db = store.settings.database_queue_enabled;
    let ledger = &mut store.queue;
    let single = operator.is_some();
    let by_batch = body["batch_ids"].is_object();
    let mode = if db && !by_batch {
        "database_queue"
    } else {
        "input"
    };

    let response = |status, rows: Vec<&Run>, skipped: Vec<Value>| {
        if single {
            (status, Json(json!(rows[0]))).into_response()
        } else {
            (
                status,
                Json(json!({"mode": mode, "runs": rows, "skipped": skipped})),
            )
                .into_response()
        }
    };
    if let Some(previous) = ledger.keys.get(key) {
        if previous.operator != operator || previous.bytes.as_slice() != bytes.as_ref() {
            return fixture_error(
                StatusCode::CONFLICT,
                "idempotency_key_reused",
                "Different request",
            )
            .into_response();
        }
        return response(
            StatusCode::OK,
            previous.ids.iter().map(|id| &ledger.rows[id]).collect(),
            vec![],
        );
    }

    let mut skipped = Vec::new();
    let ids: Vec<String> = match operator.as_ref() {
        Some(id) => vec![id.clone()],
        None if body["operator_ids"].is_array() => body["operator_ids"]
            .as_array()
            .unwrap()
            .iter()
            .filter_map(Value::as_str)
            .map(str::to_owned)
            .collect(),
        None if body["batch_ids"].is_object() => body["batch_ids"]
            .as_object()
            .unwrap()
            .keys()
            .cloned()
            .collect(),
        None => {
            skipped.push(json!({"operator_id":"operator_07","reason":"operator_inactive"}));
            vec!["operator_01".into(), "operator_02".into()]
        }
    };
    // Like the API: a named batch must be an open one of that operator, or nothing is queued.
    let named = |operator: &str| -> Option<Uuid> {
        let value = if single {
            &body["batch_id"]
        } else {
            &body["batch_ids"][operator]
        };
        serde_json::from_value(value.clone()).ok()
    };
    if ids.iter().any(|id| {
        named(id).is_some_and(|batch| {
            !batches
                .iter()
                .any(|row| row.batch_id == batch && row.operator_id == *id && row.pending_count > 0)
        })
    }) {
        return fixture_error(
            StatusCode::CONFLICT,
            "batch_not_found",
            "This operator has no batch with this ID.",
        )
        .into_response();
    }
    if ids.is_empty() {
        return fixture_error(
            StatusCode::UNPROCESSABLE_ENTITY,
            "invalid_ids",
            "Invalid operators",
        )
        .into_response();
    }
    let ids: Vec<_> = ids
        .into_iter()
        .map(|operator| {
            let mut run = example_run(state.now, 2);
            let id = Uuid::new_v4();
            run.run_id = id;
            run.batch_id = named(&operator);
            run.operator_id = operator;
            run.source = if (single && body["source"] == "database_queue")
                || (!single && mode == "database_queue")
            {
                RunSource::DatabaseQueue
            } else {
                RunSource::Batch
            };
            run.max_items = body["max_items"].as_u64();
            ledger.rows.insert(id, run);
            id
        })
        .collect();
    ledger.keys.insert(
        key.into(),
        Confirmed {
            operator,
            bytes: Zeroizing::new(bytes.to_vec()),
            ids: ids.clone(),
        },
    );
    #[cfg(test)]
    if matches!(state.scenario, Scenario::RunServerError) && !ledger.lost {
        ledger.lost = true;
        return fixture_error(
            StatusCode::BAD_GATEWAY,
            "fixture_gateway",
            "Synthetic gateway failure",
        )
        .into_response();
    }
    if matches!(state.scenario, Scenario::LostRunReply) && !ledger.lost {
        ledger.lost = true;
        return Response::builder()
            .status(StatusCode::ACCEPTED)
            .body(Body::from_stream(futures_util::stream::once(async {
                Err::<Bytes, _>(std::io::Error::other("synthetic lost response"))
            })))
            .unwrap();
    }
    response(
        StatusCode::ACCEPTED,
        ids.iter().map(|id| &ledger.rows[id]).collect(),
        skipped,
    )
}

pub(super) async fn cancel(
    State(state): State<Fixture>,
    Path(id): Path<Uuid>,
) -> Result<Json<Run>, ErrorResponse> {
    let mut run = fixture_run(&state, id).ok_or_else(not_found)?;
    let conflict =
        run.status != RunStatus::Queued || matches!(state.scenario, Scenario::RunClaimRace);
    if run.status == RunStatus::Queued {
        run.status = if conflict {
            RunStatus::Running
        } else {
            RunStatus::Cancelled
        };
        state
            .store
            .lock()
            .unwrap()
            .queue
            .rows
            .insert(id, run.clone());
    }
    if conflict {
        return Err(fixture_error(
            StatusCode::CONFLICT,
            "run_not_queued",
            "Run was claimed",
        ));
    }
    Ok(Json(run))
}
