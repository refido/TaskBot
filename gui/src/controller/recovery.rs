use super::{Clock, Controller};
use crate::{
    model::{Page, Problem},
    recovery::{
        Action, Correction, CorrectionAction, EVENT_GONE, Flow, POLL_INTERVAL, Query,
        REVEAL_DURATION, Reply, Step,
    },
};

const JOB_POLL: std::time::Duration = std::time::Duration::from_secs(2);

impl Controller {
    pub(super) fn recovery_query(&self) -> Query {
        let state = &self.model.recovery;
        if let Some(request) = &state.pending {
            return request.clone();
        }
        if let Some(flow) = &state.correction {
            match (flow.step, &flow.request) {
                (Step::Loading, _) => return Query::Preview(flow.event_id),
                (Step::Sending, Some(request)) => return Query::Correct(request.clone()),
                (Step::Waiting, Some(request)) => return Query::CorrectionJob(request.key),
                _ => {}
            }
        }
        if state.number_requested
            && let Some(id) = state.selection
        {
            return Query::Number(id);
        }
        Query::Refresh(state.selection)
    }

    pub(super) fn recovery_action(&mut self, action: Action, clock: &Clock) {
        if !self.model.unlocked || self.model.page != Page::Recovery {
            return;
        }
        // With privacy mode off, the number belongs to the open event and not to one reveal.
        let follows = self.model.privacy.allows()
            && !matches!(
                action,
                Action::Open(_)
                    | Action::Back
                    | Action::ClearFocus
                    | Action::ShowNumber
                    | Action::HideNumber
            );
        let state = &mut self.model.recovery;
        if !follows {
            state.clear_number();
        }
        if state.pending.is_some() && !matches!(action, Action::Refresh) {
            return;
        }
        let keeps_receipt = matches!(action, Action::Refresh | Action::ShowNumber);
        match action {
            Action::Receipt(value) => {
                state.receipt = value;
                state.review = None;
                return;
            }
            Action::Review(decision) => {
                if state.allows(decision) {
                    state.review = Some(decision);
                }
                return;
            }
            Action::Cancel => {
                state.review = None;
                return;
            }
            Action::Confirm => {
                let Some(decision) = state.review.take() else {
                    return;
                };
                if !state.allows(decision) {
                    return;
                }
                let Some(d) = &state.detail else { return };
                state.pending = Some(Query::Submit(
                    uuid::Uuid::new_v4(),
                    d.event.event_id,
                    d.operator_id.clone(),
                    decision,
                ));
                state.notice = Some("Submitting recovery decision...");
                state.receipt.clear();
            }
            Action::Open(id) => {
                if !state
                    .inventory
                    .as_ref()
                    .is_some_and(|rows| rows.operator_for(id).is_some())
                {
                    return;
                }
                state.selection = Some(id);
                state.followed = None;
                state.detail = None;
                state.detail_problem = None;
                // It names the event decided before, not the one opened now.
                if state.notice == Some(EVENT_GONE) {
                    state.notice = None;
                }
            }
            Action::Back | Action::ClearFocus => {
                if matches!(action, Action::ClearFocus) {
                    state.focus = None;
                }
                state.selection = None;
                state.detail = None;
                state.detail_problem = None;
            }
            Action::ShowNumber => {
                if !self.model.privacy.allows_manual() {
                    return;
                }
                if state.selection.is_some() && state.inventory_problem.is_some() {
                    state.number_notice =
                        Some("Refresh recovery successfully before showing the number.");
                    return;
                }
                if state.detail.is_none()
                    || state.loading.is_some()
                    || state.detail_problem.is_some()
                {
                    return;
                }
                state.number_requested = true;
                state.number_by_owner = true;
            }
            Action::HideNumber => return,
            Action::Refresh => {}
            Action::Correction(action) => {
                if !correction_action(state, action) {
                    return;
                }
            }
        }
        state.review = None;
        if !keeps_receipt {
            state.receipt.clear();
        }
        state.loading = None;
        if follows && state.number_requested {
            // This request goes first. The number is asked for again after it.
            state.number_requested = false;
            state.followed = None;
        }
        self.query_changed(false, clock);
        self.due = clock.elapsed;
    }

    /// With privacy mode off and an API that does not mask, the open event shows its number
    /// without a reveal.
    pub(super) fn recovery_follow(&mut self, clock: &Clock) {
        if self.model.page != Page::Recovery || !self.model.privacy.allows() {
            return;
        }
        let state = &mut self.model.recovery;
        if state.number.is_some() {
            state.reveal_until = None;
            return;
        }
        let ready =
            state.detail.is_some() && state.pending.is_none() && state.inventory_problem.is_none();
        if ready && state.followed != state.selection {
            state.followed = state.selection;
            state.number_requested = true;
        }
        if state.number_requested {
            self.due = clock.elapsed;
        }
    }

