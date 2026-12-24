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
    controller::{Clock, Completion, Controller, Intent, Poll},
    fixture::{self, RecoveryEdge, Scenario},
    model::{Page, Problem},
    read::Query,
    recovery::{Action, POLL_INTERVAL, Query as RecoveryQuery, REVEAL_DURATION},
    shell, transport,
};

const GONE: &str = "TaskBot no longer lists this event as open. It may already have a decision, or its journal cannot be read now. Check the refreshed events before you decide again.";

fn clock() -> Clock {
    Clock {
        elapsed: Duration::ZERO,
        utc: "2026-12-03T01:11:02Z"
            .parse::<chrono::DateTime<Utc>>()
            .unwrap(),
    }
}

async fn setup(scenario: Scenario, clock: &Clock) -> (Api, Controller) {
    let api = Api::new(&fixture::serve_test(scenario, clock.utc).await).unwrap();
    let mut controller = Controller::default();
    controller.drafts.token.push_str(fixture::TOKEN);
    controller.dispatch(Intent::Unlock, clock);
    controller.dispatch(Intent::Navigate(Page::Recovery), clock);
    read(&api, &mut controller, clock).await;
    (api, controller)
}

async fn finish(api: &Api, controller: &mut Controller, clock: &Clock, poll: Poll) {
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
}

async fn read(api: &Api, controller: &mut Controller, clock: &Clock) {
    let poll = controller.advance(clock, true).unwrap();
    finish(api, controller, clock, poll).await;
}

fn event(controller: &Controller, index: usize) -> Uuid {
    controller
        .model
        .recovery
        .inventory
        .as_ref()
        .unwrap()
        .operators[0]
        .events[index]
        .event_id
}

async fn open(api: &Api, controller: &mut Controller, clock: &Clock, index: usize) {
    let event = event(controller, index);
    controller.dispatch(Intent::Recovery(Action::Open(event)), clock);
    read(api, controller, clock).await;
}

async fn requests(api: &Api) -> Vec<(String, String)> {
    api.get(fixture::TOKEN, &["__recovery_requests"], &[])
        .await
        .ok()
        .unwrap()
}

fn harness(controller: Controller, clock: Clock) -> Harness<'static, Controller> {
    Harness::builder()
        .with_size(egui::vec2(1250., 2300.))
        .build_state(
            move |ctx, controller: &mut Controller| {
                for intent in shell::render(ctx, &controller.model, &mut controller.drafts, None) {
                    controller.dispatch(intent, &clock);
                }
            },
            controller,
        )
}

#[tokio::test]
async fn recovery_link_filters_to_the_run_and_clears_a_previous_selection() {
    let clock = clock();
    let (api, mut controller) = setup(Scenario::Populated, &clock).await;
    open(&api, &mut controller, &clock, 0).await;
    let operator = &controller
        .model
        .recovery
        .inventory
        .as_ref()
        .unwrap()
        .operators[0];
    let operator_id = operator.operator_id.clone();
    controller.dispatch(
        Intent::RecoveryForRun(crate::recovery::Focus {
            operator_id,
            report_reference: Some("synthetic-unmatched-run".into()),
        }),
        &clock,
    );
    assert!(controller.model.recovery.selection.is_none());
    assert!(controller.model.recovery.number.is_none());
    read(&api, &mut controller, &clock).await;
    let harness = harness(controller, clock);
    assert!(
        harness
            .query(By::new().label("No outstanding events match this run."))
            .is_some()
    );
    assert!(
        harness
            .query(By::new().label("Show all recovery events"))
            .is_some()
    );
}

