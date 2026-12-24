use super::*;
use crate::{
    edit::{self, Change, FieldIssue, Form, OperatorDraft, SettingsDraft, waits::seconds},
    read::{self, Data, WaitTime},
    wire::{Credentials, OperatorCreate, OperatorPatch, SettingsPatch},
};
use write_policy::{BatchSubmission, SettingsBaseline};

pub enum EditIntent {
    Open(Form),
    Dismiss,
    Preview,
    Confirm,
    ReapplySettings,
    ChooseOperator(String),
    Reconciled,
    ReviewBatch,
    SubmitBatch,
    ReplayBatch,
    OpenCreatedBatch,
    /// Choose how many settings-history rows to load (Parity Q6, G04).
    HistoryLimit(Option<edit::HistoryLimit>),
    /// Read the current switch state and queued database runs, then review.
    #[allow(
        dead_code,
        reason = "used once the integrator registers the card in settings.rs (P3b Registration request)"
    )]
    QueueSwitchStart(bool),
    #[allow(
        dead_code,
        reason = "used once the integrator registers the card in settings.rs (P3b Registration request)"
    )]
    QueueSwitchConfirm,
    #[allow(
        dead_code,
        reason = "used once the integrator registers the card in settings.rs (P3b Registration request)"
    )]
    QueueSwitchDismiss,
}

pub struct WriteJob {
    pub session: u64,
    pub token: Arc<Zeroizing<String>>,
    pub action: WriteAction,
}

pub enum WriteAction {
    Settings(SettingsBaseline, Box<SettingsPatch>),
    CreateOperator(OperatorCreate),
    PatchOperator(String, OperatorPatch),
    DeleteOperator(String),
    Credentials(String, Credentials),
    Batch(BatchSubmission),
    DeleteBatch(uuid::Uuid),
    RunQueue(Box<crate::run_queue::transport::Job>),
    /// Read fresh settings and, when turning off, the queued database runs.
    QueueSwitchPrepare(bool),
    /// Send only `database_queue_enabled`, conditional on the reviewed version.
    QueueSwitch(SettingsBaseline, Box<SettingsPatch>),
}

pub struct WriteCompletion {
    pub session: u64,
    pub result: Result<WriteSuccess, WriteIssue>,
    pub batch: Option<BatchSubmission>,
}

pub enum WriteSuccess {
    Settings(Box<read::Settings>),
    OperatorCreated(String),
    OperatorUpdated,
    OperatorRemoved {
        deactivated: bool,
    },
    CredentialsSet,
    Batch(Box<edit::BatchResult>),
    BatchDeleted,
    RunQueue(Box<crate::run_queue::transport::Outcome>),
    QueueSwitchPrepared {
        target: bool,
        settings: Box<read::Settings>,
        runs: Vec<edit::QueuedRun>,
        truncated: bool,
    },
    QueueSwitched(Box<read::Settings>),
}

pub enum WriteIssue {
    Problem(Problem),
    Validation(Vec<FieldIssue>),
    TooLarge,
    StaleSettings(Box<read::Settings>),
    StaleQueueSwitch(Box<read::Settings>),
    Conflict(&'static str),
    Uncertain(Problem),
    RunQueue(String),
    RunQueueUncertain(Problem, Arc<crate::run_queue::Submission>),
}

pub(super) struct SettingsEdit {
    baseline: SettingsDraft,
    etag: SettingsBaseline,
    proposed: Option<SettingsDraft>,
}

impl Controller {
    pub fn take_write(&mut self) -> Option<WriteJob> {
        self.queued_write.take()
    }

