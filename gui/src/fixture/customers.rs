use super::*;
use chrono::NaiveDate;

#[derive(Deserialize)]
pub(super) struct QueueFilter {
    limit: usize,
    first_processing_day: bool,
}

#[derive(Deserialize)]
pub(super) struct DailyFilter {
    day: NaiveDate,
    limit: usize,
    offset: usize,
}

const TOTAL: usize = 125;
const ELIGIBLE: usize = 96;

fn check(state: &Fixture, id: &str, limit: usize, max: usize) -> Result<usize, ErrorResponse> {
    let row = find_operator(state, id).ok_or_else(not_found)?;
    if !(1..=max).contains(&limit) {
        return Err(fixture_error(
            StatusCode::UNPROCESSABLE_ENTITY,
            "request_invalid",
            "Invalid limit.",
        ));
    }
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
    Ok(if matches!(state.scenario, Scenario::CustomerEmpty) {
        0
    } else {
        TOTAL
    })
}

fn customer(state: &Fixture, index: usize) -> serde_json::Value {
    let masked = state.store.lock().unwrap().settings.mask_nik;
    #[cfg(test)]
    let masked = masked && !matches!(state.scenario, Scenario::CustomerRawDespiteMask);
    json!({
        "nik": if masked { format!("999999****{index:06}") } else { format!("9999999900{index:06}") },
        "name": format!("Synthetic customer {index}"),
        "updated_at": "2026-12-01T17:01:00Z",
        "status_description": if index < ELIGIBLE { "Ready" } else { "Hold" },
        "status_code": if index < ELIGIBLE { 1 } else { 0 },
        "last_transaction_at": null,
        "quota": if index < ELIGIBLE { 1 } else { 0 },
    })
}

pub(super) async fn queue_preview(
    State(state): State<Fixture>,
    Path(id): Path<String>,
    Query(filter): Query<QueueFilter>,
) -> Result<Json<serde_json::Value>, ErrorResponse> {
    let total = check(&state, &id, filter.limit, 100)?;
    let rows: Vec<_> = (0..total.min(filter.limit))
        .map(|index| {
            let mut row = customer(&state, index);
            row["position"] = if index < ELIGIBLE {
                json!(index + 1)
            } else {
                json!(null)
            };
            row["reason"] = json!(if index >= ELIGIBLE {
                "Quota reached"
            } else if filter.first_processing_day {
                "First processing day"
            } else {
                "New customer"
            });
            row
        })
        .collect();
    #[cfg(test)]
    let rows = {
        let mut rows = rows;
        if matches!(state.scenario, Scenario::CustomerInterleaved) && rows.len() > ELIGIBLE {
            rows[1..=ELIGIBLE].rotate_right(1);
        }
        rows
    };
    Ok(Json(json!({
        "business_day": crate::model::wib(state.now).date_naive(),
        "first_processing_day": filter.first_processing_day,
        "eligible_count": total.min(ELIGIBLE),
        "total_count": total,
        "rows": rows,
    })))
}

pub(super) async fn daily(
    State(state): State<Fixture>,
    Path(id): Path<String>,
    Query(filter): Query<DailyFilter>,
) -> Result<Json<serde_json::Value>, ErrorResponse> {
    let total = check(&state, &id, filter.limit, 500)?;
    let total = if filter.day == crate::model::wib(state.now).date_naive() {
        total
    } else {
        0
    };
    let rows: Vec<_> = (filter.offset..total.min(filter.offset.saturating_add(filter.limit)))
        .map(|index| customer(&state, index))
        .collect();
    Ok(Json(
        json!({ "day": filter.day, "limit": filter.limit, "offset": filter.offset, "total": total, "rows": rows }),
    ))
}