#[tokio::test]
async fn recovery_distinguishes_unavailable_journals_from_an_empty_scan() {
    for (scenario, label, empty) in [
        (Scenario::RecoveryEmpty, "Journal is empty", true),
        (Scenario::RecoveryBusy, "Journal is busy", false),
        (Scenario::RecoveryUnreadable, "Journal is unreadable", false),
        (
            Scenario::RecoveryMissing,
            "Recovery directory is missing",
            false,
        ),
        (
            Scenario::RecoveryIdentity,
            "Wrong Windows account for recovery",
            false,
        ),
    ] {
        let clock = clock();
        let (_, controller) = setup(scenario, &clock).await;
        let harness = harness(controller, clock);
        assert!(harness.query_all(By::new().label(label)).count() > 0);
        assert_eq!(
            harness
                .query_all(By::new().label_contains("A journal that TaskBot cannot verify"))
                .count()
                > 0,
            matches!(
                scenario,
                Scenario::RecoveryUnreadable | Scenario::RecoveryIdentity
            )
        );
        assert_eq!(
            harness
                .query(By::new().label("No interrupted runs reported."))
                .is_some(),
            empty
        );
        assert_eq!(
            harness
                .query(By::new().label("No outstanding journal events."))
                .is_some(),
            empty
        );
        assert_eq!(
            harness
                .query(By::new().label("Recovery inventory is incomplete."))
                .is_none(),
            empty
        );
    }
}

#[tokio::test]
async fn recovery_requires_every_empty_inventory_condition() {
    for (edge, notice) in [
        (
            RecoveryEdge::OtherFolders,
            Some("Warning: 2 unattributed recovery folders."),
        ),
        (
            RecoveryEdge::Incomplete,
            Some("Recovery inventory is incomplete."),
        ),
        (RecoveryEdge::Outstanding, None),
        (RecoveryEdge::DirectoryBusy, Some("Journal is busy")),
        (RecoveryEdge::OperatorBusy, Some("Journal is busy")),
        (
            RecoveryEdge::UnknownJournal,
            Some("Journal state unavailable"),
        ),
        (
            RecoveryEdge::CountUnavailable,
            Some("Unattributed recovery folder count unavailable."),
        ),
    ] {
        let time = clock();
        let (_, controller) = setup(Scenario::RecoveryEdge(edge), &time).await;
        let harness = harness(controller, time);
        assert!(
            harness
                .query(By::new().label("No outstanding journal events."))
                .is_none()
        );
        if let Some(notice) = notice {
            harness.get_by_label(notice);
        }
    }
}

#[tokio::test]
async fn recovery_rejects_hostile_evidence_and_reveal_data() {
    let time = clock();
    let (api, mut controller) =
        setup(Scenario::RecoveryEdge(RecoveryEdge::HostileData), &time).await;
    open(&api, &mut controller, &time, 0).await;
    let mut harness = harness(controller, clock());
    let raw = fixture::raw_report_number();
    assert!(
        harness
            .query(By::new().label("Customer name: Unverified fixture name"))
            .is_none()
    );
    assert!(
        harness
            .query(By::new().label(&format!("Customer type: Fixture type {raw}")))
            .is_none()
    );
    assert_eq!(
        harness
            .query_all(By::new().label("Customer name: Unavailable"))
            .count(),
        3
    );
    assert_eq!(
        harness
            .query_all(By::new().label("Customer type: Unavailable"))
            .count(),
        3
    );
    harness.get_by_label("Show number").click();
    harness.run();
    read(&api, harness.state_mut(), &time).await;
    harness.run();
    harness.get_by_label("Unexpected API response");
    assert!(harness.state().model.recovery.number.is_none());
    assert!(
        harness
            .query(By::new().label(&format!("Customer number: {}x", &raw[..15])))
            .is_none()
    );
}

#[tokio::test]
async fn recovery_show_number_after_failed_refresh_explains_why_and_skips_request() {
    let time = clock();
    let (api, mut controller) = setup(Scenario::Populated, &time).await;
    open(&api, &mut controller, &time, 0).await;
    controller.dispatch(Intent::Recovery(Action::Refresh), &time);
    let poll = controller.advance(&time, true).unwrap();
    controller.complete(
        Completion {
            session: poll.session,
            generation: poll.generation,
            day: poll.day,
            result: Err(Problem::TimedOut),
        },
        &time,
    );

    let mut harness = harness(controller, clock());
    harness.get_by_label("Show number").click();
    harness.run();
    harness.get_by_label("Refresh recovery successfully before showing the number.");
    assert!(harness.state_mut().advance(&time, true).is_none());
    assert!(
        !requests(&api)
            .await
            .iter()
            .any(|(_, path)| path.ends_with("/customer-number"))
    );
}

