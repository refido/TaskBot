//! Shop tools (parity P10): the owner exports the shop session of one operator.
//!
//! The screen is sans-IO like database maintenance. `Screen::dispatch` and `Screen::tick`
//! give at most one `Request`, `transport::execute` performs it, and `Screen::complete`
//! applies the `Response`. An export goes through these steps:
//!
//! 1. The screen looks at the runs, so that the owner knows what the export meets.
//! 2. `take_ask` opens the owner's confirmation (`owner_action`), which says what happens.
//! 3. `send` takes the confirmation and sends it once. `take_answer` tells the dialog how
//!    that ended. A lost answer is the dialog's question, and `follow` gets the job it finds.
//! 4. The screen reads the job until it ends, and then the list of exports.
//!
//! The API gives names and counts only. The files stay where the worker made them.

pub(crate) mod folder;
#[cfg(test)]
mod tests;
pub(crate) mod transport;
pub(crate) mod view;

use std::time::Duration;

use chrono::{DateTime, Utc};
use serde::Deserialize;
use uuid::Uuid;

use crate::{
    model::Problem,
    owner_action::{Ask, Confirmation, Failure as Refusal, Search, Work},
    status::Tone,
};

const JOB_INTERVAL: Duration = Duration::from_secs(3);
const RETRY_INTERVAL: Duration = Duration::from_secs(10);
/// An export can go without the owner: the worker deletes it after 24 hours.
const LIST_INTERVAL: Duration = Duration::from_secs(60);

/// Whether this backend exports sessions.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum Access {
    #[default]
    Unknown,
    /// The switch or the passphrase is missing, or the backend is older than this page.
    Off,
    /// Migration 011 or its grants are missing.
    NotInstalled,
    Ready,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum State {
    Queued,
    Running,
    Succeeded,
    Failed,
    Refused,
    Expired,
    Interrupted,
}

#[derive(Clone, Debug, PartialEq, Eq, Deserialize)]
pub struct Job {
    pub job_id: Uuid,
    pub operator_id: String,
    pub state: State,
    pub result_code: Option<String>,
    pub export_name: Option<String>,
    pub expires_at: DateTime<Utc>,
}

impl Job {
    pub fn open(&self) -> bool {
        matches!(self.state, State::Queued | State::Running)
    }
}

#[derive(Clone, Debug, PartialEq, Eq, Deserialize)]
pub struct Counts {
    pub cookie_count: u64,
    pub xhr_count: u64,
    pub local_storage_items: u64,
    pub session_storage_items: u64,
    pub storage_origins: u64,
}

/// An export that is still on this PC.
#[derive(Clone, Debug, PartialEq, Eq, Deserialize)]
pub struct Export {
    pub export_name: String,
    pub operator_id: String,
    pub created_at: DateTime<Utc>,
    pub expires_at: DateTime<Utc>,
    pub files: Vec<String>,
    pub counts: Counts,
}

