#[cfg(test)]
mod correction_tests;
pub(crate) mod correction_view;
#[cfg(test)]
mod real_api_tests;
#[cfg(test)]
mod tests;
pub(crate) mod transport;
pub(crate) mod view;

use std::{collections::BTreeSet, time::Duration};

use chrono::{DateTime, Utc};
use serde::Deserialize;
use uuid::Uuid;
use zeroize::Zeroizing;

use crate::model::Problem;

pub const POLL_INTERVAL: Duration = Duration::from_secs(30);
pub const REVEAL_DURATION: Duration = Duration::from_secs(10);
/// For `Reply::Gone`. The API does not say why, so neither does the page: a settled event and one
/// whose journal is busy or unreadable look the same.
pub const EVENT_GONE: &str = "TaskBot no longer lists this event as open. It may already have a decision, or its journal cannot be read now. Check the refreshed events before you decide again.";

pub enum Action {
    Refresh,
    ClearFocus,
    Open(Uuid),
    Back,
    ShowNumber,
    HideNumber,
    Receipt(String),
    Review(Decision),
    Confirm,
    Cancel,
    Correction(CorrectionAction),
}

/// The owner's manual no-sale correction (TASKBOT_REKAP_MANUAL_CORRECTION).
pub enum CorrectionAction {
    FilterOperator(Option<String>),
    OverdueOnly(bool),
    Review(Uuid),
    Tick(String, bool),
    Continue,
    GoBack,
    Record,
    CheckWhatHappened,
    Close,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Decision {
    Sale(DateTime<Utc>),
    NoSale,
    Drain(&'static str),
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Query {
    Submit(Uuid, Uuid, String, Decision),
    Job(Uuid),
    Refresh(Option<Uuid>),
    Number(Uuid),
    Preview(Uuid),
    Correct(Correction),
    CorrectionJob(Uuid),
}

/// One correction request. The key and body stay in memory until the job is known,
/// so "Check what happened" resends exactly the same request.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Correction {
    pub key: Uuid,
    pub event: Uuid,
    pub fingerprint: String,
    pub checks: Vec<String>,
}

#[derive(Deserialize)]
pub struct Job {
    pub job_id: Uuid,
    pub status: String,
}

pub enum Reply {
    Job(Job),
    Refresh(
        Inventory,
        Option<Result<Box<Detail>, Problem>>,
        Option<CorrectionList>,
    ),
    Number(Uuid, Option<Zeroizing<String>>),
    Preview(Box<Preview>),
    /// 412: the evidence changed; the new preview.
    Stale(Box<Preview>),
    CorrectionJob(CorrectionJob),
    /// 404 `recovery_event_not_found`: the API lists no open event with this ID.
    Gone(Uuid),
    /// 409 or 422 with its code.
    Refused(String),
}

#[derive(Default)]
pub struct State {
    pub receipt: String,
    pub review: Option<Decision>,
    pub pending: Option<Query>,
    pub notice: Option<&'static str>,
    pub focus: Option<Focus>,
    pub inventory: Option<Inventory>,
    pub selection: Option<Uuid>,
    pub detail: Option<Box<Detail>>,
    pub loading: Option<Query>,
    pub inventory_problem: Option<Problem>,
    pub detail_problem: Option<Problem>,
    pub number_notice: Option<&'static str>,
    pub number: Option<Zeroizing<String>>,
    pub reveal_until: Option<Duration>,
    pub number_requested: bool,
    /// The owner asked for this number with the button, so it ends after `REVEAL_DURATION`.
    pub number_by_owner: bool,
    /// The event whose number privacy mode already asked for. It asks once: the API answers
    /// only ten of these requests in a minute.
    pub followed: Option<Uuid>,
    pub corrections: Option<CorrectionList>,
    pub filter_operator: Option<String>,
    pub overdue_only: bool,
    pub correction: Option<Flow>,
}

pub struct Focus {
    pub operator_id: String,
    pub report_reference: Option<String>,
}

impl State {
    pub fn can_decide(&self) -> bool {
        self.pending.is_none()
            && self.loading.is_none()
            && self.inventory_problem.is_none()
            && self.detail_problem.is_none()
            && self.detail.as_ref().is_some_and(|d| {
                d.actions_enabled
                    && Some(d.event.event_id) == self.selection
                    && !d.event.finishes_itself()
                    && d.operator_has_active_run.value() == Some(&false)
            })
    }

    pub fn allows(&self, decision: Decision) -> bool {
        let Some(d) = &self.detail else { return false };
        self.can_decide()
            && match (d.event.state, decision) {
                (EventState::NeedsReceiptCheck, Decision::Sale(at)) => d
                    .receipt_window
                    .value()
                    .is_some_and(|w| w.earliest <= at && at <= w.latest),
                (EventState::NeedsReceiptCheck, Decision::NoSale) => {
                    d.event.attempt_started_at.is_some()
                        && d.receipt_window.value().is_some()
                        && !d
                            .report_row
                            .value()
                            .is_some_and(|row| row.status == "completed")
                }
                (EventState::Confirmed, Decision::Drain("confirmed"))
                | (EventState::PendingDelivery, Decision::Drain("pending_delivery")) => true,
                _ => false,
            }
    }

    /// The correction list after the owner's filters.
    pub fn visible_corrections(&self) -> Vec<&Candidate> {
        self.corrections
            .iter()
            .flat_map(|list| &list.items)
            .filter(|item| {
                self.filter_operator
                    .as_ref()
                    .is_none_or(|operator| &item.operator_id == operator)
                    && (!self.overdue_only || item.overdue)
            })
            .collect()
    }

    pub fn clear_number(&mut self) {
        self.number = None;
        self.reveal_until = None;
        self.number_requested = false;
        self.number_by_owner = false;
        self.number_notice = None;
    }

    pub fn revealed_by_owner(&self) -> bool {
        self.number_by_owner || self.reveal_until.is_some()
    }
}

#[derive(Clone, Copy, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum JournalState {
    Present,
    Empty,
    Outstanding,
    Busy,
    Unreadable,
    DirectoryMissing,
    IdentityMismatch,
    #[serde(other)]
    Unknown,
}

impl JournalState {
    /// TaskBot cannot verify the journal, so it neither records nor repairs anything there.
    pub fn needs_check(self) -> bool {
        matches!(self, Self::Unreadable | Self::IdentityMismatch)
    }

