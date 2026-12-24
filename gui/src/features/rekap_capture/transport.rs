//! The two routes of the Rekap capture, and the runs that the owner has to know about.

use std::sync::Arc;

use uuid::Uuid;
use zeroize::Zeroizing;

use super::{Job, Kind, Outcome, Request, Response, folder, reason};
use crate::{
    client::{Api, Error},
    model::Problem,
    owner_action::{self, Confirmation},
    session_export::{
        Failure,
        transport::{failed, look},
    },
};

pub type Task = crate::task::Task<Box<Response>>;

pub fn spawn(
    api: Api,
    token: Arc<Zeroizing<String>>,
    request: Request,
    repaint: impl Fn() + Send + 'static,
) -> Task {
    Task::spawn(
        "taskbot-rekap-capture",
        request.ticket,
        repaint,
        async move { Box::new(execute(&api, token.as_str(), request).await) },
    )
}

pub async fn execute(api: &Api, token: &str, request: Request) -> Response {
    let outcome = match request.kind {
        Kind::Probe => Outcome::Probed(probe(api, token).await),
        Kind::Look(operator) => Outcome::Looked(look(api, token, &operator).await),
        Kind::Send(confirmation) => Outcome::Sent(send(api, token, confirmation).await),
        Kind::Job(id) => {
            let answer = job(api, token, id).await;
            Outcome::Job(answer.and_then(|job| {
                if job.job_id == id {
                    Ok(job)
                } else {
                    Err(Failure::Problem(Problem::Response))
                }
            }))
        }
    };
    Response {
        ticket: request.ticket,
        outcome,
    }
}

/// A folder name of another form is no answer: the GUI would show and open it.
fn named(job: &Job) -> bool {
    let name = job.capture_name.as_deref();
    name.is_none_or(folder::valid)
}

async fn job(api: &Api, token: &str, id: Uuid) -> Result<Job, Failure> {
    let id = id.to_string();
    let answer: Result<Job, Error> = api
        .get(token, &["v1", "rekap-captures", "jobs", &id], &[])
        .await;
    let job = answer.map_err(|error| failed(error, reason))?;
    if named(&job) {
        Ok(job)
    } else {
        Err(Failure::Problem(Problem::Response))
    }
}

/// No job has the nil ID, so the refusal tells whether the queue is there at all.
async fn probe(api: &Api, token: &str) -> Result<(), Failure> {
    match job(api, token, Uuid::nil()).await {
        Err(Failure::Gone(_)) => Ok(()),
        Err(failure) => Err(failure),
        Ok(_) => Err(Failure::Problem(Problem::Response)),
    }
}

async fn send(
    api: &Api,
    token: &str,
    confirmation: Confirmation,
) -> Result<Job, owner_action::Failure> {
    let operator = &confirmation.operator;
    let path = &["v1", "operators", operator, "rekap-captures"];
    let job: Job = api
        .confirmed_post(token, path, confirmation.key, &confirmation)
        .await
        .map_err(owner_action::transport::failure)?;
    let same = job.operator_id == *operator
        && Some(job.day) == confirmation.day
        && job.search == confirmation.search.is_some();
    if same && named(&job) {
        Ok(job)
    } else {
        Err(owner_action::Failure::Problem(Problem::Response))
    }
}
