use super::*;
use crate::{
    client::Origin,
    read::{self, Query},
    storage::{PreferenceFile, Preferences, Vault},
};

pub trait Docs {
    fn open(&self, path: &'static str) -> bool;
}

pub enum LocalAction {
    Dispatch(Intent),
    Origin(Origin),
    Handled,
}

impl Controller {
    pub fn local_action(
        &mut self,
        intent: Intent,
        vault: &dyn Vault,
        docs: &dyn Docs,
        clock: &Clock,
    ) -> LocalAction {
        match intent {
            Intent::UseSaved => {
                if self.model.vault_enabled {
                    self.use_saved(vault, clock);
                }
                LocalAction::Handled
            }
            Intent::ForgetToken => {
                if self.model.vault_enabled {
                    self.forget(vault);
                }
                LocalAction::Handled
            }
            Intent::ApplyOrigin => {
                let Ok(origin) = Origin::parse(&self.drafts.origin) else {
                    self.model.local_notice =
                        Some("Enter a literal loopback origin without a path.");
                    return LocalAction::Handled;
                };
                let canonical = origin.canonical();
                let changed = self.model.origin != canonical;
                self.set_origin(canonical);
                if changed {
                    LocalAction::Origin(origin)
                } else {
                    LocalAction::Handled
                }
            }
            Intent::OpenDoc(path) => {
                if !matches!(
                    path,
                    "guides/operator-api-guide.md"
                        | "guides/gui-user-guide.md"
                        | "plans/2026-11-29-plan-gui.md"
                ) || !docs.open(path)
                {
                    self.model.local_notice =
                        Some("Local documentation was not found in this checkout.");
                }
                LocalAction::Handled
            }
            Intent::Anomaly(crate::anomaly::Action::Guide) => {
                let guide = Intent::OpenDoc("guides/operator-api-guide.md");
                self.local_action(guide, vault, docs, clock)
            }
            intent => LocalAction::Dispatch(intent),
        }
    }

    pub fn save_preferences(&mut self, file: &PreferenceFile) {
        if file
            .save(&Preferences {
                origin: self.model.origin.clone(),
                theme: self.model.theme,
                page: self.model.page,
            })
            .is_err()
        {
            self.model.local_notice = Some("Could not save desktop preferences.");
        }
    }

    pub(super) fn reject_token(&mut self) {
        let saved = self.vault_session;
        self.lock();
        self.model.problem = Some(if saved {
            Problem::SavedTokenRejected
        } else {
            Problem::Unauthorized
        });
    }

    pub fn set_origin(&mut self, origin: String) {
        if self.model.origin != origin {
            self.lock();
            self.dedupe_confirmation = None;
            self.model.run_queue.retry = None;
            self.model.run_queue.reconcile = false;
            self.model.origin = origin.clone();
        }
        self.drafts.origin = origin;
    }

    pub fn use_saved(&mut self, vault: &dyn Vault, clock: &Clock) {
        self.drafts.remember = false;
        match vault.load(&self.model.origin) {
            Ok(Some(token)) => {
                self.drafts.token = token;
                self.dispatch(Intent::Unlock, clock);
                self.vault_session = self.model.unlocked;
            }
            Ok(None) => self.model.local_notice = Some("No saved token for this origin."),
            Err(()) => self.model.local_notice = Some("Could not read the Windows credential."),
        }
    }

    pub fn forget(&mut self, vault: &dyn Vault) {
        self.remember_pending = false;
        self.drafts.remember = false;
        self.model.local_notice = Some(match vault.forget(&self.model.origin) {
            Ok(()) => "Saved token removed for this origin.",
            Err(()) => "Could not remove the Windows credential.",
        });
    }

    pub fn save_validated_token(&mut self, vault: &dyn Vault) {
        if self.model.last_success.is_some()
            && std::mem::take(&mut self.remember_pending)
            && let Some(token) = self.token.as_ref()
        {
            self.model.local_notice = Some(match vault.save(&self.model.origin, token) {
                Ok(()) => "Token saved on this PC.",
                Err(()) => "Could not save the Windows credential. This session is still unlocked.",
            });
        }
    }

