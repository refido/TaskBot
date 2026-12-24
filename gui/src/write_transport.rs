use crate::{
    client::{Api, Error},
    controller::{WriteAction, WriteCompletion, WriteIssue, WriteJob, WriteSuccess},
    edit::{BatchResult, FieldIssue, HistoryLimit, QueuedRun},
    model::Problem,
    read_transport::{batch, settings_view},
    transport::problem,
    wire::{OperatorDeleteResult, SettingsChange},
};

/// Read settings history with the limit chosen in Settings. Without a choice the
/// request is unchanged from before the selector existed (no query string).
pub async fn settings_history(
    api: &Api,
    token: &str,
    limit: Option<HistoryLimit>,
) -> Result<Vec<SettingsChange>, Error> {
    match limit {
        None => api.settings_history(token).await,
        Some(limit) => {
            let rows = limit.rows().to_string();
            api.get(token, &["v1", "settings", "history"], &[("limit", &rows)])
                .await
        }
    }
}

/// The route's largest page. Reaching it means more queued runs may exist.
const QUEUED_RUNS_LIMIT: usize = 1000;

/// Read the current settings and, when turning the queue off, the queued
/// database runs from `GET /v1/runs?status=queued`. The API has no source
/// filter, so batch runs are dropped here.
async fn prepare_switch(api: &Api, token: &str, target: bool) -> Result<WriteSuccess, WriteIssue> {
    let (settings, etag) = api
        .settings(token)
        .await
        .map_err(|error| WriteIssue::Problem(problem(error)))?;
    let (mut runs, mut truncated) = (Vec::new(), false);
    if !target {
        let limit = QUEUED_RUNS_LIMIT.to_string();
        let rows: Vec<crate::wire::Run> = api
            .get(
                token,
                &["v1", "runs"],
                &[("status", "queued"), ("limit", &limit)],
            )
            .await
            .map_err(|error| WriteIssue::Problem(problem(error)))?;
        truncated = rows.len() >= QUEUED_RUNS_LIMIT;
        runs = rows
            .into_iter()
            .filter(|run| matches!(run.source, crate::wire::RunSource::DatabaseQueue))
            .map(|run| QueuedRun {
                run_id: run.run_id,
                operator_id: run.operator_id,
            })
            .collect();
    }
    Ok(WriteSuccess::QueueSwitchPrepared {
        target,
        settings: Box::new(settings_view(settings, etag, vec![])),
        runs,
        truncated,
    })
}

