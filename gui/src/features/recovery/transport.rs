use serde::{Deserialize, Deserializer};
use zeroize::Zeroizing;

use crate::{
    client::{Api, Error},
    model::Problem,
    recovery::{
        CorrectionJob, CorrectionList, Decision, Detail, Inventory, Job, Preview, Query, Reply,
    },
    transport::problem,
};

const CORRECTIONS: [&str; 3] = ["v1", "recovery", "corrections"];

/// Any other 404, such as one from an API without the correction routes, says nothing about the
/// event, so it stays a failed request.
fn gone(error: &Error) -> bool {
    matches!(error, Error::Http { status, body }
        if status.as_u16() == 404 && body.code == "recovery_event_not_found")
}

/// The preview of one event, wrapped by `found`, or `Reply::Gone`.
async fn preview(
    api: &Api,
    token: &str,
    event: uuid::Uuid,
    found: fn(Box<Preview>) -> Reply,
) -> Result<Reply, Problem> {
    let id = event.to_string();
    let reply = api
        .get::<Preview>(
            token,
            &["v1", "recovery", "events", &id, "correction-preview"],
            &[("decision", "no_sale")],
        )
        .await;
    match reply {
        Ok(preview) if preview.candidate.event_id == event && preview.fingerprint.len() == 64 => {
            Ok(found(Box::new(preview)))
        }
        Ok(_) => Err(Problem::Response),
        Err(error) if gone(&error) => Ok(Reply::Gone(event)),
        Err(error) => Err(problem(error)),
    }
}

fn same_job(job: CorrectionJob, key: uuid::Uuid) -> Result<Reply, Problem> {
    if job.job_id != key {
        return Err(Problem::Response);
    }
    Ok(Reply::CorrectionJob(job))
}

#[derive(Deserialize)]
struct NumberResponse {
    available: bool,
    #[serde(deserialize_with = "secret")]
    customer_number: Option<Zeroizing<String>>,
}

fn secret<'de, D: Deserializer<'de>>(decoder: D) -> Result<Option<Zeroizing<String>>, D::Error> {
    Option::<String>::deserialize(decoder).map(|value| value.map(Zeroizing::new))
}

pub async fn read(api: &Api, token: &str, query: Query) -> Result<Reply, Problem> {
    const EVENTS: [&str; 3] = ["v1", "recovery", "events"];
    match query {
        Query::Submit(key, event, operator, decision) => {
            let mut body =
                serde_json::json!({"operator_id":operator,"expected_state":"needs_receipt_check"});
            let path = match decision {
                Decision::Sale(at) => {
                    body["receipt_time"] = at.to_rfc3339().into();
                    "confirmed"
                }
                Decision::NoSale => {
                    body["decision"] = "no_sale".into();
                    "no-sale"
                }
                Decision::Drain(state) => {
                    body["expected_state"] = state.into();
                    "drain"
                }
            };
            let reply = api
                .dedupe_post::<Job>(
                    token,
                    &["v1", "recovery", "events", &event.to_string(), path],
                    Some(body),
                    Some(key),
                )
                .await;
            match reply {
                Ok(job) if job.job_id == key => Ok(Reply::Job(job)),
                Ok(_) => Err(Problem::Response),
                Err(error) if gone(&error) => Ok(Reply::Gone(event)),
                Err(error) => Err(problem(error)),
            }
        }
        Query::Job(key) => {
            let job: Job = api
                .get(token, &["v1", "recovery", "jobs", &key.to_string()], &[])
                .await
                .map_err(problem)?;
            if job.job_id != key {
                return Err(Problem::Response);
            }
            Ok(Reply::Job(job))
        }
        Query::Refresh(selection) => {
            let inventory: Inventory = api.get(token, &EVENTS, &[]).await.map_err(problem)?;
            let detail = if let Some(event) = selection
                && let Some(operator) = inventory.operator_for(event)
            {
                let id = event.to_string();
                let detail: Result<Detail, _> = api
                    .get(token, &["v1", "recovery", "events", &id], &[])
                    .await
                    .map_err(problem);
                Some(match detail {
                    Err(Problem::Unauthorized) => return Err(Problem::Unauthorized),
                    Ok(detail)
                        if detail.event.event_id != event || detail.operator_id != operator =>
                    {
                        Err(Problem::Response)
                    }
                    result => result.map(Box::new),
                })
            } else {
                None
            };
            // Only an API with TASKBOT_REKAP_MANUAL_CORRECTION=1 has the list.
            let corrections = if inventory.correction_enabled {
                match api
                    .get::<CorrectionList>(token, &CORRECTIONS, &[("limit", "100")])
                    .await
                    .map_err(problem)
                {
                    Err(Problem::Unauthorized) => return Err(Problem::Unauthorized),
                    Ok(list) if list.enabled => Some(list),
                    _ => None,
                }
            } else {
                None
            };
            Ok(Reply::Refresh(inventory, detail, corrections))
        }
        Query::Number(event) => {
            let id = event.to_string();
            let result: NumberResponse = api
                .get(
                    token,
                    &["v1", "recovery", "events", &id, "customer-number"],
                    &[],
                )
                .await
                .map_err(problem)?;
            let number = if result.available {
                Some(
                    result
                        .customer_number
                        .filter(|value| {
                            value.len() == 16 && value.bytes().all(|byte| byte.is_ascii_digit())
                        })
                        .ok_or(Problem::Response)?,
                )
            } else {
                None
            };
            Ok(Reply::Number(event, number))
        }
        Query::Preview(event) => preview(api, token, event, Reply::Preview).await,
        Query::Correct(request) => {
            let body = serde_json::json!({
                "decision": "no_sale", "checks": request.checks, "source": "gui"
            });
            let id = request.event.to_string();
            let reply = api
                .reviewed_post::<CorrectionJob>(
                    token,
                    &["v1", "recovery", "events", &id, "corrections"],
                    body,
                    Some(request.key),
                    &request.fingerprint,
                )
                .await;
            match reply {
                Ok(job) => same_job(job, request.key),
                Err(Error::Http { status, .. }) if status.as_u16() == 412 => {
                    preview(api, token, request.event, Reply::Stale).await
                }
                Err(Error::Http { status, body }) if matches!(status.as_u16(), 409 | 422) => {
                    Ok(Reply::Refused(body.code))
                }
                Err(error) if gone(&error) => Ok(Reply::Gone(request.event)),
                Err(error) => Err(problem(error)),
            }
        }
        Query::CorrectionJob(key) => {
            let job: CorrectionJob = api
                .get(
                    token,
                    &["v1", "recovery", "corrections", "jobs", &key.to_string()],
                    &[],
                )
                .await
                .map_err(problem)?;
            same_job(job, key)
        }
    }
}