    pub(super) fn query(&self) -> Option<Query> {
        let browse = &self.model.browse;
        Some(match self.model.page {
            Page::Dashboard => Query::Dashboard,
            Page::QueuePreview | Page::DailyList => Query::Customers(self.customer_query()?),
            Page::CustomerSearch => Query::Search(Box::new(self.search_pending.clone()?)),
            Page::Deduplication => Query::Dedupe(Box::new(self.dedupe_query()?)),
            Page::Recovery => Query::Recovery(self.recovery_query()),
            Page::Runs if self.standalone_runs_shown() => {
                Query::StandaloneRuns(self.standalone_runs_query())
            }
            Page::Setup => Query::Setup,
            Page::ShopTools => Query::Operators,
            Page::Settings => self
                .model
                .editor
                .history_limit
                .map_or(Query::Settings, Query::SettingsWithHistory),
            Page::Operators => browse
                .operator
                .clone()
                .map_or(Query::Operators, Query::Operator),
            Page::Batches if !browse.paste_open => {
                if let Some(id) = browse.batch {
                    Query::Batch {
                        id,
                        state: browse.item_state,
                        reason: browse.item_reason,
                        offset: browse.offset,
                    }
                } else {
                    Query::Batches {
                        status: browse.batch_status,
                        offset: browse.offset,
                    }
                }
            }
            Page::Runs => {
                if let Some(id) = browse.run {
                    if browse.reveal_report {
                        return Some(Query::RevealReport(id));
                    }
                    Query::Run {
                        id,
                        load_report: browse.load_report,
                    }
                } else if let Some(ids) = &browse.submitted_runs {
                    Query::SubmittedRuns(
                        ids.iter()
                            .skip(browse.offset)
                            .take(crate::read::PAGE_LIMIT)
                            .copied()
                            .collect(),
                    )
                } else {
                    Query::Runs {
                        status: browse.run_status,
                        operator: browse.run_operator.clone(),
                        offset: browse.offset,
                    }
                }
            }
            Page::Batches => Query::Intake(self.model.editor.target_operator.clone()),
            Page::Help if self.model.last_success.is_none() => Query::Dashboard,
            Page::Help => return None,
        })
    }

    pub(super) fn browse_intent(&mut self, intent: BrowseIntent, clock: &Clock) {
        if matches!(intent, BrowseIntent::Back) {
            self.close_editor();
        }
        let browse = &mut self.model.browse;
        let clear = match intent {
            BrowseIntent::Operator(id) => {
                browse.operator = Some(id);
                true
            }
            BrowseIntent::Batch(id) => {
                browse.batch = Some(id);
                browse.item_state = "";
                browse.item_reason = "";
                browse.offset = 0;
                true
            }
            BrowseIntent::Run(id) => {
                browse.run = Some(id);
                browse.load_report = false;
                true
            }
            BrowseIntent::Back => {
                browse.operator = None;
                browse.batch = None;
                browse.run = None;
                browse.load_report = false;
                browse.paste_open = false;
                browse.offset = 0;
                self.model.paste = PasteDraft::default();
                true
            }
            BrowseIntent::BatchStatus(status) => {
                browse.batch_status = status;
                browse.offset = 0;
                true
            }
            BrowseIntent::ItemState(state) => {
                browse.item_state = state;
                browse.offset = 0;
                true
            }
            BrowseIntent::ItemReason(reason) => {
                browse.item_reason = reason;
                browse.offset = 0;
                true
            }
            BrowseIntent::RunStatus(status) => {
                browse.run_status = status;
                browse.offset = 0;
                true
            }
            BrowseIntent::ApplyRunOperator => {
                let filter = self.drafts.run_operator.trim();
                if !filter.is_empty() && !valid_operator_id(filter) {
                    self.model.local_notice = Some("Enter a valid operator ID.");
                    return;
                }
                browse.run_operator = filter.to_owned();
                browse.offset = 0;
                true
            }
            BrowseIntent::Page(next) => {
                browse.offset = if next {
                    browse.offset.saturating_add(read::PAGE_SIZE)
                } else {
                    browse.offset.saturating_sub(read::PAGE_SIZE)
                };
                true
            }
            BrowseIntent::PasteSurface => {
                self.model.page = Page::Batches;
                self.model.customers = crate::customer::Browse::default();
                browse.paste_open = true;
                true
            }
            BrowseIntent::RevealReport(show) => {
                if show {
                    let Some(read::Data::Run(detail)) = &self.model.read else {
                        return;
                    };
                    if self.model.stale
                        || self.model.problem.is_some()
                        || Some(detail.run.id) != browse.run
                        || detail.report_hint.is_some()
                        || !matches!(&detail.items, Some(read::ReportItems::Rows(rows)) if !rows.is_empty())
                    {
                        return;
                    }
                }
                self.query_changed(false, clock);
                self.model.browse.reveal_report = show;
                self.model.browse.load_report = show;
                return;
            }
            BrowseIntent::LoadReport => {
                browse.load_report = true;
                false
            }
        };
        self.query_changed(clear, clock);
    }

