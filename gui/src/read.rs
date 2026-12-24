//! Plain state shared by the controller and read-only views.
use crate::model::RunStatus;
use chrono::{DateTime, Utc};
use uuid::Uuid;

pub const PAGE_SIZE: usize = 50;
/// What a list asks for. The row after the page is never shown: it says that a next page exists.
pub const PAGE_LIMIT: usize = PAGE_SIZE + 1;

/// The rows that a page shows.
pub fn page<T>(rows: &[T]) -> &[T] {
    &rows[..rows.len().min(PAGE_SIZE)]
}

pub const BATCH_STATUSES: &[(&str, &str)] = &[
    ("", "All statuses"),
    ("open", "Open"),
    ("finished", "Finished"),
    ("expired", "Expired"),
];
pub const ITEM_STATES: &[(&str, &str)] = &[
    ("", "All states"),
    ("pending", "Pending"),
    ("in_run", "In run"),
    ("done", "Done"),
    ("skipped", "Skipped"),
    ("held", "Held"),
];
pub const SKIP_REASONS: &[(&str, &str)] = &[
    ("", "All reasons"),
    ("empty", "Empty"),
    ("invalid_format", "Invalid format"),
    ("duplicate_in_batch", "Duplicate in batch"),
    ("already_queued", "Already queued"),
    ("already_in_database", "Already in database"),
    ("rekap_hold", crate::hold::label::DEFAULT),
];
pub const RUN_STATUSES: &[(&str, &str)] = &[
    ("", "All statuses"),
    ("queued", "Queued"),
    ("running", "Running"),
    ("completed", "Completed"),
    ("completed_with_errors", "Completed with errors"),
    ("failed", "Failed"),
    ("cancelled", "Cancelled"),
    ("needs_review", "Needs review"),
];

pub fn label<'a>(choices: &'a [(&str, &str)], key: &str) -> &'a str {
    choices
        .iter()
        .find(|(value, _)| *value == key)
        .map_or("Unknown", |(_, name)| *name)
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Query {
    Dashboard,
    Customers(crate::customer::Query),
    Search(Box<crate::search::Query>),
    Dedupe(Box<crate::dedupe::Query>),
    Recovery(crate::recovery::Query),
    StandaloneRuns(crate::standalone_runs::Query),
    Intake(Option<String>),
    Setup,
    Settings,
    /// Settings with a history limit chosen in the GUI (P3). `Settings` keeps the API default.
    SettingsWithHistory(crate::edit::HistoryLimit),
    Operators,
    Operator(String),
    Batches {
        status: &'static str,
        offset: usize,
    },
    Batch {
        id: Uuid,
        state: &'static str,
        reason: &'static str,
        offset: usize,
    },
    Runs {
        status: &'static str,
        operator: String,
        offset: usize,
    },
    SubmittedRuns(Vec<Uuid>),
    RevealReport(Uuid),
    Run {
        id: Uuid,
        load_report: bool,
    },
}

#[derive(Default)]
pub struct Browse {
    pub operator: Option<String>,
    pub batch: Option<Uuid>,
    pub run: Option<Uuid>,
    pub submitted_runs: Option<Vec<Uuid>>,
    pub batch_status: &'static str,
    pub item_state: &'static str,
    pub item_reason: &'static str,
    pub run_status: &'static str,
    pub run_operator: String,
    pub offset: usize,
    pub paste_open: bool,
    pub load_report: bool,
    pub reveal_report: bool,
}

pub enum Data {
    Customers(crate::customer::ResultPage),
    Search(Box<crate::search::Reply>),
    Dedupe(Box<crate::dedupe::Reply>),
    Recovery(Box<crate::recovery::Reply>),
    StandaloneRuns(Box<crate::standalone_runs::Reply>),
    Intake(Intake),
    Setup(crate::setup::Facts),
    Settings(Settings),
    Operators(Vec<Operator>),
    Operator(Operator),
    Batches(Vec<Batch>),
    Batch(BatchDetail),
    Runs(Vec<Run>),
    Run(Box<RunDetail>),
}

impl Data {
    /// The settings that the customer numbers in this answer were read under.
    pub fn settings_version(&self) -> Option<u64> {
        match self {
            Self::Customers(page) => Some(page.settings_version),
            Self::Settings(settings) => Some(settings.version),
            Self::Batch(detail) => detail.numbers.as_ref().map(|n| n.settings_version),
            Self::Run(detail) => detail
                .numbers_version
                .max(detail.summary.settings_version()),
            Self::Search(reply) => match &**reply {
                crate::search::Reply::Rows(page) => Some(page.settings_version),
                _ => None,
            },
            Self::Dedupe(reply) => match &**reply {
                crate::dedupe::Reply::Preview(page) => page.reveal_version,
                _ => None,
            },
            _ => None,
        }
    }
}

pub struct Settings {
    pub etag: String,
    pub retention_days: u64,
    pub max_attempts: u64,
    pub version: u64,
    pub shop_url: String,
    pub headless: bool,
    pub mask_nik: bool,
    pub pacing: f64,
    pub jitter: f64,
    pub concurrency: Option<u64>,
    pub database_queue: bool,
    pub max_batch_size: usize,
    pub waits: Waits,
    /// After a change: the waits that were saved as their default instead.
    pub replaced: Vec<(WaitTime, f64)>,
    pub history: Vec<History>,
}

