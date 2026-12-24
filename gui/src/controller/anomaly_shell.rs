//! Shell wiring of the owner review tab on Queue preview. The screen keeps its own state;
//! the controller adds the session, the token and the one pending request.

use std::sync::Arc;

use zeroize::Zeroizing;

use super::{Clock, Controller, Intent};
use crate::{
    anomaly::{Action, Request, Response},
    customer,
    model::Page,
};

type Token = Arc<Zeroizing<String>>;

impl Controller {
    pub(super) fn anomaly_action(&mut self, action: Action, clock: &Clock) {
        if !self.model.unlocked || self.model.page != Page::QueuePreview {
            return;
        }
        let hides = matches!(action, Action::Hide);
        if matches!(action, Action::Show) {
            self.drafts.db2.leave();
            self.db2_request = None;
        }
        if let Some(request) = self.drafts.anomaly.dispatch(action) {
            self.anomaly_request = Some(request);
        } else if hides {
            self.anomaly_request = None;
            // The queue list under this tab is older than a decision made here.
            self.dispatch(Intent::Customers(customer::Action::Refresh), clock);
        }
    }

    /// Forget the tab when the owner opens another view, another page or locks.
    pub(super) fn leave_anomaly(&mut self) {
        self.drafts.anomaly.leave();
        self.anomaly_request = None;
    }

    pub fn anomaly_take_request(&mut self) -> Option<(u64, Token, Request)> {
        let token = self.token.clone()?;
        let request = self.anomaly_request.take()?;
        Some((self.session, token, request))
    }

    /// `None` means the background request ended without a reply. An answer from an earlier
    /// unlock is dropped; the screen itself drops one it no longer waits for.
    pub fn anomaly_reply(&mut self, session: u64, reply: Option<Box<Response>>) {
        if session != self.session || !self.model.unlocked {
            return;
        }
        let follow_up = match reply {
            Some(reply) => self.drafts.anomaly.complete(*reply),
            None => self.drafts.anomaly.abandon(),
        };
        if let Some(version) = self.drafts.anomaly.settings_version {
            self.model.privacy.saw(version);
        }
        if follow_up.is_some() {
            self.anomaly_request = follow_up;
        }
    }
}

#[cfg(test)]
mod tests {
    use std::time::Duration;

    use chrono::Utc;
    use eframe::egui;
    use egui_kittest::{
        Harness,
        kittest::{NodeT, Queryable},
    };

    use crate::{
        anomaly::{Action, Kind, transport},
        client::Api,
        controller::{Clock, Controller, Intent},
        db2_preview,
        fixture::{self, Scenario},
        model::Page,
    };

    fn clock(seconds: u64) -> Clock {
        Clock {
            elapsed: Duration::from_secs(seconds),
            utc: Utc::now(),
        }
    }

    fn unlocked() -> Controller {
        let mut controller = Controller::default();
        controller.drafts.token.push_str(fixture::TOKEN);
        controller.dispatch(Intent::Unlock, &clock(0));
        controller.dispatch(Intent::Navigate(Page::QueuePreview), &clock(0));
        controller.advance(&clock(0), true);
        controller
    }

    async fn settle(controller: &mut Controller, api: &Api) {
        while let Some((session, token, request)) = controller.anomaly_take_request() {
            let reply = transport::execute(api, token.as_str(), request).await;
            controller.anomaly_reply(session, Some(Box::new(reply)));
        }
    }

    async fn api() -> Api {
        Api::new(&fixture::serve_test(Scenario::CustomerRaw, Utc::now()).await).unwrap()
    }

    fn act(controller: &mut Controller, action: Action) {
        controller.dispatch(Intent::Anomaly(action), &clock(1));
    }

    fn waiting(controller: &Controller) -> Option<usize> {
        controller
            .drafts
            .anomaly
            .page
            .as_ref()
            .map(|page| page.total)
    }

    #[tokio::test]
    async fn the_tab_reads_its_list_and_the_queue_is_read_again_after_it() {
        let api = api().await;
        let mut controller = unlocked();
        act(&mut controller, Action::Show);
        settle(&mut controller, &api).await;
        assert_eq!(waiting(&controller), Some(3));
        let id = controller.drafts.anomaly.page.as_ref().unwrap().rows[0].review_id;
        act(&mut controller, Action::Review(id));
        act(&mut controller, Action::Confirm);
        settle(&mut controller, &api).await;
        assert_eq!(waiting(&controller), Some(2));

        controller.model.customers.reveal = true;
        act(&mut controller, Action::Hide);
        assert!(!controller.drafts.anomaly.active && waiting(&controller).is_none());
        assert!(!controller.model.customers.reveal);
        assert!(
            controller.customer_pending,
            "the queue list no longer matches the decision"
        );
    }