    pub(super) fn edit(&mut self, intent: EditIntent, clock: &Clock) {
        if self.model.editor.busy {
            return;
        }
        match intent {
            EditIntent::Open(form) => {
                if !self.model.unlocked {
                    return;
                }
                self.close_editor();
                match form {
                    Form::Settings => {
                        let Some(Data::Settings(settings)) = self.model.read.as_ref() else {
                            return;
                        };
                        self.drafts.settings = settings.into();
                        self.settings_edit = Some(SettingsEdit {
                            baseline: self.drafts.settings.clone(),
                            etag: SettingsBaseline::capture(settings.etag.clone()),
                            proposed: None,
                        });
                    }
                    Form::CreateOperator => self.drafts.operator = OperatorDraft::default(),
                    Form::EditOperator | Form::Credentials | Form::DeleteOperator => {
                        let Some(Data::Operator(operator)) = self.model.read.as_ref() else {
                            return;
                        };
                        self.drafts.operator = operator.into();
                        self.operator_baseline = Some(self.drafts.operator.clone());
                    }
                    Form::DeleteBatch(id) => {
                        if !matches!(&self.model.read, Some(Data::Batch(detail)) if detail.batch.id == id)
                        {
                            return;
                        }
                    }
                }
                self.model.editor.form = Some(form);
            }
            EditIntent::Dismiss => self.close_editor(),
            EditIntent::HistoryLimit(limit) => {
                if !self.model.unlocked || self.model.editor.history_limit == limit {
                    return;
                }
                self.model.editor.history_limit = limit;
                if self.model.page == Page::Settings && self.model.editor.form.is_none() {
                    self.query_changed(false, clock);
                }
            }
            EditIntent::QueueSwitchStart(target) => {
                if !self.model.editor.queue_switch_gate.0
                    || !self.model.can_write()
                    || self.model.page != Page::Settings
                    || self.model.editor.form.is_some()
                    || !matches!(self.model.read, Some(Data::Settings(_)))
                {
                    return;
                }
                self.model.editor.queue_switch = None;
                self.queue_write(WriteAction::QueueSwitchPrepare(target), clock);
            }
            EditIntent::QueueSwitchConfirm => {
                if !self.model.editor.queue_switch_gate.0 || !self.model.can_write() {
                    return;
                }
                let Some(review) = &mut self.model.editor.queue_switch else {
                    return;
                };
                if review.conflict.is_some() || review.current == review.target {
                    return;
                }
                if review.confirmations + 1 < review.required() {
                    review.confirmations += 1;
                    return;
                }
                let action = WriteAction::QueueSwitch(
                    review.baseline.clone(),
                    Box::new(SettingsPatch {
                        database_queue_enabled: Some(review.target),
                        ..Default::default()
                    }),
                );
                self.queue_write(action, clock);
            }
            EditIntent::QueueSwitchDismiss => self.model.editor.queue_switch = None,
            EditIntent::Preview => {
                if let Some(edit) = &mut self.settings_edit
                    && self.model.editor.conflict.is_none()
                {
                    self.model.editor.issues.clear();
                    let (_, changes) = settings_delta(&edit.baseline, &self.drafts.settings);
                    self.model.editor.review = changes;
                    edit.proposed = Some(self.drafts.settings.clone());
                }
            }
            EditIntent::ReapplySettings => {
                let Some(server) = self.model.editor.conflict.take() else {
                    return;
                };
                if let Some(edit) = &mut self.settings_edit {
                    let mut refreshed = SettingsDraft::from(&server);
                    reapply(&edit.baseline, &self.drafts.settings, &mut refreshed);
                    edit.baseline = SettingsDraft::from(&server);
                    edit.etag = SettingsBaseline::capture(server.etag);
                    edit.proposed = None;
                    self.drafts.settings = refreshed;
                    self.model.editor.review.clear();
                    self.model.editor.issues.clear();
                }
            }
            EditIntent::Confirm => self.confirm_form(clock),
            EditIntent::ChooseOperator(id) => {
                if !self.model.browse.paste_open
                    || self.retained_batch.is_some()
                    || !valid_operator_id(&id)
                {
                    return;
                }
                self.model.editor.batch_confirm = false;
                self.model.editor.target_operator = Some(id);
                self.model.editor.intake = None;
                self.model.editor.reconciled = false;
                self.model.editor.batch_result = None;
                self.model.editor.issues.clear();
                self.query_changed(false, clock);
            }
            EditIntent::Reconciled => {
                if self.model.can_write() && self.intake_verified() {
                    self.model.editor.reconciled = true;
                }
            }
            EditIntent::ReviewBatch => {
                self.model.editor.batch_confirm = self.model.can_write()
                    && self.intake_verified()
                    && self.model.editor.reconciled;
            }
            EditIntent::SubmitBatch => {
                if !self.model.can_write()
                    || !self.intake_verified()
                    || !self.model.editor.reconciled
                    || !self.model.editor.batch_confirm
                    || self.retained_batch.is_some()
                    || !self.model.browse.paste_open
                {
                    return;
                }
                let Some(metrics) = self.model.paste.metrics.as_ref() else {
                    return;
                };
                let cap = self.model.batch_limit.unwrap_or(MAX_BATCH_SIZE);
                if metrics.entries == 0
                    || metrics.entries > cap
                    || metrics.characters > MAX_PASTE_CHARS
                    || metrics.json_bytes > MAX_BODY_BYTES
                {
                    return;
                }
                let Some(id) = &self.model.editor.target_operator else {
                    return;
                };
                let payload = BatchSubmission::confirm(
                    id.clone(),
                    std::mem::take(&mut self.model.paste.text),
                );
                self.queue_write(WriteAction::Batch(payload), clock);
            }
            EditIntent::ReplayBatch => {
                if self.model.can_write()
                    && self.intake_verified()
                    && self.model.editor.batch_ambiguous
                    && let Some(batch) = self.retained_batch.take()
                {
                    self.queue_write(WriteAction::Batch(batch), clock);
                }
            }
            EditIntent::OpenCreatedBatch => {
                if let Some(result) = &self.model.editor.batch_result {
                    let id = result.batch.id;
                    self.model.browse.paste_open = false;
                    self.browse_intent(BrowseIntent::Batch(id), clock);
                }
            }
        }
    }

