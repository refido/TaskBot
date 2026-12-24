//! The owner's review of customers that the three-month rule holds back (DEC-097).
//!
//! The screen is sans-IO like the DB2 preview. `Screen::dispatch` turns an `Action` into at
//! most one `Request`, `transport::execute` performs it, and `Screen::complete` applies the
//! `Response`, which can ask for one follow-up read. Rows live in memory only. They are
//! cleared on Lock, navigation, operator change and before every read, and a review ends
//! with the rows it belongs to: a decision always names a row that is on the screen.

#[cfg(test)]
mod tests;
pub(crate) mod transport;
pub(crate) mod view;

use chrono::{DateTime, Datelike, Months, NaiveDate, Utc};
use serde::Deserialize;
use uuid::Uuid;

use crate::{customer::Row, model::Problem, read::Operator, status::Tone};

pub const PAGE_SIZE: usize = 100;

/// Whether the months of this operator are recorded. Months of the other operator can hold
/// a customer back while this one is stopped or still collecting.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Recording {
    NotInstalled,
    Unreadable,
    Stopped,
    Collecting,
    Active,
}

/// One held customer. Neither `Debug` nor serializable, like every customer row.
pub struct Entry {
    pub customer: Row,
    pub review_id: Uuid,
    pub fingerprint: String,
    pub first_month: NaiveDate,
    pub last_month: NaiveDate,
    pub month_count: usize,
}

pub struct Page {
    pub day: NaiveDate,
    pub recording: Recording,
    pub since: Option<DateTime<Utc>>,
    pub first_review_day: Option<NaiveDate>,
    pub total: usize,
    pub offset: usize,
    pub rows: Vec<Entry>,
}

pub struct PageResult {
    pub operators: Vec<Operator>,
    pub operator: Option<String>,
    pub settings_version: u64,
    pub allows_reveal: bool,
    pub numbers: crate::number_visibility::Page,
    pub page: Option<Page>,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Failure {
    Problem(Problem),
    /// The backend is older than this screen.
    NoRoute,
    /// The customer changed after the owner opened the list.
    Stale,
    /// The review is no longer in this operator's list.
    Gone,
    /// Migration 010 or its grants are missing.
    NoHistory,
}

pub enum Kind {
    Page {
        operator: Option<String>,
        offset: usize,
    },
    Return {
        operator: String,
        review_id: Uuid,
        fingerprint: String,
    },
}

pub struct Request {
    pub ticket: u64,
    pub kind: Kind,
}

pub enum Outcome {
    Page(Result<PageResult, Failure>),
    /// The first month that can count again.
    Returned(Result<NaiveDate, Failure>),
}

pub struct Response {
    pub ticket: u64,
    pub outcome: Outcome,
}

pub enum Action {
    /// Switch to this tab, and back to the queue list.
    Show,
    Hide,
    Refresh,
    Operator(String),
    Page(bool),
    Reveal(bool),
    Review(Uuid),
    Cancel,
    Confirm,
    Guide,
}

pub struct Notice {
    pub tone: Tone,
    pub text: String,
}

#[derive(Default)]
pub struct Screen {
    /// The tab is shown instead of the queue list.
    pub active: bool,
    pub operators: Vec<Operator>,
    pub operator: Option<String>,
    pub offset: usize,
    pub page: Option<Page>,
    pub settings_version: Option<u64>,
    pub allows_reveal: bool,
    pub reveal: bool,
    pub numbers: crate::number_visibility::Page,
    /// The row whose confirmation is open.
    pub review: Option<Uuid>,
    pub notice: Option<Notice>,
    pub problem: Option<Problem>,
    pub no_route: bool,
    pub busy: bool,
    /// A decision is on its way. Nothing else is sent until it is answered.
    pub sending: bool,
    ticket: u64,
}

pub fn month(day: NaiveDate) -> String {
    day.format("%b %Y").to_string()
}

/// The next full month: where the count starts again after a return on `day`.
pub fn counts_again_from(day: NaiveDate) -> NaiveDate {
    day.with_day(1)
        .and_then(|first| first.checked_add_months(Months::new(1)))
        .unwrap_or(day)
}

impl Screen {
    pub fn reviewed(&self) -> Option<&Entry> {
        let id = self.review?;
        self.page
            .as_ref()?
            .rows
            .iter()
            .find(|row| row.review_id == id)
    }

    fn forget_rows(&mut self) {
        self.page = None;
        self.review = None;
        self.reveal = false;
        self.allows_reveal = false;
        self.settings_version = None;
        self.numbers = Default::default();
    }

    /// The API masks numbers now, so the ones from before must go. The rows stay.
    pub fn drop_numbers(&mut self) {
        self.reveal = false;
        self.allows_reveal = false;
        self.numbers.masked = true;
        if let Some(page) = &mut self.page {
            let rows = page.rows.iter_mut().map(|row| &mut row.customer);
            crate::customer::forget_numbers(rows);
        }
    }

    /// Navigation away: clear the rows and drop the answer that is still on its way.
    pub fn leave(&mut self) {
        let operator = self.operator.take();
        *self = Self {
            operator,
            ticket: self.ticket, // The next request still gets a new one.
            ..Self::default()
        };
    }

