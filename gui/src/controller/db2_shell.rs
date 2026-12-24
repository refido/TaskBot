//! Shell wiring of the DB2 preview tab on Queue preview (parity P9). The screen keeps its
//! own state; the controller adds the session, the token and the one pending request.

use std::sync::Arc;

use uuid::Uuid;
use zeroize::Zeroizing;

use super::Controller;
use crate::{
    db2_preview::{Action, Kind, Outcome, Request, Response},
    model::Page,
};

type Token = Arc<Zeroizing<String>>;

impl Controller {
    pub(super) fn db2_action(&mut self, action: Action) {
        if !self.model.unlocked || self.model.page != Page::QueuePreview {
            return;
        }
        if matches!(action, Action::Show) {
            self.leave_anomaly();
        }
        if let Some(request) = self.drafts.db2.dispatch(action) {
            self.db2_request = Some(request);
        }
    }

    /// The session and token for the one route check of this unlock, on Queue preview only.
    pub fn db2_probe_wanted(&mut self) -> Option<(u64, Token)> {
        if !self.model.unlocked || self.model.page != Page::QueuePreview {
            return None;
        }
        let token = self.token.clone()?;
        self.drafts
            .db2
            .probe_wanted()
            .then_some((self.session, token))
    }

    /// An answer from an earlier unlock is dropped.
    pub fn db2_probe_done(&mut self, session: u64, answer: Option<bool>) {
        if session == self.session && self.model.unlocked {
            self.drafts.db2.probe_done(answer);
        }
    }

    pub fn db2_take_request(&mut self) -> Option<(u64, Token, Request)> {
        let token = self.token.clone()?;
        let request = self.db2_request.take()?;
        Some((self.session, token, request))
    }

    /// Lock: forget the screen, and queue a discard on the API for each open same-day
    /// comparison, with the token of the session that opened it.
    pub(super) fn db2_lock(&mut self, token: Option<Token>) {
        let open = self.drafts.db2.lock();
        self.db2_request = None;
        if let Some(token) = token {
            for (operator, id) in open {
                self.db2_discard(token.clone(), operator, id);
            }
        }
    }

    fn db2_discard(&mut self, token: Token, operator: String, id: Uuid) {
        let request = Request {
            ticket: 0,
            kind: Kind::Discard { operator, id },
        };
        self.db2_discards.push((token, request));
    }

    /// Discards to send without waiting for their answer (a 404 means it already ended).
    pub fn db2_take_discards(&mut self) -> Vec<(Token, Request)> {
        std::mem::take(&mut self.db2_discards)
    }

    /// A reply with the token its request was sent with. A comparison that opened after
    /// Lock is discarded instead of dropped, so the API does not keep it until it expires.
    pub fn db2_reply_from(&mut self, session: u64, token: Token, reply: Option<Box<Response>>) {
        if (session != self.session || !self.model.unlocked)
            && let Some(reply) = &reply
            && let (Some(operator), Outcome::Opened(Ok(opened))) = (&reply.operator, &reply.outcome)
        {
            self.db2_discard(token, operator.clone(), opened.comparison_id);
            return;
        }
        self.db2_reply(session, reply);
    }

    /// `None` means the background request ended without a reply.
    pub fn db2_reply(&mut self, session: u64, reply: Option<Box<Response>>) {
        if session != self.session || !self.model.unlocked {
            return;
        }
        match reply {
            Some(reply) => self.drafts.db2.complete(*reply),
            None => self.drafts.db2.abandon(),
        }
        if let Some(version) = self.drafts.db2.settings_version {
            self.model.privacy.saw(version);
        }
    }
}

#[cfg(test)]
mod tests {
    use std::time::Duration;

    use chrono::{NaiveDate, Utc};
    use eframe::egui;
    use egui_kittest::{Harness, kittest::Queryable};
    use uuid::Uuid;
    use zeroize::Zeroizing;

    use crate::{
        controller::{Clock, Controller, Intent},
        db2_preview::{Action, Area, Day, Failure, Kind, Opened, Outcome, Response, SWITCH_OFF},
        model::Page,
    };

    fn clock() -> Clock {
        Clock {
            elapsed: Duration::ZERO,
            utc: Utc::now(),
        }
    }

