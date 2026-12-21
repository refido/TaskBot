use super::{Clock, Controller, WriteAction};
use crate::{
    model::{Page, RunStatus},
    read::{self, Data},
    run_queue::transport::{Job, Outcome},
    run_queue::{Action, Draft, Submission},
};

impl Controller {
    pub(super) fn prepare_batch(&mut self, id: uuid::Uuid, clock: &Clock) {
        let model = &self.model;
        if model.page != Page::Batches
            || !model.can_write()
            || model.dedupe.writing
            || model.run_queue.retry.is_some()
            || model.run_queue.reconcile
        {
            return;
        }
        let batch = match &model.read {
            Some(Data::Batch(detail)) => &detail.batch,
            Some(Data::Batches(rows)) => {
                let Some(batch) = rows.iter().find(|batch| batch.id == id) else {
                    return;
                };
                batch
            }
            _ => return,
        };
        if batch.id != id || batch.status != "Open" || batch.pending == 0 {
            return;
        }
        let target = (id, batch.operator.clone());
        self.dispatch(super::Intent::Navigate(Page::Runs), clock);
        self.model.run_queue.notice = None;
        self.queue_write(
            WriteAction::RunQueue(Box::new(Job::Open(Some(target)))),
            clock,
        );
    }

    pub(super) fn run_queue_action(&mut self, action: Action, clock: &Clock) {
        if self.model.page != Page::Runs || !self.model.unlocked || self.model.editor.busy {
            return;
        }
        let queue = &mut self.model.run_queue;
        match action {
            Action::Dismiss => {
                if queue.review.take().is_none() && queue.cancel.take().is_none() {
                    queue.setup = None;
                    self.drafts.queue = Draft::default();
                }
                return;
            }
            Action::ClearFilter => {
                self.model.browse.submitted_runs = None;
                self.model.browse.offset = 0;
                self.query_changed(true, clock);
                return;
            }
            _ if !self.model.can_write() => return,
            _ => {}
        }
        let queue = &mut self.model.run_queue;
        let job = match action {
            Action::Open if queue.retry.is_none() && !queue.reconcile => Job::Open(None),
            Action::Review if queue.retry.is_none() && !queue.reconcile => {
                let Some(setup) = &queue.setup else { return };
                match setup.request(&self.drafts.queue) {
                    Ok(request) => Job::Preview(request),
                    Err(message) => {
                        queue.notice = Some(message.into());
                        return;
                    }
                }
            }
            Action::Confirm if queue.retry.is_none() && !queue.reconcile => {
                let Some(review) = queue.review.take() else {
                    return;
                };
                Job::Submit(Submission::confirmed(review))
            }
            Action::Replay => {
                let Some(submission) = queue.retry.clone() else {
                    return;
                };
                Job::Replay(submission)
            }
            Action::Reconcile => {
                queue.retry = None;
                queue.reconcile = false;
                queue.notice = None;
                return;
            }
            Action::AskCancel(id) if queued(&self.model.read, id) => {
                queue.cancel = Some(id);
                return;
            }
            Action::Cancel => {
                let Some(id) = queue
                    .cancel
                    .take()
                    .filter(|id| queued(&self.model.read, *id))
                else {
                    return;
                };
                Job::Cancel(id)
            }
            _ => return,
        };
        queue.notice = None;
        queue.pending_submission = matches!(job, Job::Submit(_) | Job::Replay(_));
        self.queue_write(WriteAction::RunQueue(Box::new(job)), clock);
    }

    pub(super) fn apply_run_queue(&mut self, outcome: Outcome) {
        let queue = &mut self.model.run_queue;
        match outcome {
            Outcome::Open(setup, target) => {
                self.drafts.queue = if let Some((id, operator)) = target {
                    if !setup
                        .operators
                        .iter()
                        .any(|op| op.active && op.operator_id == operator)
                        || !setup.batches.iter().any(|b| {
                            b.batch_id == id && b.operator_id == operator && b.pending_count > 0
                        })
                    {
                        queue.notice = Some("Batch unavailable. Check the active operator and pending items in Batches.".into());
                        return;
                    }
                    Draft {
                        single: true,
                        batch_source: true,
                        selected: [operator].into(),
                        batch_id: Some(id),
                        ..Default::default()
                    }
                } else {
                    Draft {
                        selected: setup
                            .operators
                            .iter()
                            .filter(|row| row.active)
                            .map(|row| row.operator_id.clone())
                            .collect(),
                        ..Default::default()
                    }
                };
                queue.setup = Some(*setup);
            }
            Outcome::Review(review) => queue.review = Some(review),
            Outcome::Changed(review) => {
                queue.notice = Some("The shop settings, operator, batch or recovery context changed. Review the updated details.".into());
                queue.review = Some(review);
            }
            Outcome::Submitted(result) => {
                queue.reconcile = false;
                self.model.browse = read::Browse {
                    submitted_runs: Some(result.runs.iter().map(|(id, _, _)| *id).collect()),
                    ..Default::default()
                };
                self.model.read = None;
                queue.result = Some(result);
                queue.setup = None;
                self.drafts.queue = Draft::default();
            }
            Outcome::Cancelled => queue.notice = Some("Run cancelled.".into()),
        }
    }
}

fn queued(data: &Option<Data>, id: uuid::Uuid) -> bool {
    let queued = |run: &read::Run| run.id == id && matches!(run.status, RunStatus::Queued);
    match data {
        Some(Data::Runs(rows)) => rows.iter().any(queued),
        Some(Data::Run(detail)) => queued(&detail.run),
        _ => false,
    }
}
