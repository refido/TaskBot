use std::time::Duration;

use chrono::{TimeDelta, Utc};
use eframe::egui;
use egui_kittest::{
    Harness,
    kittest::{By, NodeT, Queryable},
};

use crate::{
    client::Api,
    controller::{Clock, Completion, Controller, Intent, Poll},
    dedupe::{self, Action, Issue, JobStatus, Query},
    fixture::{self, DEDUPE_REFUSALS, DedupeScenario as Scenario},
    model::{Page, Problem},
    read, shell, transport,
};

fn action(controller: &mut Controller, clock: &Clock, action: Action) {
    controller.dispatch(Intent::Dedupe(action), clock);
}

async fn setup(scenario: fixture::Scenario) -> (Api, Controller, Clock) {
    let clock = Clock {
        elapsed: Duration::ZERO,
        utc: Utc::now(),
    };
    let api = Api::new(&fixture::serve_test(scenario, clock.utc).await).unwrap();
    let mut controller = Controller::default();
    controller.drafts.token.push_str(fixture::TOKEN);
    controller.dispatch(Intent::Unlock, &clock);
    controller.dispatch(Intent::Navigate(Page::Deduplication), &clock);
    assert!(controller.advance(&clock, true).is_none());
    (api, controller, clock)
}

async fn load(scenario: Scenario) -> (Api, Controller, Clock) {
    let (api, mut controller, clock) = setup(fixture::Scenario::Deduplication(scenario)).await;
    action(&mut controller, &clock, Action::Load);
    send(&api, &mut controller, &clock).await;
    (api, controller, clock)
}

fn finish(
    controller: &mut Controller,
    clock: &Clock,
    poll: Poll,
    result: Result<crate::controller::Payload, Problem>,
) {
    controller.complete(
        Completion {
            session: poll.session,
            generation: poll.generation,
            day: poll.day,
            result,
        },
        clock,
    );
}

async fn send(api: &Api, controller: &mut Controller, clock: &Clock) -> read::Query {
    let poll = controller.advance(clock, true).expect("request to send");
    let query = poll.query.clone();
    let result = transport::request(api, &poll).await;
    finish(controller, clock, poll, result);
    query
}

fn select_first(controller: &mut Controller, clock: &Clock) {
    let pair = controller.model.dedupe.preview.as_ref().unwrap().rows[0]
        .pair_id
        .clone();
    action(controller, clock, Action::Select(pair.clone(), true));
    assert!(!controller.model.dedupe.can_prepare());
    action(controller, clock, Action::Approve(pair, true));
    assert!(controller.model.dedupe.can_prepare());
}

async fn prepare(api: &Api, controller: &mut Controller, clock: &Clock) {
    select_first(controller, clock);
    action(controller, clock, Action::Prepare);
    assert!(matches!(send(api, controller, clock).await,
        read::Query::Dedupe(query) if matches!(*query, Query::Plan { .. })));
    assert!(controller.model.dedupe.review.is_some());
}

fn acknowledge(controller: &mut Controller, clock: &Clock) {
    action(controller, clock, Action::ExactDeletions(true));
    action(controller, clock, Action::CliStopped(true));
}

#[tokio::test]
async fn dedupe_only_confirms_after_both_checks_and_a_separate_click() {
    let (api, mut controller, clock) = load(Scenario::Queued).await;
    action(&mut controller, &clock, Action::Confirm);
    assert!(controller.advance(&clock, true).is_none());
    prepare(&api, &mut controller, &clock).await;
    action(&mut controller, &clock, Action::Confirm);
    assert!(controller.advance(&clock, true).is_none());
    action(&mut controller, &clock, Action::CliStopped(true));
    action(&mut controller, &clock, Action::Confirm);
    assert!(controller.advance(&clock, true).is_none());
    action(&mut controller, &clock, Action::CliStopped(false));
    action(&mut controller, &clock, Action::ExactDeletions(true));
    action(&mut controller, &clock, Action::Confirm);
    assert!(controller.advance(&clock, true).is_none());
    action(&mut controller, &clock, Action::CliStopped(true));
    assert!(controller.advance(&clock, true).is_none());

    for _ in 0..3 {
        action(&mut controller, &clock, Action::Confirm);
    }
    controller.dispatch(Intent::Navigate(Page::Dashboard), &clock);
    assert!(controller.model.page == Page::Deduplication);
    action(&mut controller, &clock, Action::Confirm);
    assert!(matches!(send(&api, &mut controller, &clock).await,
        read::Query::Dedupe(query) if matches!(*query, Query::Confirm { key, .. } if !key.is_nil())));
    assert!(
        controller
            .model
            .dedupe
            .job
            .as_ref()
            .is_some_and(|job| job.status == JobStatus::Queued)
    );
    action(&mut controller, &clock, Action::Confirm);
    assert!(controller.advance(&clock, true).is_none());
}