pub async fn perform(api: &Api, job: WriteJob) -> WriteCompletion {
    let WriteJob {
        session,
        token,
        action,
    } = job;
    let token = token.as_str();
    let mut retained = None;
    let result = match action {
        WriteAction::Settings(baseline, patch) => {
            match api.patch_settings(token, &baseline, &patch).await {
                Ok((settings, etag)) => Ok(WriteSuccess::Settings(Box::new(settings_view(
                    settings,
                    etag,
                    vec![],
                )))),
                Err(Error::Http { status, .. }) if status.as_u16() == 412 => {
                    match api.settings(token).await {
                        Ok((settings, etag)) => Err(WriteIssue::StaleSettings(Box::new(
                            settings_view(settings, etag, vec![]),
                        ))),
                        Err(error) => Err(WriteIssue::Problem(problem(error))),
                    }
                }
                Err(error) => Err(issue(error)),
            }
        }
        WriteAction::QueueSwitchPrepare(target) => prepare_switch(api, token, target).await,
        WriteAction::QueueSwitch(baseline, patch) => {
            match api.patch_settings(token, &baseline, &patch).await {
                Ok((settings, etag)) => Ok(WriteSuccess::QueueSwitched(Box::new(settings_view(
                    settings,
                    etag,
                    vec![],
                )))),
                Err(Error::Http { status, .. }) if status.as_u16() == 412 => {
                    match api.settings(token).await {
                        Ok((settings, etag)) => Err(WriteIssue::StaleQueueSwitch(Box::new(
                            settings_view(settings, etag, vec![]),
                        ))),
                        Err(error) => Err(WriteIssue::Problem(problem(error))),
                    }
                }
                Err(error) => Err(issue(error)),
            }
        }
        WriteAction::CreateOperator(draft) => api
            .create_operator(token, &draft)
            .await
            .map(|row| WriteSuccess::OperatorCreated(row.operator_id))
            .map_err(issue),
        WriteAction::PatchOperator(id, draft) => api
            .patch_operator(token, &id, &draft)
            .await
            .map(|_| WriteSuccess::OperatorUpdated)
            .map_err(issue),
        WriteAction::DeleteOperator(id) => api
            .delete_operator(token, &id)
            .await
            .map(|row| WriteSuccess::OperatorRemoved {
                deactivated: matches!(row.result, OperatorDeleteResult::Deactivated),
            })
            .map_err(issue),
        WriteAction::Credentials(id, draft) => api
            .put_credentials(token, &id, &draft)
            .await
            .map(|()| WriteSuccess::CredentialsSet)
            .map_err(issue),
        WriteAction::Batch(payload) => match api.create_batch(token, &payload).await {
            Ok((saved, _, new)) => Ok(WriteSuccess::Batch(Box::new(BatchResult {
                batch: batch(saved),
                replayed: !new,
            }))),
            Err(error) => {
                retained = Some(payload);
                Err(issue(error))
            }
        },
        WriteAction::RunQueue(job) => {
            let (result, submission) = crate::run_queue::transport::perform(api, token, *job).await;
            result
                .map(|outcome| WriteSuccess::RunQueue(Box::new(outcome)))
                .map_err(|error| {
                    if error.unauthorized() {
                        return WriteIssue::Problem(Problem::Unauthorized);
                    }
                    let ambiguous = match &error {
                        Error::Http { status, .. } => status.is_server_error(),
                        _ => true,
                    };
                    if ambiguous && let Some(submission) = submission {
                        return WriteIssue::RunQueueUncertain(problem(error), submission);
                    }
                    let notice = match error {
                        Error::Http { status, body } if status.as_u16() == 409 => {
                            let mut notice = format!(
                                "Request conflicted ({}). Runs are being refreshed.",
                                body.code
                            );
                            for item in body.items {
                                if let Some(field) = item.field {
                                    notice.push_str(&format!("\n{field} · {}", item.reason));
                                }
                            }
                            notice
                        }
                        Error::Http { status, .. } if status.as_u16() == 422 => {
                            "The server rejected the inputs. Review the form and current settings."
                                .into()
                        }
                        other => format!(
                            "{}. Check current state before trying again.",
                            problem(other).label()
                        ),
                    };
                    WriteIssue::RunQueue(notice)
                })
        }
        WriteAction::DeleteBatch(id) => api
            .delete_batch(token, id)
            .await
            .map(|()| WriteSuccess::BatchDeleted)
            .map_err(issue),
    };
    WriteCompletion {
        session,
        result,
        batch: retained,
    }
}

pub fn not_sent(job: WriteJob) -> WriteCompletion {
    if matches!(&job.action, WriteAction::RunQueue(_)) {
        let result = match job.action {
            WriteAction::RunQueue(job) => match *job {
                crate::run_queue::transport::Job::Replay(submission) => {
                    WriteIssue::RunQueueUncertain(Problem::Busy, submission)
                }
                _ => WriteIssue::RunQueue("Request delayed. No queue request was sent.".into()),
            },
            _ => unreachable!(),
        };
        return WriteCompletion {
            session: job.session,
            result: Err(result),
            batch: None,
        };
    }
    let batch = if let WriteAction::Batch(payload) = job.action {
        Some(payload)
    } else {
        None
    };
    WriteCompletion {
        session: job.session,
        result: Err(WriteIssue::Problem(Problem::Busy)),
        batch,
    }
}

