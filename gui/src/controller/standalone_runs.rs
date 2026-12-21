use super::{Clock, Controller};
use crate::{
    model::{Page, Problem},
    standalone_runs::{Action, DAYS, PAGE_SIZE, POLL_INTERVAL, Query, Reply, STATUSES, State},
};

impl Controller {
    pub(super) fn standalone_runs_shown(&self) -> bool {
        self.model.page == Page::Runs && self.model.standalone_runs.active
    }

    pub(super) fn standalone_runs_query(&self) -> Query {
        self.model.standalone_runs.query()
    }

    /// Once per unlock the backend is asked, outside the poll, whether it has the route at
    /// all. Returns the session and token for that one request.
    pub fn standalone_runs_probe_wanted(
        &mut self,
    ) -> Option<(u64, std::sync::Arc<zeroize::Zeroizing<String>>)> {
        let state = &mut self.model.standalone_runs;
        if !self.model.unlocked
            || self.model.page != Page::Runs
            || state.available.is_some()
            || state.probed
        {
            return None;
        }
        let token = self.token.clone()?;
        state.probed = true;
        Some((self.session, token))
    }

    /// The answer of that request; one from an older session, or a failed check, changes nothing.
    pub fn standalone_runs_probe_done(&mut self, session: u64, answer: Option<bool>) {
        if session == self.session
            && self.model.unlocked
            && let Some(on) = answer
        {
            self.model.standalone_runs.available = Some(on);
        }
    }

    pub(super) fn standalone_runs_action(&mut self, action: Action, clock: &Clock) {
        if !self.model.unlocked || self.model.page != Page::Runs {
            return;
        }
        let state = &mut self.model.standalone_runs;
        match action {
            Action::Show => {
                if state.active || state.available != Some(true) {
                    return;
                }
                *state = State {
                    active: true,
                    available: state.available,
                    probed: true,
                    ..State::default()
                };
                self.model.read = None;
                self.query_changed(true, clock);
                return;
            }
            Action::Hide => {
                if !state.active {
                    return;
                }
                state.leave();
                self.model.read = None;
                self.query_changed(true, clock);
                return;
            }
            _ if !state.active => return,
            Action::Refresh => {}
            Action::Days(days) => {
                if !DAYS.contains(&days) || days == state.days {
                    return;
                }
                state.days = days;
                state.offset = 0;
                state.selection = None;
                state.detail = None;
                state.detail_problem = None;
            }
            Action::Status(status) => {
                if !STATUSES.iter().any(|(key, _)| *key == status) || status == state.status {
                    return;
                }
                state.status = status;
                state.offset = 0;
                state.selection = None;
                state.detail = None;
                state.detail_problem = None;
            }
            Action::Next => {
                if !state.has_next() {
                    return;
                }
                state.offset += PAGE_SIZE;
            }
            Action::Previous => {
                if state.offset == 0 {
                    return;
                }
                state.offset = state.offset.saturating_sub(PAGE_SIZE);
            }
            Action::Open(name) => {
                if !state
                    .list
                    .as_ref()
                    .is_some_and(|list| list.rows.iter().any(|row| row.report_run_id == name))
                {
                    return;
                }
                state.selection = Some(name);
                state.detail = None;
                state.detail_problem = None;
            }
            Action::Back => {
                state.selection = None;
                state.detail = None;
                state.detail_problem = None;
            }
        }
        state.loading = false;
        self.query_changed(false, clock);
        self.due = clock.elapsed;
    }

    pub(super) fn complete_standalone_runs(&mut self, reply: Reply, clock: &Clock) {
        let state = &mut self.model.standalone_runs;
        state.loading = false;
        let Reply::Loaded(loaded) = reply;
        // A reply for an older window, filter, page or selection is dropped, not shown.
        if !state.active || loaded.query != state.query() {
            self.due = clock.elapsed;
            return;
        }
        state.list = Some(loaded.list);
        state.list_problem = None;
        state.detail_problem = None;
        state.detail = match loaded.detail {
            Some(Ok(detail)) => Some(detail),
            Some(Err(problem)) => {
                state.detail_problem = Some(problem);
                None
            }
            None => None,
        };
        self.succeeded(clock);
    }

    pub(super) fn standalone_runs_failed(&mut self, problem: Problem, clock: &Clock) {
        let state = &mut self.model.standalone_runs;
        state.loading = false;
        if problem == Problem::NotFound {
            // The backend answered that the route is off: drop back to API runs, hide the
            // tab and ask no more until the next unlock.
            state.leave();
            state.available = Some(false);
            state.probed = true;
            self.model.read = None;
            self.query_changed(true, clock);
            self.model.local_notice = Some(
                "Runs started outside the API are turned off on the backend (TASKBOT_API_STANDALONE_RUNS).",
            );
            return;
        }
        state.list_problem = Some(problem);
        state.detail = None;
        self.due = clock.elapsed + POLL_INTERVAL;
    }
}