#[tokio::test]
async fn recovery_inventory_evidence_and_disabled_actions_are_accessible() {
    let time = clock();
    let (api, mut controller) = setup(Scenario::Populated, &time).await;
    open(&api, &mut controller, &time, 0).await;
    let run = controller
        .model
        .recovery
        .inventory
        .as_ref()
        .unwrap()
        .interrupted_runs[0]
        .run_id;
    let mut harness = harness(controller, clock());
    for index in 1..=3 {
        harness.get_by_label(&format!("Review event {index} for operator_01"));
    }
    for context in ["interrupted", "evidence"] {
        harness.get_by_label(&format!("Open {context} run {run}"));
    }
    for label in [
        "Warning: 2 unattributed recovery folders.",
        "Interrupted runs",
        "Confirmed",
        "Pending delivery",
        "Only Rekap Penjualan for the correct operator settles what happened in the shop.",
        "Earliest receipt time: 2026-12-03 08:05:06 WIB",
        "Latest receipt time: 2026-12-03 08:11:02 WIB",
        "Current quota: 3",
        "Matched report row: Available",
        "Operator has an active run: No",
        "Delivery receipt: Unavailable here. Checked when the worker acts.",
        "Recovery guide",
    ] {
        assert!(
            harness.query_all(By::new().label(label)).count() > 0,
            "{label}"
        );
    }
    for label in [
        "Record verified sale",
        "Record no sale",
        "Deliver recorded outcomes",
        "Leave open",
    ] {
        assert!(harness.get_by_label(label).accesskit_node().is_disabled());
    }
    harness.get_by_label("Refresh recovery").click();
    harness.run();
    read(&api, harness.state_mut(), &time).await;
    open(&api, harness.state_mut(), &time, 1).await;
    harness.run();
    for label in [
        "No valid start time. Leave this event open and review it with the owner. Never record no sale.",
        "Attempt window: Unavailable",
        "Run evidence: Unavailable",
        "Matched report row: Unavailable",
        "Current customer row: Unavailable",
        "Receipt window: Unavailable",
    ] {
        harness.get_by_label(label);
    }
    let history = requests(&api).await;
    assert_eq!(history.len(), 7);
    assert!(history.iter().all(|(method, path)| {
        method == "GET"
            && path
                .strip_prefix("/v1/recovery/events")
                .is_some_and(|rest| {
                    rest.is_empty()
                        || rest
                            .strip_prefix('/')
                            .is_some_and(|id| Uuid::parse_str(id).is_ok())
                })
    }));
}

#[tokio::test]
async fn recovery_reveals_only_on_request_even_with_masking_enabled() {
    let time = clock();
    let (api, mut controller) = setup(Scenario::Populated, &time).await;
    assert!(api.settings(fixture::TOKEN).await.ok().unwrap().0.mask_nik);
    open(&api, &mut controller, &time, 0).await;
    let raw = fixture::raw_report_number();
    let accessible = format!("Customer number: {raw}");
    let mut harness = harness(controller, clock());
    assert!(harness.query(By::new().label(&accessible)).is_none());
    assert!(
        !requests(&api)
            .await
            .iter()
            .any(|(_, path)| path.ends_with("/customer-number"))
    );
    harness.get_by_label("Show number").click();
    harness.run();
    let poll = harness.state_mut().advance(&time, true).unwrap();
    assert_eq!(
        poll.query,
        Query::Recovery(RecoveryQuery::Number(event(harness.state(), 0)))
    );
    assert!(!format!("{:?}", poll.query).contains(&raw));
    finish(&api, harness.state_mut(), &time, poll).await;
    harness.run();
    assert!(harness.query(By::new().label(&accessible)).is_some());
    assert_eq!(
        requests(&api)
            .await
            .iter()
            .filter(|(method, path)| {
                method == "GET" && path.ends_with("/customer-number") && !path.contains(&raw)
            })
            .count(),
        1
    );
    harness.get_by_label("Hide number").click();
    harness.run();
    assert!(harness.query(By::new().label(&accessible)).is_none());
}