#[tokio::test]
async fn dedupe_paging_keeps_safe_approvals_and_caps_selection() {
    let (api, mut controller, clock) = load(Scenario::Queued).await;
    let preview = controller.model.dedupe.preview.as_ref().unwrap();
    let held: Vec<_> = preview.rows[1..=5]
        .iter()
        .map(|row| row.pair_id.clone())
        .collect();
    for id in held {
        action(&mut controller, &clock, Action::Select(id.clone(), true));
        action(&mut controller, &clock, Action::Approve(id, true));
    }
    assert!(controller.model.dedupe.selections.is_empty());
    for page in 0..5 {
        let ids: Vec<_> = controller
            .model
            .dedupe
            .preview
            .as_ref()
            .unwrap()
            .rows
            .iter()
            .filter(|row| row.safe)
            .map(|row| row.pair_id.clone())
            .collect();
        for id in ids {
            action(&mut controller, &clock, Action::Select(id.clone(), true));
            action(&mut controller, &clock, Action::Approve(id, true));
        }
        if page != 4 {
            action(&mut controller, &clock, Action::Page(true));
            send(&api, &mut controller, &clock).await;
            assert_eq!(
                controller.model.dedupe.preview.as_ref().unwrap().offset,
                (page + 1) * 25
            );
        }
    }
    assert_eq!(controller.model.dedupe.selections.len(), 100);
    assert!(
        controller
            .model
            .dedupe
            .selections
            .values()
            .all(|selected| selected.approved)
    );
    action(&mut controller, &clock, Action::Prepare);
    send(&api, &mut controller, &clock).await;
    let plan = &controller.model.dedupe.review.as_ref().unwrap().plan;
    assert_eq!(plan.selected_count, 100);
    assert_eq!(plan.allocation_before.inside, [200, 200]);
    assert_eq!(plan.allocation_after.inside, [149, 200]);
    assert_eq!(plan.allocation_after.outside, [200, 151]);
}

#[tokio::test]
async fn dedupe_countdown_expires_even_if_the_wall_clock_moves_backward() {
    let (api, mut controller, mut clock) = load(Scenario::Queued).await;
    prepare(&api, &mut controller, &clock).await;
    assert_eq!(
        controller
            .model
            .dedupe
            .review
            .as_ref()
            .unwrap()
            .seconds_left,
        600
    );
    assert_eq!(controller.wake_after(&clock), Some(Duration::from_secs(1)));
    clock.elapsed = Duration::from_secs(599);
    clock.utc -= TimeDelta::minutes(30);
    send(&api, &mut controller, &clock).await;
    assert_eq!(
        controller
            .model
            .dedupe
            .review
            .as_ref()
            .unwrap()
            .seconds_left,
        1
    );
    acknowledge(&mut controller, &clock);
    assert!(controller.model.dedupe.can_confirm());
    action(&mut controller, &clock, Action::Confirm);
    clock.elapsed += Duration::from_secs(1);
    assert_eq!(
        send(&api, &mut controller, &clock).await,
        read::Query::Dedupe(Box::new(Query::Check)),
        "expiry must also stop an already queued local request"
    );
    assert_eq!(
        controller
            .model
            .dedupe
            .review
            .as_ref()
            .unwrap()
            .seconds_left,
        0
    );
    assert!(!controller.model.dedupe.can_confirm());
    action(&mut controller, &clock, Action::Confirm);
    assert!(controller.advance(&clock, true).is_none());

    let (api, mut controller, clock) = load(Scenario::Expired).await;
    prepare(&api, &mut controller, &clock).await;
    acknowledge(&mut controller, &clock);
    action(&mut controller, &clock, Action::Confirm);
    assert!(controller.advance(&clock, true).is_none());
    assert_eq!(
        controller
            .model
            .dedupe
            .review
            .as_ref()
            .unwrap()
            .seconds_left,
        0
    );
}

