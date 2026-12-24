//! Shell wiring of Shop tools. The screen keeps its own state; the controller adds the
//! token, and carries the question, the confirmation and its answer between the screen and
//! the owner's dialog, which lies above every page.
//!
//! A reply is matched by its request's ticket, like in database maintenance: an export and
//! its confirmation have to survive navigation.

use std::{sync::Arc, time::Duration};

use zeroize::Zeroizing;

use super::{Clock, Controller};
use crate::{
    model::Page,
    owner_action,
    session_export::{Action, Request, Response},
};

type Token = Arc<Zeroizing<String>>;

impl Controller {
    fn session_export_shown(&self) -> bool {
        self.model.unlocked && self.model.page == Page::ShopTools
    }

    pub(super) fn session_export_action(&mut self, action: Action) {
        if self.session_export_shown()
            && let Some(request) = self.model.session_export.dispatch(action)
        {
            self.session_export_request = Some(request);
        }
    }

    pub(super) fn session_export_tick(&mut self, clock: &Clock, visible: bool) {
        if visible
            && self.session_export_shown()
            && let Some(request) = self.model.session_export.tick(clock.elapsed)
        {
            self.session_export_request = Some(request);
        }
    }

    pub(super) fn session_export_wake(&self) -> Option<Duration> {
        let shown = self.session_export_shown();
        shown.then(|| self.model.session_export.wake())?
    }

    pub(super) fn session_export_lock(&mut self) {
        self.model.session_export.lock();
        self.session_export_request = None;
    }

    /// The next request. What the owner confirmed goes first, on any page.
    pub fn session_export_take_request(&mut self) -> Option<(Token, Request)> {
        let token = self.token.clone()?;
        if let Some(confirmation) = self
            .drafts
            .owner_action
            .take_confirmation(owner_action::Work::SessionExport)
        {
            self.session_export_request = self.model.session_export.send(confirmation);
        }
        Some((token, self.session_export_request.take()?))
    }

    /// `None` means the background request ended without a reply. The screen drops an answer
    /// that it no longer waits for, also one from before a lock.
    pub fn session_export_reply(
        &mut self,
        ticket: u64,
        reply: Option<Box<Response>>,
        clock: &Clock,
    ) {
        let screen = &mut self.model.session_export;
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