    pub fn label(self) -> &'static str {
        match self {
            Self::Present => "Recovery directory available",
            Self::Empty => "Journal is empty",
            Self::Outstanding => "Outstanding journal events",
            Self::Busy => "Journal is busy",
            Self::Unreadable => "Journal is unreadable",
            Self::DirectoryMissing => "Recovery directory is missing",
            Self::IdentityMismatch => "Wrong Windows account for recovery",
            Self::Unknown => "Journal state unavailable",
        }
    }
}

#[derive(Deserialize)]
pub struct Inventory {
    pub directory_state: JournalState,
    pub has_outstanding: Option<bool>,
    pub complete: bool,
    pub operators: Vec<Operator>,
    pub other_journal_count: Option<usize>,
    pub interrupted_runs: Vec<InterruptedRun>,
    #[serde(default)]
    pub correction_enabled: bool,
}

impl Inventory {
    pub fn operator_for(&self, id: Uuid) -> Option<&str> {
        self.operators
            .iter()
            .find(|operator| operator.events.iter().any(|event| event.event_id == id))
            .map(|operator| operator.operator_id.as_str())
    }

    pub fn clear_of_events(&self) -> bool {
        self.complete
            && self.has_outstanding == Some(false)
            && self.directory_state == JournalState::Present
            && self.other_journal_count == Some(0)
            && self.operators.iter().all(|operator| {
                operator.journal_state == JournalState::Empty && operator.events.is_empty()
            })
    }
}

#[derive(Deserialize)]
pub struct Operator {
    pub operator_id: String,
    pub journal_state: JournalState,
    pub events: Vec<Event>,
}

#[derive(Deserialize)]
pub struct InterruptedRun {
    pub run_id: Uuid,
    pub operator_id: String,
    pub reason: Option<String>,
}

#[derive(Clone, Copy, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum EventState {
    NeedsReceiptCheck,
    Confirmed,
    PendingDelivery,
    #[serde(other)]
    Unknown,
}

impl EventState {
    pub fn label(self) -> &'static str {
        match self {
            Self::NeedsReceiptCheck => "Needs receipt check",
            Self::Confirmed => "Confirmed",
            Self::PendingDelivery => "Pending delivery",
            Self::Unknown => "Event state unavailable",
        }
    }
}

#[derive(Deserialize)]
pub struct Event {
    pub event_id: Uuid,
    pub state: EventState,
    pub attempt_started_at: Option<DateTime<Utc>>,
    pub attempt_finished_at: Option<DateTime<Utc>>,
    pub run_reference: Option<String>,
    pub last_four_digits: Option<String>,
    pub name: Evidence<String>,
    pub customer_type: Evidence<String>,
    /// Why Rekap settlement left the sale open, when it looked at it.
    #[serde(default)]
    pub hold_reason: Option<String>,
}

impl Event {
    /// Rekap already decided this sale, so the API refuses an answer.
    pub fn finishes_itself(&self) -> bool {
        self.hold_reason.as_deref() == Some("decision_recorded")
    }