#[tokio::test]
async fn dedupe_cancel_only_while_fresh_and_queued_and_keeps_status_on_navigation() {
    let (api, mut controller, clock) = load(Scenario::Queued).await;
    action(&mut controller, &clock, Action::Cancel);
    assert!(controller.advance(&clock, true).is_none());
    prepare(&api, &mut controller, &clock).await;
    acknowledge(&mut controller, &clock);
    action(&mut controller, &clock, Action::Confirm);
    send(&api, &mut controller, &clock).await;
    let job_id = controller.model.dedupe.job.as_ref().unwrap().job_id;
    controller.dispatch(Intent::Navigate(Page::Dashboard), &clock);
    controller.dispatch(Intent::Navigate(Page::Deduplication), &clock);
    assert!(!controller.model.dedupe.can_cancel());
    action(&mut controller, &clock, Action::Cancel);
    assert!(matches!(send(&api, &mut controller, &clock).await,
        read::Query::Dedupe(query) if *query == Query::Job(job_id)));
    action(&mut controller, &clock, Action::Cancel);
    action(&mut controller, &clock, Action::Cancel);
    assert!(matches!(send(&api, &mut controller, &clock).await,
        read::Query::Dedupe(query) if *query == Query::Cancel(job_id)));
    assert!(
        controller
            .model
            .dedupe
            .job
            .as_ref()
            .is_some_and(|job| job.status == JobStatus::Cancelled)
    );
    action(&mut controller, &clock, Action::Cancel);
    assert!(controller.advance(&clock, true).is_none());
}

#[tokio::test]
async fn dedupe_lost_confirmation_can_only_be_replayed_explicitly_with_its_key() {
    let (api, mut controller, mut clock) = load(Scenario::LostConfirmation).await;
    prepare(&api, &mut controller, &clock).await;
    acknowledge(&mut controller, &clock);
    action(&mut controller, &clock, Action::Confirm);
    let read::Query::Dedupe(query) = send(&api, &mut controller, &clock).await else {
        panic!("Expected confirmation")
    };
    let Query::Confirm { plan_id, key } = *query else {
        panic!("Expected confirmation")
    };
    assert!(controller.model.dedupe.issue == Some(Issue::ConfirmUnknown));
    assert_eq!(
        controller.model.dedupe.recovery.as_ref().unwrap().plan_id,
        plan_id
    );
    assert!(controller.model.dedupe.review.is_none());
    clock.elapsed += Duration::from_secs(601);
    clock.utc += TimeDelta::seconds(601);
    assert!(controller.advance(&clock, true).is_none());
    action(&mut controller, &clock, Action::Confirm);
    action(&mut controller, &clock, Action::Load);
    action(&mut controller, &clock, Action::Recover);
    assert!(controller.advance(&clock, true).is_none());
    action(&mut controller, &clock, Action::CheckAccess);
    assert_eq!(
        send(&api, &mut controller, &clock).await,
        read::Query::Dedupe(Box::new(Query::Check))
    );
    action(&mut controller, &clock, Action::Recover);
    assert!(controller.advance(&clock, true).is_none());
    action(&mut controller, &clock, Action::RecoveryCliStopped(true));
    action(&mut controller, &clock, Action::Recover);
    action(&mut controller, &clock, Action::Recover);
    assert!(matches!(send(&api, &mut controller, &clock).await,
        read::Query::Dedupe(query) if *query == Query::Recover { plan_id, key }));
    assert!(controller.model.dedupe.recovery.is_none());
    controller.dispatch(Intent::Navigate(Page::Recovery), &clock);
    assert!(matches!(
        send(&api, &mut controller, &clock).await,
        read::Query::Recovery(_)
    ));
    assert!(controller.model.recovery.inventory.is_some());
    controller.dispatch(Intent::Navigate(Page::Deduplication), &clock);
    assert!(
        controller.model.dedupe.recovery.is_none(),
        "a known job must clear its recovery key"
    );
    assert!(
        controller
            .model
            .dedupe
            .job
            .as_ref()
            .is_some_and(|job| job.status == JobStatus::Queued)
    );
}