    pub(super) fn close_editor(&mut self) {
        self.model.editor.form = None;
        self.model.editor.batch_confirm = false;
        self.model.editor.review.clear();
        self.model.editor.conflict = None;
        self.model.editor.issues.clear();
        self.drafts.credentials = edit::CredentialDraft::default();
        self.settings_edit = None;
        self.operator_baseline = None;
        self.model.editor.queue_switch = None;
    }

    pub(super) fn intake_verified(&self) -> bool {
        self.model.intake_verified()
    }

    fn confirm_form(&mut self, clock: &Clock) {
        if !self.model.can_write() {
            return;
        }
        let Some(form) = self.model.editor.form else {
            return;
        };
        let action = match form {
            Form::Settings => {
                let Some(edit) = &self.settings_edit else {
                    return;
                };
                if self.model.editor.conflict.is_some()
                    || self.model.editor.review.is_empty()
                    || edit.proposed.as_ref() != Some(&self.drafts.settings)
                {
                    return;
                }
                let (patch, _) = settings_delta(&edit.baseline, &self.drafts.settings);
                WriteAction::Settings(edit.etag.clone(), Box::new(patch))
            }
            Form::CreateOperator => {
                let draft = &self.drafts.operator;
                if !valid_operator_id(&draft.id) || draft.name.trim().is_empty() {
                    return;
                }
                WriteAction::CreateOperator(OperatorCreate {
                    operator_id: draft.id.clone(),
                    display_name: draft.name.trim().into(),
                    legacy_table: (!draft.table.trim().is_empty())
                        .then(|| draft.table.trim().into()),
                    active: Some(draft.active),
                    email: None,
                    pin: None,
                })
            }
            Form::EditOperator => {
                let Some(row) = &self.operator_baseline else {
                    return;
                };
                let draft = &self.drafts.operator;
                if draft.name.trim().is_empty() || draft.table.trim().is_empty() {
                    return;
                }
                let patch = OperatorPatch {
                    display_name: (draft.name.trim() != row.name).then(|| draft.name.trim().into()),
                    legacy_table: (draft.table.trim() != row.table)
                        .then(|| draft.table.trim().into()),
                    active: (draft.active != row.active).then_some(draft.active),
                };
                if patch.display_name.is_none()
                    && patch.legacy_table.is_none()
                    && patch.active.is_none()
                {
                    self.model.editor.notice = Some("There are no operator changes to save.");
                    return;
                }
                WriteAction::PatchOperator(draft.id.clone(), patch)
            }
            Form::Credentials => {
                if self.drafts.credentials.email.trim().is_empty()
                    || self.drafts.credentials.pin.is_empty()
                {
                    return;
                }
                let mut draft = std::mem::take(&mut self.drafts.credentials);
                WriteAction::Credentials(
                    self.drafts.operator.id.clone(),
                    Credentials {
                        email: std::mem::take(&mut *draft.email),
                        pin: std::mem::take(&mut *draft.pin),
                    },
                )
            }
            Form::DeleteOperator => WriteAction::DeleteOperator(self.drafts.operator.id.clone()),
            Form::DeleteBatch(id) => WriteAction::DeleteBatch(id),
        };
        self.queue_write(action, clock);
    }