    /// A sentence for the reasons that change what the owner does next.
    pub fn hold_text(&self) -> Option<&'static str> {
        Some(match self.hold_reason.as_deref()? {
            "decision_recorded" => {
                "Rekap already settled this sale. TaskBot records it without you."
            }
            "detail_pagination_unverified" => {
                "Rekap shows more than one sale or page for this customer. TaskBot reads only a single sale, so check the whole list in Rekap Penjualan."
            }
            "search_ambiguous" | "count_rows_ambiguous" => {
                "Rekap shows several sales that could be this one. Compare the times in Rekap Penjualan."
            }
            "count_exceeded" => {
                "Rekap shows fewer sales than TaskBot tried for this customer. Compare the times in Rekap Penjualan."
            }
            "month_boundary_unsupported" => {
                "The sale is from an earlier month. TaskBot does not record it by itself."
            }
            "negative_rule_unsatisfied" | "no_sale_switch_off" | "no_sale_rule_unset" => {
                "Rekap showed no sale. TaskBot never decides that by itself, so check it again."
            }
            _ => "Rekap did not prove what happened. Check this sale in Rekap Penjualan.",
        })
    }
}

#[derive(Deserialize)]
pub struct Evidence<T> {
    available: bool,
    value: Option<T>,
}

impl<T> Evidence<T> {
    pub fn value(&self) -> Option<&T> {
        self.value.as_ref().filter(|_| self.available)
    }
}

#[derive(Deserialize)]
pub struct Detail {
    #[serde(default)]
    pub actions_enabled: bool,
    pub operator_id: String,
    pub event: Event,
    pub attempt_window: Evidence<AttemptWindow>,
    pub run: Evidence<RunEvidence>,
    pub report_row: Evidence<ReportRow>,
    pub customer_row: Evidence<CustomerRow>,
    pub operator_has_active_run: Evidence<bool>,
    pub receipt_window: Evidence<ReceiptWindow>,
    pub delivery_receipt: DeliveryReceipt,
}

#[derive(Deserialize)]
pub struct AttemptWindow {
    pub started_at: Option<DateTime<Utc>>,
    pub finished_at: Option<DateTime<Utc>>,
}

#[derive(Deserialize)]
pub struct RunEvidence {
    pub reference: String,
    pub status: Evidence<String>,
    pub link: Option<String>,
}

#[derive(Deserialize)]
pub struct ReportRow {
    pub status: String,
    pub started_at: DateTime<Utc>,
    pub finished_at: DateTime<Utc>,
}

#[derive(Deserialize)]
pub struct CustomerRow {
    pub name: Option<String>,
    pub customer_type: Option<String>,
    pub updated_at: Option<DateTime<Utc>>,
    pub status_description: Option<String>,
    pub status_code: Option<i64>,
    pub last_transaction_at: Option<DateTime<Utc>>,
    pub quota: Option<i64>,
}

#[derive(Deserialize)]
pub struct ReceiptWindow {
    pub earliest: DateTime<Utc>,
    pub latest: DateTime<Utc>,
    pub inclusive: bool,
}

#[derive(Deserialize)]
pub struct DeliveryReceipt {
    pub policy: String,
}

// --- Manual correction ------------------------------------------------------------------

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Step {
    Loading,
    Review,
    Confirm,
    Sending,
    Unsure,
    Waiting,
    Done,
    /// The API no longer lists the event. Only a refresh or a new review goes on from here.
    Gone,
}

pub struct Flow {
    pub event_id: Uuid,
    pub step: Step,
    pub preview: Option<Box<Preview>>,
    pub ticked: BTreeSet<String>,
    pub request: Option<Correction>,
    pub job: Option<CorrectionJob>,
    pub refusal: Option<String>,
    pub stale: bool,
    pub problem: Option<Problem>,
}

impl Flow {
    pub fn new(event_id: Uuid) -> Self {
        Self {
            event_id,
            step: Step::Loading,
            preview: None,
            ticked: BTreeSet::new(),
            request: None,
            job: None,
            refusal: None,
            stale: false,
            problem: None,
        }
    }

    /// Continue needs an allowed action and every required check ticked.
    pub fn can_continue(&self) -> bool {
        self.step == Step::Review && self.ready()
    }

    pub fn ready(&self) -> bool {
        self.preview.as_ref().is_some_and(|preview| {
            preview.candidate.actions.no_sale.allowed
                && !preview.required_checks.is_empty()
                && preview
                    .required_checks
                    .iter()
                    .all(|check| self.ticked.contains(check))
        })
    }
}