    #[tokio::test]
    async fn another_page_and_lock_forget_the_tab_and_its_request() {
        let api = api().await;
        for (intent, unlocked_after) in [
            (Intent::Navigate(Page::Dashboard), true),
            (Intent::Lock, false),
        ] {
            let mut controller = unlocked();
            act(&mut controller, Action::Show);
            settle(&mut controller, &api).await;
            act(&mut controller, Action::Reveal(true));
            assert!(controller.drafts.anomaly.reveal);
            act(&mut controller, Action::Refresh);
            let (session, token, request) = controller.anomaly_take_request().unwrap();
            act(&mut controller, Action::Refresh);
            controller.dispatch(intent, &clock(2));
            assert_eq!(controller.model.unlocked, unlocked_after);
            assert!(controller.anomaly_take_request().is_none());
            let late = transport::execute(&api, token.as_str(), request).await;
            controller.anomaly_reply(session, Some(Box::new(late)));
            assert!(waiting(&controller).is_none() && !controller.drafts.anomaly.reveal);
            act(&mut controller, Action::Show);
            assert!(controller.anomaly_take_request().is_none(), "another page");
        }
    }

    #[tokio::test]
    async fn an_answer_from_before_the_lock_is_dropped() {
        let api = api().await;
        let mut controller = unlocked();
        act(&mut controller, Action::Show);
        let (session, token, request) = controller.anomaly_take_request().unwrap();
        controller.dispatch(Intent::Lock, &clock(1));
        controller.drafts.token.push_str(fixture::TOKEN);
        controller.dispatch(Intent::Unlock, &clock(2));
        controller.dispatch(Intent::Navigate(Page::QueuePreview), &clock(2));
        act(&mut controller, Action::Show);
        let mut late = transport::execute(&api, token.as_str(), request).await;
        // Even a ticket that matches by chance belongs to the earlier unlock.
        let (_, _, wanted) = controller.anomaly_take_request().unwrap();
        late.ticket = wanted.ticket;
        controller.anomaly_reply(session, Some(Box::new(late)));
        assert!(waiting(&controller).is_none());
        assert!(controller.drafts.anomaly.busy);
        controller.anomaly_reply(session, None);
        assert!(controller.drafts.anomaly.busy);
    }

    #[tokio::test]
    async fn a_hidden_window_masks_the_numbers_again() {
        let api = api().await;
        let mut controller = unlocked();
        act(&mut controller, Action::Show);
        settle(&mut controller, &api).await;
        act(&mut controller, Action::Reveal(true));
        controller.advance(&clock(2), false);
        assert!(!controller.drafts.anomaly.reveal);
    }

    #[tokio::test]
    async fn one_view_of_queue_preview_is_open_at_a_time() {
        let mut controller = unlocked();
        let (session, _) = controller.db2_probe_wanted().unwrap();
        controller.db2_probe_done(session, Some(true));
        act(&mut controller, Action::Show);
        controller.dispatch(Intent::Db2(db2_preview::Action::Show), &clock(1));
        assert!(controller.drafts.db2.active && !controller.drafts.anomaly.active);
        assert!(controller.anomaly_take_request().is_none());
        act(&mut controller, Action::Show);
        assert!(controller.drafts.anomaly.active && !controller.drafts.db2.active);
        assert!(controller.db2_take_request().is_none());
        let (_, _, request) = controller.anomaly_take_request().unwrap();
        assert!(matches!(request.kind, Kind::Page { offset: 0, .. }));
    }

    #[test]
    fn the_tabs_work_without_the_db2_route() {
        let mut harness = Harness::builder()
            .with_size(egui::vec2(1100.0, 760.0))
            .build_state(
                |ctx, controller: &mut Controller| {
                    let intents =
                        crate::shell::render(ctx, &controller.model, &mut controller.drafts, None);
                    for intent in intents {
                        controller.dispatch(intent, &clock(1));
                    }
                },
                unlocked(),
            );
        harness.run();
        harness.get_by_label("Upcoming queue");
        harness.get_by_label("Owner review").click();
        harness.step();
        harness.step();
        harness.get_by_label("Customers waiting for your review");
        assert!(harness.query_by_label("Upcoming queue").is_none());
        assert!(harness.state().drafts.anomaly.busy);
        harness.get_by_label("Queue list").click();
        harness.step();
        harness.step();
        harness.get_by_label("Upcoming queue");
        assert!(
            !harness
                .get_by_label("Queue list")
                .accesskit_node()
                .is_disabled()
        );
    }
}
