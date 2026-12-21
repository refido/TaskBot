use crate::{
    client::Api,
    controller::{Poll, valid_operator_id},
    customer::{self, PAGE_SIZE, Query, ResultPage, Rows, View},
    model::Problem,
    read_transport::operator,
    transport::problem,
    wire::{CustomerState, DailyCustomers, QueuePreview},
};

pub async fn read(api: &Api, poll: &Poll, query: &Query) -> Result<ResultPage, Problem> {
    let token = poll.token.as_str();
    let ((settings, _), operators) =
        tokio::try_join!(api.settings(token), api.operators(token)).map_err(problem)?;
    let operators: Vec<_> = operators
        .into_iter()
        .filter(|row| row.active && valid_operator_id(&row.operator_id))
        .map(operator)
        .collect();
    let operator = query
        .operator
        .as_ref()
        .filter(|id| operators.iter().any(|row| &row.id == *id))
        .cloned()
        .or_else(|| operators.first().map(|row| row.id.clone()));
    let result = match &operator {
        Some(id) => {
            let view = if query.operator.as_ref() == Some(id) {
                query.view
            } else {
                // A missing or deactivated selection defaults to the first active operator.
                match query.view {
                    View::Daily { day, .. } => View::Daily { day, offset: 0 },
                    view => view,
                }
            };
            rows(api, token, id, view).await.map(Some)
        }
        None => Ok(None),
    };
    if matches!(result, Err(Problem::Unauthorized)) {
        return Err(Problem::Unauthorized);
    }
    let allows_reveal = !settings.mask_nik
        && matches!(&result, Ok(Some(rows)) if rows.rows.iter().any(|row| row.has_full_nik()));
    let mut result = result;
    // Count the reasons first: the numbers themselves may be cleared below.
    let numbers = crate::number_visibility::Page {
        masked: settings.mask_nik,
        tally: match &result {
            Ok(Some(rows)) => {
                crate::number_visibility::Tally::of(rows.rows.iter().map(|row| row.nik.as_str()))
            }
            _ => Default::default(),
        },
    };
    if !allows_reveal && let Ok(Some(rows)) = &mut result {
        // Keep raw data out of the model if the response and settings disagree.
        for row in &mut rows.rows {
            zeroize::Zeroize::zeroize(&mut *row.nik);
        }
    }
    Ok(ResultPage {
        operators,
        operator,
        settings_version: settings.version,
        allows_reveal,
        numbers,
        result,
    })
}

async fn rows(api: &Api, token: &str, id: &str, view: View) -> Result<Rows, Problem> {
    let limit = PAGE_SIZE.to_string();
    match view {
        View::Queue {
            first_processing_day,
        } => {
            let data: QueuePreview = api
                .get(
                    token,
                    &["v1", "operators", id, "queue-preview"],
                    &[
                        ("limit", &limit),
                        (
                            "first_processing_day",
                            if first_processing_day {
                                "true"
                            } else {
                                "false"
                            },
                        ),
                    ],
                )
                .await
                .map_err(problem)?;
            if data.first_processing_day != first_processing_day {
                return Err(Problem::Response);
            }
            let mut rows: Vec<_> = data
                .rows
                .into_iter()
                .map(|item| {
                    let mut row = from_wire(item.customer);
                    row.position = item.position;
                    row.reason = Some(item.reason);
                    row
                })
                .collect();
            // Preserve DB2 priority order among eligible rows and server order among held rows.
            rows.sort_by_key(|row| row.position.is_none());
            Ok(Rows {
                day: data.business_day,
                total: data.total_count,
                eligible: Some(data.eligible_count),
                rows,
            })
        }
        View::Daily { day, offset } => {
            let data: DailyCustomers = api
                .get(
                    token,
                    &["v1", "operators", id, "daily"],
                    &[
                        ("day", &day.to_string()),
                        ("limit", &limit),
                        ("offset", &offset.to_string()),
                    ],
                )
                .await
                .map_err(problem)?;
            if data.day != day || data.limit != PAGE_SIZE || data.offset != offset {
                return Err(Problem::Response);
            }
            Ok(Rows {
                day: data.day,
                total: data.total,
                eligible: None,
                rows: data.rows.into_iter().map(from_wire).collect(),
            })
        }
    }
}

pub(crate) fn from_wire(row: CustomerState) -> customer::Row {
    customer::Row {
        nik: row.nik,
        name: row.name,
        updated_at: row.updated_at,
        status_description: row.status_description,
        status_code: row.status_code,
        last_transaction_at: row.last_transaction_at,
        quota: row.quota,
        position: None,
        reason: None,
    }
}
