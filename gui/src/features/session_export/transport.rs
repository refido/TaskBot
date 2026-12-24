//! The four routes of the session export, and the runs that the owner has to know about.

use std::sync::Arc;

use serde::Deserialize;
use uuid::Uuid;
use zeroize::Zeroizing;

use super::{Export, Failure, Job, Kind, Outcome, Request, Response, Runs, folder, reason};
use crate::{
    client::{Api, Error},
    model::Problem,
    owner_action::{self, Confirmation},
    transport::problem,
    wire::Run,
};

pub type Task = crate::task::Task<Box<Response>>;

pub fn spawn(
    api: Api,
    token: Arc<Zeroizing<String>>,
    request: Request,
    repaint: impl Fn() + Send + 'static,
) -> Task {
    Task::spawn(
        "taskbot-session-export",
        request.ticket,
        repaint,
        async move { Box::new(execute(&api, token.as_str(), request).await) },
    )
}

fn failure(error: Error) -> Failure {
    failed(error, reason)
}

/// What an error of the API means. The feature says its codes in its own words.
pub fn failed(error: Error, reason: fn(&str) -> &'static str) -> Failure {
    if let Error::Http { status, body } = &error {
        match (status.as_u16(), body.code.as_str()) {
            (404, "not_found") => return Failure::Off,
            (503, "maintenance_unavailable") => return Failure::NotInstalled,
            (404, code) => return Failure::Gone(reason(code)),
            (409 | 422, code) | (503, code @ "session_exports_unavailable") => {
                return Failure::Refused(reason(code));
            }
            _ => {}
        }
    }
    Failure::Problem(problem(error))
}

pub async fn execute(api: &Api, token: &str, request: Request) -> Response {
    let outcome = match request.kind {
        Kind::Probe => Outcome::Probed(probe(api, token).await),
        Kind::List => Outcome::Listed(list(api, token).await),
        Kind::Look(operator) => Outcome::Looked(look(api, token, &operator).await),
        Kind::Send(confirmation) => Outcome::Sent(send(api, token, &confirmation).await),
        Kind::Job(id) => {
            let answer = job(api, token, id).await.map_err(failure);
            Outcome::Job(answer.and_then(|job| {
                if job.job_id == id {
                    Ok(job)
                } else {
                    Err(Failure::Problem(Problem::Response))
                }
            }))
        }
        Kind::Delete(name) => {
            let path = &["v1", "session-exports", &name];
            Outcome::Deleted(api.delete(token, path).await.map_err(failure))
        }
    };
    Response {
        ticket: request.ticket,
        outcome,
    }
}

async fn job(api: &Api, token: &str, id: Uuid) -> Result<Job, Error> {
    let id = id.to_string();
    api.get(token, &["v1", "session-exports", "jobs", &id], &[])
        .await
}

/// No job has the nil ID, so the refusal tells whether the queue is there at all.
async fn probe(api: &Api, token: &str) -> Result<(), Failure> {
    match job(api, token, Uuid::nil()).await.map_err(failure) {
        Err(Failure::Gone(_)) => Ok(()),
        Err(failure) => Err(failure),
        Ok(_) => Err(Failure::Problem(Problem::Response)),
    }
}

async fn list(api: &Api, token: &str) -> Result<Vec<Export>, Failure> {
    #[derive(Deserialize)]
    struct Answer {
        exports: Vec<Export>,
    }
    let answer: Answer = api
        .get(token, &["v1", "session-exports"], &[])
        .await
        .map_err(failure)?;
    let known = |export: &Export| {
        folder::parts(&export.export_name)
            .is_some_and(|(operator, _)| operator == export.operator_id)
    };
    if answer.exports.iter().all(known) {
        Ok(answer.exports)
    } else {
        Err(Failure::Problem(Problem::Response))
    }
}

pub async fn look(api: &Api, token: &str, operator: &str) -> Result<Runs, Failure> {
    // A 404 here is not about the export routes.
    let read = |error| match failure(error) {
        Failure::Off | Failure::Gone(_) => Failure::Problem(Problem::NotFound),
        other => other,
    };
    let runs = async |query: &[(&str, &str)]| -> Result<Vec<Run>, Failure> {
        api.get(token, &["v1", "runs"], query).await.map_err(read)
    };
    let own = ("operator_id", operator);
    let one = ("limit", "1");
    let running = runs(&[("status", "running"), own, one]).await?;
    let queued = runs(&[("status", "queued"), own, one]).await?;
    let anybody = runs(&[("status", "running"), one]).await?;
    Ok(Runs {
        running: !running.is_empty(),
        queued: !queued.is_empty(),
        others: running.is_empty() && !anybody.is_empty(),
    })
}

async fn send(
    api: &Api,
    token: &str,
    confirmation: &Confirmation,
) -> Result<Job, owner_action::Failure> {
    let operator = &confirmation.operator;
    let path = &["v1", "operators", operator, "session-exports"];
    let job: Job = api
        .confirmed_post(token, path, confirmation.key, confirmation)
        .await
        .map_err(owner_action::transport::failure)?;
    if job.operator_id == *operator {
        Ok(job)
    } else {
        Err(owner_action::Failure::Problem(Problem::Response))
    }
}
