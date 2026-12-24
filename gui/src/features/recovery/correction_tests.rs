//! The owner's manual no-sale correction on the synthetic fixture (manual correction
//! plan, section 4 "GUI tests").

use std::time::Duration;

use chrono::Utc;
use eframe::egui;
use egui_kittest::{
    Harness,
    kittest::{By, NodeT, Queryable},
};
use uuid::Uuid;

use crate::{
    client::Api,
    controller::{Clock, Completion, Controller, Intent},
    fixture::{self, CorrectionEdge, Scenario},
    model::Page,
    read::Query,
    recovery::{Action, CorrectionAction, Flow, Query as RecoveryQuery, Step},
    shell, transport,
};

const FIRST: Uuid = Uuid::from_u128(0x111);
const LATER: Uuid = Uuid::from_u128(0x114);
const FINGERPRINT: &str = "a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1";
const GONE: &str = "TaskBot no longer lists this event as open. It may already have a decision, or its journal cannot be read now. Check the refreshed events before you decide again.";
const CHANGED: &str = "b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2";

fn at(seconds: u64) -> Clock {
    Clock {
        elapsed: Duration::from_secs(seconds),
        utc: "2026-12-03T01:11:02Z"
            .parse::<chrono::DateTime<Utc>>()
            .unwrap(),
    }
}

async fn setup(edge: Option<CorrectionEdge>) -> (Api, Controller) {
    let scenario = edge.map_or(Scenario::Populated, Scenario::RecoveryCorrection);
    let clock = at(0);
    let api = Api::new(&fixture::serve_test(scenario, clock.utc).await).unwrap();
    let mut controller = Controller::default();
    controller.drafts.token.push_str(fixture::TOKEN);
    controller.dispatch(Intent::Unlock, &clock);
    controller.dispatch(Intent::Navigate(Page::Recovery), &clock);
    read(&api, &mut controller, &clock).await;
    (api, controller)
}

async fn read(api: &Api, controller: &mut Controller, clock: &Clock) -> Query {
    let poll = controller.advance(clock, true).unwrap();
    let query = poll.query.clone();
    let result = transport::request(api, &poll).await;
    controller.complete(
        Completion {
            session: poll.session,
            generation: poll.generation,
            day: poll.day,
            result,
        },
        clock,
    );
    query
}

fn act(controller: &mut Controller, action: CorrectionAction) {
    controller.dispatch(Intent::Recovery(Action::Correction(action)), &at(0));
}

fn flow(controller: &Controller) -> &Flow {
    controller.model.recovery.correction.as_ref().unwrap()
}

fn tick_all(controller: &mut Controller) {
    let checks = flow(controller)
        .preview
        .as_ref()
        .unwrap()
        .required_checks
        .clone();
    for check in checks {
        act(controller, CorrectionAction::Tick(check, true));
    }
}

/// Review the first item, tick every check and open the second confirmation.
async fn confirmed(api: &Api, controller: &mut Controller) {
    act(controller, CorrectionAction::Review(FIRST));
    assert_eq!(
        read(api, controller, &at(0)).await,
        Query::Recovery(RecoveryQuery::Preview(FIRST))
    );
    tick_all(controller);
    act(controller, CorrectionAction::Continue);
    assert_eq!(flow(controller).step, Step::Confirm);
}

fn correction(query: Query) -> crate::recovery::Correction {
    let Query::Recovery(RecoveryQuery::Correct(request)) = query else {
        panic!("expected a correction request, got {query:?}");
    };
    request
}

async fn submits(api: &Api) -> Vec<(Uuid, String)> {
    api.get(fixture::TOKEN, &["__correction_submits"], &[])
        .await
        .ok()
        .unwrap()
}

async fn requests(api: &Api) -> Vec<(String, String)> {
    api.get(fixture::TOKEN, &["__recovery_requests"], &[])
        .await
        .ok()
        .unwrap()
}

fn harness(controller: Controller) -> Harness<'static, Controller> {
    let clock = at(0);
    let mut harness = Harness::builder()
        .with_size(egui::vec2(1250., 3200.))
        .build_state(
            move |ctx, controller: &mut Controller| {
                for intent in shell::render(ctx, &controller.model, &mut controller.drafts, None) {
                    controller.dispatch(intent, &clock);
                }
            },
            controller,
        );
    harness.run();
    harness
}

