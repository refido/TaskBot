use crate::{
    client::{Api, Error},
    controller::valid_operator_id,
    model::Problem,
    search::{Issues, Query, Records, Reply, Row},
    transport::problem,
};

pub async fn read(api: &Api, token: &str, query: &Query) -> Result<Reply, Problem> {
    Ok(match query {
        Query::Operators => {
            let operators = api.operators(token).await.map_err(problem)?;
            Reply::Operators(
                operators
                    .into_iter()
                    .filter(|row| {
                        row.active
                            && valid_operator_id(&row.operator_id)
                            && matches!(row.legacy_table.as_str(), "OPERATOR_1" | "OPERATOR_2")
                    })
                    .map(|row| (row.operator_id, row.legacy_table))
                    .collect(),
            )
        }
        Query::Rows(filters, numbers) => {
            let data = match api.search_customers(token, filters, numbers).await {
                Ok(page) => page,
                Err(Error::Http { status, body }) if status.as_u16() == 422 => {
                    let mut problems = Issues::new();
                    for item in body.items {
                        if let Some(field) = item.field.as_deref().and_then(field_name) {
                            problems.insert(field, "Check this search filter.");
                        }
                    }
                    if problems.is_empty() {
                        problems.insert("form", "Check the search filters.");
                    }
                    return Ok(Reply::Invalid(problems));
                }
                Err(error) => return Err(problem(error)),
            };
            if data.limit != filters.limit
                || data.offset != filters.offset
                || data.rows.len() > data.limit
            {
                return Err(Problem::Response);
            }
            let (settings, _) = api.settings(token).await.map_err(problem)?;
            let mut page = Records {
                rows: data
                    .rows
                    .into_iter()
                    .map(|row| Row {
                        source_table: row.source_table,
                        customer: crate::customer::transport::from_wire(row.customer),
                    })
                    .collect(),
                offset: data.offset,
                total: data.total,
                settings_version: settings.version,
                allows_reveal: false,
                masked: settings.mask_nik,
            };
            if settings.mask_nik {
                page.clear_numbers();
            } else {
                page.allows_reveal = page.rows.iter().any(|row| row.customer.has_full_nik());
            }
            Reply::Rows(page)
        }
        Query::Counts => Reply::Counts(
            api.get(token, &["v1", "customers", "status-counts"], &[])
                .await
                .map_err(problem)?,
        ),
        Query::Reveal(version) => {
            let (settings, _) = api.settings(token).await.map_err(problem)?;
            Reply::Reveal(!settings.mask_nik && settings.version == *version)
        }
    })
}

fn field_name(value: &str) -> Option<&'static str> {
    [
        "operator_ids",
        "area",
        "statuses",
        "exclude_statuses",
        "status_codes",
        "quota_min",
        "quota_max",
        "max_quota_min",
        "max_quota_max",
        "updated_from",
        "updated_to",
        "customer_numbers",
        "sort",
    ]
    .into_iter()
    .find(|field| value.split(['.', '[']).any(|part| part == *field))
}