    pub fn lock(&mut self) {
        self.leave();
        self.operator = None;
    }

    fn request(&mut self, kind: Kind) -> Option<Request> {
        self.ticket += 1;
        self.busy = true;
        self.sending = matches!(kind, Kind::Return { .. });
        self.problem = None;
        Some(Request {
            ticket: self.ticket,
            kind,
        })
    }

    fn load(&mut self, offset: usize) -> Option<Request> {
        self.forget_rows();
        self.offset = offset;
        self.request(Kind::Page {
            operator: self.operator.clone(),
            offset,
        })
    }

    pub fn dispatch(&mut self, action: Action) -> Option<Request> {
        if self.sending {
            return None;
        }
        match action {
            Action::Show if !self.active => {
                self.active = true;
                self.load(0)
            }
            Action::Hide => {
                self.leave();
                None
            }
            _ if !self.active => None,
            Action::Refresh => {
                self.notice = None;
                self.load(self.offset)
            }
            Action::Operator(id) if self.operators.iter().any(|row| row.id == id) => {
                self.notice = None;
                self.operator = Some(id);
                self.load(0)
            }
            Action::Page(next) => {
                let total = self.page.as_ref()?.total;
                let offset = if next {
                    self.offset + PAGE_SIZE
                } else {
                    self.offset.checked_sub(PAGE_SIZE)?
                };
                self.notice = None;
                (offset < total).then(|| self.load(offset))?
            }
            Action::Reveal(reveal) => {
                self.reveal = reveal && self.allows_reveal && !self.busy;
                None
            }
            Action::Review(id) => {
                self.review = (!self.busy).then_some(id);
                self.notice = None;
                None
            }
            Action::Cancel => {
                self.review = None;
                None
            }
            Action::Confirm => {
                let row = self.reviewed()?;
                let kind = Kind::Return {
                    operator: self.operator.clone()?,
                    review_id: row.review_id,
                    fingerprint: row.fingerprint.clone(),
                };
                self.review = None;
                self.request(kind)
            }
            Action::Show | Action::Operator(_) | Action::Guide => None,
        }
    }

    /// The background request ended without a reply.
    pub fn abandon(&mut self) -> Option<Request> {
        let outcome = if self.sending {
            Outcome::Returned(Err(Failure::Problem(Problem::Response)))
        } else {
            Outcome::Page(Err(Failure::Problem(Problem::Response)))
        };
        self.complete(Response {
            ticket: self.ticket,
            outcome,
        })
    }

    /// Apply one answer. After a decision the list is always read again, whatever happened.
    pub fn complete(&mut self, response: Response) -> Option<Request> {
        if response.ticket != self.ticket || !self.busy {
            return None; // Locked, left or superseded while the request was in flight.
        }
        self.busy = false;
        self.sending = false;
        match response.outcome {
            Outcome::Page(Ok(result)) => {
                self.operators = result.operators;
                self.operator = result.operator;
                self.numbers = result.numbers;
                self.allows_reveal = result.allows_reveal;
                self.settings_version = Some(result.settings_version);
                self.page = result.page;
                // The last row of the last page can leave the list.
                let page = self.page.as_ref()?;
                if page.rows.is_empty() && self.offset > 0 {
                    let last = page.total.saturating_sub(1) / PAGE_SIZE * PAGE_SIZE;
                    return self.load(last.min(self.offset - PAGE_SIZE));
                }
                None
            }
            Outcome::Page(Err(failure)) => {
                match failure {
                    Failure::Problem(problem) => self.problem = Some(problem),
                    Failure::NoRoute => self.no_route = true,
                    _ => self.problem = Some(Problem::Response),
                }
                None
            }
            Outcome::Returned(Err(Failure::Problem(Problem::Unauthorized))) => {
                self.problem = Some(Problem::Unauthorized);
                None
            }
            Outcome::Returned(result) => {
                let (tone, text) = match result {
                    Ok(from) => (
                        Tone::Good,
                        format!(
                            "Returned to the queue. The three-month count starts again on {}.",
                            from.format("%-d %b %Y")
                        ),
                    ),
                    Err(Failure::Stale) => (
                        Tone::Warning,
                        "Nothing was changed: this customer has new data since you opened the \
                         list. The list is loaded again. Review the customer once more."
                            .into(),
                    ),
                    Err(Failure::Gone) => (
                        Tone::Warning,
                        "Nothing was changed: this review is no longer in the list.".into(),
                    ),
                    Err(Failure::NoHistory) => (
                        Tone::Failed,
                        "Nothing was changed: the API login cannot store the decision. Check the \
                         grants of migration 010."
                            .into(),
                    ),
                    Err(_) => (
                        Tone::Warning,
                        "TaskBot did not confirm the return. Check whether the customer is still \
                         in the list below. Returning the same customer again is safe."
                            .into(),
                    ),
                };
                self.notice = Some(Notice { tone, text });
                self.load(self.offset)
            }
        }
    }
}
