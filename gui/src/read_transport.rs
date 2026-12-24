//! Translate protected API reads into display state at the transport boundary.
use crate::{
    client::{Api, Error},
    controller::{Poll, valid_operator_id},
    model::{Counts, Problem},
    read::{self, Data, PAGE_LIMIT, PAGE_SIZE, Query},
    runs::summary,
    transport::{problem, status},
    wire,
};
use serde::Deserialize;
use uuid::Uuid;

/// Open Rekap holds for the needing-action status. The status is advisory: a transient
/// failure learns nothing, and an answer of "off" or a missing route ends the asking.
pub async fn holds(api: &Api, token: &str) -> Option<crate::hold::status::Reading> {
    crate::hold::status::reading(api.get(token, &["v1", "rekap-holds"], &[]).await)
}

pub async fn read(api: &Api, poll: &Poll) -> Result<Data, Problem> {
    let token = poll.token.as_str();
    Ok(match &poll.query {
        Query::Dashboard => unreachable!("handled by dashboard polling"),
        Query::Customers(query) => {
            Data::Customers(crate::customer::transport::read(api, poll, query).await?)
        }
        Query::Search(query) => Data::Search(Box::new(
            crate::search::transport::read(api, token, query).await?,
        )),
        Query::Dedupe(query) => Data::Dedupe(Box::new(
            crate::dedupe::transport::read(api, token, query).await?,
        )),
        Query::Recovery(query) => Data::Recovery(Box::new(
            crate::recovery::transport::read(api, token, query.clone()).await?,
        )),
        Query::StandaloneRuns(query) => Data::StandaloneRuns(Box::new(
            crate::standalone_runs::transport::read(api, token, query).await?,
        )),
        Query::Setup => Data::Setup(crate::setup::transport::read(api, token).await?),
        Query::Settings | Query::SettingsWithHistory(_) => {
            let limit = match &poll.query {
                Query::SettingsWithHistory(limit) => Some(*limit),
                _ => None,
            };
            let (settings, history) = tokio::try_join!(
                api.settings(token),
                crate::write_transport::settings_history(api, token, limit)
            )
            .map_err(problem)?;
            let (settings, etag) = settings;
            Data::Settings(settings_view(settings, etag, history))
        }
        Query::Intake(target) => {
            let (settings, operators) =
                tokio::try_join!(api.settings(token), api.operators(token)).map_err(problem)?;
            let (settings, _) = settings;
            let active_operators = operators
                .into_iter()
                .filter(|row| row.active)
                .map(operator)
                .collect::<Vec<_>>();
            let mut open_batches = Vec::new();
            let mut partial = false;
            if let Some(id) = target
                .as_ref()
                .filter(|id| active_operators.iter().any(|row| &row.id == *id))
            {
                let rows: Vec<wire::Batch> = api
                    .get(
                        token,
                        &["v1", "batches"],
                        &[("operator_id", id), ("status", "open"), ("limit", "1000")],
                    )
                    .await
                    .map_err(problem)?;
                partial = rows.len() >= 1000;
                open_batches = rows.into_iter().map(batch).collect();
            }
            Data::Intake(read::Intake {
                limit: settings.max_batch_size as usize,
                active_operators,
                target: target.clone(),
                open_batches,
                partial,
            })
        }
        Query::Operators => Data::Operators(
            api.operators(token)
                .await
                .map_err(problem)?
                .into_iter()
                .map(operator)
                .collect(),
        ),
        Query::Operator(id) => {
            if !valid_operator_id(id) {
                return Err(Problem::NotFound);
            }
            Data::Operator(operator(api.operator(token, id).await.map_err(problem)?))
        }
        Query::Batches { status, offset } => {
            let limit = PAGE_LIMIT.to_string();
            let offset = offset.to_string();
            let mut query = vec![("limit", limit.as_str()), ("offset", offset.as_str())];
            if !status.is_empty() {
                query.push(("status", *status));
            }
            let rows: Vec<wire::Batch> = api
                .get(token, &["v1", "batches"], &query)
                .await
                .map_err(problem)?;
            Data::Batches(rows.into_iter().map(batch).collect())
        }
        Query::Batch {
            id,
            state,
            reason,
            offset,
        } => {
            let limit = PAGE_LIMIT.to_string();
            let offset = offset.to_string();
            let path_id = id.to_string();
            let mut query = vec![("limit", limit.as_str()), ("offset", offset.as_str())];
            if !state.is_empty() {
                query.push(("state", *state));
            }
            if !reason.is_empty() {
                query.push(("skip_reason", *reason));
            }
            let path = ["v1", "batches", &path_id, "items"];
            let (info, rows) = tokio::try_join!(
                api.batch(token, *id),
                api.get::<Vec<wire::BatchItem>>(token, &path, &query),
            )
            .map_err(problem)?;
            // The settings come after the rows: masking that was turned on in between counts.
            let allowed = if poll.numbers {
                let (settings, _) = api.settings(token).await.map_err(problem)?;
                (!settings.mask_nik).then_some(settings.version)
            } else {
                None
            };
            let mut values = Vec::new();
            Data::Batch(read::BatchDetail {
                batch: batch(info),
                items: rows
                    .into_iter()
                    .map(|item| {
                        let number = item.customer_number.map(zeroize::Zeroizing::new);
                        let customer = read::masked(number.as_deref().map(String::as_str));
                        if allowed.is_some() {
                            values.push(number);
                        }
                        read::BatchItem {
                            position: item.position,
                            customer,
                            state: match item.state {
                                wire::BatchItemState::Pending => "Pending",
                                wire::BatchItemState::InRun => "In run",
                                wire::BatchItemState::Done => "Done",
                                wire::BatchItemState::Skipped => "Skipped",
                                wire::BatchItemState::Held => "Held",
                            },
                            reason: item
                                .skip_reason
                                .as_deref()
                                .map(|reason| read::label(read::SKIP_REASONS, reason)),
                        }
                    })
                    .collect(),
                numbers: allowed.map(|settings_version| read::ItemNumbers {
                    settings_version,
                    values,
                }),
            })
        }
        Query::Runs {
            status,
            operator,
            offset,
        } => {
            let limit = PAGE_LIMIT.to_string();
            let offset = offset.to_string();
            let mut query = vec![("limit", limit.as_str()), ("offset", offset.as_str())];
            if !status.is_empty() {
                query.push(("status", *status));
            }
            if !operator.is_empty() {
                query.push(("operator_id", operator));
            }
            let rows: Vec<wire::Run> = api
                .get(token, &["v1", "runs"], &query)
                .await
                .map_err(problem)?;
            Data::Runs(rows.into_iter().map(run).collect())
        }
        Query::SubmittedRuns(ids) => {
            use futures_util::{StreamExt, TryStreamExt, stream};
            let rows = stream::iter(ids.iter().map(|id| api.run(token, *id)))
                .buffered(8)
                .try_collect::<Vec<_>>()
                .await
                .map_err(problem)?;
            Data::Runs(rows.into_iter().map(run).collect())
        }
        Query::Run { id, .. } | Query::RevealReport(id) => {
            Data::Run(Box::new(run_detail(api, poll, *id).await?))
        }
    })
}