#[tokio::test]
async fn correction_is_hidden_and_never_requested_when_the_switch_is_off() {
    let (api, controller) = setup(None).await;
    assert!(controller.model.recovery.corrections.is_none());
    assert!(
        !requests(&api)
            .await
            .iter()
            .any(|(_, path)| path.contains("correction"))
    );
    let harness = harness(controller);
    assert!(
        harness
            .query(By::new().label("Needs your decision"))
            .is_none()
    );
}

#[tokio::test]
async fn correction_list_shows_badges_audit_holds_and_filters() {
    let (_api, mut controller) = setup(Some(CorrectionEdge::Plain)).await;
    assert_eq!(controller.model.recovery.visible_corrections().len(), 3);
    act(
        &mut controller,
        CorrectionAction::FilterOperator(Some("operator_02".into())),
    );
    assert_eq!(controller.model.recovery.visible_corrections().len(), 2);
    act(&mut controller, CorrectionAction::FilterOperator(None));
    act(&mut controller, CorrectionAction::OverdueOnly(true));
    let overdue = controller.model.recovery.visible_corrections();
    assert_eq!(overdue.len(), 2);
    assert!(overdue.iter().all(|item| item.overdue));
    act(&mut controller, CorrectionAction::OverdueOnly(false));
    let harness = harness(controller);
    assert!(
        harness
            .query(By::new().label("Needs your decision"))
            .is_some()
    );
    assert_eq!(
        harness
            .query_all(By::new().label("Older than 1 day"))
            .count(),
        2
    );
    assert!(
        harness
            .query(By::new().label("Audit hold: shown for information. No action here."))
            .is_some()
    );
    assert!(
        harness
            .query(By::new().label("Review customer ****0001 for operator operator_01"))
            .is_some()
    );
    // The audit hold has no review button; the refused item can still be reviewed.
    assert_eq!(
        harness
            .query_all(By::new().label("Review customer ****0002 for operator operator_02"))
            .count(),
        1
    );
}

#[tokio::test]
async fn continue_waits_for_every_check_and_cancel_sends_nothing() {
    let (api, mut controller) = setup(Some(CorrectionEdge::Plain)).await;
    act(&mut controller, CorrectionAction::Review(FIRST));
    read(&api, &mut controller, &at(0)).await;
    let checks = flow(&controller)
        .preview
        .as_ref()
        .unwrap()
        .required_checks
        .clone();
    assert_eq!(checks.len(), 3);
    for check in &checks {
        act(&mut controller, CorrectionAction::Continue);
        assert_eq!(flow(&controller).step, Step::Review);
        act(&mut controller, CorrectionAction::Tick(check.clone(), true));
    }
    act(
        &mut controller,
        CorrectionAction::Tick(checks[0].clone(), false),
    );
    let mut harness = harness(controller);
    assert!(
        harness
            .get_by_label("Continue")
            .accesskit_node()
            .is_disabled()
    );
    act(
        harness.state_mut(),
        CorrectionAction::Tick(checks[0].clone(), true),
    );
    harness.run();
    assert!(
        !harness
            .get_by_label("Continue")
            .accesskit_node()
            .is_disabled()
    );
    let controller = harness.state_mut();
    act(controller, CorrectionAction::Continue);
    assert_eq!(flow(controller).step, Step::Confirm);
    act(controller, CorrectionAction::GoBack);
    assert_eq!(flow(controller).step, Step::Review);
    act(controller, CorrectionAction::Close);
    assert!(controller.model.recovery.correction.is_none());
    assert!(submits(&api).await.is_empty());
    assert!(
        !requests(&api)
            .await
            .iter()
            .any(|(method, _)| method == "POST")
    );
}

#[tokio::test]
async fn the_second_confirmation_starts_on_go_back() {
    let (api, mut controller) = setup(Some(CorrectionEdge::Plain)).await;
    confirmed(&api, &mut controller).await;
    let mut harness = harness(controller);
    assert!(harness.get_by_label("Go back").is_focused());
    assert!(harness.query(By::new().label("Record no sale")).is_some());
    harness.get_by_label("Go back").click();
    harness.run();
    assert_eq!(flow(harness.state()).step, Step::Review);
    assert!(submits(&api).await.is_empty());
}

