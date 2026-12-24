use chrono::{DateTime, FixedOffset, NaiveDate, Utc};
use uuid::Uuid;
use zeroize::Zeroizing;

pub const MAX_BATCH_SIZE: usize = 50_000;
pub const MAX_PASTE_CHARS: usize = 900_000;
pub const MAX_BODY_BYTES: usize = 1024 * 1024;

pub fn wib(time: DateTime<Utc>) -> DateTime<FixedOffset> {
    time.with_timezone(&FixedOffset::east_opt(7 * 3600).unwrap())
}

#[derive(Clone, Copy, Default, PartialEq, Eq, serde::Serialize, serde::Deserialize)]
pub enum Page {
    #[default]
    Dashboard,
    Operators,
    Batches,
    Runs,
    QueuePreview,
    DailyList,
    CustomerSearch,
    Recovery,
    Deduplication,
    Settings,
    ShopTools,
    Help,
    Setup,
}

impl Page {
    pub const ALL: [Self; 13] = [
        Self::Dashboard,
        Self::Operators,
        Self::Batches,
        Self::Runs,
        Self::QueuePreview,
        Self::DailyList,
        Self::CustomerSearch,
        Self::Recovery,
        Self::Deduplication,
        Self::Settings,
        Self::ShopTools,
        Self::Help,
        Self::Setup,
    ];
    pub fn label(self) -> &'static str {
        match self {
            Self::Dashboard => "Dashboard",
            Self::Operators => "Operators",
            Self::Batches => "Batches",
            Self::Runs => "Runs",
            Self::QueuePreview => "Queue preview",
            Self::DailyList => "Daily list",
            Self::CustomerSearch => "Customer search",
            Self::Recovery => "Recovery",
            Self::Deduplication => "Deduplicate",
            Self::Settings => "Settings",
            Self::ShopTools => "Shop tools",
            Self::Help => "Help",
            Self::Setup => "Setup",
        }
    }
}

#[derive(Clone, Copy, Default, PartialEq, Eq, serde::Serialize, serde::Deserialize)]
pub enum Theme {
    #[default]
    System,
    Light,
    Dark,
}

impl Theme {
    pub const ALL: [Self; 3] = [Self::System, Self::Light, Self::Dark];
    pub fn label(self) -> &'static str {
        match self {
            Self::System => "System",
            Self::Light => "Light",
            Self::Dark => "Dark",
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Problem {
    Unreachable,
    TimedOut,
    DatabaseUnavailable,
    Unauthorized,
    SavedTokenRejected,
    Dependency,
    PreviewUnavailable,
    UnsupportedOperatorTable,
    NotFound,
    Response,
    Busy,
}

impl Problem {
    pub fn label(self) -> &'static str {
        match self {
            Self::Unreachable => "API unreachable",
            Self::TimedOut => "API slow / timed out",
            Self::DatabaseUnavailable => "Database unavailable",
            Self::Unauthorized => "Token rejected",
            Self::SavedTokenRejected => "Saved token was rejected",
            Self::Dependency => "API dependency unavailable",
            Self::PreviewUnavailable => {
                "Queue preview login unavailable. Check the preview login setup."
            }
            Self::UnsupportedOperatorTable => {
                "This operator must use OPERATOR_1 or OPERATOR_2 for customer views."
            }
            Self::NotFound => "Resource unavailable",
            Self::Response => "Unexpected API response",
            Self::Busy => "Request delayed",
        }
    }
}

#[derive(Clone, Copy)]
pub enum RunStatus {
    Queued,
    Running,
    Completed,
    CompletedWithErrors,
    Failed,
    NeedsReview,
    Cancelled,
}

impl RunStatus {
    pub fn label(self) -> &'static str {
        match self {
            Self::Queued => "Queued",
            Self::Running => "Running",
            Self::Completed => "Completed",
            Self::CompletedWithErrors => "Completed with errors",
            Self::Failed => "Failed",
            Self::NeedsReview => "Needs review",
            Self::Cancelled => "Cancelled",
        }
    }
}

pub struct LatestRun {
    pub id: Uuid,
    pub status: RunStatus,
    pub time: DateTime<Utc>,
    /// Outcomes reported so far by a running run. `None` when the API has not reported any.
    pub progress: Option<Counts>,
}

pub struct OperatorRow {
    pub id: String,
    pub name: String,
    pub active: bool,
    pub latest: Option<LatestRun>,
}

pub struct BatchRow {
    pub id: Uuid,
    pub operator: String,
    pub pending: u64,
    pub total: u64,
}

pub struct HistoryRun {
    pub operator: String,
    pub status: RunStatus,
    pub id: Uuid,
    pub ended_at: Option<DateTime<Utc>>,
    pub counts: Option<Counts>,
}

#[derive(Default, Clone, Copy)]
pub struct Counts {
    pub completed: u64,
    pub skipped: u64,
    pub failed: u64,
}

