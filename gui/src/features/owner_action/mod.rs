//! The owner confirms an action that signs in to the shop (parity I2, Parity Q14).
//!
//! One dialog for every such action. A screen opens it with `Action::Ask`. The owner types
//! the confirmation text and the passphrase, and the screen takes the `Confirmation`, sends
//! it with the action's own request (`Api::confirmed_post`) and says how that ended
//! (`Dialog::answered`). The dialog is sans-IO like database maintenance.
//!
//! The action's request is sent once. When its answer is lost, the dialog closes the
//! challenge at the API and learns whether there is a job (`Dialog::take_found`). Sending the
//! request again could start the action for the first time.
//!
//! The passphrase exists only while the owner types it and in the one request that carries
//! it. Every way out wipes it: sent, closed, expired, a hidden window, another page, Lock.
//! A customer number that belongs to the action (DEC-065) goes the same ways. The dialog has
//! the only copy, so an action that lost its number cannot be asked again without it.

#[cfg(test)]
mod tests;
pub(crate) mod transport;
pub(crate) mod view;

use std::time::Duration;

use chrono::{DateTime, NaiveDate, Utc};
use serde::{Deserialize, Serialize, Serializer};
use uuid::Uuid;
use zeroize::{Zeroize, Zeroizing};

use crate::{model::Problem, status::Tone};

/// The API's rules for a passphrase and a challenge.
const MIN_PASSPHRASE: usize = 12;
const MAX_PASSPHRASE: usize = 1024;
const CHALLENGE: Duration = Duration::from_secs(120);

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Work {
    SessionExport,
    RekapCapture,
}

/// The customer number that a Rekap capture searches.
pub enum Search {
    Nothing,
    Number(Zeroizing<String>),
    /// There was one. It was sent, or TaskBot has forgotten it.
    Gone,
}

impl Search {
    /// The number, once.
    fn take(&mut self) -> Option<Zeroizing<String>> {
        if matches!(self, Self::Nothing) {
            return None;
        }
        match std::mem::replace(self, Self::Gone) {
            Self::Number(number) => Some(number),
            _ => None,
        }
    }
}

/// What the owner is asked to confirm, in the words of the screen that asks.
pub struct Ask {
    pub work: Work,
    pub operator: String,
    /// Only a Rekap capture has a day.
    pub day: Option<NaiveDate>,
    pub search: Search,
    pub title: &'static str,
    /// What happens after the confirmation.
    pub effect: String,
    /// The button that starts it.
    pub start: &'static str,
}

#[derive(Clone, PartialEq, Eq, Deserialize)]
pub struct Challenge {
    pub challenge_id: Uuid,
    pub confirmation_text: String,
    pub expires_at: DateTime<Utc>,
}

/// What closing a challenge found. An answer without the field is no answer: reading it as
/// `null` would say that nothing was started.
#[derive(Deserialize)]
pub struct Closed {
    #[serde(deserialize_with = "Option::deserialize")]
    pub job_id: Option<Uuid>,
}

/// The owner's answer, for one request. `Serialize` gives the whole body of that request.
#[derive(Serialize)]
pub struct Confirmation {
    #[serde(skip)]
    work: Work,
    #[serde(skip)]
    pub key: Uuid,
    /// Whom the owner confirmed, for the path of the request.
    #[serde(skip)]
    pub operator: String,
    challenge_id: Uuid,
    confirmation_text: String,
    #[serde(serialize_with = "text")]
    owner_passphrase: Zeroizing<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub day: Option<NaiveDate>,
    #[serde(serialize_with = "number", skip_serializing_if = "Option::is_none")]
    pub search: Option<Zeroizing<String>>,
}

fn text<S: Serializer>(value: &Zeroizing<String>, serializer: S) -> Result<S::Ok, S::Error> {
    serializer.serialize_str(value)
}

