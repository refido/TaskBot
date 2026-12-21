use std::time::Duration;

use uuid::Uuid;

use super::{Clock, Controller};
use crate::{
    dedupe::{
        self, Action, Approval, Issue, JobStatus, Query, Recovery, Reply, Review, Selection, State,
    },
    model::{Page, Problem},
};

const ACCESS_INTERVAL: Duration = Duration::from_secs(10);
const STATUS_INTERVAL: Duration = Duration::from_secs(3);

impl Controller {
    pub(super) fn reset_dedupe(&mut self, keep_job: bool) {
        let state = &mut self.model.dedupe;
        let job = keep_job.then(|| state.job.take()).flatten();
        *state = State {
            job,
            recovery: self
                .model
                .unlocked
                .then_some(self.dedupe_confirmation)
                .flatten()
                .map(|(plan_id, _)| Recovery {
                    plan_id,
                    cli_stopped: false,
                }),
            ..State::default()
        };
        self.dedupe_pending = None;
        self.dedupe_active = None;
        self.dedupe_verified = None;
    }

    pub(super) fn dedupe_query(&self) -> Option<Query> {
        let state = &self.model.dedupe;
        if let Some(query) = &self.dedupe_pending {
            return Some(query.clone());
        }
        if state.issue == Some(Issue::NotInstalled) || state.issue == Some(Issue::Stale) {
            return None;
        }
        if let Some(job) = &state.job {
            return (job.status == JobStatus::Queued).then_some(Query::Job(job.job_id));
        }
        if state.issue.is_none()
            && (state.preview.is_some() || state.review.is_some() || state.recovery.is_some())
        {
            return Some(Query::Check);
        }
        None
    }

    pub(super) fn tick_dedupe(&mut self, clock: &Clock, visible: bool) {
        if self.model.page != Page::Deduplication {
            return;
        }
        let state = &mut self.model.dedupe;
        state.fresh = self
            .dedupe_verified
            .is_some_and(|last| clock.elapsed.saturating_sub(last) < dedupe::FRESH_FOR);
        if !visible || !state.fresh || state.reveal_until.is_some_and(|end| clock.elapsed >= end) {
            state.reveal_until = None;
        }
        if let Some(review) = &mut state.review {
            let remaining = remaining(review, clock);
            review.seconds_left = remaining.as_secs() + u64::from(remaining.subsec_nanos() != 0);
        }
        if let Some(query) = &self.dedupe_pending
            && query.writing()
            && (!visible
                || !state.fresh
                || matches!(query, Query::Confirm { .. })
                    && state
                        .review
                        .as_ref()
                        .is_none_or(|review| review.seconds_left == 0))
        {
            self.dedupe_pending = None;
            state.busy = false;
            state.writing = false;
        }
    }

    pub(super) fn dedupe_wake(&self, clock: &Clock) -> Option<Duration> {
        if self.model.page != Page::Deduplication {
            return None;
        }
        let state = &self.model.dedupe;
        let expiry_tick = state
            .review
            .as_ref()
            .filter(|review| review.seconds_left != 0)
            .map(|review| (clock.elapsed + Duration::from_secs(1)).min(review.deadline));
        state
            .reveal_until
            .into_iter()
            .chain(expiry_tick)
            .chain(
                self.dedupe_verified
                    .filter(|_| state.fresh)
                    .map(|last| last + dedupe::FRESH_FOR),
            )
            .min()
    }

    pub(super) fn dedupe_dispatched(&mut self, query: &Query) {
        self.dedupe_pending = None;
        if let Query::Confirm { plan_id, key } = query {
            self.dedupe_confirmation = Some((*plan_id, *key));
        }
        self.dedupe_active = Some(query.clone());
        self.model.dedupe.busy = true;
    }