pub struct DayTotals {
    /// Distinct run endings by hour on this WIB date, including runs without counts.
    pub hourly: [usize; 24],
    pub date: NaiveDate,
    pub counts: Counts,
    pub scanned: usize,
    pub with_totals: usize,
    pub finished: usize,
    pub partial: bool,
}

pub struct Snapshot {
    pub recent: Vec<HistoryRun>,
    pub operators: Vec<OperatorRow>,
    pub batches: Vec<BatchRow>,
    pub batches_capped: bool,
    pub totals: DayTotals,
    /// None when the API could not say (an older backend, or the read failed).
    pub worker: Option<WorkerReading>,
    pub evidence: Option<Box<crate::runs::evidence::Evidence>>,
}

/// `GET /v1/worker`: a held lock shows a live supervisor, not a healthy one.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct WorkerReading {
    pub lock_held: bool,
    pub running_runs: u64,
    pub queued_runs: u64,
}

#[derive(Default)]
pub struct PasteDraft {
    pub text: Zeroizing<String>,
    pub metrics: Option<PasteMetrics>,
}

#[derive(Debug, PartialEq, Eq)]
pub struct PasteMetrics {
    pub entries: usize,
    pub characters: usize,
    pub json_bytes: usize,
}

impl PasteDraft {
    pub fn preview(&self) -> &str {
        let end = self
            .text
            .char_indices()
            .nth(120)
            .map_or(self.text.len(), |(index, _)| index);
        &self.text[..end]
    }

    pub fn masked_preview(&self) -> String {
        self.preview()
            .chars()
            .map(|character| {
                if character.is_ascii_digit() {
                    '•'
                } else {
                    character
                }
            })
            .collect()
    }
}

#[derive(Default)]
pub struct Model {
    pub editor: crate::edit::Editor,
    pub origin: String,
    pub vault_enabled: bool,
    pub batch_limit: Option<usize>,
    pub stale: bool,
    pub local_notice: Option<&'static str>,
    pub browse: crate::read::Browse,
    pub customers: crate::customer::Browse,
    pub run_queue: crate::run_queue::State,
    pub run_summary: crate::runs::summary::State,
    pub search: crate::search::State,
    pub recovery: crate::recovery::State,
    pub standalone_runs: crate::standalone_runs::State,
    pub dedupe: crate::dedupe::State,
    pub diagnostics: crate::diagnostics::Reading,
    pub maintenance: crate::maintenance::Screen,
    pub session_export: crate::session_export::Screen,
    pub read: Option<crate::read::Data>,
    pub unlocked: bool,
    /// Whether customer numbers show without a reveal on each page. Never saved.
    pub privacy: crate::privacy::Privacy,
    pub page: Page,
    pub theme: Theme,
    /// How the GUI names the `rekap_hold` skip reason (Settings, Test migration Q14).
    pub hold_label: crate::hold::label::HoldLabel,
    /// How strongly the page illustrations show behind the content.
    pub backdrop: crate::doodle::Backdrop,
    /// Open Rekap holds, refreshed with the Dashboard and Runs polls.
    pub holds: Option<crate::hold::status::HoldStatus>,
    /// True once the API has said Rekap settlement is on. Until then, and when it is off,
    /// the GUI shows nothing new: no card, no Settings label and no skip-reason entry.
    pub holds_enabled: bool,
    pub paste: PasteDraft,
    pub snapshot: Option<Snapshot>,
    pub problem: Option<Problem>,
    pub checked_at: Option<DateTime<Utc>>,
    pub last_success: Option<DateTime<Utc>>,
    pub api_docs: crate::read_transport::docs::DocsAvailability,
}

/// Inputs use narrow mutable borrows. The controller applies state transitions
/// and transfers accepted input into the committed model.
#[derive(Default)]
pub struct Drafts {
    pub settings: crate::edit::SettingsDraft,
    pub operator: crate::edit::OperatorDraft,
    pub credentials: crate::edit::CredentialDraft,
    pub token: Zeroizing<String>,
    pub remember: bool,
    pub origin: String,
    pub queue: crate::run_queue::Draft,
    /// Batches ticked on the Batches page to run together, one per operator.
    pub batch_picks: std::collections::BTreeMap<String, uuid::Uuid>,
    pub run_operator: String,
    pub customer_day: String,
    pub incoming_paste: Option<Zeroizing<String>>,
    pub search: crate::search::Draft,
    pub search_paste: Option<Zeroizing<String>>,
    /// The owner review tab of Queue preview.
    pub anomaly: crate::anomaly::Screen,
    /// The DB2 preview tab of Queue preview. Its view edits its own inputs.
    pub db2: crate::db2_preview::Screen,
    /// The capture of Shop tools. Its view edits the day and the searched number.
    pub rekap_capture: crate::rekap_capture::Screen,
    /// The owner's confirmation, above every page. Its view edits the passphrase.
    pub owner_action: crate::owner_action::Dialog,
    pub hold_label: String,
    pub hold_label_problem: Option<crate::hold::label::Problem>,
}
