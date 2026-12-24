//! Shell wiring of database maintenance in Settings and in the run details. The screen keeps
//! its own state; the controller adds the token and the one pending request.
//!
//! A reply is matched by its request's ticket, not by the controller's session. That number
//! also changes with every other page, and a job has to survive navigation.

use std::{sync::Arc, time::Duration};

use zeroize::Zeroizing;

use super::{Clock, Controller};
use crate::{
    maintenance::{Action, Request, Response},
    model::Page,
};

type Token = Arc<Zeroizing<String>>;

impl Controller {
    fn maintenance_shown(&self) -> bool {
        self.model.unlocked
            && match self.model.page {
                Page::Settings => true,
                Page::Runs => self.model.browse.run.is_some(),
                _ => false,
            }
    }

    pub(super) fn maintenance_action(&mut self, action: Action) {
        if self.maintenance_shown()
            && let Some(request) = self.model.maintenance.dispatch(action)
        {
            self.maintenance_request = Some(request);
        }
    }

    pub(super) fn maintenance_tick(&mut self, clock: &Clock, visible: bool) {
        if visible
            && self.maintenance_shown()
            && let Some(request) = self.model.maintenance.tick(clock.elapsed)
        {
            self.maintenance_request = Some(request);
        }
    }

    pub(super) fn maintenance_wake(&self, clock: &Clock) -> Option<Duration> {
        let shown = self.maintenance_shown();
        shown.then(|| self.model.maintenance.wake(clock.elapsed))?
    }

    pub(super) fn maintenance_lock(&mut self) {
        self.model.maintenance.lock();
        self.maintenance_request = None;
    }

    pub fn maintenance_take_request(&mut self) -> Option<(Token, Request)> {
        let token = self.token.clone()?;
        Some((token, self.maintenance_request.take()?))
    }

    /// `None` means the background request ended without a reply. The screen drops an answer
    /// that it no longer waits for, also one from before a lock.
    pub fn maintenance_reply(&mut self, ticket: u64, reply: Option<Box<Response>>) {
        match reply {
            Some(reply) => self.model.maintenance.complete(*reply),
            None => self.model.maintenance.abandon(ticket),
        }
    }
}
