#[cfg(test)]
mod tests;
pub(crate) mod transport;
pub(crate) mod view;

use std::{collections::BTreeMap, time::Duration};

use chrono::{DateTime, Utc};
use serde::{Deserialize, Serialize};
use uuid::Uuid;
use zeroize::{Zeroize, Zeroizing};

use crate::model::Problem;

pub const PAGE_SIZE: usize = 25;
pub const MAX_SELECTION: usize = 100;
pub const FRESH_FOR: Duration = Duration::from_secs(20);

#[derive(Clone, Copy, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum Area {
    Inside,
    Outside,
}

impl Area {
    pub fn label(self) -> &'static str {
        match self {
            Self::Inside => "Inside Lowokwaru",
            Self::Outside => "Outside Lowokwaru",
        }
    }
}

#[derive(Clone, Copy, Deserialize, PartialEq, Eq)]
pub enum Table {
    #[serde(rename = "OPERATOR_1")]
    First,
    #[serde(rename = "OPERATOR_2")]
    Second,
}

impl Table {
    pub fn label(self) -> &'static str {
        match self {
            Self::First => "OPERATOR_1",
            Self::Second => "OPERATOR_2",
        }
    }

    pub fn other(self) -> Self {
        match self {
            Self::First => Self::Second,
            Self::Second => Self::First,
        }
    }
}

#[derive(Clone, Copy, Deserialize, PartialEq, Eq)]
pub struct Allocation {
    pub inside: [u64; 2],
    pub outside: [u64; 2],
}

impl Allocation {
    pub fn after(self, selections: &BTreeMap<String, Selection>) -> Option<Self> {
        let mut result = self;
        for selection in selections.values() {
            let area = match selection.area {
                Area::Inside => &mut result.inside,
                Area::Outside => &mut result.outside,
            };
            let count = &mut area[usize::from(selection.remove == Table::Second)];
            *count = count.checked_sub(1)?;
        }
        Some(result)
    }
}

#[derive(Deserialize)]
pub struct Side {
    pub updated_at: Option<DateTime<Utc>>,
    pub last_transaction_at: Option<DateTime<Utc>>,
    pub previous_transaction_at: Option<DateTime<Utc>>,
    pub quota: Option<i64>,
    pub status_code: Option<i64>,
    pub status_description: Option<String>,
}

#[derive(Deserialize)]
pub struct Pair {
    pub pair_id: String,
    #[serde(deserialize_with = "crate::wire::customer_text")]
    pub nik: Zeroizing<String>,
    pub area: Area,
    pub keep_table: Option<Table>,
    pub safe: bool,
    pub held_reason: Option<String>,
    pub operator_1: Side,
    pub operator_2: Side,
}

impl Pair {
    pub fn removable(&self) -> Option<Table> {
        if self.safe && self.held_reason.is_none() {
            self.keep_table.map(Table::other)
        } else {
            None
        }
    }

    pub fn has_full_number(&self) -> bool {
        self.nik.len() == 16 && self.nik.bytes().all(|byte| byte.is_ascii_digit())
    }

    pub fn number_label(&self, reveal: bool) -> &str {
        if reveal && self.has_full_number() {
            &self.nik
        } else {
            "••••••••••••••••"
        }
    }
}

#[derive(Deserialize)]
pub struct Preview {
    pub snapshot_id: String,
    pub total: usize,
    pub limit: usize,
    pub offset: usize,
    pub allocation: Allocation,
    pub rows: Vec<Pair>,
    #[serde(skip)]
    pub reveal_version: Option<u64>,
}

impl Preview {
    pub fn clear_numbers(&mut self) {
        self.reveal_version = None;
        for pair in &mut self.rows {
            pair.nik.zeroize();
        }
    }
}