fn number<S: Serializer>(
    value: &Option<Zeroizing<String>>,
    serializer: S,
) -> Result<S::Ok, S::Error> {
    value.as_deref().serialize(serializer)
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Failure {
    /// No definite answer.
    Problem(Problem),
    /// No passphrase is set up, or the backend is older than this dialog.
    Off,
    /// Migration 012 or its grant is missing.
    NotInstalled,
    /// Too many wrong passphrases.
    Locked(Duration),
    /// A fixed reason. The API started nothing.
    Refused(&'static str),
}

pub enum Action {
    Ask(Ask),
    Close,
    /// Ask the API for a new challenge.
    Again,
    Confirm,
    /// Find out whether an unanswered request started its action. This starts nothing.
    Check,
}

pub struct Request {
    pub ticket: u64,
    pub kind: Kind,
}

pub enum Kind {
    Challenge {
        work: Work,
        operator: String,
        day: Option<NaiveDate>,
    },
    Close {
        work: Work,
        challenge: Uuid,
        key: Uuid,
    },
}

pub enum Response {
    Challenge(Result<Challenge, Failure>),
    /// The job of the request, or None: then it cannot start one later either.
    Closed(Result<Option<Uuid>, Failure>),
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
enum Step {
    #[default]
    Closed,
    /// The challenge is on its way.
    Asking,
    Typing,
    /// The action's own request is on its way.
    Sending,
    /// The answer to it got lost, so the action may have started.
    Unanswered,
    /// The challenge is being closed, to find out.
    Checking,
    /// The action did start.
    Found,
    /// It ended, and nothing was started.
    Stopped {
        again: bool,
    },
}

#[derive(Default)]
pub struct Dialog {
    step: Step,
    ask: Option<Ask>,
    challenge: Option<Challenge>,
    typed: String,
    passphrase: Zeroizing<String>,
    key: Uuid,
    confirmed: Option<Confirmation>,
    found: Option<Uuid>,
    message: Option<(Tone, String)>,
    /// The challenge ends, or the lock of the passphrase does.
    ends: Duration,
    locked: bool,
    now: Duration,
    request: Option<Kind>,
    ticket: u64,
    /// The next frame puts the keyboard focus where the owner continues.
    focus: bool,
}

impl Dialog {
    pub fn open(&self) -> bool {
        self.step != Step::Closed
    }

    fn close(&mut self) {
        *self = Self {
            ticket: self.ticket,
            now: self.now,
            ..Self::default()
        };
    }

    fn send(&mut self, step: Step, kind: Kind) {
        self.ticket += 1;
        self.step = step;
        self.request = Some(kind);
    }

    fn open_with(&mut self, ask: Ask) {
        self.close();
        let kind = Kind::Challenge {
            work: ask.work,
            operator: ask.operator.clone(),
            day: ask.day,
        };
        self.ask = Some(ask);
        self.passphrase = room();
        self.send(Step::Asking, kind);
    }

    pub fn dispatch(&mut self, action: Action) {
        if self.step == Step::Sending {
            return; // Its answer comes first.
        }
        match action {
            Action::Ask(ask) => self.open_with(ask),
            Action::Close => self.close(),
            Action::Again => {
                if self.repeats()
                    && !self.locked
                    && let Some(ask) = self.ask.take()
                {
                    self.open_with(ask);
                }
            }
            Action::Confirm => self.confirm(),
            Action::Check => self.check(),
        }
    }

    /// The number of the search is gone, so the screen that asked has to ask again.
    fn forgot(&self) -> bool {
        let ask = self.ask.as_ref();
        ask.is_some_and(|ask| matches!(ask.search, Search::Gone))
    }

    fn repeats(&self) -> bool {
        self.step == (Step::Stopped { again: true }) && !self.forgot()
    }

    /// What the owner still has to do, or None when the request can be sent.
    fn missing(&self) -> Option<&'static str> {
        let text = self
            .challenge
            .as_ref()
            .map(|c| c.confirmation_text.as_str());
        if text != Some(self.typed.as_str()) {
            Some("Type the text exactly as it is shown.")
        } else if self.passphrase.chars().count() < MIN_PASSPHRASE {
            Some("Enter your passphrase. It has at least 12 characters.")
        } else {
            None
        }
    }

    fn confirm(&mut self) {
        if self.step != Step::Typing || self.missing().is_some() {
            return;
        }
        let (Some(ask), Some(challenge)) = (&mut self.ask, &self.challenge) else {
            return;
        };
        self.key = Uuid::new_v4();
        self.confirmed = Some(Confirmation {
            work: ask.work,
            key: self.key,
            operator: ask.operator.clone(),
            challenge_id: challenge.challenge_id,
            confirmation_text: challenge.confirmation_text.clone(),
            owner_passphrase: std::mem::take(&mut self.passphrase),
            day: ask.day,
            search: ask.search.take(),
        });
        self.message = None;
        self.step = Step::Sending;
    }

    fn check(&mut self) {
        if self.step == Step::Unanswered
            && let (Some(ask), Some(challenge)) = (&self.ask, &self.challenge)
        {
            let kind = Kind::Close {
                work: ask.work,
                challenge: challenge.challenge_id,
                key: self.key,
            };
            self.send(Step::Checking, kind);
        }
    }

    /// The dialog's own request, once.
    pub fn take_request(&mut self) -> Option<Request> {
        self.request.take().map(|kind| Request {
            ticket: self.ticket,
            kind,
        })
    }

    /// The job that a check found, once, for the screen that asked.
    pub fn take_found(&mut self) -> Option<(Work, Uuid)> {
        self.ask.as_ref().map(|ask| ask.work).zip(self.found.take())
    }

    /// The owner's answer, once, for the screen that asked for this work. It must call
    /// `answered`.
    pub fn take_confirmation(&mut self, work: Work) -> Option<Confirmation> {
        self.confirmed
            .take_if(|confirmation| confirmation.work == work)
    }

    pub fn tick(&mut self, now: Duration) {
        self.now = now;
        if now < self.ends {
            return;
        }
        self.locked = false;
        if self.step == Step::Typing {
            let expired = "The confirmation took longer than two minutes. Nothing was started.";
            self.stop(Tone::Warning, expired.into(), true);
        }
    }

    /// When `tick` wants to be called again: each second of a countdown.
    pub fn wake(&self) -> Option<Duration> {
        let counts = self.step == Step::Typing || self.locked;
        let left = self.ends.saturating_sub(self.now);
        (counts && !left.is_zero()).then(|| self.now + left.min(Duration::from_secs(1)))
    }

    fn left(&self) -> Duration {
        self.ends.saturating_sub(self.now)
    }

    /// `response` is None when the background request ended without an answer.
    pub fn complete(&mut self, ticket: u64, response: Option<Response>, utc: DateTime<Utc>) {
        if ticket != self.ticket {
            return; // Closed, locked or asked again while it was on its way.
        }
        let lost = Failure::Problem(Problem::Response);
        match (self.step, response) {
            (Step::Asking, Some(Response::Challenge(Ok(challenge)))) => {
                let left = (challenge.expires_at - utc).to_std().unwrap_or_default();
                self.ends = self.now + left.min(CHALLENGE);
                self.challenge = Some(challenge);
                self.step = Step::Typing;
                self.focus = true;
            }
            (Step::Asking, Some(Response::Challenge(Err(failure)))) => self.failed(failure),
            (Step::Asking, _) => self.failed(lost),
            (Step::Checking, Some(Response::Closed(Ok(Some(job))))) => {
                self.stop(Tone::Neutral, view::ARRIVED.into(), false);
                self.step = Step::Found;
                self.found = Some(job);
            }
            (Step::Checking, Some(Response::Closed(Ok(None)))) => {
                self.stop(Tone::Warning, view::NOT_ARRIVED.into(), true);
            }
            (Step::Checking, Some(Response::Closed(Err(failure)))) => self.unknown(failure),
            (Step::Checking, _) => self.unknown(lost),
            _ => {}
        }
    }

    /// Nobody can tell yet whether the action started, so no text may say that it did not.
    fn unknown(&mut self, failure: Failure) {
        let why = match failure {
            Failure::Problem(problem) => problem.label(),
            Failure::Off => "owner actions are off now",
            _ => "the API refused the check",
        };
        self.step = Step::Unanswered;
        self.message = Some((
            Tone::Warning,
            format!("TaskBot could not check: {why}. The request may have started."),
        ));
        self.focus = true;
    }

    /// How the action's own request ended. An answer to another key is not for this dialog.
    pub fn answered(&mut self, key: Uuid, answer: Result<(), Failure>) {
        if self.step != Step::Sending || key != self.key {
            return;
        }
        match answer {
            Ok(()) => self.close(),
            Err(Failure::Problem(problem)) => {
                self.step = Step::Unanswered;
                let why = problem.label();
                let text = format!("The answer got lost: {why}. The request may have started.");
                self.message = Some((Tone::Warning, text));
                self.focus = true;
            }
            // The API refused the only request that was sent.
            Err(failure) => self.failed(failure),
        }
    }

    /// Nothing was started.
    fn failed(&mut self, failure: Failure) {
        match failure {
            Failure::Problem(problem) => {
                let why = problem.label();
                let text = format!("The confirmation did not open: {why}. Nothing was started.");
                self.stop(Tone::Failed, text, true);
            }
            Failure::Off => self.stop(Tone::Warning, view::OFF.into(), false),
            Failure::NotInstalled => self.stop(Tone::Warning, view::NOT_INSTALLED.into(), false),
            Failure::Locked(period) => {
                let text = "Too many wrong passphrases. Nothing was started.";
                self.stop(Tone::Warning, text.into(), true);
                self.ends = self.now + period;
                self.locked = true;
            }
            Failure::Refused(reason) => {
                let text = format!("{reason} Nothing was started.");
                self.stop(Tone::Warning, text, true);
            }
        }
    }

    fn stop(&mut self, tone: Tone, text: String, again: bool) {
        self.typed.clear();
        self.passphrase.zeroize();
        if let Some(ask) = &mut self.ask {
            ask.search.take();
        }
        self.challenge = None;
        self.step = Step::Stopped { again };
        self.message = Some((tone, text));
        self.focus = true;
    }

    /// What the owner types, for the tests of the screens that ask.
    #[cfg(test)]
    pub fn fill(&mut self, text: &str, passphrase: &str) {
        self.typed = text.into();
        self.passphrase.clear();
        self.passphrase.push_str(passphrase);
    }

    /// The window is hidden: nobody should find a typed passphrase in it, or start a search
    /// that somebody else typed. Without its number the action must not go on.
    pub fn hide(&mut self) {
        self.passphrase.zeroize();
        let searches = self
            .ask
            .as_ref()
            .is_some_and(|ask| matches!(ask.search, Search::Number(_)));
        if searches && matches!(self.step, Step::Asking | Step::Typing) {
            let hidden = "The window was hidden. Nothing was started.";
            self.stop(Tone::Warning, hidden.into(), true);
        }
    }

    /// Another page. A request on its way still gets its answer.
    pub fn leave(&mut self) {
        if self.step != Step::Sending {
            self.close();
        }
    }

    pub fn lock(&mut self) {
        self.close();
    }
}

/// Room for the longest passphrase, so that typing never leaves an older copy in memory.
fn room() -> Zeroizing<String> {
    Zeroizing::new(String::with_capacity(4 * MAX_PASSPHRASE))
}

/// Every fixed code of the API for a refused confirmation.
pub fn reason(code: &str) -> &'static str {
    match code {
        "wrong_passphrase" => "The passphrase is wrong.",
        "wrong_text" => "The typed text was not the confirmation text.",
        "challenge_expired" => "The confirmation took longer than two minutes.",
        "challenge_reused" | "challenge_unknown" | "challenge_mismatch" => {
            "This confirmation is no longer valid."
        }
        "operator_busy" => {
            "The operator is selling now, with the same shop session. Try again after the run."
        }
        "operator_inactive" => "The operator is inactive.",
        "operator_without_credentials" => {
            "The operator has no stored credentials. Set them in Operators."
        }
        "maintenance_unavailable" => {
            "The API's database login cannot store the request. Check migration 011 and its grants."
        }
        "shop_login_busy" => "Another job that signs in to the shop is queued or running.",
        "operator_not_found" => "This operator no longer exists.",
        "invalid_day" => "This action got no valid day.",
        "rekap_search_unavailable" => {
            "No worker takes the customer number. Start the worker with Rekap capture on, or \
             capture without a search."
        }
        _ => "The API gave a reason that this version does not know.",
    }
}
