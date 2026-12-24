mod write;
pub use write::{EditIntent, WriteAction, WriteCompletion, WriteIssue, WriteJob, WriteSuccess};
mod anomaly_shell;
mod browse;
mod customers;
mod db2_shell;
mod dedupe;
mod diagnostics;
mod maintenance_shell;
mod owner_action_shell;
mod privacy;
mod recovery;
mod rekap_capture_shell;
mod run_queue;
mod search;
mod session_export_shell;
mod standalone_runs;
pub(crate) use browse::valid_operator_id;
pub use browse::{BrowseIntent, Docs, LocalAction};
pub mod write_policy;

use std::{
    collections::{HashMap, HashSet},
    sync::Arc,
    time::Duration,
};

use chrono::{DateTime, Utc};
use zeroize::{Zeroize, Zeroizing};

use crate::{model::*, wire::BatchCreate};

pub const HISTORY_LIMIT: usize = 100;
pub const BATCH_LIST_LIMIT: usize = 100;
const POLL_INTERVAL: Duration = Duration::from_secs(10);
const ACTIVE_INTERVAL: Duration = Duration::from_secs(3);

pub struct Clock {
    pub elapsed: Duration,
    pub utc: DateTime<Utc>,
}

pub enum Intent {
    Unlock,
    Lock,
    Navigate(Page),
    Theme(Theme),
    /// Privacy mode for every page: true hides customer numbers.
    Privacy(bool),
    HoldLabel(crate::hold::label::HoldLabel),
    Backdrop(crate::doodle::Backdrop),
    AcceptPaste,
    ClearPaste,
    Browse(BrowseIntent),
    Customers(crate::customer::Action),
    Search(crate::search::Action),
    Dedupe(crate::dedupe::Action),
    Recovery(crate::recovery::Action),
    RecoveryForRun(crate::recovery::Focus),
    StandaloneRuns(crate::standalone_runs::Action),
    Db2(crate::db2_preview::Action),
    Anomaly(crate::anomaly::Action),
    Maintenance(crate::maintenance::Action),
    OwnerAction(crate::owner_action::Action),
    SessionExport(crate::session_export::Action),
    RekapCapture(crate::rekap_capture::Action),
    Summary(crate::runs::summary::Action),
    PrepareBatch(uuid::Uuid),
    PrepareBatches,
    RunQueue(crate::run_queue::Action),
    UseSaved,
    ForgetToken,
    ApplyOrigin,
    OpenDoc(&'static str),
    CheckApiDocs,
    Edit(EditIntent),
}

pub struct Poll {
    pub query: crate::read::Query,
    pub summary: crate::runs::summary::Request,
    /// Privacy mode is off: read the customer numbers that the API allows, and under which
    /// settings, also on pages that otherwise never read them.
    pub numbers: bool,
    pub finished_totals: Arc<HashMap<uuid::Uuid, Counts>>,
    pub generation: u64,
    pub session: u64,
    pub token: Arc<Zeroizing<String>>,
    pub day: chrono::NaiveDate,
}

pub struct DashboardData {
    pub operators: Vec<OperatorRow>,
    pub batches: Vec<BatchRow>,
    pub batches_capped: bool,
    pub history: Vec<HistoryRun>,
    pub history_capped: bool,
    pub worker: Option<crate::model::WorkerReading>,
    pub evidence: Option<Box<crate::runs::evidence::Evidence>>,
}

pub enum Payload {
    Dashboard(DashboardData),
    Read(Box<crate::read::Data>),
}

pub struct Completion {
    pub generation: u64,
    pub session: u64,
    pub day: chrono::NaiveDate,
    pub result: Result<Payload, Problem>,
}

#[derive(Default)]
pub struct Controller {
    pub model: Model,
    pub drafts: Drafts,
    token: Option<Arc<Zeroizing<String>>>,
    session: u64,
    generation: u64,
    in_flight: Option<u64>,
    due: Duration,
    failures: u32,
    customer_pending: bool,
    search_pending: Option<crate::search::Query>,
    dedupe_pending: Option<crate::dedupe::Query>,
    anomaly_request: Option<crate::anomaly::Request>,
    maintenance_request: Option<crate::maintenance::Request>,
    session_export_request: Option<crate::session_export::Request>,
    rekap_capture_request: Option<crate::rekap_capture::Request>,
    db2_request: Option<crate::db2_preview::Request>,
    /// Same-day comparisons to discard on the API after Lock, with the token they need.
    db2_discards: Vec<(Arc<Zeroizing<String>>, crate::db2_preview::Request)>,
    dedupe_active: Option<crate::dedupe::Query>,
    dedupe_verified: Option<Duration>,
    dedupe_confirmation: Option<(uuid::Uuid, uuid::Uuid)>,
    remember_pending: bool,
    vault_session: bool,
    queued_write: Option<WriteJob>,
    interrupted_write: bool,
    interrupted_dedupe: bool,
    retained_batch: Option<write_policy::BatchSubmission>,
    settings_edit: Option<write::SettingsEdit>,
    operator_baseline: Option<crate::edit::OperatorDraft>,
    last_success_at: Option<Duration>,
    finished_totals: Arc<HashMap<uuid::Uuid, Counts>>,
    diagnostics_asked: Option<u64>,
    /// The window was hidden while a reveal check was in flight. Its answer must not open
    /// numbers after the window comes back.
    reveal_void: bool,
}

impl Controller {
    pub fn backend_auth(&self) -> crate::backend::Auth {
        self.token
            .clone()
            .map(|token| (self.model.origin.clone(), token))
    }

