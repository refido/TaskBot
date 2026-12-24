//! Shop tools (parity P11): the owner captures the Rekap pages of one operator and one day.
//!
//! The screen works like the session export beside it, and shares what both shop logins need.
//! It looks at the runs, opens the owner's confirmation (`owner_action`), sends the confirmed
//! request once and reads the job until it ends. The API gives counts and a folder name only.
//!
//! A capture can search one customer number (DEC-065). The number is in the field until the
//! question opens, then in the dialog, then in the one request. Another page, Lock and a
//! hidden window wipe it from each of them. A search without its number never becomes a
//! capture without a search: the owner has to enter it again.

pub(crate) mod folder;
#[cfg(test)]
mod tests;
pub(crate) mod transport;
pub(crate) mod view;

use std::{collections::BTreeMap, time::Duration};

use chrono::{DateTime, Days, NaiveDate, Utc};
use serde::Deserialize;
use uuid::Uuid;
use zeroize::{Zeroize, Zeroizing};

use crate::{
    model::Problem,
    owner_action::{Ask, Confirmation, Failure as Refusal, Search, Work},
    session_export::{Access, Failure, Runs, State},
    status::Tone,
};

const JOB_INTERVAL: Duration = Duration::from_secs(3);
const RETRY_INTERVAL: Duration = Duration::from_secs(10);
/// The API takes a day from so many days ago to today.
const OLDEST_DAY: Days = Days::new(31);
/// The digits of a customer number, and how much the field takes. A longer text stays visible
/// as an error instead of becoming another number.
const DIGITS: usize = 16;
const LONGEST: usize = 32;

#[derive(Clone, Debug, PartialEq, Eq, Deserialize)]
pub struct Job {
    pub job_id: Uuid,
    pub operator_id: String,
    pub day: NaiveDate,
    pub search: bool,
    pub state: State,
    pub result_code: Option<String>,
    pub counts: Option<Counts>,
    pub leak_hits: Option<BTreeMap<String, u64>>,
    pub capture_name: Option<String>,
    pub expires_at: DateTime<Utc>,
}

impl Job {
    pub fn open(&self) -> bool {
        matches!(self.state, State::Queued | State::Running)
    }
}

#[derive(Clone, Debug, PartialEq, Eq, Deserialize)]
pub struct Counts {
    pub pages: u64,
    pub requests: u64,
    pub blocked_non_get: u64,
    pub incomplete: bool,
    pub stopped_reason: String,
    pub search_rows: Option<u64>,
}

/// What the owner asked for, while the screen looks at the runs. The number stays in its field.
#[derive(Clone, Debug, PartialEq, Eq)]
struct Plan {
    operator: String,
    day: NaiveDate,
    search: bool,
}

pub enum Kind {
    Probe,
    Look(String),
    Send(Confirmation),
    Job(Uuid),
}

pub struct Request {
    pub ticket: u64,
    pub kind: Kind,
}

pub enum Outcome {
    Probed(Result<(), Failure>),
    Looked(Result<Runs, Failure>),
    Sent(Result<Job, Refusal>),
    Job(Result<Job, Failure>),
}

pub struct Response {
    pub ticket: u64,
    pub outcome: Outcome,
}

pub enum Action {
    /// The operator to capture.
    Choose(String),
    /// Look at the runs, then ask the owner to confirm.
    Start,
    /// Show the files. The app does it, because the backend sends none.
    OpenFolder(String),
    Refresh,
}

/// What is on its way, without what it carries.
#[derive(Clone, Debug, PartialEq, Eq)]
enum Doing {
    Probing,
    Looking(Plan),
    Sending(Uuid),
    Reading,
}

#[derive(Default)]
pub struct Screen {
    pub access: Access,
    pub operator: Option<String>,
    /// The day as the owner types it.
    pub day: String,
    /// The owner wants to search one customer.
    pub searches: bool,
    number: Zeroizing<String>,
    /// The backend is a launcher of this Windows user, so its folder can be opened.
    pub local: bool,
    /// The last job of this session.
    pub job: Option<Job>,
    /// The job that has not ended, as far as the screen knows.
    watched: Option<Uuid>,
    notice: Option<(Tone, String)>,
    ask: Option<Ask>,
    answer: Option<(Uuid, Result<(), Refusal>)>,
    active: Option<Doing>,
    /// The WIB day of the last tick. None: the field gets that day at the next one.
    today: Option<NaiveDate>,
    due: Duration,
    ticket: u64,
}

impl Screen {
    /// The owner waits for an answer, so nothing else can start.
    pub fn busy(&self) -> bool {
        matches!(self.active, Some(Doing::Looking(_) | Doing::Sending(_)))
    }

