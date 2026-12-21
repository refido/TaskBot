use super::*;
use axum::http::Uri;
use serde_json::Value;

fn unavailable() -> ErrorResponse {
    fixture_error(
        StatusCode::SERVICE_UNAVAILABLE,
        "preview_unavailable",
        "Fixture preview unavailable.",
    )
}

pub(super) async fn customers(
    State(state): State<Fixture>,
    uri: Uri,
    Json(body): Json<Value>,
) -> Result<Response, ErrorResponse> {
    if uri.query().is_some() {
        return Err(fixture_error(
            StatusCode::BAD_REQUEST,
            "unexpected_query",
            "Search uses only the request body.",
        ));
    }
    if matches!(state.scenario, Scenario::PreviewUnavailable) {
        return Err(unavailable());
    }
    let offset = body["offset"].as_u64().unwrap_or(0);
    let limit = body["limit"].as_u64().unwrap_or(100);
    #[cfg(test)]
    if matches!(state.scenario, Scenario::SearchExactFilters)
        && body
            != json!({
                "operator_ids": ["operator_02"], "area": "outside", "statuses": ["Stock",""],
                "exclude_statuses": ["Closed",""], "status_codes": [409,422],
                "quota_min": 1, "quota_max": 5, "max_quota_min": 2, "max_quota_max": 7,
                "updated_from": "2026-12-01", "updated_to": "2026-12-03",
                "sort": "max_quota_asc", "limit": 100, "offset": offset,
                "customer_numbers": ["9999000000000001","9999000000000002"]
            })
    {
        return Err(fixture_error(
            StatusCode::BAD_REQUEST,
            "unexpected_filters",
            "The submitted filters differed.",
        ));
    }
    #[cfg(test)]
    if matches!(state.scenario, Scenario::SearchInvalidField) {
        return Ok((StatusCode::UNPROCESSABLE_ENTITY, Json(json!({
            "error": {"code":"validation_error","message":"Check input.",
                "items":[{"position": 0,"field":"quota_min","reason":"Fixture validation error"}]}
        }))).into_response());
    }
    let mask = state.store.lock().unwrap().settings.mask_nik;
    let raw = synthetic_number(1);
    #[cfg(test)]
    let mask = mask && !matches!(state.scenario, Scenario::CustomerRawDespiteMask);
    #[cfg(test)]
    let mask = mask || matches!(state.scenario, Scenario::SearchMaskedDespiteSetting);
    let nik = if mask {
        format!("{}****{}", &raw[..6], &raw[10..])
    } else {
        raw
    };
    let row = json!({
        "source_table": "OPERATOR_2", "nik": nik, "name": "Synthetic customer",
        "updated_at": state.now, "status_description": "Fixture stock", "status_code": 409,
        "last_transaction_at": null, "quota": 3
    });
    #[cfg(test)]
    let offset = if matches!(state.scenario, Scenario::SearchWrongOffset) {
        0
    } else {
        offset
    };
    Ok(Json(json!({"limit":limit,"offset":offset,"total":101,"rows":[row]})).into_response())
}

pub(super) async fn counts(State(state): State<Fixture>) -> Result<Json<Value>, ErrorResponse> {
    if matches!(state.scenario, Scenario::PreviewUnavailable) {
        return Err(unavailable());
    }
    Ok(Json(
        json!({"totals":{"OPERATOR_1":5,"OPERATOR_2":7}, "groups":[{
            "source_table":"OPERATOR_2","operator":"Fixture","conflict":false,
            "status_code":409,"status_description":"Fixture stock","count":7
        }]}),
    ))
}