#[tokio::test]
async fn dedupe_keeps_only_the_pending_confirmation_across_lock_and_auth_rejection() {
    for problem in [
        None,
        Some(Problem::TimedOut),
        Some(Problem::Unreachable),
        Some(Problem::Unauthorized),
    ] {
        let (api, mut controller, clock) = load(Scenario::Queued).await;
        prepare(&api, &mut controller, &clock).await;
        acknowledge(&mut controller, &clock);
        action(&mut controller, &clock, Action::Confirm);
        let poll = controller.advance(&clock, true).unwrap();
        let read::Query::Dedupe(query) = &poll.query else {
            panic!("expected deduplication")
        };
        let Query::Confirm { plan_id, key } = **query else {
            panic!("expected confirmation")
        };
        let result = transport::request(&api, &poll).await;
        assert!(result.is_ok());
        if let Some(problem) = problem {
            finish(&mut controller, &clock, poll, Err(problem));
            if controller.model.unlocked {
                controller.dispatch(Intent::Navigate(Page::Dashboard), &clock);
                controller.dispatch(Intent::Navigate(Page::Deduplication), &clock);
                assert_eq!(
                    controller.model.dedupe.recovery.as_ref().unwrap().plan_id,
                    plan_id
                );
                controller.dispatch(Intent::Lock, &clock);
            }
        } else {
            controller.dispatch(Intent::Lock, &clock);
            finish(&mut controller, &clock, poll, result);
        }
        assert!(!controller.model.unlocked);
        assert!(controller.model.dedupe.recovery.is_none());
        assert!(controller.model.dedupe.review.is_none());
        assert!(controller.model.dedupe.job.is_none());
        controller.drafts.token.push_str(fixture::TOKEN);
        controller.dispatch(Intent::Unlock, &clock);
        assert_eq!(
            controller.model.local_notice,
            Some(
                "A deduplication job may still run. Keep the CLI stopped and check its outcome before starting another job."
            )
        );
        assert_eq!(
            controller.model.dedupe.recovery.as_ref().unwrap().plan_id,
            plan_id
        );
        assert!(controller.model.dedupe.review.is_none());
        assert!(controller.model.dedupe.preview.is_none());
        assert_eq!(
            send(&api, &mut controller, &clock).await,
            read::Query::Dedupe(Box::new(Query::Check))
        );
        action(&mut controller, &clock, Action::RecoveryCliStopped(true));
        action(&mut controller, &clock, Action::Recover);
        assert_eq!(
            send(&api, &mut controller, &clock).await,
            read::Query::Dedupe(Box::new(Query::Recover { plan_id, key }))
        );
        assert!(
            controller
                .model
                .dedupe
                .job
                .as_ref()
                .is_some_and(|job| job.status == JobStatus::Queued)
        );
        assert!(controller.model.dedupe.recovery.is_none());
    }
}

#[tokio::test]
async fn dedupe_recovery_does_not_follow_a_different_origin() {
    let (api, mut controller, clock) = load(Scenario::LostConfirmation).await;
    prepare(&api, &mut controller, &clock).await;
    acknowledge(&mut controller, &clock);
    action(&mut controller, &clock, Action::Confirm);
    send(&api, &mut controller, &clock).await;
    assert!(controller.model.dedupe.recovery.is_some());
    controller.set_origin("http://127.0.0.1:49152".into());
    controller.drafts.token.push_str(fixture::TOKEN);
    controller.dispatch(Intent::Unlock, &clock);
    assert!(controller.model.dedupe.recovery.is_none());
    action(&mut controller, &clock, Action::Recover);
    assert!(controller.advance(&clock, true).is_none());
}

