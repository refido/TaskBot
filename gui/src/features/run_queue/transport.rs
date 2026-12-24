use std::{
    collections::{BTreeMap, BTreeSet},
    sync::Arc,
};

use uuid::Uuid;

use crate::{
    client::{Api, Error},
    recovery::Inventory,
    run_queue::{Mode, Preview, Request, ResultRows, Review, Setup, Submission, Waiting},
    transport::status,
    wire::{Batch, Run},
};

pub enum Job {
    /// Read the form, for these batches by operator when there are any.
    Open(BTreeMap<String, Uuid>),
    Preview(Request),
    Submit(Submission),
    Replay(Arc<Submission>),
    Cancel(Uuid),
}

pub enum Outcome {
    Open(Box<Setup>, BTreeMap<String, Uuid>),
    Review(Review),
    Changed(Review),
    Submitted(ResultRows),
    Cancelled,
}

pub async fn perform(
    api: &Api,
    token: &str,
    job: Job,
) -> (Result<Outcome, Error>, Option<Arc<Submission>>) {
    match job {
        Job::Replay(submission) => {
            let result = api
                .queue_runs(token, &submission)
                .await
                .map(Outcome::Submitted);
            (result, Some(submission))
        }
        Job::Submit(submission) => submit(api, token, submission).await,
        Job::Open(batches) => (
            setup(api, token)
                .await
                .map(|data| Outcome::Open(Box::new(data), batches)),
            None,
        ),
        Job::Preview(request) => (
            preview(api, token, request).await.map(Outcome::Review),
            None,
        ),
        Job::Cancel(id) => (
            api.cancel_run(token, id).await.map(|_| Outcome::Cancelled),
            None,
        ),
    }
}

async fn submit(
    api: &Api,
    token: &str,
    submission: Submission,
) -> (Result<Outcome, Error>, Option<Arc<Submission>>) {
    let Review {
        request,
        preview: previous,
        ..
    } = submission.review;
    let refreshed = match preview(api, token, request).await {
        Ok(review) => review,
        Err(error) => return (Err(error), None),
    };
    if refreshed.preview != previous {
        return (Ok(Outcome::Changed(refreshed)), None);
    }
    let submission = Arc::new(Submission {
        review: refreshed,
        key: submission.key,
    });
    let result = api
        .queue_runs(token, &submission)
        .await
        .map(Outcome::Submitted);
    (result, Some(submission))
}

async fn setup(api: &Api, token: &str) -> Result<Setup, Error> {
    let ((settings, _), operators, batches) = tokio::try_join!(
        api.settings(token),
        api.operators(token),
        open_batches(api, token)
    )?;
    Ok(Setup {
        settings,
        operators,
        batches,
        read_at: chrono::Utc::now(),
    })
}

async fn open_batches(api: &Api, token: &str) -> Result<Vec<Batch>, Error> {
    let mut batches = Vec::new();
    loop {
        let page: Vec<Batch> = api
            .get(
                token,
                &["v1", "batches"],
                &[
                    ("status", "open"),
                    ("limit", "1000"),
                    ("offset", &batches.len().to_string()),
                ],
            )
            .await?;
        let done = page.len() < 1000;
        batches.extend(page);
        if done {
            return Ok(batches);
        }
    }
}

