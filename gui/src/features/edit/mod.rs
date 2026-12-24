pub(crate) mod view;
pub(crate) mod waits;

use uuid::Uuid;
use zeroize::Zeroizing;

use crate::{controller::write_policy::SettingsBaseline, read};

#[derive(Clone, Copy, PartialEq, Eq)]
pub enum Form {
    Settings,
    CreateOperator,
    EditOperator,
    Credentials,
    DeleteOperator,
    DeleteBatch(Uuid),
}

#[derive(Default)]
pub struct Editor {
    pub form: Option<Form>,
    pub busy: bool,
    pub review: Vec<Change>,
    pub conflict: Option<read::Settings>,
    pub issues: Vec<FieldIssue>,
    pub notice: Option<&'static str>,
    /// Beside "Settings saved.": the waits that were saved as their default instead.
    pub replaced: Vec<(read::WaitTime, f64)>,
    pub batch_result: Option<BatchResult>,
    pub batch_ambiguous: bool,
    pub batch_confirm: bool,
    pub target_operator: Option<String>,
    pub reconciled: bool,
    pub intake: Option<read::Intake>,
    /// Settings-history rows chosen for this unlocked session. `None` sends no
    /// `limit`, so the API default applies. Locking resets the editor and this.
    pub history_limit: Option<HistoryLimit>,
    /// Whether the database queue switch card is offered (Parity Q7, DB6).
    pub queue_switch_gate: QueueGate,
    /// The open switch review, if any. Never shared with the settings form.
    pub queue_switch: Option<QueueSwitchReview>,
}

/// Build gate for the database queue switch. It stays off until the owner turns
/// it on for a build; locking resets it to the build value.
pub const QUEUE_SWITCH_BUILD: bool = false;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct QueueGate(pub bool);

impl Default for QueueGate {
    fn default() -> Self {
        Self(QUEUE_SWITCH_BUILD)
    }
}

/// A queued database run that turning the queue off will cancel.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct QueuedRun {
    pub run_id: Uuid,
    pub operator_id: String,
}

/// The server state shown after a 412.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct ServerQueueState {
    pub version: u64,
    pub enabled: bool,
}

/// One review of the switch, bound to the settings version it was read at.
pub struct QueueSwitchReview {
    pub target: bool,
    pub current: bool,
    pub baseline: SettingsBaseline,
    #[allow(
        dead_code,
        reason = "used once the integrator registers the card in settings.rs (P3b Registration request)"
    )]
    pub runs: Vec<QueuedRun>,
    /// The queued-run read reached its limit, so more runs may exist.
    #[allow(
        dead_code,
        reason = "used once the integrator registers the card in settings.rs (P3b Registration request)"
    )]
    pub runs_truncated: bool,
    pub confirmations: u8,
    pub conflict: Option<ServerQueueState>,
}

impl QueueSwitchReview {
    /// Turning on needs one confirmation. Turning off cancels queued runs and
    /// needs two.
    pub fn required(&self) -> u8 {
        if self.target { 1 } else { 2 }
    }
}

/// Choices for `GET /v1/settings/history?limit=`. The route accepts 1 to 1000
/// and returns 50 rows when no limit is sent.
pub const HISTORY_LIMITS: &[u16] = &[10, 25, 50, 100, 250, 500, 1000];
pub const HISTORY_DEFAULT_ROWS: usize = 50;

/// A settings-history limit that is always one of [`HISTORY_LIMITS`].
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct HistoryLimit(u16);

impl HistoryLimit {
    pub fn new(rows: u16) -> Option<Self> {
        HISTORY_LIMITS.contains(&rows).then_some(Self(rows))
    }

    pub fn rows(self) -> u16 {
        self.0
    }
}

pub struct BatchResult {
    pub batch: read::Batch,
    pub replayed: bool,
}

pub struct Change {
    pub field: &'static str,
    pub before: String,
    pub after: String,
}

pub struct FieldIssue {
    pub field: &'static str,
    pub position: Option<u64>,
    pub reason: &'static str,
}

#[derive(Clone, Default, PartialEq)]
pub struct SettingsDraft {
    pub shop_url: String,
    pub headless: bool,
    pub mask_nik: bool,
    pub pacing: f64,
    pub jitter: f64,
    pub limited: bool,
    pub concurrency: u64,
    pub max_batch_size: usize,
    pub retention_days: u64,
    pub max_attempts: u64,
    pub waits: Vec<waits::WaitDraft>,
}

impl From<&read::Settings> for SettingsDraft {
    fn from(settings: &read::Settings) -> Self {
        Self {
            shop_url: settings.shop_url.clone(),
            headless: settings.headless,
            mask_nik: settings.mask_nik,
            pacing: settings.pacing,
            jitter: settings.jitter,
            limited: settings.concurrency.is_some(),
            concurrency: settings.concurrency.unwrap_or(1),
            max_batch_size: settings.max_batch_size,
            retention_days: settings.retention_days,
            max_attempts: settings.max_attempts,
            waits: waits::WaitDraft::of(&settings.waits),
        }
    }
}

impl SettingsDraft {
    pub fn cap(&self) -> Option<u64> {
        self.limited.then_some(self.concurrency)
    }
}

#[derive(Clone)]
pub struct OperatorDraft {
    pub id: String,
    pub name: String,
    pub table: String,
    pub active: bool,
}

impl Default for OperatorDraft {
    fn default() -> Self {
        Self {
            id: String::new(),
            name: String::new(),
            table: String::new(),
            active: true,
        }
    }
}

impl From<&read::Operator> for OperatorDraft {
    fn from(row: &read::Operator) -> Self {
        Self {
            id: row.id.clone(),
            name: row.name.clone(),
            table: row.table.clone(),
            active: row.active,
        }
    }
}

#[derive(Default)]
pub struct CredentialDraft {
    pub email: Zeroizing<String>,
    pub pin: Zeroizing<String>,
}