pub fn settings_view(
    settings: wire::Settings,
    etag: String,
    history: Vec<wire::SettingsChange>,
) -> read::Settings {
    read::Settings {
        etag,
        waits: waits(&settings),
        replaced: settings
            .warnings
            .iter()
            .filter_map(|warning| {
                Some((
                    read::WaitTime::from_field(&warning.field)?,
                    warning.used_seconds,
                ))
            })
            .collect(),
        version: settings.version,
        shop_url: safe_shop_url(&settings.url_application),
        headless: settings.headless,
        mask_nik: settings.mask_nik,
        pacing: settings.customer_update_min_interval_seconds,
        jitter: settings.customer_update_jitter_seconds,
        concurrency: settings.max_concurrent_accounts,
        database_queue: settings.database_queue_enabled,
        max_batch_size: settings.max_batch_size as usize,
        retention_days: settings.batch_retention_days,
        max_attempts: settings.max_attempts,
        history: history
            .into_iter()
            .map(|row| read::History {
                version: row.version,
                at: row.changed_at,
                fields: row
                    .changes
                    .keys()
                    .map(|field| setting_label(field))
                    .collect(),
            })
            .collect(),
    }
}

fn waits(settings: &wire::Settings) -> read::Waits {
    if settings.wait_ranges.is_empty() {
        return read::Waits::Unknown;
    }
    let known: Vec<_> = settings
        .wait_ranges
        .iter()
        .filter_map(|range| {
            let time = read::WaitTime::from_field(&range.field)?;
            let seconds = match time {
                read::WaitTime::PuzzleResult => settings.wait_puzzle_result_seconds,
                read::WaitTime::PuzzlePicture => settings.wait_puzzle_image_seconds,
                read::WaitTime::SaleResult => settings.wait_sale_result_seconds,
                read::WaitTime::LoginStock => settings.wait_login_stock_seconds,
            };
            Some(read::Wait {
                time,
                seconds: seconds?,
                default: range.default_seconds,
                slow: [range.slow_from_seconds, range.slow_to_seconds],
                longest: range.maximum_seconds,
            })
        })
        .collect();
    if known.is_empty() {
        read::Waits::NotInstalled
    } else {
        read::Waits::Known(known)
    }
}