/// How long a run waits for one thing in the shop's pages (DEC-107).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum WaitTime {
    PuzzleResult,
    PuzzlePicture,
    SaleResult,
    LoginStock,
}

impl WaitTime {
    pub fn from_field(field: &str) -> Option<Self> {
        Some(match field {
            "wait_puzzle_result_seconds" => Self::PuzzleResult,
            "wait_puzzle_image_seconds" => Self::PuzzlePicture,
            "wait_sale_result_seconds" => Self::SaleResult,
            "wait_login_stock_seconds" => Self::LoginStock,
            _ => return None,
        })
    }

    pub fn label(self) -> &'static str {
        match self {
            Self::PuzzleResult => "Puzzle result wait",
            Self::PuzzlePicture => "Puzzle picture wait",
            Self::SaleResult => "Sale result wait",
            Self::LoginStock => "Login stock wait",
        }
    }
}

/// One wait in seconds, with the numbers that the API gives for it.
#[derive(Clone, Debug, PartialEq)]
pub struct Wait {
    pub time: WaitTime,
    pub seconds: f64,
    /// Also the shortest allowed wait.
    pub default: f64,
    /// Suggested for a slow connection or a slow shop.
    pub slow: [f64; 2],
    pub longest: f64,
}

#[derive(Clone, Debug, Default, PartialEq)]
pub enum Waits {
    /// An API from before the wait times.
    #[default]
    Unknown,
    /// The database has no place for them yet. Runs use the defaults.
    NotInstalled,
    Known(Vec<Wait>),
}

pub struct History {
    pub version: u64,
    pub at: DateTime<Utc>,
    pub fields: Vec<&'static str>,
}

pub struct Operator {
    pub id: String,
    pub name: String,
    pub table: String,
    pub active: bool,
    pub has_credentials: bool,
}

pub struct Batch {
    pub id: Uuid,
    pub operator: String,
    pub status: &'static str,
    pub total: u64,
    pub pending: u64,
    pub in_run: u64,
    pub done: u64,
    pub skipped: u64,
    pub reasons: Vec<(&'static str, u64)>,
}

impl Batch {
    /// Open with something left to run.
    pub fn runnable(&self) -> bool {
        self.status == "Open" && self.pending > 0
    }
}

pub struct BatchDetail {
    pub batch: Batch,
    pub items: Vec<BatchItem>,
    /// Read only while privacy mode is off.
    pub numbers: Option<ItemNumbers>,
}

/// The customer numbers of a page of items, in the same order.
pub struct ItemNumbers {
    pub settings_version: u64,
    pub values: Vec<Option<zeroize::Zeroizing<String>>>,
}

pub struct BatchItem {
    pub position: u64,
    pub customer: Option<String>,
    pub state: &'static str,
    pub reason: Option<&'static str>,
}

pub struct Run {
    pub id: Uuid,
    pub operator: String,
    pub status: RunStatus,
    pub stopped_by_owner: bool,
    pub review: Option<RunReview>,
    pub submitted: DateTime<Utc>,
    pub started: Option<DateTime<Utc>>,
    pub ended: Option<DateTime<Utc>>,
    pub settings_version: Option<u64>,
    pub execution: &'static str,
    pub persistence: &'static str,
    pub diagnosis: Option<crate::runs::diagnosis::Diagnosis>,
    pub settlement: Option<crate::runs::diagnosis::Settlement>,
}

pub struct RunReview {
    pub hold_count: Option<u64>,
    pub stop_cause: &'static str,
    pub report_reference: Option<String>,
}

pub struct RunDetail {
    pub run: Run,
    pub report: Report,
    pub totals_final: bool,
    pub items: Option<ReportItems>,
    /// The settings under which the API allowed the numbers of `items`.
    pub numbers_version: Option<u64>,
    pub report_hint: Option<&'static str>,
    pub summary: crate::runs::summary::Update,
}

pub enum Report {
    Unlinked,
    Missing,
    Unreadable,
    Pending,
    Totals(crate::model::Counts),
}

pub enum ReportItems {
    Rows(Vec<ReportItem>),
    Unavailable,
}

impl RunDetail {
    pub fn hide_numbers(&mut self) {
        self.numbers_version = None;
        if let Some(ReportItems::Rows(rows)) = &mut self.items {
            for row in rows {
                row.revealed = None;
            }
        }
    }
}

pub struct ReportItem {
    pub revealed: Option<zeroize::Zeroizing<String>>,
    /// Why the number can or cannot be shown, kept after the raw value is dropped.
    pub kind: crate::number_visibility::Kind,
    pub customer: Option<String>,
    pub status: &'static str,
    pub duration: Option<f64>,
}

// The default display value never contains a customer number.
pub fn masked(raw: Option<&str>) -> Option<String> {
    raw.filter(|value| !value.is_empty())
        .map(|_| "••••••••••••••••".into())
}

pub struct Intake {
    pub limit: usize,
    pub active_operators: Vec<Operator>,
    pub target: Option<String>,
    pub open_batches: Vec<Batch>,
    pub partial: bool,
}