#[tokio::test]
async fn dedupe_recover_requires_a_fresh_connection_after_cli_acknowledgement() {
    let (api, mut controller, mut clock) = load(Scenario::LostConfirmation).await;
    prepare(&api, &mut controller, &clock).await;
    acknowledge(&mut controller, &clock);
    action(&mut controller, &clock, Action::Confirm);
    send(&api, &mut controller, &clock).await;
    action(&mut controller, &clock, Action::CheckAccess);
    assert_eq!(
        send(&api, &mut controller, &clock).await,
        read::Query::Dedupe(Box::new(Query::Check))
    );
    action(&mut controller, &clock, Action::RecoveryCliStopped(true));
    assert!(controller.model.dedupe.can_recover());

    clock.elapsed += Duration::from_secs(20);
    clock.utc += TimeDelta::seconds(20);
    action(&mut controller, &clock, Action::Recover);
    assert!(!controller.model.dedupe.can_recover());
    assert!(
        !controller.model.dedupe.busy,
        "a stale click must not enqueue a replay"
    );
    assert_eq!(
        send(&api, &mut controller, &clock).await,
        read::Query::Dedupe(Box::new(Query::Check))
    );
    assert!(controller.model.dedupe.can_recover());
    assert!(
        controller.advance(&clock, true).is_none(),
        "reconnecting must not replay the request"
    );
}

#[tokio::test]
async fn dedupe_view_offers_recovery_after_expiry() {
    let (api, mut controller, mut clock) = load(Scenario::LostConfirmation).await;
    prepare(&api, &mut controller, &clock).await;
    acknowledge(&mut controller, &clock);
    action(&mut controller, &clock, Action::Confirm);
    let read::Query::Dedupe(query) = send(&api, &mut controller, &clock).await else {
        panic!("expected confirmation")
    };
    let Query::Confirm { plan_id, key } = *query else {
        panic!("expected confirmation")
    };
    clock.elapsed += Duration::from_secs(601);
    clock.utc += TimeDelta::seconds(601);
    let frame_clock = Clock {
        elapsed: clock.elapsed,
        utc: clock.utc,
    };
    let mut harness = Harness::builder()
        .with_size(egui::vec2(1100., 800.))
        .build_state(
            move |ctx, controller: &mut Controller| {
                for intent in shell::render(ctx, &controller.model, &mut controller.drafts, None) {
                    controller.dispatch(intent, &frame_clock);
                }
            },
            controller,
        );
    assert!(
        harness
            .get_by_label("Check what happened")
            .accesskit_node()
            .is_disabled()
    );
    assert!(
        harness
            .query(By::new().label("Load fresh preview"))
            .is_none()
    );
    harness.get_by_label("Check connection").click();
    harness.run();
    assert_eq!(
        send(&api, harness.state_mut(), &clock).await,
        read::Query::Dedupe(Box::new(Query::Check))
    );
    harness.run();
    assert!(
        harness
            .get_by_label("Check what happened")
            .accesskit_node()
            .is_disabled()
    );
    harness.get_by_label("The CLI is still stopped").click();
    harness.run();
    harness.get_by_label("Check what happened").click();
    harness.run();
    assert_eq!(
        send(&api, harness.state_mut(), &clock).await,
        read::Query::Dedupe(Box::new(Query::Recover { plan_id, key }))
    );
    harness.run();
    harness.get_by_label("Queued");
    harness.get_by_label("Cancel queued job");
}

#[tokio::test]
async fn dedupe_rejects_a_wrong_allocation_or_overlong_plan() {
    for (scenario, issue) in [
        (Scenario::PlanAllocationMismatch, Issue::Stale),
        (Scenario::PlanTooLong, Issue::Api(Problem::Response)),
    ] {
        let (api, mut controller, clock) = load(scenario).await;
        select_first(&mut controller, &clock);
        action(&mut controller, &clock, Action::Prepare);
        send(&api, &mut controller, &clock).await;
        assert!(controller.model.dedupe.review.is_none());
        assert!(controller.model.dedupe.issue == Some(issue));
        acknowledge(&mut controller, &clock);
        action(&mut controller, &clock, Action::Confirm);
        assert!(controller.advance(&clock, true).is_none());
    }
}

#[tokio::test]
async fn dedupe_caps_skewed_clock_and_rejects_late_approvals_during_review() {
    let (api, mut controller, mut clock) = load(Scenario::Queued).await;
    clock.utc -= TimeDelta::hours(1);
    prepare(&api, &mut controller, &clock).await;
    assert_eq!(
        controller
            .model
            .dedupe
            .review
            .as_ref()
            .unwrap()
            .seconds_left,
        600
    );
    // Normal plan creation clears selections. Fault-inject an old entry to
    // verify the controller guard against a delayed approval intent.
    let id = "synthetic-stale-selection".to_owned();
    controller.model.dedupe.selections.insert(
        id.clone(),
        dedupe::Selection {
            area: dedupe::Area::Inside,
            remove: dedupe::Table::First,
            approved: false,
        },
    );
    action(&mut controller, &clock, Action::Approve(id.clone(), true));
    assert!(!controller.model.dedupe.selections[&id].approved);
}