#[tokio::test]
async fn record_sends_one_key_with_the_fingerprint_and_follows_the_job() {
    let (api, mut controller) = setup(Some(CorrectionEdge::Plain)).await;
    confirmed(&api, &mut controller).await;
    act(&mut controller, CorrectionAction::Record);
    let request = correction(read(&api, &mut controller, &at(0)).await);
    assert_eq!(request.fingerprint, FINGERPRINT);
    assert_eq!(
        request.checks,
        [
            "full_number_searched",
            "no_row_in_window",
            "rekap_day_checked"
        ]
    );
    assert_eq!(flow(&controller).step, Step::Waiting);
    assert_eq!(
        read(&api, &mut controller, &at(3)).await,
        Query::Recovery(RecoveryQuery::CorrectionJob(request.key))
    );
    assert_eq!(flow(&controller).step, Step::Waiting);
    read(&api, &mut controller, &at(6)).await;
    assert_eq!(flow(&controller).step, Step::Done);
    assert_eq!(
        submits(&api).await,
        vec![(request.key, FINGERPRINT.to_owned())]
    );
    let harness = harness(controller);
    assert!(
        harness
            .query(By::new().label("No sale recorded. Report and batch corrected."))
            .is_some()
    );
    assert!(
        harness
            .query(By::new().label("Operator operator_01 can run again."))
            .is_some()
    );
}

#[tokio::test]
async fn changed_evidence_returns_to_the_review_with_the_new_preview() {
    let (api, mut controller) = setup(Some(CorrectionEdge::Stale)).await;
    confirmed(&api, &mut controller).await;
    act(&mut controller, CorrectionAction::Record);
    let first = correction(read(&api, &mut controller, &at(0)).await);
    let state = flow(&controller);
    assert_eq!(state.step, Step::Review);
    assert!(state.stale && state.ticked.is_empty() && state.request.is_none());
    let preview = state.preview.as_ref().unwrap();
    assert_eq!(preview.fingerprint, CHANGED);
    assert_eq!(preview.required_checks.len(), 4);
    let mut harness = harness(controller);
    assert!(
        harness
            .query(By::new().label("The evidence changed since your review. Review it again."))
            .is_some()
    );
    // Warnings come before the checks.
    let warning = harness
        .get_by_label("Rekap showed a row that looked like this sale.")
        .rect();
    let check = harness
        .get_by_label("I explained the row that Rekap showed for this attempt.")
        .rect();
    assert!(warning.min.y < check.min.y);
    let controller = harness.state_mut();
    tick_all(controller);
    act(controller, CorrectionAction::Continue);
    act(controller, CorrectionAction::Record);
    let second = correction(read(&api, controller, &at(1)).await);
    assert_ne!(second.key, first.key);
    assert_eq!(second.fingerprint, CHANGED);
    assert_eq!(second.checks.len(), 4);
    assert_eq!(flow(controller).step, Step::Waiting);
}

#[tokio::test]
async fn a_lost_reply_is_checked_with_the_same_key_and_body() {
    let (api, mut controller) = setup(Some(CorrectionEdge::LostReply)).await;
    confirmed(&api, &mut controller).await;
    act(&mut controller, CorrectionAction::Record);
    let first = correction(read(&api, &mut controller, &at(0)).await);
    assert_eq!(flow(&controller).step, Step::Unsure);
    // While the outcome is unknown the review cannot be closed or replaced.
    act(&mut controller, CorrectionAction::Close);
    act(&mut controller, CorrectionAction::Review(FIRST));
    assert_eq!(flow(&controller).step, Step::Unsure);
    let mut harness = harness(controller);
    assert!(
        harness
            .query(By::new().label("Not sure the request arrived."))
            .is_some()
    );
    harness.get_by_label("Check what happened").click();
    harness.run();
    let controller = harness.state_mut();
    let again = correction(read(&api, controller, &at(1)).await);
    assert_eq!(again, first);
    assert_eq!(flow(controller).step, Step::Waiting);
    let sent = submits(&api).await;
    assert_eq!(sent.len(), 2);
    assert!(sent.iter().all(|(key, _)| *key == first.key));
}

#[tokio::test]
async fn a_refusal_is_shown_as_a_sentence_and_drops_the_key() {
    let (api, mut controller) = setup(Some(CorrectionEdge::Refused)).await;
    confirmed(&api, &mut controller).await;
    act(&mut controller, CorrectionAction::Record);
    read(&api, &mut controller, &at(0)).await;
    let state = flow(&controller);
    assert_eq!(state.step, Step::Review);
    assert_eq!(state.refusal.as_deref(), Some("too_recent"));
    assert!(state.request.is_none());
    let harness = harness(controller);
    assert!(
        harness
            .query(
                By::new().label("Wait until 60 minutes after the attempt, then check Rekap again.")
            )
            .is_some()
    );
}