    pub(super) fn dedupe_action(&mut self, action: Action, clock: &Clock) {
        if !self.model.unlocked || self.model.page != Page::Deduplication || self.model.editor.busy
        {
            return;
        }
        self.tick_dedupe(clock, true);
        let state = &mut self.model.dedupe;
        if state.busy {
            return;
        }
        state.reveal_until = None;
        let query = match action {
            Action::Load => {
                if state.recovery.is_some()
                    || state
                        .job
                        .as_ref()
                        .is_some_and(|job| job.status == JobStatus::Queued)
                {
                    return;
                }
                *state = State::default();
                self.dedupe_verified = None;
                Query::Preview {
                    offset: 0,
                    snapshot: None,
                }
            }
            Action::CheckAccess if state.review.is_some() || state.recovery.is_some() => {
                Query::Check
            }
            Action::Page(next) => {
                if !state.fresh || state.review.is_some() {
                    return;
                }
                let Some(page) = &state.preview else { return };
                let offset = if next {
                    let offset = page.offset.saturating_add(dedupe::PAGE_SIZE);
                    if offset >= page.total {
                        return;
                    }
                    offset
                } else if page.offset != 0 {
                    page.offset.saturating_sub(dedupe::PAGE_SIZE)
                } else {
                    return;
                };
                Query::Preview {
                    offset,
                    snapshot: Some(page.snapshot_id.clone()),
                }
            }
            Action::Select(id, selected) if state.can_write() && state.review.is_none() => {
                if !selected {
                    state.selections.remove(&id);
                } else if state.selections.len() < dedupe::MAX_SELECTION
                    && let Some((area, remove)) = state
                        .preview
                        .as_ref()
                        .and_then(|page| page.rows.iter().find(|pair| pair.pair_id == id))
                        .and_then(|pair| pair.removable().map(|remove| (pair.area, remove)))
                {
                    state.selections.entry(id).or_insert(Selection {
                        area,
                        remove,
                        approved: false,
                    });
                }
                return;
            }
            Action::Approve(id, approved) if state.can_write() && state.review.is_none() => {
                if let Some(selection) = state.selections.get_mut(&id) {
                    selection.approved = approved;
                }
                return;
            }
            Action::Prepare if state.can_prepare() => {
                let Some(page) = &state.preview else { return };
                if page.allocation.after(&state.selections).is_none() {
                    self.dedupe_blocked(Issue::Stale);
                    return;
                }
                Query::Plan {
                    snapshot: page.snapshot_id.clone(),
                    approvals: state
                        .selections
                        .iter()
                        .map(|(id, selection)| Approval {
                            pair_id: id.clone(),
                            operator_approved: selection.approved,
                        })
                        .collect(),
                    key: Uuid::new_v4(),
                }
            }
            Action::ExactDeletions(value) | Action::CliStopped(value) if state.can_write() => {
                if let Some(review) = &mut state.review
                    && review.seconds_left != 0
                {
                    if matches!(action, Action::ExactDeletions(_)) {
                        review.exact_deletions = value;
                    } else {
                        review.cli_stopped = value;
                    }
                }
                return;
            }
            Action::Confirm if state.can_confirm() => {
                let Some(review) = &mut state.review else {
                    return;
                };
                Query::Confirm {
                    plan_id: review.plan.plan_id,
                    key: Uuid::new_v4(),
                }
            }
            Action::RecoveryCliStopped(value) if state.can_write() => {
                if let Some(recovery) = &mut state.recovery {
                    recovery.cli_stopped = value;
                }
                return;
            }
            Action::Recover if state.can_recover() => {
                let Some((plan_id, key)) = self.dedupe_confirmation else {
                    return;
                };
                Query::Recover { plan_id, key }
            }
            Action::Reveal(true) if state.fresh && state.review.is_none() => {
                let Some(version) = state.preview.as_ref().and_then(|page| page.reveal_version)
                else {
                    return;
                };
                Query::Reveal(version)
            }
            Action::JobStatus => {
                let Some(job) = &state.job else { return };
                Query::Job(job.job_id)
            }
            Action::Cancel if state.can_cancel() => {
                let Some(job) = &state.job else { return };
                Query::Cancel(job.job_id)
            }
            _ => return,
        };
        if !query.writing() {
            state.issue = None;
        }
        state.busy = true;
        self.reveal_void = false;
        state.writing = query.writing();
        self.dedupe_pending = Some(query);
        self.due = clock.elapsed;
    }