    pub fn session(&self) -> u64 {
        self.session
    }

    /// What one read of the holds route said; a reply from an earlier session is dropped.
    pub fn set_holds(&mut self, session: u64, reading: crate::hold::status::Reading) {
        if session != self.session {
            return;
        }
        match reading {
            crate::hold::status::Reading::Off => {
                self.model.holds_enabled = false;
                self.model.holds = None;
            }
            crate::hold::status::Reading::On(status) => {
                self.model.holds_enabled = true;
                self.model.holds = Some(status);
            }
        }
    }

    pub fn dispatch(&mut self, intent: Intent, clock: &Clock) {
        // Hiding numbers never waits for a write.
        if let Intent::Privacy(on) = intent {
            self.set_privacy(on);
            return;
        }
        if self.model.dedupe.writing && matches!(intent, Intent::Navigate(_)) {
            return;
        }
        if self.model.editor.busy && !matches!(intent, Intent::Lock) {
            if matches!(intent, Intent::AcceptPaste) {
                self.drafts.incoming_paste = None;
            }
            self.drafts.search_paste = None;
            return;
        }
        match intent {
            Intent::Edit(intent) => self.edit(intent, clock),
            Intent::PrepareBatch(id) => self.prepare_batch(id, clock),
            Intent::PrepareBatches => {
                let picks = self.drafts.batch_picks.clone();
                self.prepare_batches(picks, clock);
            }
            Intent::RunQueue(action) => self.run_queue_action(action, clock),
            Intent::Unlock => {
                let mut token = std::mem::take(&mut self.drafts.token);
                if token.trim().is_empty() {
                    return;
                }
                if token.trim().len() != token.len() {
                    token = Zeroizing::new(token.trim().to_owned());
                }
                let remember = self.drafts.remember;
                self.lock();
                self.remember_pending = remember;
                self.token = Some(Arc::new(token));
                self.model.unlocked = true;
                if std::mem::take(&mut self.interrupted_write) {
                    self.model.local_notice = Some(
                        "A save was in progress when the session locked. Check the result before retrying. For batches, review the operator's existing open batches.",
                    );
                }
                if std::mem::take(&mut self.interrupted_dedupe) {
                    self.model.local_notice = Some(
                        "A deduplication job may still run. Keep the CLI stopped and check its outcome before starting another job.",
                    );
                }
                self.reset_customers(clock);
                self.reset_search();
                self.reset_dedupe(false);
                self.due = clock.elapsed;
            }
            Intent::Lock => self.lock(),
            Intent::Navigate(page) => {
                self.close_editor();
                self.model.run_queue.review = None;
                self.model.run_queue.cancel = None;
                self.model.run_queue.setup = None;
                self.drafts.queue = Default::default();
                self.drafts.batch_picks.clear();
                self.model.page = page;
                self.reset_customers(clock);
                self.reset_search();
                self.reset_dedupe(true);
                self.model.recovery = Default::default();
                self.model.standalone_runs.leave();
                self.drafts.db2.leave();
                self.db2_request = None;
                self.leave_anomaly();
                self.model.maintenance.leave();
                self.model.session_export.leave();
                self.drafts.rekap_capture.leave();
                self.drafts.owner_action.leave();
                self.model.browse = crate::read::Browse::default();
                self.model.paste = PasteDraft::default();
                self.query_changed(true, clock);
            }
            Intent::Browse(intent) => self.browse_intent(intent, clock),
            Intent::Customers(action) => self.customer_action(action, clock),
            Intent::Search(action) => self.search_action(action, clock),
            Intent::Dedupe(action) => self.dedupe_action(action, clock),
            Intent::Recovery(action) => self.recovery_action(action, clock),
            Intent::RecoveryForRun(focus) => {
                self.dispatch(Intent::Navigate(Page::Recovery), clock);
                self.model.recovery.focus = Some(focus);
            }
            Intent::StandaloneRuns(action) => self.standalone_runs_action(action, clock),
            Intent::Db2(action) => self.db2_action(action),
            Intent::Anomaly(action) => self.anomaly_action(action, clock),
            Intent::Maintenance(action) => self.maintenance_action(action),
            Intent::OwnerAction(action) => self.owner_action(action),
            Intent::SessionExport(action) => self.session_export_action(action),
            Intent::RekapCapture(action) => self.rekap_capture_action(action),
            Intent::Summary(action) => {
                use crate::runs::summary::{Action, Selection};
                if self.model.browse.run.is_none() {
                    return;
                }
                let summary = &mut self.model.run_summary;
                match action {
                    Action::Reveal(reveal) => {
                        summary.reveal = reveal
                            && self.in_flight.is_none()
                            && !self.model.stale
                            && !summary.stale
                            && summary.page_current
                            && summary.page.as_ref().is_some_and(|page| page.allows_reveal);
                        return;
                    }
                    Action::Open(group) => {
                        summary.change_selection(Some(Selection { group, offset: 0 }))
                    }
                    Action::Close => summary.change_selection(None),
                    Action::Offset(offset) => {
                        let Some(mut selection) = summary.selection.clone() else {
                            return;
                        };
                        selection.offset = offset;
                        summary.change_selection(Some(selection));
                    }
                }
                self.query_changed(false, clock);
            }
            Intent::UseSaved
            | Intent::ForgetToken
            | Intent::ApplyOrigin
            | Intent::OpenDoc(_)
            | Intent::CheckApiDocs
            | Intent::Privacy(_) => {}
            Intent::Theme(theme) => self.model.theme = theme,
            Intent::HoldLabel(label) => self.model.hold_label = label,
            Intent::Backdrop(level) => self.model.backdrop = level,
            Intent::AcceptPaste => {
                let Some(text) = self.drafts.incoming_paste.take() else {
                    return;
                };
                if self.model.editor.batch_ambiguous {
                    return;
                }
                self.model.editor.batch_confirm = false;
                self.model.editor.issues.clear();
                self.model.paste.text = text;
                let raw = self.model.paste.text.as_str();
                let mut bytes = ByteCount::default();
                // Use the same serializer and envelope as the eventual request, without an allocated body.
                serde_json::to_writer(
                    &mut bytes,
                    &BatchCreate {
                        customer_numbers: raw,
                    },
                )
                .expect("counting writer cannot fail");
                self.model.paste.metrics = Some(PasteMetrics {
                    entries: if raw.is_empty() {
                        0
                    } else {
                        raw.split(',').count()
                    },
                    characters: raw.chars().count(),
                    json_bytes: bytes.0,
                });
            }
            Intent::ClearPaste => self.model.paste = PasteDraft::default(),
        }
    }

