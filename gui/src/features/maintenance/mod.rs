//! The owner's database maintenance (parity P6): create missing operator tables from
//! Settings, and synchronize a finished run's report again from its details.
//!
//! The screen is sans-IO like the owner review. `Screen::dispatch` and `Screen::tick` give at
//! most one `Request`, `transport::execute` performs it, and `Screen::complete` applies the
//! `Response`. One request of the owner is open at a time. It keeps its key until the API
//! gives a definite answer, so asking again can never do the same work twice.

#[cfg(test)]
mod tests;
pub(crate) mod transport;
pub(crate) mod view;

use std::time::Duration;

use chrono::{DateTime, Utc};
use serde::Deserialize;
use uuid::Uuid;

use crate::{model::Problem, status::Tone};

const JOB_INTERVAL: Duration = Duration::from_secs(3);
const RETRY_INTERVAL: Duration = Duration::from_secs(10);

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Target {
    /// The missing operator tables.
    Tables,
    /// The report of one run.
    Report(Uuid),
}

/// Whether this backend takes maintenance requests.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum Access {
    #[default]
    Unknown,
    /// The switch is off, or the backend is older than this screen.
    Off,
    /// Migration 011 or its grants are missing.
    NotInstalled,
    Ready,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Status {
    Queued,
    Running,
    Succeeded,
    Failed,
    Refused,
    Expired,
    Interrupted,
    Cancelled,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum JobKind {
    DatabaseInit,
    ReportSync,
}

#[derive(Clone, Debug, PartialEq, Eq, Deserialize)]
pub struct Tables {
    pub created: u64,
    pub existing: u64,
}

#[derive(Clone, Debug, PartialEq, Eq, Deserialize)]
pub struct Counts {
    pub rows: u64,
    pub updated: u64,
    pub sales_added: u64,
    pub unchanged: u64,
    pub held: u64,
}

#[derive(Clone, Debug, PartialEq, Eq, Deserialize)]
pub struct Job {
    pub job_id: Uuid,
    pub kind: JobKind,
    pub status: Status,
    pub run_id: Option<Uuid>,
    pub operator_id: Option<String>,
    pub operator_table: Option<String>,
    pub result_code: Option<String>,
    pub tables: Option<Tables>,
    pub report: Option<Counts>,
    pub waits: u64,
    pub expires_at: DateTime<Utc>,
}

impl Job {
    /// `None` for a job that names no run although it needs one.
    pub fn target(&self) -> Option<Target> {
        match self.kind {
            JobKind::DatabaseInit => Some(Target::Tables),
            JobKind::ReportSync => self.run_id.map(Target::Report),
        }
    }

    pub fn open(&self) -> bool {
        matches!(self.status, Status::Queued | Status::Running)
    }
}

/// Where a report comes from and where its rows go, as the API knows it now.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Provenance {
    pub run: Uuid,
    pub report: String,
    pub operator: String,
    pub table: String,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Review {
    Tables,
    Report(Provenance),
}

impl Review {
    fn target(&self) -> Target {
        match self {
            Self::Tables => Target::Tables,
            Self::Report(from) => Target::Report(from.run),
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Failure {
    /// No definite answer.
    Problem(Problem),
    Off,
    NotInstalled,
    /// A fixed reason. The API changed nothing.
    Refused(&'static str),
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Kind {
    Probe,
    Describe(Uuid),
    Submit { target: Target, key: Uuid },
    Job(Uuid),
    Cancel(Uuid),
}

pub struct Request {
    pub ticket: u64,
    pub kind: Kind,
}

pub enum Outcome {
    Probed(Result<(), Failure>),
    Described(Result<Provenance, Failure>),
    Job(Result<Job, Failure>),
}

pub struct Response {
    pub ticket: u64,
    pub outcome: Outcome,
}

pub enum Action {
    Review(Target),
    Close,
    Confirm,
    /// Send the unanswered request again with its own key.
    Check,
    Refresh,
    Cancel,
}

pub struct Notice {
    pub target: Target,
    pub tone: Tone,
    pub text: String,
}

#[derive(Default)]
pub struct Screen {
    pub access: Access,
    pub review: Option<Review>,
    /// A request without a definite answer, with its key.
    pub sent: Option<(Target, Uuid)>,
    /// An answer to `sent` got lost, so the backend may have accepted it.
    lost: bool,
    pub job: Option<Job>,
    pub notice: Option<Notice>,
    /// What is on its way. A read of the job can be replaced by the owner's next action.
    pub active: Option<Kind>,
    /// The next automatic read is not before this moment.
    due: Duration,
    /// Set by an answer: the next tick turns it into `due`.
    pause: Option<Duration>,
    ticket: u64,
}

impl Screen {
    /// The owner waits for an answer, so nothing else can start.
    pub fn busy(&self) -> bool {
        matches!(
            self.active,
            Some(Kind::Describe(_) | Kind::Submit { .. } | Kind::Cancel(_))
        )
    }

    /// The request that has to end before another one can start.
    pub fn open(&self) -> Option<Target> {
        self.sent.map(|(target, _)| target).or_else(|| {
            let job = self.job.as_ref().filter(|job| job.open())?;
            job.target()
        })
    }

    fn request(&mut self, kind: Kind) -> Option<Request> {
        self.ticket += 1;
        self.active = Some(kind);
        Some(Request {
            ticket: self.ticket,
            kind,
        })
    }

    /// Navigation away: an open request and its job stay, the rest goes.
    pub fn leave(&mut self) {
        self.review = None;
        self.notice = None;
        if matches!(self.active, Some(Kind::Describe(_))) {
            self.active = None;
        }
    }

    /// Lock forgets everything. The work itself is safe to ask for again.
    pub fn lock(&mut self) {
        *self = Self {
            ticket: self.ticket,
            ..Self::default()
        };
    }

    /// The automatic read that is due while the screen is visible.
    pub fn tick(&mut self, now: Duration) -> Option<Request> {
        if self.active.is_some() {
            return None;
        }
        if let Some(pause) = self.pause.take() {
            self.due = now + pause;
        }
        let kind = self.waiting()?;
        if now < self.due {
            return None;
        }
        self.request(kind)
    }

    fn waiting(&self) -> Option<Kind> {
        if self.access == Access::Unknown {
            return Some(Kind::Probe);
        }
        let job = self.job.as_ref().filter(|job| job.open())?;
        Some(Kind::Job(job.job_id))
    }

    /// When `tick` wants to be called again.
    pub fn wake(&self, now: Duration) -> Option<Duration> {
        self.waiting().filter(|_| self.active.is_none())?;
        Some(self.pause.map_or(self.due, |pause| now + pause))
    }

    pub fn dispatch(&mut self, action: Action) -> Option<Request> {
        if self.busy() {
            return None;
        }
        match action {
            Action::Review(target) => {
                if self.access != Access::Ready || self.open().is_some() {
                    return None;
                }
                self.notice = None;
                match target {
                    Target::Tables => {
                        self.review = Some(Review::Tables);
                        None
                    }
                    Target::Report(run) => self.request(Kind::Describe(run)),
                }
            }
            Action::Close => {
                self.review = None;
                None
            }
            Action::Confirm => {
                let target = self.review.take()?.target();
                let key = Uuid::new_v4();
                self.job = None;
                self.sent = Some((target, key));
                self.lost = false;
                self.request(Kind::Submit { target, key })
            }
            Action::Check => {
                let (target, key) = self.sent?;
                self.notice = None;
                self.request(Kind::Submit { target, key })
            }
            Action::Refresh => {
                let id = self.job.as_ref()?.job_id;
                self.request(Kind::Job(id))
            }
            Action::Cancel => {
                let job = self.job.as_ref()?;
                if job.status != Status::Queued {
                    return None;
                }
                let id = job.job_id;
                self.request(Kind::Cancel(id))
            }
        }
    }

    /// The background request ended without a reply.
    pub fn abandon(&mut self, ticket: u64) {
        let lost = Failure::Problem(Problem::Response);
        let outcome = match self.active {
            None => return,
            Some(Kind::Probe) => Outcome::Probed(Err(lost)),
            Some(Kind::Describe(_)) => Outcome::Described(Err(lost)),
            Some(_) => Outcome::Job(Err(lost)),
        };
        self.complete(Response { ticket, outcome });
    }

    pub fn complete(&mut self, response: Response) {
        if response.ticket != self.ticket {
            return; // Replaced or locked while the request was on its way.
        }
        let Some(active) = self.active.take() else {
            return;
        };
        self.pause = Some(JOB_INTERVAL);
        match response.outcome {
            Outcome::Probed(Ok(())) => self.access = Access::Ready,
            Outcome::Described(Ok(from)) => self.review = Some(Review::Report(from)),
            Outcome::Job(Ok(job)) => {
                self.access = Access::Ready;
                self.sent = None;
                self.notice = None;
                self.job = Some(job);
            }
            Outcome::Probed(Err(failure))
            | Outcome::Described(Err(failure))
            | Outcome::Job(Err(failure)) => self.failed(active, failure),
        }
    }

    fn failed(&mut self, active: Kind, failure: Failure) {
        self.pause = Some(RETRY_INTERVAL);
        let target = match active {
            Kind::Describe(run) => Some(Target::Report(run)),
            Kind::Submit { target, .. } => Some(target),
            Kind::Job(_) | Kind::Cancel(_) => self.job.as_ref().and_then(Job::target),
            Kind::Probe => None,
        };
        let submitted = matches!(active, Kind::Submit { .. });
        let (tone, text) = match failure {
            Failure::Off | Failure::NotInstalled => {
                let (access, text) = if failure == Failure::Off {
                    (Access::Off, view::OFF)
                } else {
                    (Access::NotInstalled, view::NOT_INSTALLED)
                };
                self.access = access;
                // The worker has its own switch, so it may still do what it was asked before.
                let asked = match active {
                    Kind::Submit { .. } => self.lost,
                    Kind::Job(_) | Kind::Cancel(_) => true,
                    Kind::Probe | Kind::Describe(_) => false,
                };
                let start = if asked {
                    "TaskBot cannot tell what happened to the request."
                } else {
                    self.sent = None;
                    "Nothing was changed."
                };
                (Tone::Warning, format!("{start} {text}"))
            }
            Failure::Refused(reason) if submitted => {
                self.sent = None;
                (Tone::Warning, format!("Nothing was changed. {reason}"))
            }
            Failure::Refused(reason) => (Tone::Warning, reason.into()),
            Failure::Problem(problem) if submitted => (
                Tone::Warning,
                format!(
                    "TaskBot did not confirm the request ({}). It may be queued. Checking sends \
                     the same request again, and the same request never works twice.",
                    problem.label()
                ),
            ),
            Failure::Problem(problem) => (
                Tone::Failed,
                format!("The answer did not come: {}.", problem.label()),
            ),
        };
        self.lost |= submitted && matches!(failure, Failure::Problem(_));
        self.notice = target.map(|target| Notice { target, tone, text });
    }
}

/// Every fixed code of the API and the worker for these two requests.
pub fn reason(code: &str) -> &'static str {
    match code {
        "report_masked" => {
            "This report has masked customer numbers. Only a report with complete numbers can be \
             synchronized. TaskBot never guesses a number."
        }
        "report_missing" => "The report file of this run is missing.",
        "report_unreadable" => "The report or its stored corrections cannot be read.",
        "report_unsafe" => "The report is behind a link, so TaskBot does not read it.",
        "report_format" => "The report is not a JSONL, CSV or JSON file.",
        "sale_time_unreadable" => "The report has a sale without a readable time.",
        "archive_unreadable" => {
            "The worker cannot read the archive of deduplicated customers. Check its grants."
        }
        "report_too_large" => "The report is too large to synchronize here.",
        "report_mismatch" => "The report file belongs to another run or operator.",
        "report_changed" => {
            "The report or its corrections changed after your request. Review it and ask again."
        }
        "report_in_other_table" => {
            "Another operator table already has results of this report. The run did not use the \
             table that the operator has now."
        }
        "run_not_found" => "This run no longer exists.",
        "run_not_finished" => "This run has not finished yet.",
        "run_has_no_report" => "This run has no report.",
        "unsupported_operator_table" => {
            "Only the reports of OPERATOR_1 and OPERATOR_2 can be synchronized."
        }
        "operator_busy" => {
            "The operator has a queued or running run. Ask again when it has finished."
        }
        "operator_changed" => "The operator now uses another table. Review it and ask again.",
        "table_missing" => {
            "The operator table is missing. Initialize the tables in Settings first."
        }
        "table_layout_differs" => {
            "An operator table has an older or unknown layout. TaskBot did not change it."
        }
        "month_history_unavailable" => {
            "The worker cannot use the monthly customer history. Check migration 010 and its \
             grants."
        }
        "journal_unavailable" => {
            "The operator's recovery journal is missing or not in order. Check the operator in \
             Recovery."
        }
        "journal_events_outstanding" => {
            "The operator still has sales to settle. Settle them in Recovery first."
        }
        "journal_busy" => "Another TaskBot program is working for this operator.",
        "maintenance_busy" => "Deduplication is working on the same tables.",
        "database_busy" => "Another program is using the same tables.",
        "writer_permissions" => "The worker's database login lacks a right that this work needs.",
        "maintenance_in_progress" => "The same maintenance is already queued or running.",
        "maintenance_job_not_found" => "This request is no longer known.",
        "maintenance_job_not_queued" => "The work has already started, so it cannot be cancelled.",
        "capability_disabled" => {
            "Database maintenance is off for the worker. Set TASKBOT_API_DB_MAINTENANCE=1 for it \
             too, then restart it."
        }
        "took_too_long" => {
            "The report needs more time than TaskBot allows between two runs. It is too large to \
             synchronize here."
        }
        "worker_stopping" => "The worker stopped during the work. You can ask again.",
        "expired" => "The worker did not start it in time.",
        "interrupted" => "The worker stopped before the end. You can ask again.",
        "database_timeout" => "The database took too long. You can ask again.",
        "database_connection_lost" => "The worker lost its database connection. You can ask again.",
        "database_error" | "internal_error" => {
            "The worker could not finish the work. Look at its log before you ask again."
        }
        _ => "The API gave a reason that this version does not know.",
    }
}
