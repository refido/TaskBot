//! DB2 customer-selection preview screen (parity P9): state, inputs and wire types.
//!
//! The screen is sans-IO. `Screen::dispatch` turns an `Action` into at most one `Request`;
//! `transport::execute` performs it; `Screen::complete` applies the `Response`. Rows, pasted
//! lists and comparison results live in memory only and are cleared on Lock, navigation
//! and operator change. Comparison results hold counts only, never a customer number.

pub(crate) mod controller;
#[cfg(any(test, feature = "fixture"))]
pub(crate) mod fixture;
#[cfg(test)]
mod tests;
pub(crate) mod transport;
pub(crate) mod view;

use std::collections::BTreeMap;

use chrono::{DateTime, NaiveDate, Utc};
use serde::Deserialize;
use uuid::Uuid;
use zeroize::Zeroizing;

use crate::{customer::Row, model::Problem, read::Operator};

pub const PAGE_SIZE: usize = 200;
pub const MAX_OFFSET: usize = 100_000;
pub const MAX_SALES: u32 = 100_000;
pub const MAX_ENTRIES: usize = 50_000;
pub type Issues = BTreeMap<&'static str, &'static str>;
/// Shown when the backend has no preview route: its switch is off.
pub const SWITCH_OFF: &str =
    "DB2 preview is off on the backend. Set TASKBOT_API_DB2_PREVIEW=1 there and restart it.";
/// The API cancelled the read at its statement timeout; the login is not the problem.
pub const TIMED_OUT: &str =
    "The preview read took longer than 10 seconds and was cancelled. Try again.";

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Area {
    #[default]
    Inside,
    Outside,
}