#[tokio::test]
async fn recovery_number_clears_on_every_scope_change_and_rejects_late_replies() {
    let mut time = clock();
    let (api, mut controller) = setup(Scenario::Populated, &time).await;
    open(&api, &mut controller, &time, 0).await;
    for intent in [
        Intent::Recovery(Action::Open(event(&controller, 1))),
        Intent::Navigate(Page::Dashboard),
        Intent::Lock,
    ] {
        controller.dispatch(Intent::Recovery(Action::ShowNumber), &time);
        read(&api, &mut controller, &time).await;
        assert!(controller.model.recovery.number.is_some());
        controller.dispatch(intent, &time);
        assert!(controller.model.recovery.number.is_none());
        if !controller.model.unlocked {
            controller.drafts.token.push_str(fixture::TOKEN);
            controller.dispatch(Intent::Unlock, &time);
        }
        controller.dispatch(Intent::Navigate(Page::Recovery), &time);
        read(&api, &mut controller, &time).await;
        open(&api, &mut controller, &time, 0).await;
    }
    controller.dispatch(Intent::Recovery(Action::ShowNumber), &time);
    read(&api, &mut controller, &time).await;
    assert_eq!(controller.wake_after(&time), Some(REVEAL_DURATION));
    time.elapsed += REVEAL_DURATION;
    assert!(controller.advance(&time, true).is_none());
    assert!(controller.model.recovery.number.is_none());
    controller.dispatch(Intent::Recovery(Action::ShowNumber), &time);
    let hidden = controller.advance(&time, true).unwrap();
    assert!(controller.advance(&time, false).is_none());
    finish(&api, &mut controller, &time, hidden).await;
    assert!(controller.model.recovery.number.is_none());
    controller.dispatch(Intent::Recovery(Action::ShowNumber), &time);
    let stale = controller.advance(&time, true).unwrap();
    controller.dispatch(Intent::Recovery(Action::Open(event(&controller, 1))), &time);
    finish(&api, &mut controller, &time, stale).await;
    assert!(controller.model.recovery.number.is_none());
}

#[tokio::test]
async fn recovery_polls_slowly_only_while_visible_and_keeps_read_failures_separate() {
    let mut time = clock();
    let (api, mut controller) = setup(Scenario::RecoveryEmpty, &time).await;
    time.elapsed = POLL_INTERVAL - Duration::from_millis(1);
    assert!(controller.advance(&time, true).is_none());
    time.elapsed += Duration::from_millis(1);
    assert!(controller.advance(&time, false).is_none());
    let poll = controller.advance(&time, true).unwrap();
    assert_eq!(poll.query, Query::Recovery(RecoveryQuery::Refresh(None)));
    controller.complete(
        Completion {
            session: poll.session,
            generation: poll.generation,
            day: poll.day,
            result: Err(Problem::TimedOut),
        },
        &time,
    );
    assert_eq!(
        controller.model.recovery.inventory_problem,
        Some(Problem::TimedOut)
    );
    let mut harness = harness(controller, clock());
    harness.get_by_label("Showing the last recovery inventory.");
    assert!(
        harness
            .query(By::new().label("No outstanding journal events."))
            .is_none()
    );
    let controller = harness.state_mut();
    controller.dispatch(Intent::Recovery(Action::Refresh), &time);
    read(&api, controller, &time).await;
    assert!(controller.model.recovery.inventory_problem.is_none());
    controller.dispatch(Intent::Navigate(Page::Help), &time);
    time.elapsed += POLL_INTERVAL;
    assert!(controller.advance(&time, true).is_none());
    assert_eq!(requests(&api).await.len(), 2);
}