    /// One job at a time signs in to the shop.
    pub fn open(&self) -> bool {
        self.watched.is_some()
    }

    /// The days that the API takes.
    fn days(&self) -> Option<(NaiveDate, NaiveDate)> {
        let today = self.today?;
        Some((today - OLDEST_DAY, today))
    }

    fn chosen_day(&self) -> Option<NaiveDate> {
        let (first, last) = self.days()?;
        let day = self.day.trim().parse().ok()?;
        (first..=last).contains(&day).then_some(day)
    }

    fn number_is_whole(&self) -> bool {
        self.number.len() == DIGITS && self.number.bytes().all(|byte| byte.is_ascii_digit())
    }

    /// What the owner still has to do, or None when the capture can start.
    fn missing(&self) -> Option<String> {
        if self.operator.is_none() {
            return Some("Choose an operator.".into());
        }
        if self.chosen_day().is_none() {
            let (first, last) = self.days()?;
            return Some(format!("Enter a WIB day from {first} to {last}."));
        }
        (self.searches && !self.number_is_whole())
            .then(|| format!("Enter all {DIGITS} digits of the customer number."))
    }

    fn request(&mut self, doing: Doing, kind: Kind) -> Option<Request> {
        self.ticket += 1;
        self.active = Some(doing);
        Some(Request {
            ticket: self.ticket,
            kind,
        })
    }

    fn stop_looking(&mut self) {
        if matches!(self.active, Some(Doing::Looking(_))) {
            self.active = None;
            self.ticket += 1;
        }
    }

    /// Navigation away: a job and a sent confirmation stay, the rest goes. The next visit
    /// starts with that day's date.
    pub fn leave(&mut self) {
        self.number.zeroize();
        self.searches = false;
        (self.notice, self.ask, self.today) = (None, None, None);
        self.stop_looking();
    }

    /// The window is hidden: nobody should find a typed number in it.
    pub fn hide(&mut self) {
        self.number.zeroize();
        if let Some(Doing::Looking(Plan { search: true, .. })) = &self.active {
            self.stop_looking();
            self.forgot();
        }
    }

    fn forgot(&mut self) {
        let text =
            "TaskBot has forgotten the customer number. Nothing was started. Enter it again.";
        self.notice = Some((Tone::Warning, text.into()));
    }

