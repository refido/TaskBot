//! The four maintenance routes, and the two reads behind the review of a report.

use std::sync::Arc;

use uuid::Uuid;
use zeroize::Zeroizing;

use super::{Failure, Job, Kind, Outcome, Provenance, Request, Response, Status, Target, reason};
use crate::{
    client::{Api, Error},
    model::Problem,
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
    Task::spawn("taskbot-maintenance", request.ticket, repaint, async move {
        Box::new(execute(&api, token.as_str(), request).await)
    })
}

fn failure(error: Error) -> Failure {
    if let Error::Http { status, body } = &error {
        match (status.as_u16(), body.code.as_str()) {
            (404, "not_found") => return Failure::Off,
            (503, "maintenance_unavailable") => return Failure::NotInstalled,
            (404 | 409 | 422, code) => return Failure::Refused(reason(code)),
            _ => {}
        }
    }
    Failure::Problem(problem(error))
}

pub async fn execute(api: &Api, token: &str, request: Request) -> Response {
    let outcome = match request.kind {
        Kind::Probe => Outcome::Probed(probe(api, token).await),
        Kind::Describe(run) => Outcome::Described(describe(api, token, run).await),
        Kind::Submit { target, key } => {
            let run = match target {
                Target::Tables => String::new(),
                Target::Report(run) => run.to_string(),
            };
            let path: &[&str] = match target {
                Target::Tables => &["v1", "database", "init"],
                Target::Report(_) => &["v1", "runs", &run, "sync-report"],
            };
            let answer = api.maintenance_post(token, path, Some(key)).await;
            Outcome::Job(expect(answer, |job| job.target() == Some(target)))
        }
        Kind::Job(id) => {
            let answer = api.maintenance_job(token, id).await;
            Outcome::Job(expect(answer, |job| job.job_id == id))
        }
        Kind::Cancel(id) => {
            let path = &["v1", "maintenance", "jobs", &id.to_string(), "cancel"];
            let answer = api.maintenance_post(token, path, None).await;
            Outcome::Job(expect(answer, |job| {
                job.job_id == id && job.status == Status::Cancelled
            }))
        }
    };
    Response {
        ticket: request.ticket,
        outcome,
    }
}

fn expect(answer: Result<Job, Error>, right: impl FnOnce(&Job) -> bool) -> Result<Job, Failure> {
    let job = answer.map_err(failure)?;
    if job.target().is_some() && right(&job) {
        Ok(job)
    } else {
        Err(Failure::Problem(Problem::Response))
    }
}

/// No job has the nil ID, so the refusal tells whether the queue is there at all.
async fn probe(api: &Api, token: &str) -> Result<(), Failure> {
    match api.maintenance_job(token, Uuid::nil()).await {
        Err(Error::Http { status, body })
            if status.as_u16() == 404 && body.code == "maintenance_job_not_found" =>
        {
            Ok(())
        }
        Err(error) => Err(failure(error)),
        Ok(_) => Err(Failure::Problem(Problem::Response)),
    }
}

async fn describe(api: &Api, token: &str, id: Uuid) -> Result<Provenance, Failure> {
    // A plain 404 here is about the run or the operator, not about the maintenance routes.
    let read = |error| match failure(error) {
        Failure::Off => Failure::Problem(Problem::NotFound),
        other => other,
    };
    let run: Run = api
        .get(token, &["v1", "runs", &id.to_string()], &[])
        .await
        .map_err(read)?;
    let Some(report) = run.report_run_id.filter(|_| run.run_id == id) else {
        return Err(Failure::Refused(reason("run_has_no_report")));
    };
    let operator = api.operator(token, &run.operator_id).await.map_err(read)?;
    Ok(Provenance {
        run: id,
        report,
        operator: run.operator_id,
        table: operator.legacy_table,
    })
}