    fn unlocked() -> Controller {
        let mut controller = Controller::default();
        controller.drafts.token = Zeroizing::new("synthetic-token".into());
        controller.dispatch(Intent::Unlock, &clock());
        controller
    }

    #[test]
    fn the_route_is_checked_once_and_only_on_queue_preview() {
        let mut controller = unlocked();
        assert!(controller.db2_probe_wanted().is_none(), "not on Dashboard");
        controller.dispatch(Intent::Navigate(Page::QueuePreview), &clock());
        let (session, _) = controller.db2_probe_wanted().unwrap();
        assert!(controller.db2_probe_wanted().is_none());
        controller.db2_probe_done(session + 1, Some(true));
        assert_eq!(controller.drafts.db2.available, None, "another session");
        controller.db2_probe_done(session, Some(true));
        assert_eq!(controller.drafts.db2.available, Some(true));
    }

    #[test]
    fn a_request_is_handed_out_once_and_navigation_and_lock_drop_it() {
        let mut controller = unlocked();
        controller.dispatch(Intent::Navigate(Page::QueuePreview), &clock());
        let (session, _) = controller.db2_probe_wanted().unwrap();
        controller.db2_probe_done(session, Some(true));
        controller.dispatch(Intent::Db2(Action::Show), &clock());
        assert!(controller.db2_take_request().is_some());
        assert!(controller.db2_take_request().is_none());
        controller.db2_reply(session, None);
        assert!(!controller.drafts.db2.busy);

        controller.dispatch(Intent::Db2(Action::Load), &clock());
        controller.dispatch(Intent::Navigate(Page::Dashboard), &clock());
        assert!(controller.db2_take_request().is_none());
        assert!(!controller.drafts.db2.active);
        controller.dispatch(Intent::Db2(Action::Show), &clock());
        assert!(controller.db2_take_request().is_none(), "another page");

        controller.dispatch(Intent::Lock, &clock());
        assert_eq!(controller.drafts.db2.available, None);
    }

    fn on_queue_preview() -> (Controller, u64) {
        let mut controller = unlocked();
        controller.dispatch(Intent::Navigate(Page::QueuePreview), &clock());
        let (session, _) = controller.db2_probe_wanted().unwrap();
        controller.db2_probe_done(session, Some(true));
        (controller, session)
    }

    fn opened(id: u128) -> Opened {
        Opened {
            comparison_id: Uuid::from_u128(id),
            business_day: NaiveDate::from_ymd_opt(2026, 12, 8).unwrap(),
            eligible_count: 3,
            expires_at: Utc::now(),
        }
    }

    fn opened_reply(ticket: u64, operator: &str, id: u128) -> Box<Response> {
        Box::new(Response {
            ticket,
            operator: Some(operator.into()),
            fresh: false,
            area: Some(Area::Inside),
            outcome: Outcome::Opened(Ok(opened(id))),
        })
    }

    /// The discards handed out, as (token, operator, id).
    fn discards(controller: &mut Controller) -> Vec<(String, String, Uuid)> {
        controller
            .db2_take_discards()
            .into_iter()
            .map(|(token, request)| match request.kind {
                Kind::Discard { operator, id } => (token.as_str().to_owned(), operator, id),
                _ => panic!("only discards are handed out"),
            })
            .collect()
    }

    #[test]
    fn lock_discards_the_open_day_comparison_with_the_token_from_before_lock() {
        let (mut controller, _) = on_queue_preview();
        let days = &mut controller.drafts.db2.days;
        days.insert(
            "operator_01".into(),
            Day::Open {
                opened: opened(1),
                area: Area::Inside,
            },
        );
        days.insert("operator_02".into(), Day::Gone("ended"));
        assert!(discards(&mut controller).is_empty(), "nothing before Lock");
        controller.dispatch(Intent::Lock, &clock());
        assert_eq!(
            discards(&mut controller),
            vec![(
                "synthetic-token".to_owned(),
                "operator_01".to_owned(),
                Uuid::from_u128(1)
            )]
        );
        assert!(discards(&mut controller).is_empty(), "handed out once");
    }