fn safe_shop_url(raw: &str) -> String {
    let Ok(mut url) = reqwest::Url::parse(raw) else {
        return "Unavailable".into();
    };
    if !matches!(url.scheme(), "http" | "https") {
        return "Unavailable".into();
    }
    let _ = url.set_password(None);
    let _ = url.set_username("");
    url.set_query(None);
    url.set_fragment(None);
    url.into()
}

fn setting_label(field: &str) -> &'static str {
    match field {
        "headless" => "Headless",
        "mask_nik" => "Customer-number masking",
        "customer_update_min_interval_seconds" => "Pacing interval",
        "customer_update_jitter_seconds" => "Pacing jitter",
        "max_concurrent_accounts" => "Concurrency",
        "url_application" => "Shop URL",
        "database_queue_enabled" => "Database queue",
        "max_batch_size" => "Batch size",
        "batch_retention_days" => "Batch retention",
        "max_attempts" => "Attempts",
        _ => read::WaitTime::from_field(field).map_or("Other setting", read::WaitTime::label),
    }
}

/// The settings, the active operators, and the selected one when it is still active, else
/// the first.
pub(crate) async fn active_operators(
    api: &Api,
    token: &str,
    selected: Option<&str>,
) -> Result<(wire::Settings, Vec<read::Operator>, Option<String>), Error> {
    let ((settings, _), operators) = tokio::try_join!(api.settings(token), api.operators(token))?;
    let operators: Vec<_> = operators
        .into_iter()
        .filter(|row| row.active && valid_operator_id(&row.operator_id))
        .map(operator)
        .collect();
    let chosen = operators
        .iter()
        .find(|row| Some(row.id.as_str()) == selected)
        .or(operators.first())
        .map(|row| row.id.clone());
    Ok((settings, operators, chosen))
}

pub(crate) fn operator(value: wire::Operator) -> read::Operator {
    read::Operator {
        id: value.operator_id,
        name: value.display_name,
        table: value.legacy_table,
        active: value.active,
        has_credentials: value.has_credentials,
    }
}

pub(crate) fn batch(value: wire::Batch) -> read::Batch {
    read::Batch {
        id: value.batch_id,
        operator: value.operator_id,
        status: match value.status {
            wire::BatchStatus::Open => "Open",
            wire::BatchStatus::Finished => "Finished",
            wire::BatchStatus::Expired => "Expired",
        },
        total: value.total_count,
        pending: value.pending_count,
        done: value.counts.done,
        in_run: value.counts.in_run,
        skipped: value.counts.skipped,
        reasons: value
            .counts
            .skip_reasons
            .into_iter()
            .map(|(key, count)| (read::label(read::SKIP_REASONS, &key), count))
            .collect(),
    }
}