/// The runs that an export would meet.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct Runs {
    /// A run of the operator uses the same shop session now.
    pub running: bool,
    pub queued: bool,
    /// The worker is selling for somebody else, and the export waits for that.
    pub others: bool,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Failure {
    /// No definite answer.
    Problem(Problem),
    Off,
    NotInstalled,
    /// A fixed reason. The API changed nothing.
    Refused(&'static str),
    /// The job or the export is not there any more.
    Gone(&'static str),
}

pub enum Kind {
    Probe,
    List,
    Look(String),
    Send(Confirmation),
    Job(Uuid),
    Delete(String),
}

pub struct Request {
    pub ticket: u64,
    pub kind: Kind,
}

pub enum Outcome {
    Probed(Result<(), Failure>),
    Listed(Result<Vec<Export>, Failure>),
    Looked(Result<Runs, Failure>),
    Sent(Result<Job, Refusal>),
    Job(Result<Job, Failure>),
    Deleted(Result<(), Failure>),
}

pub struct Response {
    pub ticket: u64,
    pub outcome: Outcome,
}

pub enum Action {
    /// The operator to export.
    Choose(String),
    /// Look at the runs, then ask the owner to confirm.
    Export,
    /// Ask before an export is deleted, or stop asking.
    Discard(Option<String>),
    Delete,
    /// Show the files. The app does it, because the backend sends none.
    OpenFolder(String),
    Refresh,
}

/// What is on its way, without what it carries.
#[derive(Clone, Debug, PartialEq, Eq)]
enum Doing {
    Probing,
    Listing,
    Looking(String),
    Sending(Uuid),
    Reading,
    Deleting(String),
}

type Notice = Option<(Tone, String)>;

#[derive(Default)]
pub struct Screen {
    pub access: Access,
    pub operator: Option<String>,
    /// The backend is a launcher of this Windows user, so its folder can be opened.
    pub local: bool,
    pub exports: Option<Vec<Export>>,
    /// The last job of this session.
    pub job: Option<Job>,
    /// The job that has not ended, as far as the screen knows.
    watched: Option<Uuid>,
    /// About the export, and about the list below it.
    notice: Notice,
    listed: Notice,
    /// The list could not be read, and `listed` says why.
    unread: bool,
    /// The owner is asked whether this export may go.
    discard: Option<String>,
    ask: Option<Ask>,
    answer: Option<(Uuid, Result<(), Refusal>)>,
    active: Option<Doing>,
    /// The next automatic read, and the next one of the list, are not before these moments.
    due: Duration,
    list_due: Duration,
    ticket: u64,
}

impl Screen {
    /// The owner waits for an answer, so nothing else can start.
    pub fn busy(&self) -> bool {
        matches!(
            self.active,
            Some(Doing::Looking(_) | Doing::Sending(_) | Doing::Deleting(_))
        )
    }

    /// One job at a time signs in to the shop.
    pub fn open(&self) -> bool {
        self.watched.is_some()
    }

    fn request(&mut self, doing: Doing, kind: Kind) -> Option<Request> {
        self.ticket += 1;
        self.active = Some(doing);
        Some(Request {
            ticket: self.ticket,
            kind,
        })
    }

    /// Navigation away: a job and a sent confirmation stay, the rest goes.
    pub fn leave(&mut self) {
        (self.notice, self.listed) = (None, None);
        (self.discard, self.ask) = (None, None);
        if matches!(self.active, Some(Doing::Looking(_))) {
            self.active = None;
            self.ticket += 1;
        }
    }

    /// Lock forgets everything. The list still shows what a job made.
    pub fn lock(&mut self) {
        *self = Self {
            ticket: self.ticket + 1,
            local: self.local,
            ..Self::default()
        };
    }

    /// The automatic read that is next, and when.
    fn next(&self) -> Option<(Duration, Doing, Kind)> {
        if self.active.is_some() {
            return None;
        }
        match self.access {
            Access::Unknown => Some((self.due, Doing::Probing, Kind::Probe)),
            Access::Off | Access::NotInstalled => None,
            Access::Ready => {
                let list = (self.list_due, Doing::Listing, Kind::List);
                match self.watched {
                    Some(job) if self.due <= self.list_due => {
                        Some((self.due, Doing::Reading, Kind::Job(job)))
                    }
                    _ => Some(list),
                }
            }
        }
    }

    /// The automatic read that is due while the page is visible.
    pub fn tick(&mut self, now: Duration) -> Option<Request> {
        let (due, doing, kind) = self.next()?;
        (now >= due).then(|| self.request(doing, kind))?
    }

    /// When `tick` wants to be called again.
    pub fn wake(&self) -> Option<Duration> {
        self.next().map(|(due, ..)| due)
    }

    pub fn dispatch(&mut self, action: Action) -> Option<Request> {
        if self.busy() {
            return None;
        }
        match action {
            Action::Choose(operator) => {
                self.operator = Some(operator);
                self.notice = None;
                None
            }
            Action::Export => {
                if self.access != Access::Ready || self.open() {
                    return None;
                }
                let operator = self.operator.clone()?;
                (self.notice, self.discard) = (None, None);
                self.request(Doing::Looking(operator.clone()), Kind::Look(operator))
            }
            Action::Discard(export) => {
                self.discard = export;
                None
            }
            Action::Delete => {
                let export = self.discard.take()?;
                self.listed = None;
                self.request(Doing::Deleting(export.clone()), Kind::Delete(export))
            }
            Action::OpenFolder(_) => None,
            Action::Refresh => {
                (self.notice, self.listed) = (None, None);
                if let Some(job) = self.watched
                    && self.access == Access::Ready
                {
                    return self.request(Doing::Reading, Kind::Job(job));
                }
                self.access = Access::Unknown;
                self.request(Doing::Probing, Kind::Probe)
            }
        }
    }

    /// The question for the owner's confirmation, once.
    pub fn take_ask(&mut self) -> Option<Ask> {
        self.ask.take()
    }

    /// The owner confirmed. This is the only request that starts an export.
    pub fn send(&mut self, confirmation: Confirmation) -> Option<Request> {
        (self.job, self.notice) = (None, None);
        self.request(Doing::Sending(confirmation.key), Kind::Send(confirmation))
    }

    /// How the request with this key ended, once, for the dialog.
    pub fn take_answer(&mut self) -> Option<(Uuid, Result<(), Refusal>)> {
        self.answer.take()
    }

    /// Read a job that the dialog found after a lost answer.
    pub fn follow(&mut self, job: Uuid, now: Duration) {
        self.job = None;
        self.watched = Some(job);
        self.due = now;
    }

    /// `folder::open` did not work.
    pub fn no_folder(&mut self) {
        self.listed = Some((Tone::Warning, view::NO_FOLDER.into()));
        self.list_due = Duration::ZERO;
    }

    /// The background request ended without a reply.
    pub fn abandon(&mut self, ticket: u64, now: Duration) {
        let lost = Failure::Problem(Problem::Response);
        let outcome = match self.active {
            None => return,
            Some(Doing::Probing) => Outcome::Probed(Err(lost)),
            Some(Doing::Listing) => Outcome::Listed(Err(lost)),
            Some(Doing::Looking(_)) => Outcome::Looked(Err(lost)),
            Some(Doing::Sending(_)) => Outcome::Sent(Err(Refusal::Problem(Problem::Response))),
            Some(Doing::Reading) => Outcome::Job(Err(lost)),
            Some(Doing::Deleting(_)) => Outcome::Deleted(Err(lost)),
        };
        self.complete(Response { ticket, outcome }, now);
    }

    pub fn complete(&mut self, response: Response, now: Duration) {
        if response.ticket != self.ticket {
            return; // Replaced or locked while the request was on its way.
        }
        let Some(active) = self.active.take() else {
            return;
        };
        match (response.outcome, active) {
            (Outcome::Probed(Ok(())), _) => {
                self.access = Access::Ready;
                self.notice = None;
                (self.due, self.list_due) = (now, now);
            }
            (Outcome::Listed(Ok(exports)), _) => {
                self.list_due = now + LIST_INTERVAL;
                if std::mem::take(&mut self.unread) {
                    self.listed = None;
                }
                if !self
                    .discard
                    .as_ref()
                    .is_some_and(|name| exports.iter().any(|export| export.export_name == *name))
                {
                    self.discard = None;
                }
                self.exports = Some(exports);
            }
            (Outcome::Looked(Ok(runs)), Doing::Looking(operator)) => self.looked(operator, runs),
            (Outcome::Sent(answer), Doing::Sending(key)) => {
                let answer = answer.map(|job| self.read(job, now));
                self.answer = Some((key, answer));
            }
            (Outcome::Job(Ok(job)), _) => {
                self.notice = None;
                self.read(job, now);
            }
            (Outcome::Deleted(answer), Doing::Deleting(export)) => {
                self.deleted(&export, answer, now)
            }
            (
                Outcome::Probed(Err(failure))
                | Outcome::Listed(Err(failure))
                | Outcome::Looked(Err(failure))
                | Outcome::Job(Err(failure)),
                active,
            ) => self.failed(&active, failure, now),
            _ => {}
        }
    }

    fn looked(&mut self, operator: String, runs: Runs) {
        if runs.running {
            let reason = reason("operator_busy");
            self.notice = Some((Tone::Warning, format!("Nothing was started. {reason}")));
            return;
        }
        self.ask = Some(Ask {
            work: Work::SessionExport,
            operator,
            day: None,
            search: Search::Nothing,
            title: "Export this shop session?",
            effect: view::effect(runs),
            start: "Export session",
        });
    }

    fn read(&mut self, job: Job, now: Duration) {
        self.due = now + JOB_INTERVAL;
        self.watched = job.open().then_some(job.job_id);
        if self.watched.is_none() {
            self.list_due = now; // A finished export is new in the list.
        }
        self.job = Some(job);
    }

    fn deleted(&mut self, export: &str, answer: Result<(), Failure>, now: Duration) {
        self.list_due = now;
        let listed = match answer {
            Ok(()) => {
                if let Some(exports) = &mut self.exports {
                    exports.retain(|row| row.export_name != export);
                }
                Some((Tone::Good, format!("Export {export} was deleted.")))
            }
            Err(failure) => {
                self.failed(&Doing::Listing, failure, now);
                self.list_due = now;
                self.listed.take()
            }
        };
        (self.listed, self.unread) = (listed, false);
    }

    fn failed(&mut self, active: &Doing, failure: Failure, now: Duration) {
        self.due = now + RETRY_INTERVAL;
        self.list_due = now + RETRY_INTERVAL;
        let (tone, text) = match failure {
            Failure::Off | Failure::NotInstalled => {
                let (access, why) = if failure == Failure::Off {
                    (Access::Off, view::OFF)
                } else {
                    (Access::NotInstalled, view::NOT_INSTALLED)
                };
                self.access = access;
                if self.open() {
                    // The worker has its own switch, so it may still do the export.
                    let lost = "TaskBot cannot tell what happened to the export.";
                    self.notice = Some((Tone::Warning, lost.into()));
                }
                (Tone::Warning, why.into())
            }
            Failure::Refused(reason) => (Tone::Warning, reason.into()),
            Failure::Gone(reason) => {
                if *active == Doing::Reading {
                    self.watched = None;
                }
                (Tone::Warning, reason.into())
            }
            Failure::Problem(problem) => (
                Tone::Failed,
                format!("The answer did not come: {}.", problem.label()),
            ),
        };
        if self.access == Access::Ready || self.access == Access::Unknown {
            if *active == Doing::Listing {
                (self.listed, self.unread) = (Some((tone, text)), true);
            } else {
                self.notice = Some((tone, text));
            }
        }
    }
}

/// Every fixed code of the API and the worker for an export.
pub fn reason(code: &str) -> &'static str {
    match code {
        "operator_busy" => {
            "The operator is selling, or another TaskBot program works for this operator. Export \
             the session after that."
        }
        "operator_changed" => {
            "The operator, the credentials or the shop address changed after your confirmation."
        }
        "operator_without_credentials" => {
            "The operator has no stored credentials. Set them in Operators."
        }
        "credentials_unreadable" => {
            "The worker cannot read the stored credentials. Set them again in Operators."
        }
        "journal_needs_check" => {
            "The operator's recovery journal is not in order. Check the operator in Recovery."
        }
        "previous_login_not_ended" => {
            "An earlier sign-in to the shop has not ended yet. If this stays, restart the backend."
        }
        "browser_missing" => {
            "The browser for the export is not installed. Run `uv run --locked playwright \
             install` in the TaskBot folder."
        }
        "export_failed" => {
            "The sign-in or the export did not work. Check the operator's credentials and the \
             shop address before you try again."
        }
        "files_unavailable" => "TaskBot could not store the files in its private folder.",
        "took_too_long" => "It took more than ten minutes, so TaskBot ended it.",
        "login_not_ended" => {
            "The browser of the export did not end, so the export does not count. The operator \
             waits until it has ended. If this stays, restart the backend."
        }
        "worker_stopped" | "interrupted" => "The worker stopped before the end.",
        "expired" => "No worker started it within five minutes.",
        "capability_disabled" => {
            "Session export is off for the worker. Give it the same switch and passphrase as the \
             API, then restart it."
        }
        "writer_permissions" => "The worker's database login lacks a right that the export needs.",
        "database_connection_lost" => "The worker lost its database connection.",
        "database_timeout" => "The database took too long.",
        "database_error" | "internal_error" => {
            "The worker could not finish the work. Look at its log before you try again."
        }
        "maintenance_job_not_found" => "This export request is no longer known.",
        "session_export_not_found" => "This export was already deleted.",
        "session_export_in_use" => {
            "Another program has a file of this export open. Close it and delete the export again."
        }
        "session_exports_unavailable" => {
            "TaskBot cannot use its private folder for exports. Check the folder on this PC."
        }
        _ => "The API gave a reason that this version does not know.",
    }
}
