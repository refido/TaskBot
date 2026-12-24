//! Privacy mode: whether this session shows customer numbers without a reveal on each page
//! (DEC-108).
//!
//! It is on by default and lives in memory only: Lock, a hidden window and a new start turn
//! it on again. Off means "show what the API allows", so nothing is shown before the API
//! has said that its own masking is off. That answer is asked for again while the mode is
//! off, and it ends by itself. A failed or late answer, masking in the API, and data that
//! was read under other settings all hide the numbers.

#[cfg(test)]
mod page_tests;
#[cfg(test)]
mod real_api_tests;
#[cfg(test)]
mod tests;
pub(crate) mod view;

use std::time::Duration;

use crate::{client::Api, model::Problem, transport::problem};

/// The same rhythm as the pages.
pub const CHECK_EVERY: Duration = Duration::from_secs(10);
/// How long one answer counts, from the moment its question was sent.
pub const TRUSTED_FOR: Duration = Duration::from_secs(20);

pub type Task = crate::task::Task<Result<Answer, Problem>>;

/// What the API says about its own masking.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Answer {
    pub version: u64,
    pub masked: bool,
}

pub async fn check(api: &Api, token: &str) -> Result<Answer, Problem> {
    let (settings, _) = api.settings(token).await.map_err(problem)?;
    Ok(Answer {
        version: settings.version,
        masked: settings.mask_nik,
    })
}

#[derive(Clone, Copy, Default, PartialEq, Eq)]
enum Policy {
    #[default]
    Checking,
    Open(u64),
    Masked(u64),
    Failed,
}

/// Where the mode stands, for the Settings card and the header.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Status {
    On,
    Checking,
    Showing,
    Masked,
    Failed,
    /// Nothing would tell TaskBot that its window was hidden for a moment.
    Unwatched,
}

/// What one page does with its numbers.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Gate {
    /// Privacy mode is on: the page keeps its own reveal control.
    Manual,
    Shown,
    Hidden(Why),
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Why {
    Checking,
    Failed,
    Masked,
    /// The page was read under other settings than the API has now.
    Outdated,
    /// The page has no numbers that belong to a settings version.
    NotRead,
    /// The page itself is no longer current.
    Stale,
    /// As in [`Status::Unwatched`].
    Unwatched,
}

impl Gate {
    /// `manual` is the page's own reveal, which counts only while privacy mode is on.
    pub fn reveals(self, manual: bool) -> bool {
        match self {
            Self::Manual => manual,
            Self::Shown => true,
            Self::Hidden(_) => false,
        }
    }
}

#[derive(Default)]
pub struct Privacy {
    off: bool,
    unwatched: bool,
    policy: Policy,
    /// Names the one check whose answer still counts.
    ticket: u64,
    /// When the check in flight was sent.
    asked: Option<Duration>,
    due: Duration,
    trusted_until: Duration,
}

impl Privacy {
    pub fn is_on(&self) -> bool {
        !self.off
    }

    /// Close every reveal until TaskBot starts again: a window that was hidden for a moment
    /// could come back with its numbers.
    pub fn window_unwatched(&mut self) {
        self.turn_on();
        self.unwatched = true;
    }

    /// False when not even a page's own reveal may show a number.
    pub fn allows_manual(&self) -> bool {
        !self.unwatched
    }

    pub fn turn_on(&mut self) {
        if self.off {
            self.off = false;
            self.ask_again();
        }
    }

    pub fn turn_off(&mut self) {
        if !self.off && !self.unwatched {
            self.off = true;
            self.ask_again();
        }
    }

    pub fn status(&self) -> Status {
        match self.policy {
            _ if self.unwatched => Status::Unwatched,
            _ if !self.off => Status::On,
            Policy::Checking => Status::Checking,
            Policy::Open(_) => Status::Showing,
            Policy::Masked(_) => Status::Masked,
            Policy::Failed => Status::Failed,
        }
    }

    /// The API allows full numbers now, whatever page asks.
    pub fn allows(&self) -> bool {
        self.status() == Status::Showing
    }

    /// `version` is the settings version the page's numbers were read under, and `current`
    /// says whether the page still counts as fresh by its own rule.
    pub fn gate(&self, version: Option<u64>, current: bool) -> Gate {
        if self.unwatched {
            return Gate::Hidden(Why::Unwatched);
        }
        if !self.off {
            return Gate::Manual;
        }
        Gate::Hidden(match (self.policy, version) {
            (Policy::Checking, _) => Why::Checking,
            (Policy::Failed, _) => Why::Failed,
            (Policy::Masked(_), _) => Why::Masked,
            (Policy::Open(_), None) => Why::NotRead,
            (Policy::Open(now), Some(read)) if now != read => Why::Outdated,
            (Policy::Open(_), Some(_)) if !current => Why::Stale,
            (Policy::Open(_), Some(_)) => return Gate::Shown,
        })
    }

    /// The API may allow something else now: show nothing until it has answered again. An
    /// answer that is still on its way belongs to the time before, so it no longer counts.
    pub fn ask_again(&mut self) {
        self.ticket += 1;
        self.policy = Policy::Checking;
        self.asked = None;
        self.due = Duration::ZERO;
    }

    /// A page was read under this settings version.
    pub fn saw(&mut self, version: u64) {
        if let Policy::Open(known) | Policy::Masked(known) = self.policy
            && known < version
        {
            self.ask_again();
        }
    }

    /// The ticket of the check to send now, if one is due.
    pub fn take_check(&mut self, now: Duration) -> Option<u64> {
        if !self.off || self.asked.is_some() || now < self.due {
            return None;
        }
        self.asked = Some(now);
        Some(self.ticket)
    }

    /// True when this answer is the one the mode waits for.
    pub fn awaits(&self, ticket: u64) -> bool {
        self.off && self.asked.is_some() && ticket == self.ticket
    }

    pub fn answered(&mut self, ticket: u64, reply: Result<Answer, Problem>, now: Duration) {
        if !self.awaits(ticket) {
            return;
        }
        let sent = self.asked.take().unwrap_or(now);
        self.ticket += 1;
        self.due = now + CHECK_EVERY;
        self.trusted_until = sent + TRUSTED_FOR;
        self.policy = match reply {
            Ok(answer) if answer.masked => Policy::Masked(answer.version),
            Ok(answer) => Policy::Open(answer.version),
            Err(_) => Policy::Failed,
        };
        self.tick(now);
    }

    /// An answer that allows numbers ends by itself when no newer one arrives.
    pub fn tick(&mut self, now: Duration) {
        if matches!(self.policy, Policy::Open(_)) && now >= self.trusted_until {
            self.policy = Policy::Checking;
        }
    }

    /// When the window must look at this again.
    pub fn wake(&self) -> Option<Duration> {
        let check = (self.off && self.asked.is_none()).then_some(self.due);
        let end = matches!(self.policy, Policy::Open(_)).then_some(self.trusted_until);
        check.into_iter().chain(end).min()
    }
}