fn run(value: wire::Run) -> read::Run {
    let review = value.counts.as_ref().and_then(|counts| {
        let review = counts.get("review")?;
        if review.get("recovery_path")?.as_str()? != "/v1/recovery" {
            return None;
        }
        let stop_cause = match review.get("stop_cause")?.as_str()? {
            "queue_completed" => "Reached the end of the queue",
            "consecutive_holds_limit" => "Two consecutive holds",
            "total_holds_limit" => "Three holds in this run",
            "stopped_by_owner" => "Stopped by owner",
            "shop_signed_out" => "Shop signed out",
            "shop_page_closed" => "Shop page closed",
            "shop_page_crashed" => "Shop page crashed",
            "shop_browser_disconnected" => "Shop browser disconnected",
            "shop_error_page" => "Shop error page",
            "shop_throttled" => "Shop throttled requests",
            "shop_health_unavailable" => "Shop session health unavailable",
            "dashboard_unusable" => "Dashboard recovery failed",
            "out_of_stock" => "Out of stock",
            "hold_persistence_failed" => "Could not defer the hold",
            "unconfirmed_result" => "Sale result unconfirmed",
            "run_interrupted" => "Run interrupted",
            "waiting_for_settlement" => "Your decision in Recovery",
            "waiting_for_delivery" => "TaskBot to record known sales. You have nothing to do.",
            "waiting_for_journal_check" => {
                "Your check of its sale journal. TaskBot cannot verify the file, so it writes nothing to it."
            }
            _ => "Stop cause unavailable",
        };
        Some(read::RunReview {
            hold_count: review.get("hold_count").and_then(serde_json::Value::as_u64),
            stop_cause,
            report_reference: value.report_run_id.clone(),
        })
    });
    read::Run {
        id: value.run_id,
        operator: value.operator_id,
        status: status(value.status),
        stopped_by_owner: value.status_reason.as_deref() == Some("stopped_by_owner"),
        review,
        submitted: value.submitted_at,
        started: value.started_at,
        ended: value.ended_at,
        settings_version: value.settings_version,
        execution: match value.execution_status.as_deref() {
            Some("completed") => "Completed",
            Some("failed") => "Failed",
            Some("not_started") => "Not started",
            Some(_) => "Unknown",
            None => "—",
        },
        persistence: match value.persistence_status.as_deref() {
            Some("successful") => "Successful",
            Some("failed") => "Failed",
            Some(_) => "Unknown",
            None => "—",
        },
        diagnosis: value.diagnosis,
        settlement: value.rekap_settlement,
    }
}

#[cfg(test)]
mod review_tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn run_review_maps_known_and_unknown_causes_and_requires_recovery_path() {
        let input: wire::Run = serde_json::from_value(json!({
            "run_id": Uuid::nil(), "operator_id": "operator_01", "source": "batch",
            "batch_id": null, "max_items": null, "first_processing_day": false,
            "status": "needs_review", "status_reason": null, "settings_version": null,
            "report_run_id": null, "execution_status": null, "persistence_status": null,
            "counts": null, "submitted_at": "2026-12-01T10:00:00Z",
            "started_at": null, "ended_at": null
        }))
        .unwrap();
        for (cause, expected) in [
            ("dashboard_unusable", "Dashboard recovery failed"),
            ("waiting_for_settlement", "Your decision in Recovery"),
            (
                "waiting_for_delivery",
                "TaskBot to record known sales. You have nothing to do.",
            ),
            (
                "waiting_for_journal_check",
                "Your check of its sale journal. TaskBot cannot verify the file, so it writes nothing to it.",
            ),
            ("future_cause", "Stop cause unavailable"),
        ] {
            let mut value = input.clone();
            value.counts = Some(
                [(
                    "review".into(),
                    json!({
                        "hold_count": 3, "stop_cause": cause, "recovery_path": "/v1/recovery"
                    }),
                )]
                .into(),
            );
            let review = run(value).review.unwrap();
            assert_eq!(review.stop_cause, expected);
            assert_eq!(review.hold_count, Some(3));
        }
        let mut value = input;
        value.counts = Some(
            [(
                "review".into(),
                json!({
                    "hold_count": 1, "stop_cause": "dashboard_unusable"
                }),
            )]
            .into(),
        );
        assert!(run(value).review.is_none());
    }
}