    /// Lock forgets everything. The files of a capture stay in their folder.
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
        match (self.access, self.watched) {
            (Access::Unknown, _) => Some((self.due, Doing::Probing, Kind::Probe)),
            (Access::Ready, Some(job)) => Some((self.due, Doing::Reading, Kind::Job(job))),
            _ => None,
        }
    }

    /// The automatic read that is due while the page is visible.
    pub fn tick(&mut self, now: Duration, today: NaiveDate) -> Option<Request> {
        if self.today.replace(today).is_none() {
            self.day = today.to_string();
            // Room for all that the field takes, so typing never leaves a copy in memory.
            self.number = Zeroizing::new(String::with_capacity(4 * LONGEST));
        }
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
            Action::Start => {
                if self.access != Access::Ready || self.open() || self.missing().is_some() {
                    return None;
                }
                let plan = Plan {
                    operator: self.operator.clone()?,
                    day: self.chosen_day()?,
                    search: self.searches,
                };
                self.notice = None;
                let look = Kind::Look(plan.operator.clone());
                self.request(Doing::Looking(plan), look)
            }
            Action::OpenFolder(_) => None,
            Action::Refresh => {
                self.notice = None;
                self.access = Access::Unknown;
                self.request(Doing::Probing, Kind::Probe)
            }
        }
    }

    /// The question for the owner's confirmation, once.
    pub fn take_ask(&mut self) -> Option<Ask> {
        self.ask.take()
    }

    /// The owner confirmed. This is the only request that starts a capture.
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
        self.notice = Some((Tone::Warning, view::NO_FOLDER.into()));
    }

    /// The background request ended without a reply.
    pub fn abandon(&mut self, ticket: u64, now: Duration) {
        let lost = Failure::Problem(Problem::Response);
        let outcome = match self.active {
            None => return,
            Some(Doing::Probing) => Outcome::Probed(Err(lost)),
            Some(Doing::Looking(_)) => Outcome::Looked(Err(lost)),
            Some(Doing::Sending(_)) => Outcome::Sent(Err(Refusal::Problem(Problem::Response))),
            Some(Doing::Reading) => Outcome::Job(Err(lost)),
        };
        self.complete(Response { ticket, outcome }, now);
    }

    pub fn complete(&mut self, response: Response, now: Duration) {
        if response.ticket != self.ticket {
            return; // Replaced, left or locked while the request was on its way.
        }
        let Some(active) = self.active.take() else {
            return;
        };
        match (response.outcome, active) {
            (Outcome::Probed(Ok(())), _) => {
                self.access = Access::Ready;
                self.notice = None;
                self.due = now;
            }
            (Outcome::Looked(Ok(runs)), Doing::Looking(plan)) => self.looked(plan, runs),
            (Outcome::Sent(answer), Doing::Sending(key)) => {
                let answer = answer.map(|job| self.read(job, now));
                self.answer = Some((key, answer));
            }
            (Outcome::Job(Ok(job)), _) => {
                self.notice = None;
                self.read(job, now);
            }
            (
                Outcome::Probed(Err(failure))
                | Outcome::Looked(Err(failure))
                | Outcome::Job(Err(failure)),
                active,
            ) => self.failed(&active, failure, now),
            _ => {}
        }
    }

    fn looked(&mut self, plan: Plan, runs: Runs) {
        if runs.running {
            let reason = reason("operator_busy");
            self.notice = Some((Tone::Warning, format!("Nothing was started. {reason}")));
            return;
        }
        let search = if !plan.search {
            Search::Nothing
        } else if self.number_is_whole() {
            Search::Number(std::mem::replace(
                &mut self.number,
                Zeroizing::new(String::with_capacity(4 * LONGEST)),
            ))
        } else {
            return self.forgot();
        };
        self.ask = Some(Ask {
            work: Work::RekapCapture,
            operator: plan.operator,
            day: Some(plan.day),
            search,
            title: "Start this Rekap capture?",
            effect: view::effect(runs, plan.search),
            start: "Start capture",
        });
    }

    fn read(&mut self, job: Job, now: Duration) {
        self.due = now + JOB_INTERVAL;
        self.watched = job.open().then_some(job.job_id);
        self.job = Some(job);
    }

    fn failed(&mut self, active: &Doing, failure: Failure, now: Duration) {
        self.due = now + RETRY_INTERVAL;
        self.notice = Some(match failure {
            Failure::Off | Failure::NotInstalled => {
                self.access = if failure == Failure::Off {
                    Access::Off
                } else {
                    Access::NotInstalled
                };
                if !self.open() {
                    self.notice = None;
                    return; // The page says it, because of `access`.
                }
                // The worker has its own switch, so it may still make the capture.
                let lost = "TaskBot cannot tell what happened to the capture.";
                (Tone::Warning, lost.into())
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
        });
    }

    /// What the owner types, for the tests.
    #[cfg(test)]
    pub fn enter(&mut self, number: &str) {
        self.searches = true;
        self.number.clear();
        self.number.push_str(number);
    }
}

/// Every fixed code of the API and the worker for a capture. The words that are the same for
/// every shop login are those of the session export.
pub fn reason(code: &str) -> &'static str {
    match code {
        "operator_busy" => {
            "The operator is selling, or another TaskBot program works for this operator. Start \
             the capture after that."
        }
        "leak_refused" => {
            "The check of the files found data that must not be in them, so TaskBot stored nothing."
        }
        "search_lost" => {
            "The worker no longer had the customer number, for example after a restart. TaskBot \
             never captures without the search instead. Enter the number again."
        }
        "rekap_search_unavailable" => crate::owner_action::reason(code),
        "target_refused" => {
            "A capture needs a shop address with HTTPS and without anything added, and the \
             shop's exact API origin in TASKBOT_REKAP_API_ORIGIN."
        }
        "browser_missing" => {
            "The browser for the capture is not installed. Run `uv run --locked playwright \
             install` in the TaskBot folder."
        }
        "capture_failed" => {
            "The capture did not work, so TaskBot stored nothing. Check the shop address and \
             whether the shop is reachable before you try again."
        }
        "login_not_ended" => {
            "The browser of the capture did not end, so the capture does not count. The operator \
             waits until it has ended. If this stays, restart the backend."
        }
        "capability_disabled" => {
            "Rekap capture is off for the worker. Give it the same switch and passphrase as the \
             API, then restart it."
        }
        "writer_permissions" => "The worker's database login lacks a right that the capture needs.",
        "maintenance_job_not_found" => "This capture request is no longer known.",
        _ => crate::session_export::reason(code),
    }
}

/// Why a capture stopped early, in the middle of a sentence.
pub fn stopped(reason: &str) -> &'static str {
    match reason {
        "selector_not_found" => "a button or a field was not on the page",
        "expected_page_not_reached" => "the next page did not come",
        "unexpected_route" => "the shop opened a page that TaskBot does not know",
        "date_range_not_verified" => "the shop did not show the chosen day",
        "invalid_search" => "the customer number was not valid",
        "browser_error" => "the browser had an error, or the sign-in did not work",
        "unread_responses" => "an answer of the shop could not be read",
        _ => "for a reason that this version does not know",
    }
}