    fn lock(&mut self) {
        self.model.privacy.turn_on();
        // Kept until the DB2 screen's open comparisons are queued for discard below.
        let discard_token = self.token.clone();
        self.interrupted_write |= self.model.editor.busy;
        let queue_reconcile = self.model.run_queue.reconcile
            || self.model.run_queue.retry.is_some()
            || self.model.run_queue.pending_submission;
        self.model.run_queue = crate::run_queue::State {
            retry: self.model.run_queue.retry.take(),
            reconcile: queue_reconcile,
            ..Default::default()
        };
        self.drafts.queue = Default::default();
        self.drafts.batch_picks.clear();
        self.interrupted_dedupe |= self.dedupe_confirmation.is_some()
            || self
                .model
                .dedupe
                .job
                .as_ref()
                .is_some_and(|job| job.status == crate::dedupe::JobStatus::Queued);
        self.session += 1;
        self.model.holds = None;
        self.model.holds_enabled = false;
        self.in_flight = None;
        self.token = None;
        self.failures = 0;
        self.customer_pending = false;
        self.model.customers = crate::customer::Browse::default();
        self.drafts.customer_day.clear();
        self.model.unlocked = false;
        self.reset_search();
        self.reset_dedupe(false);
        self.model.recovery = Default::default();
        self.model.standalone_runs = Default::default();
        self.model.diagnostics = Default::default();
        self.diagnostics_asked = None;
        self.db2_lock(discard_token);
        self.drafts.anomaly.lock();
        self.anomaly_request = None;
        self.maintenance_lock();
        self.session_export_lock();
        self.rekap_capture_lock();
        self.drafts.owner_action.lock();
        self.close_editor();
        self.queued_write = None;
        self.retained_batch = None;
        self.model.editor = crate::edit::Editor::default();
        self.drafts.token.zeroize();
        self.drafts.incoming_paste = None;
        self.drafts.run_operator.clear();
        self.model.batch_limit = None;
        self.model.browse = crate::read::Browse::default();
        self.model.run_summary = crate::runs::summary::State::default();
        self.model.read = None;
        self.drafts.remember = false;
        self.model.local_notice = None;
        self.remember_pending = false;
        self.vault_session = false;
        self.model.paste = PasteDraft::default();
        self.model.snapshot = None;
        self.model.problem = None;
        self.model.checked_at = None;
        self.model.last_success = None;
        self.model.stale = false;
        self.last_success_at = None;
        self.finished_totals = Arc::default();
    }