#[derive(Deserialize)]
pub struct CorrectionList {
    pub enabled: bool,
    pub items: Vec<Candidate>,
}

#[derive(Deserialize)]
pub struct Candidate {
    pub event_id: Uuid,
    pub operator_id: String,
    pub state: String,
    pub attempt_started_at: Option<DateTime<Utc>>,
    pub attempt_finished_at: Option<DateTime<Utc>>,
    pub overdue: bool,
    pub last_four_digits: Option<String>,
    pub run: CorrectionRun,
    pub rekap: CorrectionRekap,
    pub batch: Option<CorrectionBatch>,
    pub hold: Option<CorrectionHold>,
    pub report_row: String,
    pub pending_job: Option<PendingJob>,
    pub actions: CorrectionActions,
}

#[derive(Deserialize)]
pub struct CorrectionRun {
    pub report_run_reference: Option<String>,
    pub status: Option<String>,
}

#[derive(Deserialize)]
pub struct CorrectionRekap {
    pub source: String,
    pub verdict: Option<String>,
    pub reason: Option<String>,
    pub checked_at: Option<DateTime<Utc>>,
}

#[derive(Deserialize)]
pub struct CorrectionBatch {
    pub state: String,
    pub attempts: i64,
}

#[derive(Deserialize)]
pub struct CorrectionHold {
    pub outcome: String,
    pub acknowledged: bool,
}

#[derive(Deserialize)]
pub struct PendingJob {
    pub state: String,
}

#[derive(Deserialize)]
pub struct CorrectionActions {
    pub no_sale: ActionState,
}

#[derive(Deserialize)]
pub struct ActionState {
    pub allowed: bool,
    pub refusal: Option<String>,
    pub not_before: Option<DateTime<Utc>>,
}

#[derive(Deserialize)]
pub struct Change {
    pub target: String,
    pub before: String,
    pub after: String,
    pub detail: Option<String>,
}

#[derive(Deserialize)]
pub struct Preview {
    pub candidate: Candidate,
    pub changes: Vec<Change>,
    pub unchanged: Vec<String>,
    pub warnings: Vec<String>,
    pub required_checks: Vec<String>,
    pub fingerprint: String,
}

#[derive(Clone, Deserialize)]
pub struct CorrectionJob {
    pub job_id: Uuid,
    pub event_id: Uuid,
    pub status: String,
    pub result_code: Option<String>,
    pub changes: Vec<String>,
}

/// A refusal or result code as a sentence the owner can act on.
pub fn refusal_text(code: &str) -> &'static str {
    match code {
        "start_time_missing" => {
            "This event has no valid start time. Leave it open and review it with the owner."
        }
        "operator_busy" => "The operator has a run. Try again after the run.",
        "already_settled" => "This sale already has a decision.",
        "pending_delivery" => {
            "This event already has an outcome. Deliver recorded outcomes instead."
        }
        "too_recent" => "Wait until 60 minutes after the attempt, then check Rekap again.",
        "report_row_ambiguous" => "Several report rows match this attempt. Leave it open.",
        "run_ambiguous" => "The run of this event cannot be verified. Leave it open.",
        "correction_in_progress" => "Another correction for this event is in progress.",
        "journal_unavailable" => {
            "TaskBot cannot use this operator's journal now, so nothing was changed. Refresh, check the journal's state on this page, then decide again."
        }
        "prerequisites_missing" => "The database needs migration 009 before corrections.",
        "evidence_changed" => "The evidence changed since your review.",
        "checks_incomplete" => "Tick every check you did in Rekap Penjualan.",
        "switch_off" => "Manual correction is off for the worker. Nothing was changed.",
        "queue_expired" => "The worker did not start within 10 minutes. Nothing was changed.",
        "cancelled" => "Cancelled. Nothing was changed.",
        "check_required" => "The worker stopped during the change. Review the event before acting.",
        _ => "Refused. Refresh and review the event again.",
    }
}

pub fn check_text(check: &str) -> &'static str {
    match check {
        "rekap_day_checked" => {
            "I opened this operator's Rekap Penjualan for the attempt's WIB day."
        }
        "full_number_searched" => "I searched the full customer number.",
        "no_row_in_window" => "No sale row lies in the attempt window.",
        "matching_row_explained" => "I explained the row that Rekap showed for this attempt.",
        _ => "Unknown check",
    }
}

pub fn warning_text(warning: &str) -> &'static str {
    match warning {
        "rekap_found_match" => "Rekap showed a row that looked like this sale.",
        "report_row_missing" => "The report has no row to correct for this attempt.",
        "no_rekap_check" => "TaskBot never checked Rekap for this attempt.",
        _ => "Check this event carefully.",
    }
}
