//! The five DB2 preview routes over the loopback API. Reads can take seconds, so each
//! request gets its own 15-second timeout.

use std::{
    sync::{Arc, mpsc},
    time::Duration,
};

use chrono::NaiveDate;
use reqwest::Method;
use serde::Deserialize;
use serde_json::{Map, Value};
use uuid::Uuid;
use zeroize::Zeroizing;

use super::{
    Area, DayResult, Failure, Kind, ManualResult, Opened, Outcome, Outside, PAGE_SIZE, Page,
    PageResult, Params, Request, Response,
};
use crate::{
    client::{Api, Error},
    customer::transport::from_wire,
    model::Problem,
    read_transport::operator,
    transport::problem,
    wire::QueuePreviewRow,
};

const TIMEOUT: Duration = Duration::from_secs(15);

#[derive(Deserialize)]
struct WirePage {
    business_day: NaiveDate,
    area: Area,
    first_processing_day: bool,
    eligible_count: usize,
    review_count: usize,
    total_count: usize,
    outside_gate: Option<String>,
    outside_target_reached: Option<bool>,
    limit: usize,
    offset: usize,
    order_token: String,
    rows: Vec<QueuePreviewRow>,
}

fn failure(error: Error) -> Failure {
    if let Error::Http { status, body } = &error {
        match (status.as_u16(), body.code.as_str()) {
            (404, "not_found") => return Failure::SwitchOff,
            (503, "preview_timeout") => return Failure::TimedOut,
            (409, "comparison_open") => return Failure::ComparisonOpen,
            (409, "wib_day_changed") => return Failure::WibDayChanged,
            (404, "comparison_not_found") => return Failure::ComparisonGone,
            (422, code) if code != "unsupported_operator_table" => return Failure::Invalid,
            _ => {}
        }
    }
    Failure::Problem(problem(error))
}

fn body(params: Option<&Params>, outside: Option<&Outside>, extra: &[(&str, &str)]) -> Value {
    let mut map = Map::new();
    if let Some(params) = params {
        map.insert("area".into(), params.area.wire().into());
        if params.first_processing_day {
            map.insert("first_processing_day".into(), true.into());
        }
    }
    let outside = outside.or(params.and_then(|params| params.outside.as_ref()));
    if let Some(outside) = outside {
        map.insert("inside_sales".into(), outside.inside.into());
        map.insert("outside_sales".into(), outside.outside.into());
        map.insert("outside_state".into(), outside.state.wire().into());
    }
    for (name, value) in extra {
        map.insert((*name).into(), (*value).into());
    }
    Value::Object(map)
}

pub async fn execute(api: &Api, token: &str, request: Request) -> Response {
    let ticket = request.ticket;
    let mut response = Response {
        ticket,
        operator: None,
        fresh: false,
        area: None,
        outcome: Outcome::Discarded(Ok(())),
    };
    match request.kind {
        Kind::Page {
            operator,
            params,
            offset,
            fresh,
        } => {
            response.fresh = fresh;
            response.outcome = Outcome::Page(page(api, token, operator, &params, offset).await);
        }
        Kind::Manual {
            operator,
            params,
            numbers,
        } => {
            response.operator = Some(operator.clone());
            let payload = body(
                Some(&params),
                None,
                &[("customer_numbers", numbers.as_wire())],
            );
            response.outcome = Outcome::Manual(
                api.timed_json::<ManualResult, _>(
                    Method::POST,
                    token,
                    &[
                        "v1",
                        "operators",
                        &operator,
                        "db2-preview",
                        "manual-comparison",
                    ],
                    &[],
                    Some(&payload),
                    TIMEOUT,
                )
                .await
                .map_err(failure),
            );
        }
        Kind::OpenDay { operator, params } => {
            response.operator = Some(operator.clone());
            response.area = Some(params.area);
            let payload = body(Some(&params), None, &[]);
            response.outcome = Outcome::Opened(
                api.timed_json::<Opened, _>(
                    Method::POST,
                    token,
                    &[
                        "v1",
                        "operators",
                        &operator,
                        "db2-preview",
                        "day-comparisons",
                    ],
                    &[],
                    Some(&payload),
                    TIMEOUT,
                )
                .await
                .map_err(failure),
            );
        }
        Kind::CloseDay {
            operator,
            id,
            closing,
        } => {
            response.operator = Some(operator);
            let payload = body(None, closing.as_ref(), &[]);
            response.outcome = Outcome::Closed(
                api.timed_json::<DayResult, _>(
                    Method::POST,
                    token,
                    &[
                        "v1",
                        "db2-preview",
                        "day-comparisons",
                        &id.to_string(),
                        "close",
                    ],
                    &[],
                    Some(&payload),
                    TIMEOUT,
                )
                .await
                .map_err(failure),
            );
        }
        Kind::Discard { operator, id } => {
            response.operator = Some(operator);
            response.outcome = Outcome::Discarded(discard(api, token, id).await.map_err(failure));
        }
    }
    response
}

async fn discard(api: &Api, token: &str, id: Uuid) -> Result<(), Error> {
    api.timed::<()>(
        Method::DELETE,
        token,
        &["v1", "db2-preview", "day-comparisons", &id.to_string()],
        &[],
        None,
        TIMEOUT,
    )
    .await
    .map(drop)
}