#[tokio::test]
async fn an_event_that_is_no_longer_listed_ends_the_review() {
    for edge in [CorrectionEdge::Gone, CorrectionEdge::StaleThenGone] {
        let (api, mut controller) = setup(Some(edge)).await;
        confirmed(&api, &mut controller).await;
        act(&mut controller, CorrectionAction::Record);
        correction(read(&api, &mut controller, &at(0)).await);
        let state = flow(&controller);
        assert_eq!(state.step, Step::Gone);
        assert!(state.preview.is_none() && state.request.is_none() && state.job.is_none());
        assert!(state.ticked.is_empty() && !state.stale);
        // The events are read again at once, and the old key is never sent again.
        assert_eq!(
            read(&api, &mut controller, &at(0)).await,
            Query::Recovery(RecoveryQuery::Refresh(None))
        );
        act(&mut controller, CorrectionAction::CheckWhatHappened);
        assert_eq!(flow(&controller).step, Step::Gone);
        let mut harness = harness(controller);
        assert!(harness.query(By::new().label(GONE)).is_some());
        for label in ["Check what happened", "Continue", "Record no sale"] {
            assert!(harness.query(By::new().label(label)).is_none(), "{label}");
        }
        harness.get_by_label("Close").click();
        harness.run();
        assert!(harness.state().model.recovery.correction.is_none());
        assert!(harness.query(By::new().label(GONE)).is_none());
        assert_eq!(submits(&api).await.len(), 1);
    }
}

#[tokio::test]
async fn an_event_that_is_gone_never_ends_the_review_of_another_one() {
    let (api, mut controller) = setup(Some(CorrectionEdge::Gone)).await;
    confirmed(&api, &mut controller).await;
    act(&mut controller, CorrectionAction::Record);
    read(&api, &mut controller, &at(0)).await;
    // The list is not refreshed yet, so the same event can be opened again.
    act(&mut controller, CorrectionAction::Review(FIRST));
    let poll = controller.advance(&at(0), true).unwrap();
    let result = transport::request(&api, &poll).await;
    let gone = Completion {
        session: poll.session,
        generation: poll.generation,
        day: poll.day,
        result,
    };
    act(&mut controller, CorrectionAction::Review(LATER));
    controller.complete(gone, &at(0));
    assert_eq!(flow(&controller).event_id, LATER);
    assert_eq!(flow(&controller).step, Step::Loading);
    assert_eq!(
        read(&api, &mut controller, &at(0)).await,
        Query::Recovery(RecoveryQuery::Preview(LATER))
    );
    assert_eq!(flow(&controller).step, Step::Review);
}

#[tokio::test]
async fn another_404_says_nothing_about_the_event() {
    let (api, mut controller) = setup(Some(CorrectionEdge::SwitchedOff)).await;
    confirmed(&api, &mut controller).await;
    act(&mut controller, CorrectionAction::Record);
    let first = correction(read(&api, &mut controller, &at(0)).await);
    assert_eq!(flow(&controller).step, Step::Unsure);
    let mut harness = harness(controller);
    for label in [
        "Not sure the request arrived.",
        "The API does not offer corrections now. TASKBOT_REKAP_MANUAL_CORRECTION may be off.",
    ] {
        assert!(harness.query(By::new().label(label)).is_some(), "{label}");
    }
    assert!(harness.query(By::new().label(GONE)).is_none());
    // Only the owner's click sends it again, with the same key and body.
    harness.get_by_label("Check what happened").click();
    harness.run();
    let controller = harness.state_mut();
    let again = correction(read(&api, controller, &at(1)).await);
    assert_eq!(again, first);
    assert_eq!(flow(controller).step, Step::Unsure);
    assert_eq!(submits(&api).await.len(), 2);
}

#[tokio::test]
async fn lock_clears_the_preview_and_the_key() {
    let (api, mut controller) = setup(Some(CorrectionEdge::LostReply)).await;
    confirmed(&api, &mut controller).await;
    act(&mut controller, CorrectionAction::Record);
    read(&api, &mut controller, &at(0)).await;
    assert!(flow(&controller).request.is_some());
    controller.dispatch(Intent::Lock, &at(1));
    assert!(controller.model.recovery.correction.is_none());
    assert!(controller.model.recovery.corrections.is_none());
    assert!(controller.model.recovery.number.is_none());
}