#[tokio::test]
async fn dedupe_definite_confirmation_refusal_requires_a_fresh_plan() {
    let (api, mut controller, clock) = load(Scenario::ConfirmationRefused).await;
    prepare(&api, &mut controller, &clock).await;
    acknowledge(&mut controller, &clock);
    action(&mut controller, &clock, Action::Confirm);
    send(&api, &mut controller, &clock).await;
    assert!(
        controller.model.dedupe.issue
            == Some(Issue::Refused(
                "Wait for queued and running sales to finish."
            ))
    );
    assert!(controller.model.dedupe.review.is_none());
    assert!(controller.model.dedupe.recovery.is_none());
    action(&mut controller, &clock, Action::Confirm);
    action(&mut controller, &clock, Action::Recover);
    assert!(controller.advance(&clock, true).is_none());
    controller.dispatch(Intent::Navigate(Page::Recovery), &clock);
    controller.dispatch(Intent::Navigate(Page::Deduplication), &clock);
    assert!(
        controller.model.dedupe.recovery.is_none(),
        "a definitive refusal must clear its recovery key"
    );
    action(&mut controller, &clock, Action::Load);
    send(&api, &mut controller, &clock).await;
    assert!(controller.model.dedupe.preview.is_some());
}

#[tokio::test]
async fn dedupe_fails_closed_when_unavailable_stale_or_locked() {
    let (_api, mut plain, clock) = load(Scenario::PlainNotFound).await;
    assert!(plain.model.dedupe.issue == Some(Issue::NotInstalled));
    assert!(plain.model.dedupe.preview.is_none());
    action(&mut plain, &clock, Action::Prepare);
    assert!(plain.advance(&clock, true).is_none());

    let (api, mut controller, clock) = load(Scenario::NotInstalled).await;
    assert!(controller.model.dedupe.issue == Some(Issue::NotInstalled));
    for intent in [Action::Prepare, Action::Confirm, Action::Cancel] {
        action(&mut controller, &clock, intent);
        assert!(controller.advance(&clock, true).is_none());
    }
    action(&mut controller, &clock, Action::Load);
    let poll = controller.advance(&clock, true).unwrap();
    let reply = transport::request(&api, &poll).await;
    controller.dispatch(Intent::Lock, &clock);
    finish(&mut controller, &clock, poll, reply);
    assert!(controller.model.dedupe.issue.is_none());
    action(&mut controller, &clock, Action::Load);
    assert!(controller.advance(&clock, true).is_none());

    let (api, mut controller, clock) = load(Scenario::Stale).await;
    action(&mut controller, &clock, Action::Page(true));
    send(&api, &mut controller, &clock).await;
    assert!(controller.model.dedupe.issue == Some(Issue::Stale));
    assert!(!controller.model.dedupe.fresh);
    assert!(
        controller
            .model
            .dedupe
            .preview
            .as_ref()
            .unwrap()
            .rows
            .iter()
            .all(|row| row.nik.is_empty())
    );
    action(&mut controller, &clock, Action::Prepare);
    assert!(controller.advance(&clock, true).is_none());

    let (api, mut controller, mut clock) = load(Scenario::Queued).await;
    prepare(&api, &mut controller, &clock).await;
    acknowledge(&mut controller, &clock);
    clock.elapsed += Duration::from_secs(20);
    action(&mut controller, &clock, Action::Confirm);
    let poll = controller.advance(&clock, true).unwrap();
    assert_eq!(poll.query, read::Query::Dedupe(Box::new(Query::Check)));
    finish(&mut controller, &clock, poll, Err(Problem::Unreachable));
    assert!(controller.model.dedupe.issue == Some(Issue::Api(Problem::Unreachable)));
    action(&mut controller, &clock, Action::Confirm);
    assert!(controller.advance(&clock, true).is_none());
}