    pub(super) fn complete_dedupe(&mut self, reply: Reply, clock: &Clock) {
        let active = self.dedupe_active.take();
        let state = &mut self.model.dedupe;
        state.busy = false;
        state.writing = false;
        state.issue = None;
        match reply {
            Reply::Preview(preview) => state.preview = Some(preview),
            Reply::Checked => {}
            // A late answer after the window was hidden grants nothing.
            Reply::Reveal(true) if self.reveal_void => {}
            Reply::Reveal(true) => {
                state.reveal_until = Some(clock.elapsed + crate::search::REVEAL_DURATION);
            }
            Reply::Reveal(false) => {
                self.dedupe_blocked(Issue::Stale);
                return;
            }
            Reply::Plan(plan) => {
                if !state.preview.as_ref().is_some_and(|page| {
                    page.allocation == plan.allocation_before
                        && page.allocation.after(&state.selections) == Some(plan.allocation_after)
                }) {
                    self.dedupe_blocked(Issue::Stale);
                    return;
                }
                state.preview = None;
                state.selections.clear();
                let remaining = (plan.expires_at - clock.utc)
                    .to_std()
                    .unwrap_or_default()
                    .min(Duration::from_secs(600));
                state.review = Some(Review {
                    plan,
                    deadline: clock.elapsed + remaining,
                    seconds_left: remaining.as_secs() + u64::from(remaining.subsec_nanos() != 0),
                    exact_deletions: false,
                    cli_stopped: false,
                });
            }
            Reply::Job(job) => {
                if state
                    .job
                    .as_ref()
                    .is_some_and(|current| current.plan_id != job.plan_id)
                {
                    self.dedupe_blocked(Issue::Api(Problem::Response));
                    self.due = clock.elapsed + STATUS_INTERVAL;
                    return;
                }
                state.preview = None;
                state.selections.clear();
                state.review = None;
                state.recovery = None;
                self.dedupe_confirmation = None;
                state.job = Some(job);
            }
            Reply::ConfirmationRefused(reason) => {
                state.review = None;
                state.recovery = None;
                self.dedupe_confirmation = None;
                self.dedupe_blocked(Issue::Refused(reason));
                return;
            }
            Reply::Blocked(issue) => {
                if active.as_ref().is_some_and(Query::confirming) {
                    self.show_confirmation_recovery();
                }
                self.dedupe_blocked(issue);
                self.due = clock.elapsed + STATUS_INTERVAL;
                return;
            }
        }
        self.succeeded(clock);
        self.model.dedupe.fresh = true;
        self.dedupe_verified = Some(clock.elapsed);
        let after = if self
            .model
            .dedupe
            .job
            .as_ref()
            .is_some_and(|job| job.status == JobStatus::Queued)
        {
            STATUS_INTERVAL
        } else {
            ACCESS_INTERVAL
        };
        self.due = clock.elapsed + after;
    }

    pub(super) fn dedupe_failed(&mut self, problem: Problem, clock: &Clock) {
        let issue = if self
            .dedupe_active
            .take()
            .as_ref()
            .is_some_and(Query::confirming)
        {
            self.show_confirmation_recovery();
            Issue::ConfirmUnknown
        } else {
            Issue::Api(problem)
        };
        self.dedupe_blocked(issue);
        self.due = clock.elapsed + ACCESS_INTERVAL;
    }

    fn show_confirmation_recovery(&mut self) {
        if let Some((plan_id, _)) = self.dedupe_confirmation {
            self.model.dedupe.review = None;
            self.model.dedupe.recovery = Some(Recovery {
                plan_id,
                cli_stopped: false,
            });
        }
    }

    fn dedupe_blocked(&mut self, issue: Issue) {
        let state = &mut self.model.dedupe;
        state.issue = Some(issue);
        state.busy = false;
        state.writing = false;
        state.fresh = false;
        state.reveal_until = None;
        if let Some(recovery) = &mut state.recovery {
            recovery.cli_stopped = false;
        }
        self.dedupe_verified = None;
        if let Some(page) = &mut state.preview {
            page.clear_numbers();
        }
    }
}

fn remaining(review: &Review, clock: &Clock) -> Duration {
    review.deadline.saturating_sub(clock.elapsed).min(
        (review.plan.expires_at - clock.utc)
            .to_std()
            .unwrap_or_default(),
    )
}