    pub(super) fn complete_recovery(&mut self, reply: Reply, clock: &Clock) {
        let shows = self.model.privacy.allows();
        let state = &mut self.model.recovery;
        let request = state.loading.take();
        match reply {
            Reply::Job(job) => {
                let waiting = matches!(job.status.as_str(), "queued" | "running");
                state.notice = Some(match job.status.as_str() {
                    "queued" => "Queued. The worker handles recovery between runs.",
                    "running" => "Worker is processing recovery.",
                    "succeeded" => "Recovery completed. Refreshing events.",
                    "refused" => {
                        "Recovery refused. Check the current event and receipt before deciding again."
                    }
                    _ => {
                        "Delivery uncertain. Refresh and check Rekap and pending outcomes before acting."
                    }
                });
                if !waiting {
                    state.pending = None;
                    state.selection = None;
                    state.detail = None;
                    state.clear_number();
                }
                self.succeeded(clock);
                self.due =
                    clock.elapsed + std::time::Duration::from_secs(if waiting { 2 } else { 0 });
                return;
            }
            Reply::Refresh(inventory, detail, corrections) => {
                state.review = None;
                state.corrections = corrections;
                state.inventory = Some(inventory);
                state.inventory_problem = None;
                state.detail_problem = None;
                state.detail = match detail {
                    Some(Ok(detail)) => Some(detail),
                    Some(Err(problem)) => {
                        state.detail_problem = Some(problem);
                        None
                    }
                    None => {
                        if state.selection.is_some() {
                            state.detail_problem = Some(Problem::NotFound);
                        }
                        None
                    }
                };
                if state.detail.is_none() {
                    state.clear_number();
                    state.followed = None;
                }
                self.succeeded(clock);
                self.recovery_follow(clock);
                return;
            }
            Reply::Preview(preview) => {
                if let Some(flow) = &mut state.correction
                    && flow.step == Step::Loading
                    && flow.event_id == preview.candidate.event_id
                {
                    flow.preview = Some(preview);
                    flow.step = Step::Review;
                    flow.problem = None;
                }
            }
            Reply::Stale(preview) => {
                if let Some(flow) = &mut state.correction
                    && flow.step == Step::Sending
                    && flow.event_id == preview.candidate.event_id
                {
                    // Review the new evidence; a new confirmation makes a new key.
                    flow.preview = Some(preview);
                    flow.step = Step::Review;
                    flow.stale = true;
                    flow.ticked.clear();
                    flow.request = None;
                }
            }
            Reply::Gone(event) => {
                if matches!(request, Some(Query::Submit(..))) {
                    // The API knows no job for this key either, so there is none to follow.
                    state.pending = None;
                    state.selection = None;
                    state.detail = None;
                    state.clear_number();
                    state.notice = Some(EVENT_GONE);
                } else if let Some(flow) = &mut state.correction
                    && matches!(flow.step, Step::Loading | Step::Sending)
                    && flow.event_id == event
                {
                    // Nothing of the old review is worth keeping, and nothing is sent again.
                    *flow = Flow::new(event);
                    flow.step = Step::Gone;
                }
                self.succeeded(clock);
                self.due = clock.elapsed;
                return;
            }
            Reply::Refused(code) => {
                if let Some(flow) = &mut state.correction
                    && flow.step == Step::Sending
                {
                    flow.step = Step::Review;
                    flow.refusal = Some(code);
                    flow.request = None;
                }
            }
            Reply::CorrectionJob(job) => {
                let mut waiting = false;
                if let Some(flow) = &mut state.correction
                    && job.event_id == flow.event_id
                    && flow.request.as_ref().is_some_and(|r| r.key == job.job_id)
                    && matches!(flow.step, Step::Sending | Step::Waiting)
                {
                    waiting = matches!(job.status.as_str(), "queued" | "running");
                    flow.step = if waiting { Step::Waiting } else { Step::Done };
                    flow.job = Some(job);
                }
                self.succeeded(clock);
                self.due = clock.elapsed
                    + if waiting {
                        JOB_POLL
                    } else {
                        std::time::Duration::ZERO
                    };
                return;
            }
            Reply::Number(id, number) => {
                let expected = state.number_requested && state.selection == Some(id);
                let by_owner = state.number_by_owner;
                state.clear_number();
                if !by_owner && !shows {
                    // The mode asked, and it no longer knows that the API allows it.
                    state.followed = None;
                } else if expected {
                    if let Some(number) = number {
                        state.number = Some(number);
                        state.reveal_until =
                            (by_owner && !shows).then(|| clock.elapsed + REVEAL_DURATION);
                    } else {
                        state.number_notice = Some("Customer number unavailable.");
                    }
                }
            }
        }
        self.succeeded(clock);
    }