    pub fn advance(&mut self, clock: &Clock, visible: bool) -> Option<Poll> {
        self.tick_dedupe(clock, visible);
        self.maintenance_tick(clock, visible);
        self.session_export_tick(clock, visible);
        self.rekap_capture_tick(clock, visible);
        self.owner_action_tick(clock, visible);
        if visible {
            self.model.privacy.tick(clock.elapsed);
        } else {
            self.conceal();
        }
        if self
            .model
            .recovery
            .reveal_until
            .is_some_and(|end| clock.elapsed >= end)
        {
            self.model.recovery.clear_number();
        }
        if self
            .model
            .search
            .reveal_until
            .is_some_and(|deadline| clock.elapsed >= deadline)
        {
            self.model.search.reveal = false;
            self.model.search.reveal_until = None;
        }
        self.model.stale = !matches!(self.model.page, Page::CustomerSearch | Page::Deduplication)
            && self.last_success_at.is_some_and(|last| {
                self.model.problem.is_some() || clock.elapsed >= last + self.interval() * 2
            });
        if self.model.stale {
            self.model.run_summary.reveal = false;
            self.hide_report();
        }
        let token = Arc::clone(self.token.as_ref()?);
        if !visible
            || self.model.editor.busy
            || self.in_flight.is_some()
            || clock.elapsed < self.due
        {
            return None;
        }
        // Reveal is limited to one fetched snapshot. Drop it before polling again.
        if self.model.browse.reveal_report && !self.model.browse.load_report {
            self.hide_report();
        }
        let query = self.query()?;
        if matches!(query, crate::read::Query::Customers(_)) {
            self.customer_pending = false;
        }
        if matches!(query, crate::read::Query::Search(_)) {
            self.search_pending = None;
        }
        if let crate::read::Query::Dedupe(query) = &query {
            self.dedupe_dispatched(query);
        }
        if let crate::read::Query::Recovery(query) = &query {
            self.model.recovery.loading = Some(query.clone());
            if let crate::recovery::Query::Submit(key, ..) = query {
                // Even on a lost response only GET the job, never repeat a POST.
                self.model.recovery.pending = Some(crate::recovery::Query::Job(*key));
            }
        }
        if matches!(query, crate::read::Query::StandaloneRuns(_)) {
            self.model.standalone_runs.loading = true;
        }
        self.generation += 1;
        self.in_flight = Some(self.generation);
        if self.model.run_summary.selection.is_some() {
            self.model.run_summary.page_current = false;
        }
        Some(Poll {
            query,
            summary: self.model.run_summary.request(),
            numbers: !self.model.privacy.is_on(),
            finished_totals: Arc::clone(&self.finished_totals),
            token,
            session: self.session,
            generation: self.generation,
            day: wib(clock.utc).date_naive(),
        })
    }

    pub fn wake_after(&self, clock: &Clock) -> Option<Duration> {
        let poll = (self.model.unlocked
            && !self.model.editor.busy
            && self.in_flight.is_none()
            && self.query().is_some())
        .then_some(self.due);
        let stale = self
            .last_success_at
            .filter(|_| {
                !matches!(self.model.page, Page::CustomerSearch | Page::Deduplication)
                    && !self.model.stale
            })
            .map(|last| last + self.interval() * 2);
        poll.into_iter()
            .chain(stale)
            .chain(self.model.search.reveal_until)
            .chain(self.dedupe_wake(clock))
            .chain(self.maintenance_wake(clock))
            .chain(self.session_export_wake())
            .chain(self.rekap_capture_wake())
            .chain(self.drafts.owner_action.wake())
            .chain(self.model.recovery.reveal_until)
            .chain(self.model.privacy.wake())
            .min()
            .map(|due| due.saturating_sub(clock.elapsed))
    }