impl Area {
    pub const CHOICES: [(Self, &'static str); 2] = [
        (Self::Inside, "Inside Lowokwaru"),
        (Self::Outside, "Outside Lowokwaru"),
    ];

    pub fn wire(self) -> &'static str {
        match self {
            Self::Inside => "inside",
            Self::Outside => "outside",
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum State {
    Open,
    Closed,
}

impl State {
    pub fn wire(self) -> &'static str {
        match self {
            Self::Open => "open",
            Self::Closed => "closed",
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Outside {
    pub inside: u32,
    pub outside: u32,
    pub state: State,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Params {
    pub area: Area,
    pub first_processing_day: bool,
    pub outside: Option<Outside>,
}

impl Params {
    /// Name and value pairs for a query string or a JSON body.
    pub fn fields(&self) -> Vec<(&'static str, String)> {
        let mut fields = vec![("area", self.area.wire().to_owned())];
        if self.first_processing_day {
            fields.push(("first_processing_day", "true".into()));
        }
        if let Some(outside) = &self.outside {
            fields.extend(outside.fields());
        }
        fields
    }
}

impl Outside {
    pub fn fields(&self) -> [(&'static str, String); 3] {
        [
            ("inside_sales", self.inside.to_string()),
            ("outside_sales", self.outside.to_string()),
            ("outside_state", self.state.wire().to_owned()),
        ]
    }
}

pub fn parse_sales(raw: &str) -> Option<u32> {
    let raw = raw.trim();
    if raw.is_empty() || raw.len() > 6 || !raw.bytes().all(|byte| byte.is_ascii_digit()) {
        return None;
    }
    raw.parse().ok().filter(|value| *value <= MAX_SALES)
}

#[derive(Default)]
pub struct OutsideDraft {
    pub inside_sales: String,
    pub outside_sales: String,
    pub state: Option<State>,
}

impl OutsideDraft {
    pub fn parse(&self) -> Result<Outside, Issues> {
        let mut issues = Issues::new();
        let inside = parse_sales(&self.inside_sales);
        let outside = parse_sales(&self.outside_sales);
        if inside.is_none() {
            issues.insert("inside_sales", "Enter a whole number from 0 to 100,000.");
        }
        if outside.is_none() {
            issues.insert("outside_sales", "Enter a whole number from 0 to 100,000.");
        }
        if self.state.is_none() {
            issues.insert(
                "outside_state",
                "Choose whether outside selection is closed.",
            );
        }
        match (inside, outside, self.state) {
            (Some(inside), Some(outside), Some(state)) => Ok(Outside {
                inside,
                outside,
                state,
            }),
            _ => Err(issues),
        }
    }
}

#[derive(Default)]
pub struct Draft {
    pub area: Area,
    pub first_day: bool,
    pub outside: OutsideDraft,
}

impl Draft {
    pub fn params(&self) -> Result<Params, Issues> {
        let outside = match self.area {
            Area::Inside => None,
            Area::Outside => Some(self.outside.parse()?),
        };
        Ok(Params {
            area: self.area,
            first_processing_day: self.first_day,
            outside,
        })
    }
}

/// One page of the preview. Rows are neither `Debug` nor serializable.
pub struct Page {
    pub day: NaiveDate,
    pub area: Area,
    pub first_processing_day: bool,
    pub eligible: usize,
    pub review: usize,
    pub total: usize,
    pub gate: Option<String>,
    pub target_reached: Option<bool>,
    pub offset: usize,
    pub token: String,
    pub rows: Vec<Row>,
}

pub struct PageResult {
    pub operators: Vec<Operator>,
    pub operator: Option<String>,
    pub settings_version: u64,
    pub allows_reveal: bool,
    pub numbers: crate::number_visibility::Page,
    pub page: Option<Page>,
}

#[derive(Clone, Debug, Deserialize, PartialEq, Eq)]
pub struct ReasonCount {
    pub reason: String,
    pub count: usize,
}

#[derive(Clone, Copy, Debug, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum ListOrder {
    Matches,
    Differs,
}

#[derive(Clone, Debug, Deserialize, PartialEq, Eq)]
pub struct ManualResult {
    pub business_day: NaiveDate,
    pub area: Area,
    pub manual_entries: usize,
    pub duplicate_entries: usize,
    pub eligible_preview: usize,
    pub compared_prefix: usize,
    pub shared: usize,
    pub manual_only: usize,
    pub preview_only: usize,
    pub manual_only_reasons: Vec<ReasonCount>,
    pub relative_order: ListOrder,
    pub exact_match: bool,
}

#[derive(Clone, Copy, Debug, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum DayOrder {
    Unchanged,
    Changed,
}

#[derive(Clone, Debug, Deserialize, PartialEq, Eq)]
pub struct DayResult {
    pub business_day: NaiveDate,
    pub area: Area,
    pub eligible_before: usize,
    pub eligible_after: usize,
    pub added: usize,
    pub removed: usize,
    pub removal_reasons: Vec<ReasonCount>,
    pub reason_changed: usize,
    pub retained_same_reason: usize,
    pub relative_order: DayOrder,
}

#[derive(Clone, Debug, Deserialize, PartialEq, Eq)]
pub struct Opened {
    pub comparison_id: Uuid,
    pub business_day: NaiveDate,
    pub eligible_count: usize,
    pub expires_at: DateTime<Utc>,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Day {
    Idle,
    Open { opened: Opened, area: Area },
    Closed(DayResult),
    Gone(&'static str),
}

/// A failure the screen distinguishes from the shared `Problem`s.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Failure {
    Problem(Problem),
    ComparisonOpen,
    WibDayChanged,
    ComparisonGone,
    Invalid,
    /// The preview route does not exist: the API switch is off.
    SwitchOff,
    TimedOut,
}

pub enum Kind {
    Page {
        operator: Option<String>,
        params: Params,
        offset: usize,
        /// A new query (Load, operator change) rather than another page of the same list.
        fresh: bool,
    },
    Manual {
        operator: String,
        params: Params,
        numbers: Entries,
    },
    OpenDay {
        operator: String,
        params: Params,
    },
    CloseDay {
        operator: String,
        id: Uuid,
        closing: Option<Outside>,
    },
    Discard {
        operator: String,
        id: Uuid,
    },
}

pub struct Request {
    pub ticket: u64,
    pub kind: Kind,
}

pub enum Outcome {
    Page(Result<PageResult, Failure>),
    Manual(Result<ManualResult, Failure>),
    Opened(Result<Opened, Failure>),
    Closed(Result<DayResult, Failure>),
    Discarded(Result<(), Failure>),
}

impl Outcome {
    pub fn failure(&self) -> Option<Failure> {
        match self {
            Self::Page(result) => result.as_ref().err().copied(),
            Self::Manual(result) => result.as_ref().err().copied(),
            Self::Opened(result) => result.as_ref().err().copied(),
            Self::Closed(result) => result.as_ref().err().copied(),
            Self::Discarded(result) => result.as_ref().err().copied(),
        }
    }
}

pub struct Response {
    pub ticket: u64,
    pub operator: Option<String>,
    pub fresh: bool,
    pub area: Option<Area>,
    pub outcome: Outcome,
}

/// A pasted list of customer numbers, kept only until it is sent.
#[derive(Default)]
pub struct Entries(Zeroizing<String>);

impl Entries {
    /// Accept decimal entries separated by commas or white space.
    pub fn parse(raw: &str) -> Result<Self, &'static str> {
        if raw.len() > crate::model::MAX_PASTE_CHARS {
            return Err("Paste up to 50,000 numbers (about 900,000 characters).");
        }
        let mut joined = Zeroizing::new(String::with_capacity(raw.len()));
        let mut count = 0usize;
        for entry in raw
            .split(|ch: char| ch == ',' || ch.is_whitespace())
            .filter(|part| !part.is_empty())
        {
            if !entry.bytes().all(|byte| byte.is_ascii_digit()) {
                return Err("Use digits only, separated by commas or line breaks.");
            }
            count += 1;
            if count > MAX_ENTRIES {
                return Err("Paste up to 50,000 numbers (about 900,000 characters).");
            }
            if count > 1 {
                joined.push(',');
            }
            joined.push_str(entry);
        }
        if count == 0 {
            return Err("The pasted text has no customer numbers.");
        }
        Ok(Self(joined))
    }

    pub fn count(&self) -> usize {
        if self.0.is_empty() {
            0
        } else {
            self.0.bytes().filter(|byte| *byte == b',').count() + 1
        }
    }

    pub fn as_wire(&self) -> &str {
        &self.0
    }

    pub fn is_empty(&self) -> bool {
        self.0.is_empty()
    }
}

#[derive(Default)]
pub struct Manual {
    pub entries: Entries,
    pub issue: Option<&'static str>,
    pub result: Option<ManualResult>,
}

pub enum Action {
    /// Switch to the DB2 preview tab, and back.
    Show,
    Hide,
    Load,
    Operator(String),
    Page(bool),
    Reveal(bool),
    Edited,
    Paste(Zeroizing<String>),
    ClearManual,
    Compare,
    OpenDay,
    CloseDay,
    DiscardDay,
    RestartDay,
}

#[derive(Default)]
pub struct Screen {
    /// `None` until the backend has answered; `Some(false)` when its route is off.
    pub available: Option<bool>,
    /// The tab is shown instead of the page it belongs to.
    pub active: bool,
    /// The route check was started once for this unlock; it is not repeated.
    probed: bool,
    pub operators: Vec<Operator>,
    pub operator: Option<String>,
    pub draft: Draft,
    pub closing: OutsideDraft,
    pub issues: Issues,
    pub closing_issues: Issues,
    pub applied: Option<Params>,
    pub offset: usize,
    pub page: Option<Page>,
    pub list_changed: bool,
    pub reveal: bool,
    pub settings_version: Option<u64>,
    pub allows_reveal: bool,
    pub numbers: crate::number_visibility::Page,
    pub manual: Manual,
    pub days: BTreeMap<String, Day>,
    pub problem: Option<Problem>,
    pub notice: Option<&'static str>,
    pub busy: bool,
    baseline: Option<(String, usize, usize)>,
    ticket: u64,
}

impl Screen {
    /// The API masks numbers now, so the ones from before must go. The rows stay.
    pub fn drop_numbers(&mut self) {
        self.reveal = false;
        self.allows_reveal = false;
        self.numbers.masked = true;
        if let Some(page) = &mut self.page {
            crate::customer::forget_numbers(&mut page.rows);
        }
    }

    pub fn day(&self) -> &Day {
        const IDLE: Day = Day::Idle;
        self.operator
            .as_ref()
            .and_then(|operator| self.days.get(operator))
            .unwrap_or(&IDLE)
    }
}