async fn run_detail(api: &Api, poll: &Poll, id: Uuid) -> Result<read::RunDetail, Problem> {
    let token = poll.token.as_str();
    let query = &poll.query;
    let cached = poll.finished_totals.get(&id).copied();
    let item = api.run(token, id).await.map_err(problem)?;
    let linked = item.report_run_id.is_some();
    let mut totals_final = false;
    let report = if !linked {
        read::Report::Unlinked
    } else if let Some(counts) = cached {
        totals_final = true;
        read::Report::Totals(counts)
    } else {
        match api.totals(token, id).await {
            Ok(totals) => {
                totals_final = totals.finished
                    && item.ended_at.is_some()
                    && totals
                        .operators
                        .iter()
                        .any(|row| row.operator_id == item.operator_id && row.results_found);
                read::Report::Totals(Counts {
                    completed: totals.completed,
                    skipped: totals.skipped,
                    failed: totals.failed,
                })
            }
            Err(Error::Http { status, body })
                if status.as_u16() == 404 && body.code == "report_missing" =>
            {
                read::Report::Missing
            }
            Err(Error::Http { status, body })
                if status.as_u16() == 409 && body.code == "report_unreadable" =>
            {
                read::Report::Unreadable
            }
            Err(Error::Http { status, .. }) if matches!(status.as_u16(), 404 | 409) => {
                read::Report::Pending
            }
            Err(error) => return Err(problem(error)),
        }
    };
    let mut report_hint = None;
    let mut numbers_version = None;
    let items = if matches!(
        query,
        Query::Run {
            load_report: true,
            ..
        } | Query::RevealReport(_)
    ) {
        if matches!(report, read::Report::Totals(_)) {
            let response = api
                .get::<Vec<ReportRow>>(token, &["v1", "runs", &id.to_string(), "items"], &[])
                .await;
            Some(match response {
                Ok(rows) => {
                    let mut reveal = false;
                    if !rows.iter().any(ReportRow::has_number) {
                        report_hint = Some("The report contains no full NIKs.");
                    } else {
                        match api.settings(token).await {
                            Ok((settings, _)) if settings.mask_nik => {
                                report_hint =
                                    Some("Customer-number masking is enabled in Settings.")
                            }
                            Ok((settings, _)) => {
                                reveal = poll.numbers || matches!(query, Query::RevealReport(_));
                                numbers_version = reveal.then_some(settings.version);
                            }
                            Err(error) => {
                                if matches!(problem(error), Problem::Unauthorized) {
                                    return Err(Problem::Unauthorized);
                                }
                                report_hint =
                                    Some("Masking could not be checked. Reload report rows.");
                            }
                        }
                    }
                    read::ReportItems::Rows(
                        rows.into_iter().map(|row| row.display(reveal)).collect(),
                    )
                }
                Err(Error::Http { status, .. }) if matches!(status.as_u16(), 404 | 409) => {
                    read::ReportItems::Unavailable
                }
                Err(error) => return Err(problem(error)),
            })
        } else {
            Some(read::ReportItems::Unavailable)
        }
    } else {
        None
    };
    let summary = fetch_summary(api, token, &item, &poll.summary).await?;
    Ok(read::RunDetail {
        run: run(item),
        report,
        totals_final,
        items,
        numbers_version,
        report_hint,
        summary,
    })
}