async fn page(
    api: &Api,
    token: &str,
    selected: Option<String>,
    params: &Params,
    offset: usize,
) -> Result<PageResult, Failure> {
    let ((settings, _), operators) =
        tokio::try_join!(api.settings(token), api.operators(token)).map_err(failure)?;
    let operators: Vec<_> = operators
        .into_iter()
        .filter(|row| row.active && valid_operator_id(&row.operator_id))
        .map(operator)
        .collect();
    let chosen = selected
        .filter(|id| operators.iter().any(|row| &row.id == id))
        .or_else(|| operators.first().map(|row| row.id.clone()));
    let Some(id) = chosen.clone() else {
        return Ok(PageResult {
            operators,
            operator: None,
            allows_reveal: false,
            numbers: Default::default(),
            page: None,
        });
    };
    let limit = PAGE_SIZE.to_string();
    let offset_text = offset.to_string();
    let mut query: Vec<(&str, String)> = params.fields();
    query.push(("limit", limit));
    query.push(("offset", offset_text));
    let query: Vec<(&str, &str)> = query.iter().map(|(k, v)| (*k, v.as_str())).collect();
    let data: WirePage = api
        .timed_json::<_, ()>(
            Method::GET,
            token,
            &["v1", "operators", &id, "db2-preview"],
            &query,
            None,
            TIMEOUT,
        )
        .await
        .map_err(failure)?;
    if data.area != params.area
        || data.first_processing_day != params.first_processing_day
        || data.limit != PAGE_SIZE
        || data.offset != offset
        || data.rows.len() > PAGE_SIZE
    {
        return Err(Failure::Problem(Problem::Response));
    }
    let allows_reveal = !settings.mask_nik
        && data
            .rows
            .iter()
            .any(|row| full_number(row.customer.nik.as_str()));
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
    let numbers = crate::number_visibility::Page {
        masked: settings.mask_nik,
        tally: crate::number_visibility::Tally::of(rows.iter().map(|row| row.nik.as_str())),
    };
    if !allows_reveal {
        // Keep raw data out of the model if the response and settings disagree.
        for row in &mut rows {
            zeroize::Zeroize::zeroize(&mut *row.nik);
        }
    }
    Ok(PageResult {
        operators,
        operator: chosen,
        allows_reveal,
        numbers,
        page: Some(Page {
            day: data.business_day,
            area: data.area,
            first_processing_day: data.first_processing_day,
            eligible: data.eligible_count,
            review: data.review_count,
            total: data.total_count,
            gate: data.outside_gate,
            target_reached: data.outside_target_reached,
            offset,
            token: data.order_token,
            rows,
        }),
    })
}

fn full_number(nik: &str) -> bool {
    nik.len() == 16 && nik.bytes().all(|digit| digit.is_ascii_digit())
}

fn valid_operator_id(id: &str) -> bool {
    let mut bytes = id.bytes();
    id.len() <= 64
        && bytes
            .next()
            .is_some_and(|first| first.is_ascii_alphabetic())
        && bytes.all(|byte| byte.is_ascii_alphanumeric() || matches!(byte, b'_' | b'-'))
}

/// Whether the backend has the preview route, without reading anything: `limit=0` is
/// refused before the handler runs (422), and a route that is off answers 404. Any other
/// failure says nothing (`None`).
pub async fn probe(api: &Api, token: &str) -> Option<bool> {
    let result = api
        .timed::<()>(
            Method::GET,
            token,
            &["v1", "operators", "probe", "db2-preview"],
            &[("limit", "0")],
            None,
            TIMEOUT,
        )
        .await;
    match result {
        Ok(_) => Some(true),
        Err(Error::Http { status, body }) => match (status.as_u16(), body.code.as_str()) {
            (404, "not_found") => Some(false),
            (422, _) => Some(true),
            _ => None,
        },
        Err(_) => None,
    }
}

pub enum Done {
    Probe(Option<bool>),
    Reply(Box<Response>),
}

/// One route check or one request on its own thread, outside the app's read poll. `session`
/// lets the app drop an answer that belongs to an earlier unlock.
pub struct Task {
    session: u64,
    reply: mpsc::Receiver<Done>,
}

impl Task {
    pub fn probe(
        api: Api,
        token: Arc<Zeroizing<String>>,
        session: u64,
        repaint: impl Fn() + Send + 'static,
    ) -> Self {
        Self::spawn(session, repaint, async move {
            Done::Probe(probe(&api, token.as_str()).await)
        })
    }

    pub fn run(
        api: Api,
        token: Arc<Zeroizing<String>>,
        request: Request,
        session: u64,
        repaint: impl Fn() + Send + 'static,
    ) -> Self {
        Self::spawn(session, repaint, async move {
            Done::Reply(Box::new(execute(&api, token.as_str(), request).await))
        })
    }

    fn spawn(
        session: u64,
        repaint: impl Fn() + Send + 'static,
        work: impl Future<Output = Done> + Send + 'static,
    ) -> Self {
        let (sender, reply) = mpsc::channel();
        // If the thread or its runtime cannot start, the sender drops and `poll` says so.
        let _ = std::thread::Builder::new()
            .name("taskbot-db2-preview".into())
            .spawn(move || {
                if let Ok(runtime) = tokio::runtime::Builder::new_current_thread()
                    .enable_all()
                    .build()
                {
                    let _ = sender.send(runtime.block_on(work));
                }
                drop(sender);
                repaint();
            });
        Self { session, reply }
    }

    pub fn session(&self) -> u64 {
        self.session
    }

    /// `None` while it runs; `Some(None)` when it ended without an answer.
    pub fn poll(&self) -> Option<Option<Done>> {
        match self.reply.try_recv() {
            Ok(done) => Some(Some(done)),
            Err(mpsc::TryRecvError::Empty) => None,
            Err(mpsc::TryRecvError::Disconnected) => Some(None),
        }
    }
}
