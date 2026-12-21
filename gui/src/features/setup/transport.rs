//! Read the setup facts from three existing routes. No new API call.
//!
//! `GET /v1/settings`, `GET /v1/operators` and `GET /v1/batches?limit=1` are the
//! same reads the Settings, Operators and Batches screens make. Only counts and
//! booleans leave this function.
use crate::{
    client::Api,
    model::Problem,
    setup::{Facts, shop_url_set},
    transport::problem,
    wire,
};

pub async fn read(api: &Api, token: &str) -> Result<Facts, Problem> {
    let (settings, operators, batches) = tokio::try_join!(
        api.settings(token),
        api.operators(token),
        api.get::<Vec<wire::Batch>>(token, &["v1", "batches"], &[("limit", "1")]),
    )
    .map_err(problem)?;
    let (settings, _etag) = settings;
    let active = operators.iter().filter(|row| row.active);
    Ok(Facts {
        shop_url_set: shop_url_set(&settings.url_application),
        settings_version: settings.version,
        database_queue: settings.database_queue_enabled,
        active_operators: active.clone().count(),
        inactive_operators: operators.iter().filter(|row| !row.active).count(),
        active_without_credentials: active.filter(|row| !row.has_credentials).count(),
        any_batch: !batches.is_empty(),
    })
}