    pub(super) fn queue_write(&mut self, action: WriteAction, clock: &Clock) {
        let Some(token) = self.token.clone() else {
            return;
        };
        // Cancel any read superseded by the confirmed write. View navigation is
        // held until the reply, while Lock can still terminate the session.
        self.query_changed(false, clock);
        self.queued_write = Some(WriteJob {
            session: self.session,
            token,
            action,
        });
        self.model.editor.busy = true;
        self.model.editor.batch_confirm = false;
        self.model.editor.notice = None;
        self.model.editor.replaced.clear();
        self.model.editor.issues.clear();
    }

    pub fn complete_write(&mut self, completion: WriteCompletion, clock: &Clock) {
        if completion.session != self.session || !self.model.editor.busy {
            return;
        }
        self.drafts.credentials = edit::CredentialDraft::default();
        self.model.editor.busy = false;
        if matches!(
            &completion.result,
            Ok(WriteSuccess::Settings(_) | WriteSuccess::QueueSwitched(_))
                | Err(WriteIssue::StaleSettings(_)
                    | WriteIssue::StaleQueueSwitch(_)
                    | WriteIssue::Uncertain(_))
        ) {
            // The settings may be new, and a masking check from before says nothing about them.
            self.model.privacy.ask_again();
        }
        if self.model.run_queue.pending_submission
            && !matches!(
                &completion.result,
                Err(WriteIssue::Problem(Problem::Unauthorized))
            )
        {
            self.model.run_queue.retry = None;
        }
        self.model.run_queue.pending_submission = false;
        self.model.editor.batch_ambiguous = false;
        match completion.result {
            Ok(success) => {
                self.close_editor();
                self.model.editor.notice = Some(match success {
                    WriteSuccess::Settings(settings) => {
                        self.model.editor.replaced.clone_from(&settings.replaced);
                        self.model.batch_limit = Some(settings.max_batch_size);
                        self.model.read = Some(Data::Settings(*settings));
                        "Settings saved."
                    }
                    WriteSuccess::OperatorCreated(id) => {
                        self.model.browse.operator = Some(id);
                        self.model.read = None;
                        "Operator created."
                    }
                    WriteSuccess::OperatorUpdated => "Operator saved.",
                    WriteSuccess::OperatorRemoved { deactivated } => {
                        self.model.browse.operator = None;
                        self.model.read = None;
                        if deactivated {
                            "Operator deactivated because it has history."
                        } else {
                            "Operator deleted."
                        }
                    }
                    WriteSuccess::CredentialsSet => "Credentials updated.",
                    WriteSuccess::Batch(result) => {
                        self.model.editor.batch_result = Some(*result);
                        self.model.editor.reconciled = false;
                        self.model.paste = PasteDraft::default();
                        "Batch intake completed."
                    }
                    WriteSuccess::QueueSwitchPrepared {
                        target,
                        settings,
                        runs,
                        truncated,
                    } => {
                        self.model.editor.queue_switch = Some(edit::QueueSwitchReview {
                            target,
                            current: settings.database_queue,
                            baseline: SettingsBaseline::capture(settings.etag.clone()),
                            runs,
                            runs_truncated: truncated,
                            confirmations: 0,
                            conflict: None,
                        });
                        self.due = clock.elapsed;
                        return;
                    }
                    WriteSuccess::QueueSwitched(settings) => {
                        let enabled = settings.database_queue;
                        self.model.read = Some(Data::Settings(*settings));
                        if enabled {
                            "Database queue turned on. Database runs can now be queued."
                        } else {
                            "Database queue turned off. Queued database runs were cancelled."
                        }
                    }
                    WriteSuccess::RunQueue(outcome) => {
                        self.apply_run_queue(*outcome);
                        self.due = clock.elapsed;
                        return;
                    }
                    WriteSuccess::BatchDeleted => {
                        self.model.browse.batch = None;
                        self.model.read = None;
                        "Batch deleted."
                    }
                });
            }
            Err(WriteIssue::Problem(Problem::Unauthorized)) => {
                self.reject_token();
                return;
            }
            Err(WriteIssue::Uncertain(problem)) => {
                self.model.editor.reconciled = false;
                if let Some(batch) = completion.batch {
                    self.retained_batch = Some(batch);
                    self.model.editor.batch_ambiguous = true;
                    self.model.editor.notice = Some(
                        "Batch outcome unknown. Check or resubmit the same request explicitly.",
                    );
                } else {
                    self.close_editor();
                    self.model.editor.notice = Some(
                        "Write outcome unknown. Check the refreshed resource before trying again.",
                    );
                }
                self.model.stale = true;
                self.model.problem = Some(problem);
            }
            Err(issue) => {
                // A failed switch write needs fresh confirmations.
                if let Some(review) = &mut self.model.editor.queue_switch {
                    review.confirmations = 0;
                }
                if let Some(batch) = completion.batch {
                    self.model.paste.text = batch.into_text();
                }
                match issue {
                    WriteIssue::Validation(issues) => {
                        self.model.editor.issues = issues;
                        self.model.editor.notice = Some("Correct the highlighted inputs.");
                    }
                    WriteIssue::TooLarge => {
                        self.model.editor.notice =
                            Some("The server rejected the body size. Paste a smaller list.");
                    }
                    WriteIssue::StaleSettings(settings) => {
                        self.model.editor.conflict = Some(*settings);
                        self.model.editor.notice =
                            Some("Settings changed on the server. Review and reapply your fields.");
                    }
                    WriteIssue::StaleQueueSwitch(settings) => {
                        if let Some(review) = &mut self.model.editor.queue_switch {
                            review.conflict = Some(edit::ServerQueueState {
                                version: settings.version,
                                enabled: settings.database_queue,
                            });
                        }
                        self.model.editor.notice = Some(
                            "Settings changed on the server. Review the current state before reapplying the switch.",
                        );
                    }
                    WriteIssue::Conflict(notice) => {
                        if matches!(
                            self.model.editor.form,
                            Some(Form::DeleteBatch(_) | Form::DeleteOperator)
                        ) {
                            self.close_editor();
                        }
                        self.model.editor.notice = Some(notice);
                    }
                    WriteIssue::Problem(problem) => {
                        // A failed read for the switch must not leave a stale review open.
                        self.model.editor.queue_switch = None;
                        self.model.problem = Some(problem);
                        self.model.stale = true;
                        self.model.editor.notice = Some(problem.label());
                    }
                    WriteIssue::RunQueue(notice) => {
                        self.model.run_queue.notice = Some(notice);
                    }
                    WriteIssue::RunQueueUncertain(problem, submission) => {
                        self.model.run_queue.retry = Some(submission);
                        self.model.run_queue.notice = Some(format!(
                            "{}. Check Runs, then replay the exact submission if needed.",
                            problem.label()
                        ));
                    }
                    WriteIssue::Uncertain(_) => unreachable!(),
                }
            }
        }
        self.due = clock.elapsed;
    }
}

fn settings_delta(before: &SettingsDraft, after: &SettingsDraft) -> (SettingsPatch, Vec<Change>) {
    let mut patch = SettingsPatch::default();
    let mut changes = Vec::new();
    macro_rules! change {
        ($label:literal, $dst:ident, $before:expr, $after:expr, $display:expr) => {
            if $before != $after {
                patch.$dst = Some($after);
                changes.push(Change {
                    field: $label,
                    before: $display($before),
                    after: $display($after),
                });
            }
        };
    }
    change!(
        "Shop URL",
        url_application,
        before.shop_url.clone(),
        after.shop_url.clone(),
        |v| v
    );
    change!(
        "Headless",
        headless,
        before.headless,
        after.headless,
        |v: bool| v.to_string()
    );
    change!(
        "Customer-number masking",
        mask_nik,
        before.mask_nik,
        after.mask_nik,
        |v: bool| v.to_string()
    );
    change!(
        "Pacing interval",
        customer_update_min_interval_seconds,
        before.pacing,
        after.pacing,
        |v: f64| format!("{v} s")
    );
    change!(
        "Pacing jitter",
        customer_update_jitter_seconds,
        before.jitter,
        after.jitter,
        |v: f64| format!("{v} s")
    );
    change!(
        "Concurrency",
        max_concurrent_accounts,
        before.cap(),
        after.cap(),
        |v: Option<u64>| v.map_or_else(|| "No configured limit".into(), |n| n.to_string())
    );
    change!(
        "Batch size",
        max_batch_size,
        before.max_batch_size as u64,
        after.max_batch_size as u64,
        |v: u64| v.to_string()
    );
    change!(
        "Batch retention",
        batch_retention_days,
        before.retention_days,
        after.retention_days,
        |v: u64| format!("{v} days")
    );
    change!(
        "Attempts",
        max_attempts,
        before.max_attempts,
        after.max_attempts,
        |v: u64| v.to_string()
    );
    for (before, after) in before.waits.iter().zip(&after.waits) {
        if before.number() == after.number() {
            continue;
        }
        let time = after.wait.time;
        *match time {
            WaitTime::PuzzleResult => &mut patch.wait_puzzle_result_seconds,
            WaitTime::PuzzlePicture => &mut patch.wait_puzzle_image_seconds,
            WaitTime::SaleResult => &mut patch.wait_sale_result_seconds,
            WaitTime::LoginStock => &mut patch.wait_login_stock_seconds,
        } = Some(after.number());
        changes.push(Change {
            field: time.label(),
            before: seconds(before.wait.seconds),
            after: after.outcome(),
        });
    }
    (patch, changes)
}

fn reapply(before: &SettingsDraft, proposed: &SettingsDraft, latest: &mut SettingsDraft) {
    macro_rules! changed {
        ($($field:ident),+) => { $(if before.$field != proposed.$field { latest.$field = proposed.$field.clone(); })+ };
    }
    changed!(
        shop_url,
        headless,
        mask_nik,
        pacing,
        jitter,
        max_batch_size,
        retention_days,
        max_attempts
    );
    if before.cap() != proposed.cap() {
        latest.limited = proposed.limited;
        latest.concurrency = proposed.concurrency;
    }
    for (before, proposed) in before.waits.iter().zip(&proposed.waits) {
        if before.text != proposed.text
            && let Some(wait) = latest
                .waits
                .iter_mut()
                .find(|wait| wait.wait.time == proposed.wait.time)
        {
            wait.text.clone_from(&proposed.text);
        }
    }
}

impl Model {
    pub fn can_write(&self) -> bool {
        self.unlocked && self.write_block().is_none()
    }

    /// Why a change cannot be sent now, with the way out. Shown next to disabled buttons.
    pub fn write_block(&self) -> Option<&'static str> {
        if self.editor.busy {
            Some("Wait for the current request to finish.")
        } else if self.problem.is_some() {
            Some("The last check failed. Changes are possible again after a successful refresh.")
        } else if self.last_success.is_none() {
            Some("Waiting for the first successful check.")
        } else if self.stale {
            Some("This data is out of date. Wait for the next refresh.")
        } else {
            None
        }
    }

    /// Why a new run cannot be prepared now. An uncertain submission comes first, because
    /// the owner must check Runs before anything else.
    pub fn run_block(&self) -> Option<&'static str> {
        if self.run_queue.retry.is_some() || self.run_queue.reconcile {
            Some("A previous submission may have succeeded. Check it in Runs first.")
        } else {
            self.write_block()
        }
    }

    pub fn intake_verified(&self) -> bool {
        self.editor.intake.as_ref().is_some_and(|intake| {
            !intake.partial
                && self.editor.target_operator.as_ref().is_some_and(|id| {
                    intake.target.as_ref() == Some(id)
                        && intake
                            .active_operators
                            .iter()
                            .any(|operator| &operator.id == id)
                })
        })
    }
}