pub struct Selection {
    pub area: Area,
    pub remove: Table,
    pub approved: bool,
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Approval {
    pub pair_id: String,
    pub operator_approved: bool,
}

#[derive(Deserialize)]
pub struct Plan {
    pub plan_id: Uuid,
    pub created_at: DateTime<Utc>,
    pub expires_at: DateTime<Utc>,
    pub selected_count: usize,
    pub allocation_before: Allocation,
    pub allocation_after: Allocation,
}

pub struct Review {
    pub plan: Plan,
    pub deadline: Duration,
    pub seconds_left: u64,
    pub exact_deletions: bool,
    pub cli_stopped: bool,
}

pub struct Recovery {
    pub plan_id: Uuid,
    pub cli_stopped: bool,
}

#[derive(Clone, Copy, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum JobStatus {
    Queued,
    Succeeded,
    Refused,
    Cancelled,
}

#[derive(Deserialize)]
pub struct Deleted {
    #[serde(rename = "OPERATOR_1")]
    pub first: u64,
    #[serde(rename = "OPERATOR_2")]
    pub second: u64,
}

#[derive(Deserialize)]
pub struct JobResult {
    pub code: Option<String>,
    pub outstanding_folders: Option<u64>,
    pub deleted: Option<Deleted>,
    pub allocation_before: Option<Allocation>,
    pub allocation_after: Option<Allocation>,
}

#[derive(Deserialize)]
pub struct Job {
    pub job_id: Uuid,
    pub plan_id: Uuid,
    pub status: JobStatus,
    #[serde(default)]
    pub admission_wait_polls: u64,
    pub result: Option<JobResult>,
    // Only the count is needed on this screen. Skip identifiers in the result.
    #[serde(
        default,
        deserialize_with = "reappeared_count",
        rename = "reappeared_pairs"
    )]
    pub reappeared: Option<usize>,
}

