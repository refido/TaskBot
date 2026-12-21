use std::{sync::Arc, time::Duration};

use futures_util::{StreamExt, stream};
use tokio::sync::{mpsc, watch};

use crate::{
    client::{Api, Error},
    controller::{
        BATCH_LIST_LIMIT, Completion, DashboardData, HISTORY_LIMIT, Payload, Poll, WriteCompletion,
        WriteJob,
    },
    model::{self, BatchRow, Counts, HistoryRun, LatestRun, OperatorRow, Problem, wib},
    wire,
};

const FAN_OUT: usize = 8;
const POLL_TIMEOUT: Duration = Duration::from_secs(20);
const HOLDS_TIMEOUT: Duration = Duration::from_secs(5);
const PROGRESS_TIMEOUT: Duration = Duration::from_secs(3);
const EVIDENCE_TIMEOUT: Duration = Duration::from_secs(8);

enum Command {
    Poll(Poll),
    Write(WriteJob),
}

pub enum Reply {
    Read(Completion),
    Write(WriteCompletion),
    /// Open Rekap holds read after a Dashboard or Runs poll, for the poll's session.
    Holds(u64, crate::hold::status::Reading),
}

pub struct Transport {
    commands: mpsc::Sender<Command>,
    completions: mpsc::Receiver<Reply>,
    session: watch::Sender<u64>,
}