#[tokio::test]
async fn recovery_marks_an_unavailable_number_without_displaying_it() {
    let time = clock();
    let (api, mut controller) = setup(Scenario::RecoveryNumberUnavailable, &time).await;
    open(&api, &mut controller, &time, 0).await;
    controller.dispatch(Intent::Recovery(Action::ShowNumber), &time);
    read(&api, &mut controller, &time).await;
    assert!(controller.model.recovery.number.is_none());
    assert_eq!(
        controller.model.recovery.number_notice,
        Some("Customer number unavailable.")
    );
}

#[tokio::test]
async fn recovery_requires_review_and_never_reposts_an_uncertain_decision() {
    let time = clock();
    let (api, mut controller) = setup(Scenario::Populated, &time).await;
    open(&api, &mut controller, &time, 0).await;
    controller
        .model
        .recovery
        .detail
        .as_mut()
        .unwrap()
        .actions_enabled = true;
    let id = event(&controller, 0);
    let mut ui = harness(controller, clock());
    assert!(
        ui.get_by_label("Record verified sale")
            .accesskit_node()
            .is_disabled()
    );
    assert!(
        ui.get_by_label("Deliver recorded outcomes")
            .accesskit_node()
            .is_disabled()
    );
    ui.get_by_label("Record no sale").click();
    ui.run();
    assert!(ui.state_mut().advance(&time, true).is_none());
    ui.get_by_label("Cancel decision").click();
    ui.run();
    assert!(ui.state().model.recovery.review.is_none());
    ui.state_mut().dispatch(
        Intent::Recovery(Action::Receipt("2026-12-03 08:05:05".into())),
        &time,
    );
    ui.run();
    assert!(
        ui.get_by_label("Record verified sale")
            .accesskit_node()
            .is_disabled()
    );
    ui.state_mut().dispatch(
        Intent::Recovery(Action::Receipt("2026-12-03 08:06:10".into())),
        &time,
    );
    ui.run();
    ui.get_by_label("Record verified sale").click();
    ui.run();
    ui.get_by_label("Confirm decision").click();
    ui.run();
    let poll = ui.state_mut().advance(&time, true).unwrap();
    let Query::Recovery(RecoveryQuery::Submit(key, event, ref operator, super::Decision::Sale(at))) =
        poll.query
    else {
        panic!("missing sale")
    };
    assert_eq!(event, id);
    assert_eq!(operator, "operator_01");
    assert_eq!(at.to_rfc3339(), "2026-12-03T01:06:10+00:00");
    finish(&api, ui.state_mut(), &time, poll).await;
    let mut later = clock();
    later.elapsed += Duration::from_secs(3);
    assert_eq!(
        ui.state_mut().advance(&later, true).unwrap().query,
        Query::Recovery(RecoveryQuery::Job(key))
    );
}

#[tokio::test]
async fn recovery_delivery_never_changes_an_open_attempt() {
    let time = clock();
    let (api, mut controller) = setup(Scenario::Populated, &time).await;
    open(&api, &mut controller, &time, 1).await;
    controller
        .model
        .recovery
        .detail
        .as_mut()
        .unwrap()
        .actions_enabled = true;
    let mut ui = harness(controller, clock());
    assert!(
        ui.get_by_label("Record no sale")
            .accesskit_node()
            .is_disabled()
    );
    ui.get_by_label("Deliver recorded outcomes").click();
    ui.run();
    ui.get_by_label("Confirm decision").click();
    ui.run();
    assert!(matches!(
        ui.state_mut().advance(&time, true).unwrap().query,
        Query::Recovery(RecoveryQuery::Submit(
            _,
            _,
            _,
            super::Decision::Drain("confirmed")
        ))
    ));
}