fn reappeared_count<'de, D: serde::Deserializer<'de>>(d: D) -> Result<Option<usize>, D::Error> {
    Option::<Vec<serde::de::IgnoredAny>>::deserialize(d).map(|rows| rows.map(|rows| rows.len()))
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Query {
    Preview {
        offset: usize,
        snapshot: Option<String>,
    },
    Check,
    Reveal(u64),
    Plan {
        snapshot: String,
        approvals: Vec<Approval>,
        key: Uuid,
    },
    Confirm {
        plan_id: Uuid,
        key: Uuid,
    },
    Recover {
        plan_id: Uuid,
        key: Uuid,
    },
    Job(Uuid),
    Cancel(Uuid),
}

impl Query {
    pub fn writing(&self) -> bool {
        matches!(
            self,
            Self::Plan { .. } | Self::Confirm { .. } | Self::Recover { .. } | Self::Cancel(_)
        )
    }

    pub fn confirming(&self) -> bool {
        matches!(self, Self::Confirm { .. } | Self::Recover { .. })
    }
}

pub enum Reply {
    Preview(Preview),
    Checked,
    Reveal(bool),
    Plan(Plan),
    Job(Job),
    Blocked(Issue),
    ConfirmationRefused(&'static str),
}

#[derive(Clone, Copy, PartialEq, Eq)]
pub enum Issue {
    Api(Problem),
    NotInstalled,
    Stale,
    Refused(&'static str),
    ConfirmUnknown,
}

impl Issue {
    pub fn label(self) -> &'static str {
        match self {
            Self::Api(Problem::PreviewUnavailable) => "Check the read-only preview login.",
            Self::Api(problem) => problem.label(),
            Self::NotInstalled => {
                "Deduplication is unavailable. Ask the owner to install migration 006 and check its grants."
            }
            Self::Stale => "The preview changed. Load a fresh preview and select the pairs again.",
            Self::Refused(reason) => reason,
            Self::ConfirmUnknown => {
                "The confirmation outcome is unknown. Keep the CLI stopped and check what happened."
            }
        }
    }
}

pub enum Action {
    Load,
    CheckAccess,
    Page(bool),
    Select(String, bool),
    Approve(String, bool),
    Reveal(bool),
    Prepare,
    ExactDeletions(bool),
    CliStopped(bool),
    Confirm,
    RecoveryCliStopped(bool),
    Recover,
    JobStatus,
    Cancel,
}

#[derive(Default)]
pub struct State {
    pub preview: Option<Preview>,
    pub selections: BTreeMap<String, Selection>,
    pub review: Option<Review>,
    pub recovery: Option<Recovery>,
    pub job: Option<Job>,
    pub issue: Option<Issue>,
    pub busy: bool,
    pub writing: bool,
    pub fresh: bool,
    pub reveal_until: Option<Duration>,
}

impl State {
    pub fn can_write(&self) -> bool {
        self.fresh && !self.busy
    }

    pub fn can_prepare(&self) -> bool {
        self.can_write()
            && self.review.is_none()
            && self.recovery.is_none()
            && self.job.is_none()
            && self.preview.is_some()
            && !self.selections.is_empty()
            && self.selections.values().all(|selection| selection.approved)
    }

    pub fn can_confirm(&self) -> bool {
        self.can_write()
            && self.recovery.is_none()
            && self.review.as_ref().is_some_and(|review| {
                review.seconds_left != 0 && review.exact_deletions && review.cli_stopped
            })
    }

    pub fn can_recover(&self) -> bool {
        self.can_write()
            && self
                .recovery
                .as_ref()
                .is_some_and(|recovery| recovery.cli_stopped)
    }

    pub fn can_cancel(&self) -> bool {
        self.can_write()
            && self
                .job
                .as_ref()
                .is_some_and(|job| job.status == JobStatus::Queued)
    }
}

pub fn reason(code: &str) -> &'static str {
    match code {
        "missing_update_time" => "An update timestamp is missing.",
        "tied_update_time" => "Both update timestamps are the same.",
        "newer_sale_on_older_row" => "The older row has a more recent sale.",
        "journal_unavailable" => "The worker could not verify the recovery journals.",
        "journal_events_outstanding" | "journal_event_outstanding" => {
            "Recovery journals still contain outstanding events."
        }
        "journal_busy" | "maintenance_busy" => {
            "The worker could not obtain maintenance access. Wait for the other work to finish."
        }
        "journal_changed" => "The recovery journal directory changed during the check.",
        "active_runs" | "dedupe_active_runs" => "Wait for queued and running sales to finish.",
        "pending_batch_items" | "dedupe_pending_batch" => {
            "An affected row still has a pending batch item."
        }
        "plan_expired" | "dedupe_plan_expired" => "The plan expired. Load a fresh preview.",
        "dedupe_plan_used" => "This plan has already been used.",
        "dedupe_plan_not_found" | "plan_obsolete" => {
            "The plan is no longer available. Load a fresh preview."
        }
        "dedupe_job_not_found" => "This job is no longer available.",
        "dedupe_job_not_queued" => "The job can no longer be cancelled. Refresh its status.",
        "operator_registry_incomplete" => "Both operator tables need registry entries.",
        "operator_registry_changed" | "destination_changed" => {
            "The operator registry or database destination changed."
        }
        "selected_pair_changed" | "selected_pair_missing" | "keeper_changed" => {
            "A selected pair changed after the preview."
        }
        "selected_pair_is_held" | "pair_held_or_missing" => {
            "A selected pair is no longer eligible."
        }
        "unselected_or_held_pair_changed" => {
            "An unselected or held pair changed after the preview."
        }
        "selected_pair_approval_changed" | "invalid_selection" | "invalid_pair_selection" => {
            "The selection or its operator approvals could not be verified."
        }
        "allocation_count_mismatch" | "archive_count_mismatch" | "delete_count_mismatch" => {
            "The worker could not verify the row counts."
        }
        "database_lock_timeout" => "The database locks could not be obtained in time.",
        "database_statement_timeout" | "transaction_deadline" => {
            "The database exceeded the maintenance time limit."
        }
        "database_connection_lost" => "The worker lost its database connection.",
        "unsupported_postgresql_version" => "Deduplication requires PostgreSQL 17 or newer.",
        "unsupported_table_schema" => "The operator table schema failed its safety checks.",
        "writer_permissions" => "Check the maintenance writer’s database permissions.",
        "database_error" | "dedupe_error" => "The worker could not complete its database checks.",
        "idempotency_key_reused" => "The request key was already used with a different selection.",
        "cancelled_by_owner" => "The owner cancelled this job before deletion.",
        _ => "The server reported a refusal. Check the job with the owner.",
    }
}