    #[test]
    fn navigation_keeps_open_day_comparisons_and_discards_nothing() {
        let (mut controller, _) = on_queue_preview();
        controller.drafts.db2.days.insert(
            "operator_01".into(),
            Day::Open {
                opened: opened(1),
                area: Area::Inside,
            },
        );
        controller.dispatch(Intent::Navigate(Page::Dashboard), &clock());
        assert!(discards(&mut controller).is_empty());
        assert!(controller.drafts.db2.days.contains_key("operator_01"));
    }

    #[test]
    fn an_open_that_answers_after_lock_is_discarded() {
        let (mut controller, _) = on_queue_preview();
        controller.drafts.db2.operator = Some("operator_01".into());
        controller.dispatch(Intent::Db2(Action::OpenDay), &clock());
        let (session, token, request) = controller.db2_take_request().unwrap();
        assert!(matches!(request.kind, Kind::OpenDay { .. }));
        controller.dispatch(Intent::Lock, &clock());
        assert!(discards(&mut controller).is_empty(), "nothing was open yet");

        controller.db2_reply_from(
            session,
            token,
            Some(opened_reply(request.ticket, "operator_01", 7)),
        );
        assert_eq!(
            discards(&mut controller),
            vec![(
                "synthetic-token".to_owned(),
                "operator_01".to_owned(),
                Uuid::from_u128(7)
            )]
        );
        assert!(controller.drafts.db2.days.is_empty());
    }

    #[test]
    fn a_current_open_is_kept_and_a_stale_failure_discards_nothing() {
        let (mut controller, session) = on_queue_preview();
        controller.drafts.db2.operator = Some("operator_01".into());
        controller.dispatch(Intent::Db2(Action::OpenDay), &clock());
        let (_, token, request) = controller.db2_take_request().unwrap();
        controller.db2_reply_from(
            session,
            token.clone(),
            Some(opened_reply(request.ticket, "operator_01", 7)),
        );
        assert!(discards(&mut controller).is_empty());
        assert!(matches!(
            controller.drafts.db2.days.get("operator_01"),
            Some(Day::Open { .. })
        ));

        controller.dispatch(Intent::Lock, &clock());
        let _ = discards(&mut controller);
        let failed = Box::new(Response {
            ticket: request.ticket,
            operator: Some("operator_01".into()),
            fresh: false,
            area: Some(Area::Inside),
            outcome: Outcome::Opened(Err(Failure::ComparisonOpen)),
        });
        controller.db2_reply_from(session, token.clone(), Some(failed));
        controller.db2_reply_from(session, token, None);
        assert!(discards(&mut controller).is_empty());
    }

    #[test]
    fn lock_drops_a_pending_request_so_the_next_unlock_sends_nothing() {
        let (mut controller, _) = on_queue_preview();
        controller.dispatch(Intent::Db2(Action::Load), &clock());
        controller.dispatch(Intent::Lock, &clock());
        controller.drafts.token = Zeroizing::new("synthetic-token".into());
        controller.dispatch(Intent::Unlock, &clock());
        assert!(controller.model.unlocked);
        assert!(controller.db2_take_request().is_none());
    }

    #[test]
    fn hiding_the_window_turns_the_reveal_off() {
        let (mut controller, _) = on_queue_preview();
        controller.drafts.db2.reveal = true;
        let _ = controller.advance(&clock(), true);
        assert!(controller.drafts.db2.reveal, "a visible window keeps it");
        let _ = controller.advance(&clock(), false);
        assert!(!controller.drafts.db2.reveal);
    }

    #[test]
    fn queue_preview_shows_the_tab_or_names_the_switch() {
        for answer in [None, Some(true), Some(false)] {
            let mut controller = unlocked();
            controller.dispatch(Intent::Navigate(Page::QueuePreview), &clock());
            let (session, _) = controller.db2_probe_wanted().unwrap();
            controller.db2_probe_done(session, answer);
            let mut harness = Harness::builder()
                .with_size(egui::vec2(1100.0, 760.0))
                .build_state(
                    |ctx, controller: &mut Controller| {
                        crate::shell::render(ctx, &controller.model, &mut controller.drafts, None);
                    },
                    controller,
                );
            harness.run();
            harness.get_by_label("Upcoming queue");
            assert_eq!(
                harness.query_by_label("DB2 preview").is_some(),
                answer == Some(true)
            );
            assert_eq!(
                harness.query_by_label(SWITCH_OFF).is_some(),
                answer == Some(false)
            );
        }
    }
}