async fn fetch_summary(
    api: &Api,
    token: &str,
    run: &wire::Run,
    request: &summary::Request,
) -> Result<summary::Update, Problem> {
    if run.status == wire::RunStatus::Queued {
        return Ok(summary::Update::default());
    }
    let terminal = run.status != wire::RunStatus::Running;
    let id = run.run_id.to_string();
    let snapshot = async {
        if !request.read_snapshot {
            return Ok(None);
        }
        let response = api
            .conditional_get::<summary::Snapshot>(
                token,
                &["v1", "runs", &id, "summary"],
                &[],
                request.etag.as_deref(),
            )
            .await;
        summary_response(response.map(|value| value.map(|(value, tag)| (Box::new(value), tag))))
            .map(Some)
    };
    let page = async {
        let Some((selection, etag)) = &request.page else {
            return Ok(None);
        };
        let offset = selection.offset.to_string();
        let limit = PAGE_SIZE.to_string();
        let response = api
            .conditional_get::<summary::WirePage>(
                token,
                &["v1", "runs", &id, "summary", "customers"],
                &[
                    ("group", &selection.group),
                    ("offset", &offset),
                    ("limit", &limit),
                ],
                etag.as_deref(),
            )
            .await;
        let response = response.and_then(|page| {
            page.map(|(page, etag)| {
                if page.run_id == run.run_id
                    && page.group == selection.group
                    && page.offset == selection.offset
                {
                    Ok((summary::Page::from_wire(page), etag))
                } else {
                    Err(Error::Protocol)
                }
            })
            .transpose()
        });
        summary_response(response).map(Some)
    };
    let (snapshot, page) = tokio::try_join!(snapshot, page)?;
    Ok(summary::Update {
        snapshot,
        page,
        terminal,
    })
}

fn summary_response<T>(
    result: Result<Option<(T, String)>, Error>,
) -> Result<summary::Response<T>, Problem> {
    Ok(match result {
        Ok(Some((value, etag))) => summary::Response::Updated(value, etag),
        Ok(None) => summary::Response::Unchanged,
        Err(error) if error.unauthorized() => return Err(Problem::Unauthorized),
        Err(Error::Http { status, body })
            if status.as_u16() == 409 && body.code == "run_summary_not_ready" =>
        {
            summary::Response::NotReady
        }
        Err(Error::Http { status, body })
            if status.as_u16() == 409 && body.code == "run_summary_too_large" =>
        {
            summary::Response::Unavailable
        }
        Err(_) => summary::Response::Failed,
    })
}

// Serde skips names and raw errors rather than allocating them as strings.
#[derive(Deserialize)]
struct ReportRow {
    #[serde(default, deserialize_with = "report_number")]
    nik: Option<zeroize::Zeroizing<String>>,
    status: Option<String>,
    duration_seconds: Option<f64>,
}

fn report_number<'de, D: serde::Deserializer<'de>>(
    deserializer: D,
) -> Result<Option<zeroize::Zeroizing<String>>, D::Error> {
    Ok(Option::<String>::deserialize(deserializer)?.map(zeroize::Zeroizing::new))
}

impl ReportRow {
    fn has_number(&self) -> bool {
        self.nik
            .as_ref()
            .is_some_and(|n| n.len() == 16 && n.bytes().all(|b| b.is_ascii_digit()))
    }
    fn display(self, reveal: bool) -> read::ReportItem {
        let status = match self.status.as_deref() {
            Some("success" | "successful") => "Successful",
            Some("completed") => "Completed",
            Some("skipped") => "Skipped",
            Some("failed" | "error") => "Failed",
            Some("cancelled") => "Cancelled",
            Some(_) => "Unknown",
            None => "—",
        };
        read::ReportItem {
            kind: crate::number_visibility::kind(self.nik.as_deref().map_or("", String::as_str)),
            customer: read::masked(self.nik.as_deref().map(String::as_str)),
            revealed: if reveal && self.has_number() {
                self.nik
            } else {
                None
            },
            status,
            duration: self.duration_seconds,
        }
    }
}