impl Transport {
    pub fn start(api: Api, repaint: impl Fn() + Send + 'static) -> Result<Self, &'static str> {
        let runtime = tokio::runtime::Builder::new_current_thread()
            .enable_all()
            .build()
            .map_err(|_| "Could not initialize the request runtime.")?;
        let (commands, command_rx) = mpsc::channel(2);
        let (completion_tx, completions) = mpsc::channel(2);
        let (session, session_rx) = watch::channel(0);
        std::thread::Builder::new()
            .name("taskbot-http".into())
            .spawn(move || {
                runtime.block_on(worker(api, repaint, command_rx, completion_tx, session_rx))
            })
            .map_err(|_| "Could not start the request runtime.")?;
        Ok(Self {
            commands,
            completions,
            session,
        })
    }

    pub fn session(&self, generation: u64) {
        self.session.send_if_modified(|current| {
            if *current == generation {
                false
            } else {
                *current = generation;
                true
            }
        });
    }

    pub fn dispatch(&self, poll: Poll) -> Option<Completion> {
        self.commands
            .try_send(Command::Poll(poll))
            .err()
            .map(|error| {
                let Command::Poll(poll) = error.into_inner() else {
                    unreachable!()
                };
                completion(&poll, Err(Problem::Busy))
            })
    }

    pub fn dispatch_write(&self, job: WriteJob) -> Option<WriteCompletion> {
        self.commands
            .try_send(Command::Write(job))
            .err()
            .map(|error| {
                let Command::Write(job) = error.into_inner() else {
                    unreachable!()
                };
                crate::write_transport::not_sent(job)
            })
    }

    pub fn next(&mut self) -> Option<Reply> {
        self.completions.try_recv().ok()
    }
}

fn completion(poll: &Poll, result: Result<Payload, Problem>) -> Completion {
    Completion {
        generation: poll.generation,
        session: poll.session,
        day: poll.day,
        result,
    }
}

async fn worker(
    api: Api,
    repaint: impl Fn(),
    mut commands: mpsc::Receiver<Command>,
    completions: mpsc::Sender<Reply>,
    mut session: watch::Receiver<u64>,
) {
    // What this session's first answer said about Rekap settlement: (session, enabled).
    let mut settlement: Option<(u64, bool)> = None;
    while let Some(command) = commands.recv().await {
        let generation = match &command {
            Command::Poll(poll) => poll.session,
            Command::Write(job) => job.session,
        };
        if *session.borrow_and_update() != generation {
            continue;
        }
        let holds_token = match &command {
            Command::Poll(poll)
                if crate::hold::status::wants_reading(settlement, poll.session, &poll.query) =>
            {
                Some((Arc::clone(&poll.token), poll.session))
            }
            _ => None,
        };
        let reply = tokio::select! {
            biased;
            _ = session.changed() => continue,
            reply = async {
                match command {
                    Command::Poll(poll) => {
                        let result = tokio::time::timeout(POLL_TIMEOUT, request(&api, &poll)).await
                            .unwrap_or(Err(Problem::TimedOut));
                        Reply::Read(completion(&poll, result))
                    }
                    Command::Write(job) => Reply::Write(crate::write_transport::perform(&api, job).await),
                }
            } => reply,
        };
        if completions.send(reply).await.is_err() {
            break;
        }
        repaint();
        if let Some((token, poll_session)) = holds_token
            && let Some(reading) = read_holds(&api, token.as_str(), &mut session).await
        {
            settlement = Some((
                poll_session,
                matches!(reading, crate::hold::status::Reading::On(_)),
            ));
            if completions
                .send(Reply::Holds(poll_session, reading))
                .await
                .is_err()
            {
                break;
            }
            repaint();
        }
    }
}

/// The Rekap holds read, bounded and cancelled by a session change like the other reads.
pub(crate) async fn read_holds(
    api: &Api,
    token: &str,
    session: &mut watch::Receiver<u64>,
) -> Option<crate::hold::status::Reading> {
    tokio::select! {
        biased;
        _ = session.changed() => None,
        reading = tokio::time::timeout(
            HOLDS_TIMEOUT,
            crate::read_transport::holds(api, token),
        ) => reading.ok().flatten(),
    }
}

pub async fn request(api: &Api, poll: &Poll) -> Result<Payload, Problem> {
    if poll.query == crate::read::Query::Dashboard {
        dashboard(api, poll).await.map(Payload::Dashboard)
    } else {
        crate::read_transport::read(api, poll)
            .await
            .map(|data| Payload::Read(Box::new(data)))
    }
}

pub async fn dashboard(api: &Api, poll: &Poll) -> Result<DashboardData, Problem> {
    let token = poll.token.as_str();
    // Protected reads are checked even if the real API's public health probe succeeds.
    let (health, operators, batches, runs) = tokio::join!(
        api.health(token),
        api.operators(token),
        api.open_batches(token, BATCH_LIST_LIMIT),
        api.runs(token, None, HISTORY_LIMIT),
    );
    if [
        &operators.as_ref().err(),
        &batches.as_ref().err(),
        &runs.as_ref().err(),
    ]
    .iter()
    .any(|error| error.is_some_and(Error::unauthorized))
    {
        return Err(Problem::Unauthorized);
    }
    health.map_err(problem)?;
    let (operators, batches, runs) = (
        operators.map_err(problem)?,
        batches.map_err(problem)?,
        runs.map_err(problem)?,
    );
    let history_capped = runs.len() >= HISTORY_LIMIT;
    let batches_capped = batches.len() >= BATCH_LIST_LIMIT;

    let latest = stream::iter(operators)
        .map(|operator| async move {
            let runs = api
                .runs(token, Some(&operator.operator_id), 1)
                .await
                .map_err(problem)?;
            let mut latest = runs.first().map(|run| LatestRun {
                id: run.run_id,
                status: status(run.status),
                time: run.ended_at.or(run.started_at).unwrap_or(run.submitted_at),
                progress: None,
            });
            if let Some(run) = runs
                .first()
                .filter(|run| run.status == wire::RunStatus::Running && run.report_run_id.is_some())
                && let Some(latest) = &mut latest
            {
                latest.progress = progress(api, token, run).await?;
            }
            Ok(OperatorRow {
                id: operator.operator_id,
                name: operator.display_name,
                active: operator.active,
                latest,
            })
        })
        .buffered(FAN_OUT)
        .collect::<Vec<Result<_, Problem>>>();

    let mut seen = std::collections::HashSet::new();
    let history = stream::iter(runs)
        .map(|run| {
            let eligible = seen.insert(run.run_id)
                && run
                    .ended_at
                    .is_some_and(|ended| wib(ended).date_naive() == poll.day)
                && run.report_run_id.is_some();
            async move {
                let counts = if run.status == wire::RunStatus::Cancelled
                    && run.started_at.is_none()
                    && run.ended_at.is_some()
                {
                    Some(Counts::default())
                } else if let Some(counts) = poll.finished_totals.get(&run.run_id) {
                    Some(*counts)
                } else if eligible {
                    match api.totals(token, run.run_id).await {
                        Ok(totals)
                            if totals.finished
                                && totals.operators.iter().any(|item| {
                                    item.operator_id == run.operator_id && item.results_found
                                }) =>
                        {
                            Some(Counts {
                                completed: totals.completed,
                                skipped: totals.skipped,
                                failed: totals.failed,
                            })
                        }
                        Ok(_) => None,
                        Err(Error::Http { status, .. }) if matches!(status.as_u16(), 404 | 409) => {
                            None
                        }
                        Err(error) => return Err(problem(error)),
                    }
                } else {
                    None
                };
                Ok(HistoryRun {
                    operator: run.operator_id,
                    status: status(run.status),
                    id: run.run_id,
                    ended_at: run.ended_at,
                    counts,
                })
            }
        })
        .buffered(FAN_OUT)
        .collect::<Vec<Result<_, Problem>>>();

    let day = poll.day.to_string();
    let evidence_query = [("day", day.as_str())];
    let (operators, history, worker, evidence) = tokio::join!(
        latest,
        history,
        advisory::<wire::WorkerStatus>(api, token, &["v1", "worker"], &[], PROGRESS_TIMEOUT),
        // The evidence reads every run's report files of the day: allow it longer.
        advisory::<crate::runs::evidence::Evidence>(
            api,
            token,
            &["v1", "run-evidence"],
            &evidence_query,
            EVIDENCE_TIMEOUT,
        ),
    );
    Ok(DashboardData {
        worker: worker?.map(|status| crate::model::WorkerReading {
            lock_held: status.supervisor_lock == "held",
            running_runs: status.running_runs,
            queued_runs: status.queued_runs,
        }),
        evidence: evidence?.map(Box::new),
        operators: operators.into_iter().collect::<Result<_, _>>()?,
        history: history.into_iter().collect::<Result<_, _>>()?,
        history_capped,
        batches_capped,
        batches: batches
            .into_iter()
            .map(|batch| BatchRow {
                id: batch.batch_id,
                operator: batch.operator_id,
                pending: batch.pending_count,
                total: batch.total_count,
            })
            .collect(),
    })
}

/// An extra Dashboard read (P0). Only a rejected token fails the Dashboard; anything else,
/// including a route an older backend does not have, leaves the value unknown.
async fn advisory<T: serde::de::DeserializeOwned>(
    api: &Api,
    token: &str,
    path: &[&str],
    query: &[(&str, &str)],
    limit: Duration,
) -> Result<Option<T>, Problem> {
    match tokio::time::timeout(limit, api.get::<T>(token, path, query)).await {
        Ok(Ok(value)) => Ok(Some(value)),
        Ok(Err(error)) if error.unauthorized() => Err(Problem::Unauthorized),
        _ => Ok(None),
    }
}

/// Outcomes reported so far by a running run. Progress is extra information: only a rejected
/// token fails the Dashboard, anything else leaves the progress unknown.
pub(crate) async fn progress(
    api: &Api,
    token: &str,
    run: &wire::Run,
) -> Result<Option<Counts>, Problem> {
    match tokio::time::timeout(PROGRESS_TIMEOUT, api.totals(token, run.run_id)).await {
        Ok(Ok(totals))
            if totals
                .operators
                .iter()
                .any(|item| item.operator_id == run.operator_id && item.results_found) =>
        {
            Ok(Some(Counts {
                completed: totals.completed,
                skipped: totals.skipped,
                failed: totals.failed,
            }))
        }
        Ok(Err(error)) if error.unauthorized() => Err(Problem::Unauthorized),
        _ => Ok(None),
    }
}

pub fn problem(error: Error) -> Problem {
    match error {
        Error::Unreachable => Problem::Unreachable,
        Error::TimedOut => Problem::TimedOut,
        Error::Http { status, body }
            if status.as_u16() == 503 && body.code == "database_unavailable" =>
        {
            Problem::DatabaseUnavailable
        }
        Error::Http { status, body }
            if status.as_u16() == 503 && body.code == "preview_unavailable" =>
        {
            Problem::PreviewUnavailable
        }
        Error::Http { status, body }
            if status.as_u16() == 422 && body.code == "unsupported_operator_table" =>
        {
            Problem::UnsupportedOperatorTable
        }
        Error::Http { status, .. } if status.as_u16() == 503 => Problem::Dependency,
        Error::Http { status, .. } if status.as_u16() == 404 => Problem::NotFound,
        error if error.unauthorized() => Problem::Unauthorized,
        _ => Problem::Response,
    }
}

pub(crate) fn status(status: wire::RunStatus) -> model::RunStatus {
    match status {
        wire::RunStatus::Queued => model::RunStatus::Queued,
        wire::RunStatus::Running => model::RunStatus::Running,
        wire::RunStatus::Completed => model::RunStatus::Completed,
        wire::RunStatus::CompletedWithErrors => model::RunStatus::CompletedWithErrors,
        wire::RunStatus::Failed => model::RunStatus::Failed,
        wire::RunStatus::NeedsReview => model::RunStatus::NeedsReview,
        wire::RunStatus::Cancelled => model::RunStatus::Cancelled,
    }
}
