//! The two review routes over the loopback API: read one page, and return one customer.

use std::{sync::Arc, time::Duration};

use chrono::{DateTime, NaiveDate, Utc};
use reqwest::Method;
use serde::Deserialize;
use serde_json::json;
use uuid::Uuid;
use zeroize::Zeroizing;

use super::{
    Entry, Failure, Kind, Outcome, PAGE_SIZE, Page, PageResult, Recording, Request, Response,
};
use crate::{
    client::{Api, Error},
    customer::transport::from_wire,
    model::Problem,
    number_visibility,
    read_transport::active_operators,
    transport::problem,
    wire::CustomerState,
};

/// The read has a 5-second limit on the backend.
const TIMEOUT: Duration = Duration::from_secs(10);

pub type Task = crate::task::Task<Box<Response>>;

pub fn spawn(
    api: Api,
    token: Arc<Zeroizing<String>>,
    request: Request,
    session: u64,
    repaint: impl Fn() + Send + 'static,
) -> Task {
    Task::spawn("taskbot-owner-review", session, repaint, async move {
        Box::new(execute(&api, token.as_str(), request).await)
    })
}

#[derive(Deserialize)]
struct WireRow {
    #[serde(flatten)]
    customer: CustomerState,
    review_id: Uuid,
    fingerprint: String,
    first_month: NaiveDate,
    last_month: NaiveDate,
    month_count: usize,
}

#[derive(Deserialize)]
struct WirePage {
    business_day: NaiveDate,
    recording: Recording,
    recording_since: Option<DateTime<Utc>>,
    first_review_day: Option<NaiveDate>,
    limit: usize,
    offset: usize,
    total: usize,
    rows: Vec<WireRow>,
}

#[derive(Deserialize)]
struct WireReturn {
    review_id: Uuid,
    counts_again_from: NaiveDate,
}

fn failure(error: Error) -> Failure {
    if let Error::Http { status, body } = &error {
        match (status.as_u16(), body.code.as_str()) {
            (404, "not_found") => return Failure::NoRoute,
            (404, "review_not_found") => return Failure::Gone,
            (412, _) => return Failure::Stale,
            (503, "month_history_unavailable") => return Failure::NoHistory,
            _ => {}
        }
    }
    Failure::Problem(problem(error))
}

pub async fn execute(api: &Api, token: &str, request: Request) -> Response {
    let outcome = match request.kind {
        Kind::Page { operator, offset } => Outcome::Page(page(api, token, operator, offset).await),
        Kind::Return {
            operator,
            review_id,
            fingerprint,
        } => Outcome::Returned(give_back(api, token, &operator, review_id, &fingerprint).await),
    };
    Response {
        ticket: request.ticket,
        outcome,
    }
}

async fn give_back(
    api: &Api,
    token: &str,
    operator: &str,
    review_id: Uuid,
    fingerprint: &str,
) -> Result<NaiveDate, Failure> {
    let answer: WireReturn = api
        .reviewed_post(
            token,
            &[
                "v1",
                "operators",
                operator,
                "anomalies",
                &review_id.to_string(),
                "return",
            ],
            json!({"decision": "return_to_queue", "source": "gui"}),
            None,
            fingerprint,
        )
        .await
        .map_err(failure)?;
    if answer.review_id == review_id {
        Ok(answer.counts_again_from)
    } else {
        Err(Failure::Problem(Problem::Response))
    }
}

async fn page(
    api: &Api,
    token: &str,
    selected: Option<String>,
    offset: usize,
) -> Result<PageResult, Failure> {
    let (settings, operators, operator) = active_operators(api, token, selected.as_deref())
        .await
        .map_err(failure)?;
    let Some(id) = &operator else {
        return Ok(PageResult {
            operators,
            operator,
            settings_version: settings.version,
            allows_reveal: false,
            numbers: Default::default(),
            page: None,
        });
    };
    let data: WirePage = api
        .timed_json::<_, ()>(
            Method::GET,
            token,
            &["v1", "operators", id, "anomalies"],
            &[
                ("limit", &PAGE_SIZE.to_string()),
                ("offset", &offset.to_string()),
            ],
            None,
            TIMEOUT,
        )
        .await
        .map_err(failure)?;
    if data.limit != PAGE_SIZE || data.offset != offset || data.rows.len() > PAGE_SIZE {
        return Err(Failure::Problem(Problem::Response));
    }
    let mut rows: Vec<_> = data
        .rows
        .into_iter()
        .map(|row| Entry {
            customer: from_wire(row.customer),
            review_id: row.review_id,
            fingerprint: row.fingerprint,
            first_month: row.first_month,
            last_month: row.last_month,
            month_count: row.month_count,
        })
        .collect();
    let numbers = number_visibility::Page {
        masked: settings.mask_nik,
        tally: number_visibility::Tally::of(rows.iter().map(|row| row.customer.nik.as_str())),
    };
    let allows_reveal = !settings.mask_nik && rows.iter().any(|row| row.customer.has_full_nik());
    if !allows_reveal {
        // Keep raw data out of the model if the response and settings disagree.
        for row in &mut rows {
            zeroize::Zeroize::zeroize(&mut *row.customer.nik);
        }
    }
    Ok(PageResult {
        operators,
        operator,
        settings_version: settings.version,
        allows_reveal,
        numbers,
        page: Some(Page {
            day: data.business_day,
            recording: data.recording,
            since: data.recording_since,
            first_review_day: data.first_review_day,
            total: data.total,
            offset,
            rows,
        }),
    })
}
