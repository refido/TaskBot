//! The routes that open and close a challenge, and what their errors mean. The action's own
//! request gets the same errors, so its screen uses `failure` too.

use std::{sync::Arc, time::Duration};

use chrono::NaiveDate;
use zeroize::Zeroizing;

use super::{Challenge, Failure, Kind, Request, Response, reason};
use crate::{
    client::{Api, Error},
    model::Problem,
    transport::problem,
};

pub type Task = crate::task::Task<Response>;

/// The API's own period. No lock is longer.
const LOCK: Duration = Duration::from_secs(15 * 60);

pub fn spawn(
    api: Api,
    token: Arc<Zeroizing<String>>,
    request: Request,
    repaint: impl Fn() + Send + 'static,
) -> Task {
    Task::spawn(
        "taskbot-owner-action",
        request.ticket,
        repaint,
        async move { execute(&api, token.as_str(), request).await },
    )
}

pub fn failure(error: Error) -> Failure {
    if let Error::Http { status, body } = &error {
        match (status.as_u16(), body.code.as_str()) {
            (404, "not_found") => return Failure::Off,
            (503, "owner_actions_unavailable") => return Failure::NotInstalled,
            (429, "owner_actions_locked") => {
                return Failure::Locked(body.retry_after.map_or(LOCK, |left| left.min(LOCK)));
            }
            (503, code @ ("maintenance_unavailable" | "rekap_search_unavailable"))
            | (403 | 404 | 409 | 422, code) => {
                return Failure::Refused(reason(code));
            }
            _ => {}
        }
    }
    Failure::Problem(problem(error))
}

pub async fn execute(api: &Api, token: &str, request: Request) -> Response {
    match request.kind {
        Kind::Challenge {
            work,
            operator,
            day,
        } => {
            let answer = api.owner_challenge(token, work, &operator, day).await;
            Response::Challenge(answer.map_err(failure).and_then(|challenge| {
                if names(&challenge, &operator, day) {
                    Ok(challenge)
                } else {
                    Err(Failure::Problem(Problem::Response))
                }
            }))
        }
        Kind::Close {
            work,
            challenge,
            key,
        } => {
            let answer = api.owner_close(token, work, challenge, key).await;
            Response::Closed(answer.map_err(failure))
        }
    }
}

/// The owner must never type a text about another operator or day than the dialog shows.
fn names(challenge: &Challenge, operator: &str, day: Option<NaiveDate>) -> bool {
    let day = day.map(|day| day.to_string());
    let mut words = challenge.confirmation_text.split(' ').skip(1);
    words.next() == Some(operator) && words.next() == day.as_deref() && words.next().is_none()
}