#[tokio::test]
async fn recovery_no_sale_posts_one_scoped_decision_and_polls_to_completion() {
    use axum::{
        Json, Router,
        extract::Path,
        http::{HeaderMap, StatusCode},
        routing::{get, post},
    };
    use serde_json::{Value, json};
    use std::sync::{
        Arc,
        atomic::{AtomicUsize, Ordering},
    };

    let mut now = clock();
    let (api, mut controller) = setup(Scenario::Populated, &now).await;
    open(&api, &mut controller, &now, 0).await;
    let id = event(&controller, 0);
    controller
        .model
        .recovery
        .detail
        .as_mut()
        .unwrap()
        .actions_enabled = true;
    let mut ui = harness(controller, clock());
    ui.get_by_label("Record no sale").click();
    ui.run();
    ui.get_by_label("Confirm decision").click();
    ui.run();
    let poll = ui.state_mut().advance(&now, true).unwrap();
    let Query::Recovery(RecoveryQuery::Submit(key, ..)) = &poll.query else {
        panic!("missing decision")
    };
    let key = *key;
    let posts = Arc::new(AtomicUsize::new(0));
    let count = posts.clone();
    let router = Router::new()
        .route("/v1/recovery/events/{event}/no-sale",post(move |Path(event): Path<Uuid>, headers:HeaderMap, Json(data):Json<Value>| async move {
            assert_eq!(event,id);
            assert_eq!(headers["Idempotency-Key"],key.to_string());
            assert_eq!(headers["authorization"],format!("Bearer {}",fixture::TOKEN));
            assert_eq!(data,json!({"operator_id":"operator_01","decision":"no_sale","expected_state":"needs_receipt_check"}));
            count.fetch_add(1,Ordering::SeqCst);
            (StatusCode::ACCEPTED, Json(json!({"job_id":key,"status":"queued"})))
        }))
        .route("/v1/recovery/jobs/{job}", get(move |Path(job): Path<Uuid>| async move {
            assert_eq!(job,key);
            Json(json!({"job_id":key,"status":"succeeded"}))
        }));
    let listener = fixture::bind(0).await.unwrap();
    let worker = Api::new(&format!(
        "http://localhost:{}",
        listener.local_addr().unwrap().port()
    ))
    .unwrap();
    tokio::spawn(async move { axum::serve(listener, router).await.unwrap() });
    finish(&worker, ui.state_mut(), &now, poll).await;
    assert_eq!(posts.load(Ordering::SeqCst), 1);
    assert!(ui.state().model.recovery.notice.unwrap().contains("Queued"));
    now.elapsed += Duration::from_secs(3);
    read(&worker, ui.state_mut(), &now).await;
    let state = &ui.state().model.recovery;
    assert!(state.notice.unwrap().contains("completed"));
    assert!(state.pending.is_none() && state.selection.is_none() && state.detail.is_none());
    let refresh = ui.state_mut().advance(&now, true).unwrap();
    assert_eq!(refresh.query, Query::Recovery(RecoveryQuery::Refresh(None)));
    assert_eq!(posts.load(Ordering::SeqCst), 1);
}

