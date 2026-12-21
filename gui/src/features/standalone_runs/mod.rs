//! Runs started outside the API (parity P12, G02): state and wire types.
//!
//! The list is read-only, counts and statuses only. It shows the folders of the API's own
//! `reports/` folder that no API run is linked to (`GET /v1/standalone-runs`). The screen never
//! shows report rows, customer numbers or paths, and offers no reveal, change or delete.
#[cfg(test)]
mod tests;
pub(crate) mod transport;
pub(crate) mod view;

use std::time::Duration;

use chrono::{DateTime, Utc};
use serde::Deserialize;

use crate::{model::Problem, status::Tone};

/// The backend scans up to 1,000 folders per read, so the list refreshes slowly.
pub const POLL_INTERVAL: Duration = Duration::from_secs(30);
pub const PAGE_SIZE: usize = 25;
pub const DEFAULT_DAYS: u32 = 7;
/// The API accepts 1 to 92 days. The screen offers these steps.
pub const DAYS: &[u32] = &[1, 3, 7, 14, 30, 60, 92];
pub const STATUSES: &[(&str, &str)] = &[
    ("", "All statuses"),
    ("running", "Running"),
    ("completed", "Completed"),
    ("completed_with_errors", "Completed with errors"),
    ("failed", "Failed"),
    ("unknown", "Unknown"),
    ("unreadable", "Unreadable"),
];

pub enum Action {
    /// Open the "Started outside the API" tab of Runs.
    Show,
    /// Back to the API's own run queue.
    Hide,
    Refresh,
    Days(u32),
    Status(&'static str),
    Next,
    Previous,
    Open(String),
    Back,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Query {
    pub days: u32,
    pub status: &'static str,
    pub offset: usize,
    pub selection: Option<String>,
}

pub enum Reply {
    Loaded(Box<Loaded>),
}

pub struct Loaded {
    pub query: Query,
    pub list: List,
    pub detail: Option<Result<Box<Detail>, Problem>>,
}

pub struct State {
    /// `None` until the backend has been asked once; `Some(false)` when its route is off.
    pub available: Option<bool>,
    /// The route check was started once for this unlock; it is not repeated.
    pub probed: bool,
    pub active: bool,
    pub days: u32,
    pub status: &'static str,
    pub offset: usize,
    pub selection: Option<String>,
    pub list: Option<List>,
    pub detail: Option<Box<Detail>>,
    pub loading: bool,
    pub list_problem: Option<Problem>,
    pub detail_problem: Option<Problem>,
}

impl Default for State {
    fn default() -> Self {
        Self {
            available: None,
            probed: false,
            active: false,
            days: DEFAULT_DAYS,
            status: "",
            offset: 0,
            selection: None,
            list: None,
            detail: None,
            loading: false,
            list_problem: None,
            detail_problem: None,
        }
    }
}

impl State {
    pub fn query(&self) -> Query {
        Query {
            days: self.days,
            status: self.status,
            offset: self.offset,
            selection: self.selection.clone(),
        }
    }

    /// The tab exists only while the backend has said it has the route.
    pub fn tab_visible(&self) -> bool {
        self.active || self.available == Some(true)
    }

    /// Leaving Runs: forget the list but keep what the backend said about its route.
    pub fn leave(&mut self) {
        *self = Self {
            available: self.available,
            probed: self.probed,
            ..Self::default()
        };
    }

    pub fn has_next(&self) -> bool {
        self.list
            .as_ref()
            .is_some_and(|list| ((self.offset + PAGE_SIZE) as u64) < list.total)
    }
}

/// A report folder name, `YYYYMMDD_HHMMSS_xxxx` with lowercase hex.
pub fn valid_name(name: &str) -> bool {
    let bytes = name.as_bytes();
    bytes.len() == 20
        && bytes[..8].iter().all(u8::is_ascii_digit)
        && bytes[8] == b'_'
        && bytes[9..15].iter().all(u8::is_ascii_digit)
        && bytes[15] == b'_'
        && bytes[16..]
            .iter()
            .all(|byte| byte.is_ascii_digit() || (b'a'..=b'f').contains(byte))
}

/// Operator labels are shown only in the shape of an operator ID; anything else is hidden.
pub fn label(label: &str) -> &str {
    if crate::controller::valid_operator_id(label) {
        label
    } else {
        "Operator (label hidden)"
    }
}

pub fn time(value: Option<&str>) -> String {
    value
        .and_then(|text| DateTime::parse_from_rfc3339(text).ok())
        .map_or_else(
            || "Time unavailable".to_owned(),
            |time| {
                crate::model::wib(time.with_timezone(&Utc))
                    .format("%Y-%m-%d %H:%M WIB")
                    .to_string()
            },
        )
}

#[derive(Clone, Copy, Debug, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum RunState {
    Running,
    Completed,
    CompletedWithErrors,
    Failed,
    Unreadable,
    #[serde(other)]
    Unknown,
}

impl RunState {
    pub fn label(self) -> &'static str {
        match self {
            Self::Running => "Running or stopped early",
            Self::Completed => "Completed",
            Self::CompletedWithErrors => "Completed with errors",
            Self::Failed => "Failed",
            Self::Unreadable => "Unreadable report folder",
            Self::Unknown => "Status unknown",
        }
    }

    pub fn tone(self) -> Tone {
        match self {
            Self::Completed => Tone::Good,
            Self::CompletedWithErrors | Self::Unreadable | Self::Unknown => Tone::Warning,
            Self::Failed => Tone::Failed,
            Self::Running => Tone::Neutral,
        }
    }
}

#[derive(Deserialize)]
pub struct List {
    pub window_days: u32,
    pub folders_examined: u64,
    pub truncated: bool,
    pub total: u64,
    pub rows: Vec<Row>,
}

#[derive(Deserialize)]
pub struct Row {
    pub report_run_id: String,
    pub started_at: Option<String>,
    pub ended_at: Option<String>,
    pub status: RunState,
    pub finished: bool,
    pub operators: Vec<String>,
    pub completed: Option<u64>,
    pub skipped: Option<u64>,
    pub failed: Option<u64>,
}

#[derive(Deserialize)]
pub struct Detail {
    pub run_id: String,
    pub status: RunState,
    pub started_at: Option<String>,
    pub ended_at: Option<String>,
    pub finished: bool,
    pub completed: u64,
    pub skipped: u64,
    pub failed: u64,
    pub operators: Vec<OperatorTotals>,
}

#[derive(Deserialize)]
pub struct OperatorTotals {
    pub operator_id: String,
    pub completed: u64,
    pub skipped: u64,
    pub failed: u64,
    pub requested: Option<u64>,
    pub processed: Option<u64>,
    pub remaining: Option<u64>,
    pub results_found: bool,
}
