//! Shell wiring of the owner's confirmation. The dialog lies above every page, so the shell
//! gives it the clock and the token, and closes it with the page, the window and Lock. The
//! action's own screen opens it and takes what the owner confirmed.

use std::sync::Arc;

use zeroize::Zeroizing;

use super::{Clock, Controller};
use crate::owner_action::{Action, Request, Response, Work};

type Token = Arc<Zeroizing<String>>;

impl Controller {
    pub(super) fn owner_action(&mut self, action: Action) {
        if self.model.unlocked {
            self.drafts.owner_action.dispatch(action);
        }
    }

    pub(super) fn owner_action_tick(&mut self, clock: &Clock, visible: bool) {
        if !visible {
            self.drafts.owner_action.hide();
        }
        self.drafts.owner_action.tick(clock.elapsed);
    }

    pub fn owner_action_take_request(&mut self) -> Option<(Token, Request)> {
        let token = self.token.clone()?;
        Some((token, self.drafts.owner_action.take_request()?))
    }

    /// `None` means the background request ended without a reply.
    pub fn owner_action_reply(&mut self, ticket: u64, reply: Option<Response>, clock: &Clock) {
        let dialog = &mut self.drafts.owner_action;
        dialog.complete(ticket, reply, clock.utc);
        match dialog.take_found() {
            Some((Work::SessionExport, job)) => {
                self.model.session_export.follow(job, clock.elapsed);
            }
            Some((Work::RekapCapture, job)) => {
                self.drafts.rekap_capture.follow(job, clock.elapsed);
            }
            None => {}
        }
    }
}
