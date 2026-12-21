use super::{Clock, Controller};
use crate::{
    model::{Page, Problem, wib},
    search::{Action, Area, Draft, LIMIT, Preset, Query, Reply},
};

impl Controller {
    pub(super) fn reset_search(&mut self) {
        self.model.search = Default::default();
        self.drafts.search = Default::default();
        self.drafts.search_paste = None;
        self.search_pending = (self.model.unlocked && self.model.page == Page::CustomerSearch)
            .then_some(Query::Operators);
        self.model.search.busy = self.search_pending.is_some();
        if self.search_pending.is_some() {
            self.model.problem = None;
        }
    }

    pub(super) fn search_action(&mut self, action: Action, clock: &Clock) {
        if !self.model.unlocked || self.model.page != Page::CustomerSearch {
            self.drafts.search_paste = None;
            return;
        }
        let state = &mut self.model.search;
        let draft = &mut self.drafts.search;
        let was_busy = state.busy;
        if was_busy {
            self.drafts.search_paste = None;
            return;
        }
        state.reveal = false;
        state.reveal_until = None;
        let query = match action {
            Action::Edited
            | Action::Paste
            | Action::ClearNumbers
            | Action::Preset(_)
            | Action::Remove(_)
            | Action::Reset => {
                state.issues.retain(|key, _| {
                    matches!(action, Action::Edited | Action::Remove(_))
                        && *key == "customer_numbers"
                });
                match action {
                    Action::Paste => {
                        if let Some(raw) = self.drafts.search_paste.take()
                            && let Err(reason) = draft.numbers.replace(raw)
                        {
                            draft.numbers = Default::default();
                            state.records = None;
                            state.issues.insert("customer_numbers", reason);
                            return;
                        }
                    }
                    Action::ClearNumbers => draft.numbers = Default::default(),
                    Action::Remove(filter) => draft.remove(filter),
                    Action::Reset => *draft = Draft::default(),
                    Action::Preset(preset) => {
                        let operator = draft.operator.take();
                        *draft = Draft {
                            operator,
                            ..Default::default()
                        };
                        match preset {
                            Preset::Outside => {
                                draft.area = Area::Outside;
                                draft.sort = crate::search::Sort::UpdatedOldest;
                            }
                            Preset::Both => {
                                draft.operator = None;
                                draft.area = Area::Inside;
                                draft.sort = crate::search::Sort::MaxQuotaAsc;
                            }
                            Preset::Number => draft.operator = None,
                            Preset::Quota => {
                                draft.quota_min = "1".into();
                                draft.quota_max = "4".into();
                            }
                            Preset::Status => draft.status_codes = "409, 422".into(),
                            Preset::Recent => {
                                draft.updated_from = wib(clock.utc).date_naive().to_string()
                            }
                        }
                    }
                    _ => {}
                }
                state.records = None;
                state.stale = false;
                state.problem = None;
                return;
            }
            Action::Operators => Query::Operators,
            Action::Counts => Query::Counts,
            Action::Reveal(false) => return,
            Action::Reveal(true) => {
                let Some(page) = state
                    .records
                    .as_ref()
                    .filter(|page| page.allows_reveal && !state.stale)
                else {
                    return;
                };
                Query::Reveal(page.settings_version)
            }
            Action::Search | Action::Refresh | Action::Page(_) => {
                if state.issues.contains_key("customer_numbers") {
                    return;
                }
                let offset = match action {
                    Action::Search => 0,
                    Action::Refresh => state.records.as_ref().map_or(0, |page| page.offset),
                    Action::Page(next) => {
                        let Some(page) = &state.records else {
                            return;
                        };
                        if next {
                            let next = page.offset.saturating_add(LIMIT);
                            if next >= page.total {
                                return;
                            }
                            next
                        } else {
                            page.offset.saturating_sub(LIMIT)
                        }
                    }
                    _ => unreachable!(),
                };
                match draft.filters(offset) {
                    Ok(filters) => Query::Rows(filters, draft.numbers.clone()),
                    Err(issues) => {
                        state.issues = issues;
                        state.stale = state.records.is_some();
                        return;
                    }
                }
            }
        };
        state.problem = None;
        state.issues.clear();
        state.busy = true;
        self.reveal_void = false;
        self.search_pending = Some(query);
        self.query_changed(false, clock);
        self.due = clock.elapsed;
    }

    pub(super) fn complete_search(&mut self, reply: Reply, clock: &Clock) {
        let state = &mut self.model.search;
        state.busy = false;
        match reply {
            Reply::Operators(operators) => state.operators = operators,
            Reply::Rows(records) => {
                state.records = Some(records);
                state.stale = false;
            }
            Reply::Counts(counts) => {
                state.counts = Some(counts);
                if state.records.is_none() {
                    state.stale = false;
                }
            }
            Reply::Invalid(issues) => {
                state.issues = issues;
                state.stale = state.records.is_some();
            }
            // A late answer after the window was hidden grants nothing.
            Reply::Reveal(true) if self.reveal_void => {}
            Reply::Reveal(true) => {
                state.reveal = true;
                state.reveal_until = Some(clock.elapsed + crate::search::REVEAL_DURATION);
            }
            Reply::Reveal(false) => {
                if let Some(records) = &mut state.records {
                    records.clear_numbers();
                }
                state.stale = true;
                self.model.local_notice =
                    Some("Masking settings changed. Refresh before revealing.");
            }
        }
        self.succeeded(clock);
    }

    pub(super) fn search_failed(&mut self, problem: Problem) {
        let state = &mut self.model.search;
        state.busy = false;
        state.reveal = false;
        state.reveal_until = None;
        state.stale = state.records.is_some() || state.counts.is_some();
        state.problem = Some(problem);
    }
}