    pub(super) fn query_changed(&mut self, clear: bool, clock: &Clock) {
        self.hide_report();
        self.session += 1;
        self.in_flight = None;
        self.model.local_notice = None;
        if clear {
            self.model.read = None;
            self.model.run_summary = crate::runs::summary::State::default();
        }
        if self.model.problem.is_none() {
            self.due = clock.elapsed;
        }
    }

    pub(super) fn hide_report(&mut self) {
        if self.model.browse.reveal_report {
            self.model.browse.reveal_report = false;
            if let Some(read::Data::Run(detail)) = &mut self.model.read {
                detail.hide_numbers();
            }
        }
    }

    pub(super) fn apply_read(&mut self, mut data: read::Data) {
        if let read::Data::Intake(intake) = data {
            self.model.batch_limit = Some(intake.limit);
            if !intake
                .active_operators
                .iter()
                .any(|row| Some(&row.id) == self.model.editor.target_operator.as_ref())
                || intake.partial
            {
                self.model.editor.reconciled = false;
            }
            if let Some(previous) = &self.model.editor.intake
                && !previous
                    .open_batches
                    .iter()
                    .map(|batch| batch.id)
                    .eq(intake.open_batches.iter().map(|batch| batch.id))
            {
                self.model.editor.reconciled = false;
                self.model.editor.batch_confirm = false;
            }
            self.model.editor.intake = Some(intake);
            return;
        }
        if let read::Data::Settings(settings) = &data {
            self.model.batch_limit = Some(settings.max_batch_size);
        }
        let private = self.model.privacy.is_on();
        if let read::Data::Batch(detail) = &mut data
            && private
        {
            // Asked for before the mode was turned on again.
            detail.numbers = None;
        }
        if let read::Data::Run(detail) = &mut data {
            if let Some(read::Data::Run(previous)) = &mut self.model.read
                && previous.run.id == detail.run.id
                && detail.items.is_none()
            {
                detail.items = previous.items.take();
                detail.report_hint = previous.report_hint;
                detail.numbers_version = previous.numbers_version;
            }
            if !self.model.browse.reveal_report || self.model.browse.run != Some(detail.run.id) {
                self.model.browse.reveal_report = false;
                if private {
                    detail.hide_numbers();
                }
            }
            if detail.report_hint.is_some()
                || !matches!(detail.items, Some(read::ReportItems::Rows(_)))
            {
                self.model.browse.reveal_report = false;
            }
            if detail.items.is_some() {
                self.model.browse.load_report = false;
            }
        }
        self.model.read = Some(data);
    }
}

pub(crate) fn valid_operator_id(id: &str) -> bool {
    let mut chars = id.bytes();
    id.len() <= 64
        && chars.next().is_some_and(|byte| byte.is_ascii_alphabetic())
        && chars.all(|byte| byte.is_ascii_alphanumeric() || matches!(byte, b'_' | b'-'))
}

pub enum BrowseIntent {
    Operator(String),
    Batch(uuid::Uuid),
    Run(uuid::Uuid),
    Back,
    BatchStatus(&'static str),
    ItemState(&'static str),
    ItemReason(&'static str),
    RunStatus(&'static str),
    ApplyRunOperator,
    Page(bool),
    PasteSurface,
    LoadReport,
    RevealReport(bool),
}