// ---- API docs availability (P2, G03) ----

/// The backend serves Swagger UI at `/v1/docs` and the contract at `/v1/openapi.json` when
/// `TASKBOT_API_DOCS` is on. Both carry only the contract, so the probe sends no bearer token
/// and the desktop opens them in the system browser without one.
pub mod docs {
    /// Which backend documentation page an action opens.
    #[derive(Clone, Copy, Debug, PartialEq, Eq)]
    pub enum DocsPage {
        Swagger,
        Schema,
    }

    impl DocsPage {
        fn path(self) -> &'static str {
            match self {
                Self::Swagger => "/v1/docs",
                Self::Schema => "/v1/openapi.json",
            }
        }
    }

    /// What the docs probe learned about the configured backend.
    #[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
    pub enum DocsAvailability {
        #[default]
        Checking,
        Available,
        Disabled,
        Unavailable,
    }

    impl DocsAvailability {
        pub fn enabled(self) -> bool {
            matches!(self, Self::Available)
        }
    }

    /// The exact URL for a docs page: the literal loopback origin plus a fixed path, nothing else.
    pub fn docs_url(origin: &str, page: DocsPage) -> Option<String> {
        let origin = crate::client::Origin::parse(origin).ok()?;
        Some(format!("{}{}", origin.canonical(), page.path()))
    }

    /// Ask the backend whether it serves the docs page. No token, no query, no redirects.
    pub async fn probe_docs(origin: &str) -> DocsAvailability {
        let Some(url) = docs_url(origin, DocsPage::Swagger) else {
            return DocsAvailability::Unavailable;
        };
        let Ok(url) = reqwest::Url::parse(&url) else {
            return DocsAvailability::Unavailable;
        };
        let Some(port) = url.port_or_known_default() else {
            return DocsAvailability::Unavailable;
        };
        let Ok(http) = reqwest::Client::builder()
            .no_proxy()
            .redirect(reqwest::redirect::Policy::none())
            .retry(reqwest::retry::never())
            .connect_timeout(std::time::Duration::from_secs(2))
            .timeout(std::time::Duration::from_secs(4))
            .resolve_to_addrs(
                "localhost",
                &[
                    std::net::SocketAddr::from((std::net::Ipv4Addr::LOCALHOST, port)),
                    std::net::SocketAddr::from((std::net::Ipv6Addr::LOCALHOST, port)),
                ],
            )
            .build()
        else {
            return DocsAvailability::Unavailable;
        };
        match http.get(url).send().await.map(|reply| reply.status()) {
            Ok(reqwest::StatusCode::OK) => DocsAvailability::Available,
            Ok(reqwest::StatusCode::NOT_FOUND) => DocsAvailability::Disabled,
            _ => DocsAvailability::Unavailable,
        }
    }

    /// One docs probe running on its own thread, so it works before the token is entered.
    pub struct DocsProbe {
        origin: String,
        reply: std::sync::mpsc::Receiver<DocsAvailability>,
    }

    impl DocsProbe {
        pub fn start(origin: String, repaint: impl Fn() + Send + 'static) -> Self {
            let (sender, reply) = std::sync::mpsc::channel();
            let target = origin.clone();
            let failed = sender.clone();
            let spawned = std::thread::Builder::new()
                .name("taskbot-docs-probe".into())
                .spawn(move || {
                    let state = tokio::runtime::Builder::new_current_thread()
                        .enable_all()
                        .build()
                        .map_or(DocsAvailability::Unavailable, |runtime| {
                            runtime.block_on(probe_docs(&target))
                        });
                    let _ = sender.send(state);
                    repaint();
                });
            if spawned.is_err() {
                let _ = failed.send(DocsAvailability::Unavailable);
            }
            Self { origin, reply }
        }

        pub fn origin(&self) -> &str {
            &self.origin
        }

        /// The probe result once it has arrived; `None` while it is still running.
        pub fn poll(&self) -> Option<DocsAvailability> {
            self.reply.try_recv().ok()
        }
    }
}