    fn interval(&self) -> Duration {
        if self.model.page == Page::Recovery {
            return crate::recovery::POLL_INTERVAL;
        }
        if self.standalone_runs_shown() {
            let state = &self.model.standalone_runs;
            if state
                .detail
                .as_ref()
                .is_some_and(|d| d.status == crate::standalone_runs::RunState::Running)
                || state.list.as_ref().is_some_and(|l| {
                    l.rows
                        .iter()
                        .any(|r| r.status == crate::standalone_runs::RunState::Running)
                })
            {
                return ACTIVE_INTERVAL;
            }
            return crate::standalone_runs::POLL_INTERVAL;
        }
        let active = |status| matches!(status, RunStatus::Queued | RunStatus::Running);
        let active_runs = match self.model.read.as_ref() {
            Some(crate::read::Data::Run(detail)) => active(detail.run.status),
            Some(crate::read::Data::Runs(rows)) => rows.iter().any(|row| active(row.status)),
            _ if self.model.page == Page::Dashboard => {
                self.model.snapshot.as_ref().is_some_and(|s| {
                    s.operators
                        .iter()
                        .any(|row| row.latest.as_ref().is_some_and(|run| active(run.status)))
                })
            }
            _ => false,
        };
        if active_runs || self.model.run_summary.fast_refresh() {
            ACTIVE_INTERVAL
        } else {
            POLL_INTERVAL
        }
    }

    fn succeeded(&mut self, clock: &Clock) {
        self.failures = 0;
        self.due = clock.elapsed + self.interval();
        self.model.last_success = Some(clock.utc);
        self.last_success_at = Some(clock.elapsed);
        self.model.problem = None;
        self.model.stale = false;
    }

    fn remember_counts(&mut self, records: impl IntoIterator<Item = (uuid::Uuid, Counts)>) {
        let cache = Arc::make_mut(&mut self.finished_totals);
        for (id, counts) in records {
            if cache.len() >= 200 && !cache.contains_key(&id) {
                cache.clear();
            }
            cache.insert(id, counts);
        }
    }

    pub fn complete(&mut self, completion: Completion, clock: &Clock) {
        if completion.session != self.session || self.in_flight != Some(completion.generation) {
            return;
        }
        self.in_flight = None;
        self.model.checked_at = Some(clock.utc);
        match completion.result {
            Ok(Payload::Dashboard(data)) => {
                let today = wib(clock.utc).date_naive();
                if today != completion.day {
                    // This poll crossed midnight. Preserve the previous snapshot until today's poll.
                    self.due = clock.elapsed;
                    return;
                }
                self.remember_counts(
                    data.history
                        .iter()
                        .filter_map(|run| run.counts.map(|counts| (run.id, counts))),
                );
                self.model.snapshot = Some(Snapshot {
                    worker: data.worker,
                    evidence: data.evidence,
                    operators: data.operators,
                    batches: data.batches,
                    batches_capped: data.batches_capped,
                    totals: day_totals(today, &data.history, data.history_capped),
                    recent: {
                        let mut history = data.history;
                        history.retain(|run| run.ended_at.is_some());
                        history.sort_by_key(|run| std::cmp::Reverse(run.ended_at));
                        let mut seen = HashSet::new();
                        history.retain(|run| seen.insert(run.id));
                        history.truncate(10);
                        history
                    },
                });
                self.succeeded(clock);
            }
            Ok(Payload::Read(mut data)) => {
                if let Some(version) = data.settings_version() {
                    self.model.privacy.saw(version);
                }
                if let crate::read::Data::Customers(customers) = *data {
                    self.complete_customers(customers, clock);
                    return;
                }
                if let crate::read::Data::Search(reply) = *data {
                    self.complete_search(*reply, clock);
                    return;
                }
                if let crate::read::Data::Dedupe(reply) = *data {
                    self.complete_dedupe(*reply, clock);
                    return;
                }
                if let crate::read::Data::Recovery(reply) = *data {
                    self.complete_recovery(*reply, clock);
                    return;
                }
                if let crate::read::Data::StandaloneRuns(reply) = *data {
                    self.complete_standalone_runs(*reply, clock);
                    return;
                }
                if let crate::read::Data::Run(detail) = &mut *data {
                    self.model
                        .run_summary
                        .apply(std::mem::take(&mut detail.summary));
                    if detail.totals_final
                        && let crate::read::Report::Totals(counts) = detail.report
                    {
                        self.remember_counts([(detail.run.id, counts)]);
                    }
                }
                self.apply_read(*data);
                self.succeeded(clock);
            }
            Err(Problem::Unauthorized) => {
                self.reject_token();
            }
            Err(problem) => {
                self.hide_report();
                if self.model.page == Page::Deduplication {
                    self.dedupe_failed(problem, clock);
                    return;
                }
                if self.model.page == Page::CustomerSearch {
                    self.search_failed(problem);
                    return;
                }
                if self.model.page == Page::Recovery {
                    self.recovery_failed(problem, clock);
                    return;
                }
                if self.standalone_runs_shown() {
                    self.standalone_runs_failed(problem, clock);
                    return;
                }
                if self.model.browse.run.is_some() {
                    self.model.run_summary.stale = true;
                    if self.model.run_summary.selection.is_some() {
                        self.model.run_summary.page_failed();
                    }
                }
                self.model.customers.reveal = false;
                if let Some(crate::read::Data::Customers(data)) = &mut self.model.read {
                    data.allows_reveal = false;
                }
                self.model.problem = Some(problem);
                self.model.stale = self.last_success_at.is_some();
                self.failures += 1;
                let seconds = 2_u64.pow(self.failures.min(6));
                self.due = clock.elapsed + Duration::from_secs(seconds);
            }
        }
    }
}

fn day_totals(date: chrono::NaiveDate, history: &[HistoryRun], capped: bool) -> DayTotals {
    let mut totals = DayTotals {
        hourly: [0; 24],
        date,
        counts: Counts::default(),
        scanned: history.len(),
        finished: 0,
        with_totals: 0,
        partial: capped,
    };
    let mut seen = HashSet::new();
    for run in history {
        if !seen.insert(run.id) {
            totals.partial = true;
            continue;
        }
        let Some(end) = run.ended_at.map(wib).filter(|end| end.date_naive() == date) else {
            continue;
        };
        totals.hourly[chrono::Timelike::hour(&end) as usize] += 1;
        totals.finished += 1;
        if let Some(counts) = run.counts {
            totals.with_totals += 1;
            totals.counts.completed = totals.counts.completed.saturating_add(counts.completed);
            totals.counts.skipped = totals.counts.skipped.saturating_add(counts.skipped);
            totals.counts.failed = totals.counts.failed.saturating_add(counts.failed);
        } else {
            totals.partial = true;
        }
    }
    totals
}

#[derive(Default)]
struct ByteCount(usize);

impl std::io::Write for ByteCount {
    fn write(&mut self, bytes: &[u8]) -> std::io::Result<usize> {
        self.0 += bytes.len();
        Ok(bytes.len())
    }

