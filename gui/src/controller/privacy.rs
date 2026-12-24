//! Privacy mode at the shell: the check of the API's masking, and what a transition clears.
use std::sync::Arc;

use zeroize::Zeroizing;

use super::{Clock, Controller};
use crate::{
    model::Problem,
    privacy::{Answer, Status},
    read::Data,
};

impl Controller {
    pub(super) fn set_privacy(&mut self, on: bool) {
        if on {
            self.conceal();
        } else if self.model.unlocked {
            self.model.privacy.turn_off();
        }
    }

    /// Hide every customer number now, however it came on screen. Used when the owner asks
    /// for it and when the window is hidden; Lock clears more than this.
    pub(super) fn conceal(&mut self) {
        self.model.privacy.turn_on();
        self.drafts.db2.reveal = false;
        self.drafts.anomaly.reveal = false;
        self.model.customers.reveal = false;
        // A reveal check that is still on its way must not open numbers when it answers.
        self.reveal_void |= self.model.search.busy || self.model.dedupe.busy;
        self.model.search.reveal = false;
        self.model.search.reveal_until = None;
        self.model.dedupe.reveal_until = None;
        self.model.run_summary.reveal = false;
        self.hide_report();
        self.forget_page_numbers();
        self.model.recovery.clear_number();
        self.model.recovery.followed = None;
    }

    /// Report rows and batch items have full numbers only because privacy mode is off.
    fn forget_page_numbers(&mut self) {
        match &mut self.model.read {
            Some(Data::Run(detail)) => detail.hide_numbers(),
            Some(Data::Batch(detail)) => detail.numbers = None,
            _ => {}
        }
    }

    /// The check to send now, on its own thread beside the page's poll.
    pub fn privacy_take_check(&mut self, clock: &Clock) -> Option<(u64, Arc<Zeroizing<String>>)> {
        let token = Arc::clone(self.token.as_ref()?);
        Some((self.model.privacy.take_check(clock.elapsed)?, token))
    }

    /// `None` means the background request ended without a reply. An answer to a question from
    /// before Lock, a hidden window or a later change of the mode is dropped.
    pub fn privacy_reply(
        &mut self,
        ticket: u64,
        reply: Option<Result<Answer, Problem>>,
        clock: &Clock,
    ) {
        if !self.model.privacy.awaits(ticket) {
            return;
        }
        let reply = reply.unwrap_or(Err(Problem::Response));
        if reply == Err(Problem::Unauthorized) {
            self.reject_token();
            return;
        }
        self.model.privacy.answered(ticket, reply, clock.elapsed);
        match self.model.privacy.status() {
            Status::Masked => self.drop_numbers(),
            Status::Showing => self.recovery_follow(clock),
            _ => {}
        }
    }

    /// The API masks numbers now, so what was read before has no place in memory either.
    fn drop_numbers(&mut self) {
        self.forget_page_numbers();
        if let Some(Data::Customers(page)) = &mut self.model.read {
            page.drop_numbers();
        }
        self.model.search.drop_numbers();
        self.model.dedupe.reveal_until = None;
        if let Some(preview) = &mut self.model.dedupe.preview {
            preview.clear_numbers();
        }
        self.model.run_summary.drop_numbers();
        self.drafts.anomaly.drop_numbers();
        self.drafts.db2.drop_numbers();
        // The owner's own reveal of one event is allowed also while the API masks.
        if !self.model.recovery.revealed_by_owner() {
            self.model.recovery.clear_number();
        }
    }
}