async fn preview(api: &Api, token: &str, request: Request) -> Result<Review, Error> {
    let recovery = api.get::<Inventory>(token, &["v1", "recovery", "events"], &[]);
    let (setup, recovery) = tokio::join!(setup(api, token), recovery);
    let setup = setup?;
    let (attention, mut waiting, recovery_complete) = match recovery {
        Ok(inventory) => {
            let waiting: BTreeMap<_, _> = inventory
                .operators
                .iter()
                .map(|operator| (operator.operator_id.clone(), waits_for(&operator.events)))
                .filter(|(_, waiting)| *waiting != Waiting::default())
                .collect();
            let affected = inventory
                .interrupted_runs
                .into_iter()
                .map(|run| run.operator_id)
                .chain(
                    inventory
                        .operators
                        .into_iter()
                        .filter(needs_attention)
                        .map(|operator| operator.operator_id),
                )
                .collect::<BTreeSet<_>>();
            (
                affected,
                waiting,
                inventory.complete && inventory.other_journal_count == Some(0),
            )
        }
        // A transport failure must block preview. An incomplete inventory has its own UI state.
        Err(error) => return Err(error),
    };
    let mut operators: Vec<_> = setup
        .operators
        .iter()
        .filter(|row| match (&request.operator, &request.ids) {
            (Some(id), _) => &row.operator_id == id && row.active,
            (_, Some(ids)) => ids.contains(&row.operator_id) && row.active,
            _ => true,
        })
        .map(|row| (row.operator_id.clone(), row.display_name.clone()))
        .collect();
    operators.sort();
    let required = request
        .ids
        .as_ref()
        .map_or(usize::from(request.operator.is_some()), BTreeSet::len);
    if operators.is_empty() || operators.len() < required {
        return Err(conflict("operator_selection_changed"));
    }
    if request.operator.is_none()
        && request.mode != Mode::Batch
        && (request.mode == Mode::Database) != setup.settings.database_queue_enabled
    {
        return Err(conflict("queue_mode_changed"));
    }
    let mut batches: Vec<_> = setup
        .batches
        .iter()
        .filter(|batch| match request.mode {
            Mode::Batch => request.batches.get(&batch.operator_id) == Some(&batch.batch_id),
            Mode::Input => {
                !request.inline.contains(&batch.operator_id)
                    && operators.iter().any(|(id, _)| id == &batch.operator_id)
            }
            Mode::Database => false,
        })
        .map(|batch| {
            (
                batch.operator_id.clone(),
                batch.batch_id,
                batch.pending_count,
            )
        })
        .collect();
    batches.sort();
    if request.mode == Mode::Batch
        && (batches.len() != request.batches.len()
            || batches.iter().any(|(_, _, pending)| *pending == 0))
    {
        return Err(conflict("open_batch_changed"));
    }
    let attention = attention
        .into_iter()
        .filter(|id| operators.iter().any(|(operator, _)| operator == id))
        .collect();
    waiting.retain(|id, _| operators.iter().any(|(operator, _)| operator == id));
    Ok(Review {
        preview: Preview {
            version: setup.settings.version,
            shop: setup.settings.url_application,
            operators,
            batches,
            parallel: setup.settings.max_concurrent_accounts,
            attention,
            waiting,
            recovery_complete,
            mode: request.mode,
        },
        request,
        checked_at: chrono::Utc::now(),
    })
}

pub(super) fn needs_attention(operator: &crate::recovery::Operator) -> bool {
    !operator.events.is_empty()
        || operator.journal_state == crate::recovery::JournalState::Outstanding
        || operator.journal_state.needs_check()
}

pub(super) fn waits_for(events: &[crate::recovery::Event]) -> Waiting {
    use crate::recovery::EventState;
    let known = events
        .iter()
        .filter(|event| {
            event.finishes_itself()
                || matches!(
                    event.state,
                    EventState::Confirmed | EventState::PendingDelivery
                )
        })
        .count();
    Waiting {
        undecided: events.len() - known,
        known,
    }
}

fn conflict(code: &str) -> Error {
    Error::Http {
        status: reqwest::StatusCode::CONFLICT,
        body: crate::wire::ErrorBody {
            code: code.into(),
            message: String::new(),
            items: vec![],
            retry_after: None,
        },
    }
}

#[derive(serde::Deserialize)]
pub struct RunAll {
    mode: RunAllMode,
    runs: Vec<Run>,
    skipped: Vec<Skipped>,
}

#[derive(serde::Deserialize)]
#[serde(rename_all = "snake_case")]
enum RunAllMode {
    DatabaseQueue,
    Input,
}

#[derive(serde::Deserialize)]
struct Skipped {
    operator_id: String,
    reason: String,
}

impl ResultRows {
    pub fn single(run: Run, mode: Mode, replayed: bool) -> Self {
        Self {
            mode,
            replayed,
            runs: vec![row(run)],
            skipped: vec![],
        }
    }

    pub fn all(data: RunAll, requested: Mode, replayed: bool) -> Self {
        Self {
            // The API counts named batches as input mode.
            mode: match data.mode {
                RunAllMode::DatabaseQueue => Mode::Database,
                RunAllMode::Input if requested == Mode::Batch => Mode::Batch,
                RunAllMode::Input => Mode::Input,
            },
            replayed,
            runs: data.runs.into_iter().map(row).collect(),
            skipped: data
                .skipped
                .into_iter()
                .map(|entry| (entry.operator_id, entry.reason))
                .collect(),
        }
    }
}

fn row(run: Run) -> (Uuid, String, crate::model::RunStatus) {
    (run.run_id, run.operator_id, status(run.status))
}