    pub(super) fn recovery_failed(&mut self, problem: Problem, clock: &Clock) {
        let state = &mut self.model.recovery;
        if let Some(flow) = &mut state.correction
            && matches!(
                state.loading,
                Some(Query::Preview(_) | Query::Correct(_) | Query::CorrectionJob(_))
            )
        {
            match state.loading.take() {
                // The request may have arrived. Never make a new key: offer the same one.
                Some(Query::Correct(_)) => {
                    flow.step = Step::Unsure;
                    flow.problem = Some(problem);
                }
                Some(Query::Preview(_)) => {
                    flow.step = Step::Review;
                    flow.problem = Some(problem);
                }
                _ => flow.problem = Some(problem),
            }
            self.due = clock.elapsed
                + if flow.step == Step::Waiting {
                    JOB_POLL
                } else {
                    POLL_INTERVAL
                };
            return;
        }
        if state.pending.is_some() {
            if matches!(state.loading, Some(Query::Job(_))) && problem == Problem::NotFound {
                state.pending = None;
                state.detail = None;
                state.notice = Some(
                    "No recovery job found. Refresh and verify the event before resubmitting.",
                );
            } else {
                state.notice =
                    Some("Recovery response uncertain. Checking job status without resubmitting.");
            }
            state.loading = None;
            self.due = clock.elapsed + std::time::Duration::from_secs(2);
            return;
        }
        state.review = None;
        let is_reveal = matches!(state.loading.take(), Some(Query::Number(_)));
        let wanted_number = state.number_requested;
        state.clear_number();
        if is_reveal {
            if wanted_number {
                state.number_notice = Some(problem.label());
            }
        } else {
            state.inventory_problem = Some(problem);
            state.detail = None;
            state.followed = None;
        }
        self.due = clock.elapsed + POLL_INTERVAL;
    }
}

/// Applies one correction step. True when a request must follow.
fn correction_action(state: &mut crate::recovery::State, action: CorrectionAction) -> bool {
    let busy = state
        .correction
        .as_ref()
        .is_some_and(|flow| matches!(flow.step, Step::Sending | Step::Unsure | Step::Waiting));
    match action {
        CorrectionAction::FilterOperator(operator) => {
            state.filter_operator = operator;
            false
        }
        CorrectionAction::OverdueOnly(only) => {
            state.overdue_only = only;
            false
        }
        CorrectionAction::Review(id) => {
            let listed = state
                .corrections
                .as_ref()
                .is_some_and(|list| list.items.iter().any(|item| item.event_id == id));
            if busy || !listed {
                return false;
            }
            state.correction = Some(Flow::new(id));
            true
        }
        CorrectionAction::Tick(check, ticked) => {
            if let Some(flow) = &mut state.correction
                && flow.step == Step::Review
            {
                if ticked {
                    flow.ticked.insert(check);
                } else {
                    flow.ticked.remove(&check);
                }
            }
            false
        }
        CorrectionAction::Continue => {
            if let Some(flow) = &mut state.correction
                && flow.can_continue()
            {
                flow.step = Step::Confirm;
            }
            false
        }
        CorrectionAction::GoBack => {
            if let Some(flow) = &mut state.correction
                && flow.step == Step::Confirm
            {
                flow.step = Step::Review;
            }
            false
        }
        CorrectionAction::Record => {
            let Some(flow) = &mut state.correction else {
                return false;
            };
            if flow.step != Step::Confirm || !flow.ready() {
                return false;
            }
            let Some(preview) = &flow.preview else {
                return false;
            };
            flow.request = Some(Correction {
                key: uuid::Uuid::new_v4(),
                event: flow.event_id,
                fingerprint: preview.fingerprint.clone(),
                checks: flow.ticked.iter().cloned().collect(),
            });
            flow.step = Step::Sending;
            flow.refusal = None;
            flow.stale = false;
            flow.problem = None;
            true
        }
        CorrectionAction::CheckWhatHappened => {
            let Some(flow) = &mut state.correction else {
                return false;
            };
            if flow.step != Step::Unsure || flow.request.is_none() {
                return false;
            }
            flow.step = Step::Sending;
            flow.problem = None;
            true
        }
        CorrectionAction::Close => {
            if !busy {
                state.correction = None;
            }
            false
        }
    }
}