#[tokio::test]
async fn dedupe_masks_by_default_erases_disallowed_numbers_and_clears_on_scope_change() {
    let (_api, mut controller, clock) = load(Scenario::RawDespiteMask).await;
    let preview = controller.model.dedupe.preview.as_ref().unwrap();
    assert!(preview.reveal_version.is_none());
    assert!(preview.rows.iter().all(|row| row.nik.is_empty()));
    action(&mut controller, &clock, Action::Reveal(true));
    assert!(controller.advance(&clock, true).is_none());

    let (api, controller, mut clock) = load(Scenario::Reveal).await;
    let raw = controller.model.dedupe.preview.as_ref().unwrap().rows[0]
        .nik
        .to_string();
    let draw_clock = Clock {
        elapsed: clock.elapsed,
        utc: clock.utc,
    };
    let mut harness = Harness::builder()
        .with_size(egui::vec2(1100., 1050.))
        .build_state(
            move |ctx, controller: &mut Controller| {
                for intent in shell::render(ctx, &controller.model, &mut controller.drafts, None) {
                    controller.dispatch(intent, &draw_clock);
                }
            },
            controller,
        );
    assert!(harness.query(By::new().label(&raw)).is_none());
    harness.get_by_label("Reveal customer numbers").click();
    harness.run();
    send(&api, harness.state_mut(), &clock).await;
    harness.run();
    assert!(harness.query(By::new().label(&raw)).is_some());
    clock.elapsed += Duration::from_secs(10);
    let poll = harness.state_mut().advance(&clock, true).unwrap();
    let reply = transport::request(&api, &poll).await;
    finish(harness.state_mut(), &clock, poll, reply);
    harness.run();
    assert!(harness.query(By::new().label(&raw)).is_none());

    let state = harness.state_mut();
    action(state, &clock, Action::Reveal(true));
    send(&api, state, &clock).await;
    assert!(state.model.dedupe.reveal_until.is_some());
    assert!(state.advance(&clock, false).is_none());
    assert!(state.model.dedupe.reveal_until.is_none());
    action(state, &clock, Action::Reveal(true));
    send(&api, state, &clock).await;
    action(state, &clock, Action::Page(true));
    assert!(state.model.dedupe.reveal_until.is_none());
    let delayed = state.advance(&clock, true).unwrap();
    let result = transport::request(&api, &delayed).await;
    state.dispatch(Intent::Navigate(Page::Dashboard), &clock);
    finish(state, &clock, delayed, result);
    assert!(state.model.dedupe.preview.is_none());
    assert!(state.model.dedupe.selections.is_empty());
    state.dispatch(Intent::Lock, &clock);
    assert!(state.model.dedupe.reveal_until.is_none());

    let (api, mut controller, clock) = load(Scenario::Reveal).await;
    select_first(&mut controller, &clock);
    action(&mut controller, &clock, Action::Reveal(true));
    send(&api, &mut controller, &clock).await;
    controller.dispatch(Intent::Lock, &clock);
    assert!(controller.model.dedupe.preview.is_none());
    assert!(controller.model.dedupe.selections.is_empty());
    assert!(controller.model.dedupe.reveal_until.is_none());
}

#[tokio::test]
async fn dedupe_rechecks_settings_when_reveal_is_requested() {
    let (api, mut controller, clock) = load(Scenario::Reveal).await;
    let (_, etag) = api
        .settings(fixture::TOKEN)
        .await
        .ok()
        .expect("read settings");
    let baseline = crate::controller::write_policy::SettingsBaseline::capture(etag);
    api.patch_settings(
        fixture::TOKEN,
        &baseline,
        &crate::wire::SettingsPatch {
            mask_nik: Some(true),
            ..Default::default()
        },
    )
    .await
    .ok()
    .expect("change masking settings");
    action(&mut controller, &clock, Action::Reveal(true));
    send(&api, &mut controller, &clock).await;
    assert!(controller.model.dedupe.reveal_until.is_none());
    assert!(controller.model.dedupe.issue == Some(Issue::Stale));
    assert!(
        controller.model.dedupe.preview.as_ref().unwrap().rows[0]
            .nik
            .is_empty()
    );
}