#[tokio::test]
async fn a_decision_on_an_event_that_is_no_longer_listed_says_so() {
    use axum::{Json, Router, http::StatusCode, routing::post};

    // Only this code says that the event is gone. Any other 404 leaves the job to be checked.
    for (code, gone) in [("recovery_event_not_found", true), ("not_found", false)] {
        let now = clock();
        let mut ui = deciding(|_| {}).await;
        ui.get_by_label("Record no sale").click();
        ui.run();
        ui.get_by_label("Confirm decision").click();
        ui.run();
        let poll = ui.state_mut().advance(&now, true).unwrap();
        let Query::Recovery(RecoveryQuery::Submit(key, ..)) = poll.query else {
            panic!("missing decision")
        };
        let error = serde_json::json!({"error": {"code": code, "message": "", "items": []}});
        let router = Router::new().route(
            "/v1/recovery/events/{event}/no-sale",
            post(move || async move { (StatusCode::NOT_FOUND, Json(error)) }),
        );
        let listener = fixture::bind(0).await.unwrap();
        let port = listener.local_addr().unwrap().port();
        let api = Api::new(&format!("http://localhost:{port}")).unwrap();
        tokio::spawn(async move { axum::serve(listener, router).await.unwrap() });
        finish(&api, ui.state_mut(), &now, poll).await;
        ui.run();
        assert_eq!(shows(&ui, GONE), gone);
        let state = &ui.state().model.recovery;
        assert_eq!(state.pending.is_none(), gone);
        assert_eq!(state.detail.is_none() && state.selection.is_none(), gone);
        let mut later = clock();
        later.elapsed += POLL_INTERVAL;
        let next = if gone {
            RecoveryQuery::Refresh(None)
        } else {
            RecoveryQuery::Job(key)
        };
        assert_eq!(
            ui.state_mut().advance(&later, true).unwrap().query,
            Query::Recovery(next)
        );
        if gone {
            // "This event" must not stay above the evidence of another one.
            let other = event(ui.state(), 1);
            ui.state_mut()
                .dispatch(Intent::Recovery(Action::Open(other)), &later);
            ui.run();
            assert_eq!(ui.state().model.recovery.selection, Some(other));
            assert!(!shows(&ui, GONE));
        }
    }
}

/// Harness for one event with actions on, after `change`.
async fn deciding(
    change: impl FnOnce(&mut crate::recovery::Detail),
) -> Harness<'static, Controller> {
    let time = clock();
    let (api, mut controller) = setup(Scenario::Populated, &time).await;
    open(&api, &mut controller, &time, 0).await;
    let detail = controller.model.recovery.detail.as_mut().unwrap();
    detail.actions_enabled = true;
    change(detail);
    harness(controller, clock())
}

fn shows(harness: &Harness<'static, Controller>, label: &str) -> bool {
    harness.query_all(By::new().label(label)).count() > 0
}

#[tokio::test]
async fn recovery_says_why_rekap_left_a_sale_open() {
    let harness = deciding(|_| {}).await;
    let text = "Rekap shows more than one sale or page for this customer. TaskBot reads only a single sale, so check the whole list in Rekap Penjualan.";
    assert!(shows(&harness, text));
    assert!(
        !harness
            .get_by_label("Record no sale")
            .accesskit_node()
            .is_disabled()
    );
}

#[tokio::test]
async fn recovery_offers_no_answer_for_a_sale_that_finishes_itself() {
    let harness = deciding(|detail| {
        detail.event.hold_reason = Some("decision_recorded".into());
    })
    .await;
    assert!(shows(
        &harness,
        "Rekap already settled this sale. TaskBot records it without you."
    ));
    for label in ["Record verified sale", "Record no sale"] {
        assert!(harness.get_by_label(label).accesskit_node().is_disabled());
    }
}

#[tokio::test]
async fn recovery_waits_only_for_the_operator_that_sells() {
    let harness = deciding(|detail| {
        detail.operator_has_active_run =
            serde_json::from_value(serde_json::json!({"available": true, "value": true})).unwrap();
    })
    .await;
    assert!(shows(
        &harness,
        "This operator is selling now. Decide after its run. The other operators can keep selling."
    ));
    assert!(
        harness
            .get_by_label("Record no sale")
            .accesskit_node()
            .is_disabled()
    );
}

#[tokio::test]
async fn recovery_warns_that_a_queued_run_can_sell_again_after_no_sale() {
    let mut harness = deciding(|_| {}).await;
    harness.get_by_label("Record no sale").click();
    harness.run();
    assert!(shows(
        &harness,
        "Record no sale? A queued run of this operator can then start at once and sell to this customer again."
    ));
    assert!(shows(
        &harness,
        "Continue only if Rekap Penjualan shows no sale for this attempt."
    ));
}
