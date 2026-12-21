use std::collections::HashSet;

use serde_json::json;
use uuid::Uuid;

use crate::{
    client::{Api, Error},
    dedupe::{self, Issue, Job, JobStatus, Plan, Preview, Query, Reply},
    model::Problem,
    transport::problem,
};

const PREVIEW: &[&str] = &["v1", "deduplication", "preview"];
const PLANS: &[&str] = &["v1", "deduplication", "plans"];

fn issue(error: Error) -> Result<Reply, Problem> {
    match error {
        Error::Http { body, .. } if body.code == "dedupe_unavailable" => {
            Ok(Reply::Blocked(Issue::NotInstalled))
        }
        Error::Http { body, .. } if body.code == "preview_changed" => {
            Ok(Reply::Blocked(Issue::Stale))
        }
        Error::Http { status, body } if matches!(status.as_u16(), 404 | 409 | 422) => {
            Ok(Reply::Blocked(Issue::Refused(dedupe::reason(&body.code))))
        }
        other => Err(problem(other)),
    }
}

async fn check(api: &Api, token: &str) -> Result<Reply, Problem> {
    // A nil UUID cannot be a generated job ID. This read distinguishes an
    // installed ledger from a missing migration without submitting a plan.
    let missing = Uuid::nil().to_string();
    match api
        .get::<Job>(token, &["v1", "deduplication", "jobs", &missing], &[])
        .await
    {
        Err(Error::Http { status, body })
            if status.as_u16() == 404 && body.code == "dedupe_job_not_found" =>
        {
            Ok(Reply::Checked)
        }
        Err(Error::Http { status, .. }) if status.as_u16() == 404 => {
            Ok(Reply::Blocked(Issue::NotInstalled))
        }
        Err(error) => issue(error),
        Ok(_) => Err(Problem::Response),
    }
}

fn fingerprint(value: &str) -> bool {
    value.len() == 64
        && value
            .bytes()
            .all(|byte| byte.is_ascii_digit() || (b'a'..=b'f').contains(&byte))
}

pub async fn read(api: &Api, token: &str, query: &Query) -> Result<Reply, Problem> {
    match query {
        Query::Preview { offset, snapshot } => {
            if let blocked @ Reply::Blocked(_) = check(api, token).await? {
                return Ok(blocked);
            }
            let limit_param = dedupe::PAGE_SIZE.to_string();
            let offset_param = offset.to_string();
            let mut query = vec![
                ("limit", limit_param.as_str()),
                ("offset", offset_param.as_str()),
            ];
            if let Some(snapshot) = snapshot {
                query.push(("snapshot_id", snapshot));
            }
            let mut page: Preview = match api.get(token, PREVIEW, &query).await {
                Ok(page) => page,
                Err(error) => return issue(error),
            };
            let mut seen = HashSet::new();
            if page.offset != *offset
                || page.limit != dedupe::PAGE_SIZE
                || page.rows.len() != page.total.saturating_sub(*offset).min(page.limit)
                || !fingerprint(&page.snapshot_id)
                || snapshot
                    .as_ref()
                    .is_some_and(|value| *value != page.snapshot_id)
                || !page
                    .rows
                    .iter()
                    .all(|pair| fingerprint(&pair.pair_id) && seen.insert(&pair.pair_id))
            {
                return Err(Problem::Response);
            }
            let (settings, _) = api.settings(token).await.map_err(problem)?;
            if settings.mask_nik {
                page.clear_numbers();
            } else if page.rows.iter().any(|row| row.has_full_number()) {
                page.reveal_version = Some(settings.version);
            }
            Ok(Reply::Preview(page))
        }
        Query::Check => check(api, token).await,
        Query::Reveal(version) => {
            let (settings, _) = api.settings(token).await.map_err(problem)?;
            Ok(Reply::Reveal(
                !settings.mask_nik && settings.version == *version,
            ))
        }
        Query::Plan {
            snapshot,
            approvals,
            key,
        } => {
            let body = json!({"snapshot_id":snapshot,"selections":approvals});
            let plan: Result<Plan, Error> =
                api.dedupe_post(token, PLANS, Some(body), Some(*key)).await;
            match plan {
                Ok(plan)
                    if plan.selected_count == approvals.len()
                        && !plan.plan_id.is_nil()
                        && plan.expires_at > plan.created_at
                        && plan.expires_at - plan.created_at <= chrono::TimeDelta::minutes(10) =>
                {
                    Ok(Reply::Plan(plan))
                }
                Ok(_) => Err(Problem::Response),
                Err(error) => issue(error),
            }
        }
        Query::Confirm { plan_id, key } | Query::Recover { plan_id, key } => {
            let plan = plan_id.to_string();
            let path = &["v1", "deduplication", "plans", &plan, "confirm"];
            let body = json!({"owner_confirmed":true,"no_cli_active":true});
            let result = api.dedupe_post(token, path, Some(body), Some(*key)).await;
            if let Err(Error::Http { status, body }) = &result
                && matches!(status.as_u16(), 404 | 409)
                && matches!(
                    body.code.as_str(),
                    "dedupe_plan_expired"
                        | "dedupe_plan_not_found"
                        | "dedupe_plan_used"
                        | "dedupe_active_runs"
                        | "dedupe_pending_batch"
                )
            {
                return Ok(Reply::ConfirmationRefused(dedupe::reason(&body.code)));
            }
            job_reply(result, |job| job.plan_id == *plan_id)
        }
        Query::Job(job_id) => {
            let job = job_id.to_string();
            let result = api
                .get(token, &["v1", "deduplication", "jobs", &job], &[])
                .await;
            job_reply(result, |job| job.job_id == *job_id)
        }
        Query::Cancel(job_id) => {
            let job = job_id.to_string();
            let path = &["v1", "deduplication", "jobs", &job, "cancel"];
            let result = api.dedupe_post(token, path, None::<()>, None).await;
            job_reply(result, |job| {
                job.job_id == *job_id && job.status == JobStatus::Cancelled
            })
        }
    }
}

fn job_reply(
    result: Result<Job, Error>,
    matches: impl FnOnce(&Job) -> bool,
) -> Result<Reply, Problem> {
    match result {
        Ok(job) if !job.job_id.is_nil() && !job.plan_id.is_nil() && matches(&job) => {
            Ok(Reply::Job(job))
        }
        Ok(_) => Err(Problem::Response),
        Err(error) => issue(error),
    }
}