    fn flush(&mut self) -> std::io::Result<()> {
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{
        read::{Data, Query},
        storage::{Vault, tests::FakeVault},
    };

    fn clock(seconds: u64) -> Clock {
        Clock {
            elapsed: Duration::from_secs(seconds),
            utc: "2026-12-01T17:01:00Z".parse::<DateTime<Utc>>().unwrap()
                + chrono::TimeDelta::seconds(seconds as i64),
        }
    }

    fn unlock(controller: &mut Controller) {
        controller.drafts.token.push_str(crate::fixture::TOKEN);
        controller.dispatch(Intent::Unlock, &clock(0));
    }

    fn done(poll: &Poll, result: Result<DashboardData, Problem>) -> Completion {
        Completion {
            session: poll.session,
            generation: poll.generation,
            day: poll.day,
            result: result.map(Payload::Dashboard),
        }
    }

    fn empty_data() -> DashboardData {
        DashboardData {
            operators: vec![],
            batches: vec![],
            batches_capped: false,
            history: vec![],
            history_capped: false,
            worker: None,
            evidence: None,
        }
    }

    #[test]
    fn saved_credentials_are_origin_scoped_and_only_written_after_validation() {
        let a = "http://127.0.0.1:9100";
        let b = "http://localhost:9100";
        let vault = FakeVault::default();
        let mut controller = Controller::default();
        controller.set_origin(a.into());
        controller.drafts.remember = true;
        unlock(&mut controller);
        controller.save_validated_token(&vault);
        assert!(vault.load(a).unwrap().is_none());
        let first = controller.advance(&clock(0), true).unwrap();
        controller.complete(done(&first, Ok(empty_data())), &clock(1));
        controller.save_validated_token(&vault);
        assert!(vault.load(a).unwrap().is_some());
        assert!(vault.load(b).unwrap().is_none());
        controller.model.paste.text.push_str("synthetic draft");
        controller.dispatch(Intent::Lock, &clock(2));
        assert!(!controller.model.unlocked && controller.token.is_none());
        assert!(controller.model.paste.text.is_empty());
        assert!(controller.model.snapshot.is_none());
        controller.use_saved(&vault, &clock(2));
        let stale = controller.advance(&clock(2), true).unwrap();
        controller.set_origin(b.into());
        assert!(!controller.model.unlocked && controller.token.is_none());
        controller.complete(done(&stale, Ok(empty_data())), &clock(3));
        assert!(controller.model.snapshot.is_none());
        controller.set_origin(a.into());
        controller.use_saved(&vault, &clock(3));
        let rejected = controller.advance(&clock(3), true).unwrap();
        controller.complete(done(&rejected, Err(Problem::Unauthorized)), &clock(4));
        assert!(!controller.model.unlocked && controller.token.is_none());
        assert_eq!(controller.model.problem, Some(Problem::SavedTokenRejected));
        controller.forget(&vault);
        assert!(vault.load(a).unwrap().is_none());
    }

    #[test]
    fn active_runs_poll_at_three_seconds_and_hidden_window_pauses() {
        let mut controller = Controller::default();
        unlock(&mut controller);
        controller.dispatch(Intent::Navigate(Page::Runs), &clock(0));
        assert!(controller.advance(&clock(0), false).is_none());
        let poll = controller.advance(&clock(5), true).unwrap();
        assert!(matches!(poll.query, Query::Runs { .. }));
        let id = uuid::Uuid::from_u128(9);
        let data = Data::Runs(vec![crate::read::Run {
            id,
            operator: "operator_01".into(),
            status: RunStatus::Running,
            stopped_by_owner: false,
            review: None,
            submitted: clock(0).utc,
            started: Some(clock(1).utc),
            ended: None,
            settings_version: Some(1),
            execution: "—",
            persistence: "—",
            diagnosis: None,
            settlement: None,
        }]);
        controller.complete(
            Completion {
                generation: poll.generation,
                session: poll.session,
                day: poll.day,
                result: Ok(Payload::Read(Box::new(data))),
            },
            &clock(5),
        );
        assert!(controller.advance(&clock(7), true).is_none());
        assert!(controller.advance(&clock(10), false).is_none());
        assert!(controller.advance(&clock(10), true).is_some());
        controller.dispatch(Intent::Browse(BrowseIntent::Run(id)), &clock(10));
        assert!(controller.model.read.is_none());
        assert_eq!(
            controller.advance(&clock(10), true).unwrap().query,
            Query::Run {
                id,
                load_report: false
            }
        );
        controller.dispatch(Intent::Browse(BrowseIntent::LoadReport), &clock(10));
        assert_eq!(
            controller.advance(&clock(10), true).unwrap().query,
            Query::Run {
                id,
                load_report: true
            }
        );
        controller.dispatch(Intent::Navigate(Page::Settings), &clock(10));
        assert!(controller.model.read.is_none() && !controller.model.browse.load_report);
        assert_eq!(
            controller.advance(&clock(10), true).unwrap().query,
            Query::Settings
        );
    }

    #[test]
    fn fake_clock_coalesces_polls_and_backs_off_preserving_stale_snapshot() {
        let mut controller = Controller::default();
        assert!(controller.advance(&clock(0), true).is_none());
        unlock(&mut controller);
        assert!(controller.advance(&clock(0), false).is_none());
        let first = controller.advance(&clock(0), true).unwrap();
        assert!(controller.advance(&clock(20), true).is_none());
        controller.complete(done(&first, Ok(empty_data())), &clock(1));
        assert!(controller.advance(&clock(10), true).is_none());
        let second = controller.advance(&clock(11), true).unwrap();
        controller.complete(done(&second, Err(Problem::Unreachable)), &clock(11));
        assert_eq!(controller.model.problem, Some(Problem::Unreachable));
        assert_eq!(controller.model.last_success, Some(clock(1).utc));
        assert_eq!(controller.model.checked_at, Some(clock(11).utc));
        assert!(controller.model.snapshot.is_some());
        assert!(controller.advance(&clock(12), true).is_none());
        let third = controller.advance(&clock(13), true).unwrap();
        controller.complete(done(&third, Err(Problem::DatabaseUnavailable)), &clock(13));
        assert!(controller.advance(&clock(16), true).is_none());
        let fourth = controller.advance(&clock(17), true).unwrap();
        controller.complete(done(&fourth, Ok(empty_data())), &clock(17));
        assert!(controller.model.problem.is_none());
        assert!(controller.advance(&clock(27), true).is_some());
    }

    #[test]
    fn drops_late_responses_across_lock_and_across_polls() {
        let mut controller = Controller::default();
        unlock(&mut controller);
        let old = controller.advance(&clock(0), true).unwrap();
        controller.dispatch(Intent::Lock, &clock(0));
        unlock(&mut controller);
        let current = controller.advance(&clock(0), true).unwrap();
        controller.complete(done(&old, Err(Problem::Unauthorized)), &clock(1));
        assert!(controller.model.unlocked);
        controller.complete(done(&current, Ok(empty_data())), &clock(1));
        let next = controller.advance(&clock(11), true).unwrap();
        controller.complete(done(&current, Err(Problem::Unreachable)), &clock(12));
        assert!(controller.model.problem.is_none());
        controller.complete(done(&next, Err(Problem::Unauthorized)), &clock(12));
        assert!(!controller.model.unlocked);
        assert!(controller.model.snapshot.is_none());
    }

    #[test]
    fn wib_end_date_deduplication_and_partial_coverage() {
        let date = wib(clock(0).utc).date_naive();
        let row = |id, time: &str, count| HistoryRun {
            operator: "fixture".into(),
            status: RunStatus::Completed,
            id: uuid::Uuid::from_u128(id),
            ended_at: Some(time.parse().unwrap()),
            counts: count,
        };
        let counts = Some(Counts {
            completed: 5,
            skipped: 2,
            failed: 1,
        });
        let mut runs = vec![
            row(1, "2026-12-01T16:59:59Z", counts),
            row(2, "2026-12-01T17:00:00Z", counts),
        ];
        let totals = day_totals(date, &runs, false);
        assert_eq!(totals.counts.completed, 5);
        assert_eq!(totals.finished, 1);
        assert!(!totals.partial);
        assert!(day_totals(date, &runs, true).partial);
        runs.push(row(2, "2026-12-01T17:00:00Z", counts));
        runs.push(row(3, "2026-12-02T16:59:59Z", None));
        let totals = day_totals(date, &runs, false);
        assert_eq!(
            (totals.finished, totals.with_totals, totals.counts.completed),
            (2, 1, 5)
        );
        assert!(totals.partial);
        assert_eq!(totals.hourly[0], 1);
        assert_eq!(totals.hourly[23], 1);
        assert_eq!(totals.hourly.iter().sum::<usize>(), 2);
    }

    #[test]
    fn duplicate_rows_alone_make_the_coverage_partial() {
        let now = clock(0).utc;
        let row = || HistoryRun {
            operator: "fixture".into(),
            status: RunStatus::Completed,
            id: uuid::Uuid::from_u128(4),
            ended_at: Some(now),
            counts: Some(Counts::default()),
        };
        let totals = day_totals(wib(now).date_naive(), &[row(), row()], false);
        assert!(totals.partial);
        assert_eq!(totals.finished, 1);
    }

    #[test]
    fn midnight_completion_is_repolled_and_a_hanging_poll_gets_marked_stale() {
        let mut controller = Controller::default();
        unlock(&mut controller);
        let today = clock(0);
        let yesterday = Clock {
            elapsed: Duration::ZERO,
            utc: today.utc - chrono::Days::new(1),
        };
        let poll = controller.advance(&yesterday, true).unwrap();
        controller.complete(done(&poll, Ok(empty_data())), &today);
        assert!(controller.model.snapshot.is_none());
        let retry = controller.advance(&today, true).unwrap();
        controller.complete(done(&retry, Ok(empty_data())), &today);
        assert!(!controller.model.stale);
        assert!(controller.advance(&clock(10), true).is_some());
        assert_eq!(
            controller.wake_after(&clock(10)),
            Some(Duration::from_secs(10))
        );
        assert!(controller.advance(&clock(20), true).is_none());
        assert!(controller.model.stale);
    }

    #[test]
    fn paste_metrics_preserve_bytes_and_measure_maximum() {
        let mut controller = Controller::default();
        controller.drafts.incoming_paste = Some(Zeroizing::new(" a, \"é\",\n".into()));
        controller.dispatch(Intent::AcceptPaste, &clock(0));
        let raw = controller.model.paste.text.as_str();
        let metrics = controller.model.paste.metrics.as_ref().unwrap();
        assert_eq!(raw, " a, \"é\",\n");
        assert_eq!(metrics.entries, 3);
        assert_eq!(metrics.characters, raw.chars().count());
        assert_eq!(
            metrics.json_bytes,
            serde_json::to_vec(&BatchCreate {
                customer_numbers: raw
            })
            .unwrap()
            .len()
        );

        controller.drafts.incoming_paste = Some(Zeroizing::new(crate::synthetic::maximum_paste()));
        controller.dispatch(Intent::AcceptPaste, &clock(0));
        let metrics = controller.model.paste.metrics.as_ref().unwrap();
        assert_eq!((metrics.entries, metrics.characters), (50_000, 900_000));
        assert_eq!(controller.model.paste.preview().chars().count(), 120);
    }
}