fn issue(error: Error) -> WriteIssue {
    match error {
        Error::Unreachable => WriteIssue::Uncertain(Problem::Unreachable),
        Error::TimedOut => WriteIssue::Uncertain(Problem::TimedOut),
        Error::Protocol => WriteIssue::Uncertain(Problem::Response),
        Error::Http { status, body } => match status.as_u16() {
            413 => WriteIssue::TooLarge,
            422 => WriteIssue::Validation(
                body.items
                    .into_iter()
                    .map(|item| FieldIssue {
                        field: field(item.field.as_deref().unwrap_or_default()),
                        position: item.position.filter(|position| *position > 0),
                        reason: match item.reason.as_str() {
                            "not_a_url" | "https_required" => {
                                "Enter an HTTPS URL or a local HTTP URL."
                            }
                            "must_be_positive" | "greater_than_equal" | "out_of_range" => {
                                "Enter a value within the allowed range."
                            }
                            "invalid_format" | "string_pattern_mismatch" => {
                                "Check the required format."
                            }
                            _ => "The API rejected this value.",
                        },
                    })
                    .collect(),
            ),
            409 => WriteIssue::Conflict(match body.code.as_str() {
                "operator_exists" => "This operator ID already exists.",
                "legacy_table_taken" => "Another operator uses this table.",
                "legacy_table_locked" => "The table cannot change after the operator has history.",
                "batch_in_use" | "batch_active" => {
                    "The batch is in use. Its current state is being refreshed."
                }
                "batch_has_held_sale" => {
                    "The batch has an unsettled sale. Run recover_quota list for the batch operator before deleting it."
                }
                "idempotency_key_reused" => {
                    "The server already used this key for different data. Review open batches."
                }
                "wait_settings_not_installed" => {
                    "The database has no wait times yet, so nothing was saved. Apply migration 013-wait-times.sql first."
                }
                _ => "The resource changed or is in use. Its current state is being refreshed.",
            }),
            code if code >= 500 => WriteIssue::Uncertain(problem(Error::Http { status, body })),
            _ => WriteIssue::Problem(problem(Error::Http { status, body })),
        },
    }
}

fn field(path: &str) -> &'static str {
    match path.split('.').next_back().unwrap_or_default() {
        "url_application" => "Shop URL",
        "headless" => "Headless",
        "mask_nik" => "Customer-number masking",
        "max_concurrent_accounts" => "Concurrency",
        "customer_update_min_interval_seconds" => "Pacing interval",
        "customer_update_jitter_seconds" => "Pacing jitter",
        "max_batch_size" => "Batch size",
        "batch_retention_days" => "Batch retention",
        "max_attempts" => "Attempts",
        "operator_id" => "Operator ID",
        "display_name" => "Display name",
        "legacy_table" => "Legacy table",
        "active" => "Active",
        "email" => "Email",
        "pin" => "PIN",
        "customer_numbers" => "Customer numbers",
        name => {
            crate::read::WaitTime::from_field(name).map_or("Request", crate::read::WaitTime::label)
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn held_batch_delete_shows_the_api_recovery_message() {
        let message = "The batch has an unsettled sale. Run recover_quota list for the batch operator before deleting it.";
        assert!(matches!(
            issue(Error::Http {
                status: reqwest::StatusCode::CONFLICT,
                body: crate::wire::ErrorBody {
                    code: "batch_has_held_sale".into(),
                    message: message.into(),
                    items: Vec::new(),
                    retry_after: None,
                },
            }),
            WriteIssue::Conflict(notice) if notice == message
        ));
    }

    #[test]
    fn timeout_has_an_ambiguous_write_outcome() {
        assert!(matches!(
            issue(Error::TimedOut),
            WriteIssue::Uncertain(Problem::TimedOut)
        ));
    }
}
