//! Shell wiring of the Rekap capture in Shop tools. It is the wiring of the session export
//! again, for a screen of its own: both can wait for a job at the same time, and the owner's
//! dialog says whose question it was.

use std::{sync::Arc, time::Duration};

use zeroize::Zeroizing;

use super::{Clock, Controller};
use crate::{
    model::{Page, wib},
    owner_action::{self, Work},
    rekap_capture::{Action, Request, Response},
};

type Token = Arc<Zeroizing<String>>;

impl Controller {
    fn rekap_capture_shown(&self) -> bool {
        self.model.unlocked && self.model.page == Page::ShopTools
    }

    pub(super) fn rekap_capture_action(&mut self, action: Action) {
        if self.rekap_capture_shown()
            && let Some(request) = self.drafts.rekap_capture.dispatch(action)
        {
            self.rekap_capture_request = Some(request);
        }
    }

    pub(super) fn rekap_capture_tick(&mut self, clock: &Clock, visible: bool) {
        if !visible {
            self.drafts.rekap_capture.hide();
        } else if self.rekap_capture_shown()
            && let Some(request) = self
                .drafts
                .rekap_capture
                .tick(clock.elapsed, wib(clock.utc).date_naive())
        {
            self.rekap_capture_request = Some(request);
        }
    }

    pub(super) fn rekap_capture_wake(&self) -> Option<Duration> {
        let shown = self.rekap_capture_shown();
        shown.then(|| self.drafts.rekap_capture.wake())?
    }

    pub(super) fn rekap_capture_lock(&mut self) {
        self.drafts.rekap_capture.lock();
        self.rekap_capture_request = None;
    }

    /// The next request. What the owner confirmed goes first, on any page.
    pub fn rekap_capture_take_request(&mut self) -> Option<(Token, Request)> {
        let token = self.token.clone()?;
        let dialog = &mut self.drafts.owner_action;
        if let Some(confirmation) = dialog.take_confirmation(Work::RekapCapture) {
            self.rekap_capture_request = self.drafts.rekap_capture.send(confirmation);
        }
        Some((token, self.rekap_capture_request.take()?))
    }

    /// `None` means the background request ended without a reply. The screen drops an answer
    /// that it no longer waits for, also one from before a lock.
    pub fn rekap_capture_reply(
        &mut self,
        ticket: u64,
        reply: Option<Box<Response>>,
        clock: &Clock,
    ) {
        let screen = &mut self.drafts.rekap_capture;
        match reply {
            Some(reply) => screen.complete(*reply, clock.elapsed),
            None => screen.abandon(ticket, clock.elapsed),
        }
        let (answer, ask) = (screen.take_answer(), screen.take_ask());
        if let Some((key, answer)) = answer {
            self.drafts.owner_action.answered(key, answer);
        }
        if let Some(ask) = ask {
            self.owner_action(owner_action::Action::Ask(ask));
        }
    }
}