#[tokio::test]
async fn dedupe_status_displays_counts_and_every_known_refusal_can_restart() {
    let (api, mut controller, mut clock) = load(Scenario::Succeeded).await;
    prepare(&api, &mut controller, &clock).await;
    acknowledge(&mut controller, &clock);
    action(&mut controller, &clock, Action::Confirm);
    send(&api, &mut controller, &clock).await;
    clock.elapsed += Duration::from_secs(3);
    send(&api, &mut controller, &clock).await;
    let job = controller.model.dedupe.job.as_ref().unwrap();
    assert!(job.status == JobStatus::Succeeded);
    let deleted = job.result.as_ref().unwrap().deleted.as_ref().unwrap();
    assert_eq!(
        (deleted.first, deleted.second, job.reappeared),
        (1, 0, Some(1))
    );

    for code in DEDUPE_REFUSALS {
        let (api, mut controller, clock) = load(Scenario::Refused(code)).await;
        prepare(&api, &mut controller, &clock).await;
        acknowledge(&mut controller, &clock);
        action(&mut controller, &clock, Action::Confirm);
        send(&api, &mut controller, &clock).await;
        action(&mut controller, &clock, Action::JobStatus);
        send(&api, &mut controller, &clock).await;
        let job = controller.model.dedupe.job.as_ref().unwrap();
        assert!(job.status == JobStatus::Refused);
        assert_eq!(job.result.as_ref().unwrap().code.as_deref(), Some(*code));
        assert_ne!(
            dedupe::reason(code),
            dedupe::reason("unrecognized_fixture_code")
        );
        assert!(!controller.model.dedupe.can_cancel());
        action(&mut controller, &clock, Action::Load);
        send(&api, &mut controller, &clock).await;
        assert!(controller.model.dedupe.job.is_none());
        assert!(controller.model.dedupe.preview.is_some());
        assert!(controller.model.dedupe.selections.is_empty());
    }
}

#[tokio::test]
async fn dedupe_view_connects_the_preview_approval_confirmation_and_cancel_controls() {
    let (api, controller, clock) = setup(fixture::Scenario::Deduplication(Scenario::Queued)).await;
    let frame_clock = Clock {
        elapsed: clock.elapsed,
        utc: clock.utc,
    };
    let mut harness = Harness::builder()
        .with_size(egui::vec2(1100., 1160.))
        .build_state(
            move |ctx, controller: &mut Controller| {
                for intent in shell::render(ctx, &controller.model, &mut controller.drafts, None) {
                    controller.dispatch(intent, &frame_clock);
                }
            },
            controller,
        );
    harness.get_by_label("Load fresh preview").click();
    harness.run();
    send(&api, harness.state_mut(), &clock).await;
    harness.run();
    harness.get_by_label("Held · Both update timestamps are the same.");
    assert!(
        harness
            .query_all(By::new().label_contains("Last sale ·"))
            .count()
            >= 2
    );
    assert!(
        harness
            .query(By::new().label("Select pair 2, Outside Lowokwaru"))
            .is_none()
    );
    assert!(
        harness
            .query(By::new().label("Operator approved pair 2, Outside Lowokwaru"))
            .is_none()
    );
    harness
        .get_by_label("Select pair 1, Inside Lowokwaru")
        .click();
    harness.run();
    harness
        .get_by_label("Operator approved pair 1, Inside Lowokwaru")
        .click();
    harness.run();
    assert!(harness.state_mut().advance(&clock, true).is_none());
    harness.get_by_label("Prepare deletion plan").click();
    harness.run();
    send(&api, harness.state_mut(), &clock).await;
    harness.run();
    harness.get_by_label_contains("Plan expires in 10:00");
    harness.get_by_label_contains("The owner can restore deleted rows");
    assert!(
        harness
            .get_by_label("Confirm and queue deletion")
            .accesskit_node()
            .is_disabled()
    );
    harness.get_by_label("I confirm these deletions").click();
    harness.run();
    harness
        .get_by_label("The CLI is stopped and will stay stopped")
        .click();
    harness.run();
    assert!(harness.state_mut().advance(&clock, true).is_none());
    harness.get_by_label("Confirm and queue deletion").click();
    harness.run();
    send(&api, harness.state_mut(), &clock).await;
    harness.run();
    harness.get_by_label("Queued");
    harness.get_by_label("Cancel queued job").click();
    harness.run();
    send(&api, harness.state_mut(), &clock).await;
    harness.run();
    harness.get_by_label("Cancelled");
    assert!(
        harness
            .query(By::new().label("Cancel queued job"))
            .is_none()
    );
}
