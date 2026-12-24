use chrono::{DateTime, NaiveDate, Utc};
use eframe::egui;
use egui_kittest::{
    Harness,
    kittest::{NodeT, Queryable},
};

use super::{
    Action, Entry, Failure, Kind, Outcome, Recording, Request, Response, Screen, counts_again_from,
    transport,
};
use crate::{
    client::Api,
    fixture::{self, AnomalyEdge, Scenario},
    model::Problem,
};

fn now() -> DateTime<Utc> {
    // 1 May 2027, 00:01 WIB: April has just ended.
    "2027-04-30T17:01:00Z".parse().unwrap()
}

fn day(text: &str) -> NaiveDate {
    text.parse().unwrap()
}

async fn api(scenario: Scenario) -> Api {
    Api::new(&fixture::serve_test(scenario, now()).await).unwrap()
}

/// Perform requests until the screen asks for nothing more, like the app does.
async fn settle(screen: &mut Screen, api: &Api, mut next: Option<Request>) {
    while let Some(request) = next {
        next = screen.complete(transport::execute(api, fixture::TOKEN, request).await);
    }
}

async fn act(screen: &mut Screen, api: &Api, action: Action) {
    let request = screen.dispatch(action);
    settle(screen, api, request).await;
}

async fn opened(scenario: Scenario) -> (Screen, Api) {
    let api = api(scenario).await;
    let mut screen = Screen::default();
    act(&mut screen, &api, Action::Show).await;
    (screen, api)
}

fn rows(screen: &Screen) -> &[Entry] {
    &screen.page.as_ref().unwrap().rows
}

fn names(screen: &Screen) -> Vec<String> {
    let name = |row: &Entry| row.customer.name.as_ref().unwrap().to_string();
    rows(screen).iter().map(name).collect()
}

async fn sent(api: &Api) -> Vec<(String, String, String)> {
    let found = api.get(fixture::TOKEN, &["__anomaly_returns"], &[]).await;
    found.ok().unwrap()
}

fn harness(screen: Screen) -> Harness<'static, Screen> {
    sized(screen, egui::vec2(1100., 760.))
}

fn sized(screen: Screen, size: egui::Vec2) -> Harness<'static, Screen> {
    Harness::builder().with_size(size).build_state(draw, screen)
}

fn draw(ctx: &egui::Context, screen: &mut Screen) {
    egui::CentralPanel::default().show(ctx, |ui| {
        let mut intents = Vec::new();
        super::view::show(ui, screen, &Default::default(), &mut intents);
        for action in intents {
            // The test applies the decision itself, so nothing is sent here.
            screen.dispatch(action);
        }
    });
}

#[tokio::test]
async fn the_owner_returns_one_customer_after_a_review() {
    let (mut screen, api) = opened(Scenario::Populated).await;
    assert_eq!(screen.operator.as_deref(), Some("operator_01"));
    assert_eq!(names(&screen).len(), 3);
    let chosen = rows(&screen)[1].review_id;
    let fingerprint = rows(&screen)[1].fingerprint.clone();
    act(&mut screen, &api, Action::Confirm).await;
    assert!(sent(&api).await.is_empty(), "no review, no decision");

    act(&mut screen, &api, Action::Review(chosen)).await;
    assert!(
        sent(&api).await.is_empty(),
        "opening a review sends nothing"
    );
    act(&mut screen, &api, Action::Confirm).await;

    assert_eq!(
        sent(&api).await,
        [(
            chosen.to_string(),
            format!("\"{fingerprint}\""),
            "return_to_queue gui".to_owned()
        )]
    );
    assert_eq!(
        names(&screen),
        ["Synthetic customer 0", "Synthetic customer 2"]
    );
    assert!(screen.review.is_none() && !screen.busy && !screen.sending);
    let notice = screen.notice.as_ref().unwrap();
    assert!(notice.text.starts_with("Returned to the queue."));
    assert!(notice.text.ends_with("starts again on 1 Jun 2027."));
}

#[tokio::test]
async fn a_customer_who_changed_is_reviewed_again() {
    let (mut screen, api) = opened(Scenario::OwnerReview(AnomalyEdge::Stale)).await;
    let id = rows(&screen)[0].review_id;
    let old = rows(&screen)[0].fingerprint.clone();
    act(&mut screen, &api, Action::Review(id)).await;
    act(&mut screen, &api, Action::Confirm).await;
    assert_eq!(names(&screen).len(), 3, "nobody was returned");
    assert!(screen.review.is_none(), "the old review does not stay open");
    assert_ne!(rows(&screen)[0].fingerprint, old, "the list was read again");
    let text = &screen.notice.as_ref().unwrap().text;
    assert!(text.starts_with("Nothing was changed: this customer has new data"));
    act(&mut screen, &api, Action::Review(id)).await;
    assert!(screen.notice.is_none());
    act(&mut screen, &api, Action::Confirm).await;
    assert_eq!(names(&screen).len(), 2);
}

#[tokio::test]
async fn every_unclear_answer_reads_the_list_again() {
    for (edge, left, text) in [
        (
            AnomalyEdge::LostReply,
            2,
            "TaskBot did not confirm the return.",
        ),
        (
            AnomalyEdge::Gone,
            2,
            "Nothing was changed: this review is no longer",
        ),
        (
            AnomalyEdge::NoGrant,
            3,
            "Nothing was changed: the API login cannot store",
        ),
    ] {
        let (mut screen, api) = opened(Scenario::OwnerReview(edge)).await;
        let id = rows(&screen)[0].review_id;
        act(&mut screen, &api, Action::Review(id)).await;
        act(&mut screen, &api, Action::Confirm).await;
        assert_eq!(rows(&screen).len(), left, "{text}");
        assert!(screen.notice.as_ref().unwrap().text.starts_with(text));
        assert_eq!(
            sent(&api).await.len(),
            1,
            "TaskBot does not repeat a decision"
        );
        assert!(!screen.busy && !screen.sending);
    }
}

#[tokio::test]
async fn pages_follow_the_total_and_an_emptied_last_page_steps_back() {
    let (mut screen, api) = opened(Scenario::OwnerReview(AnomalyEdge::Many)).await;
    assert_eq!((rows(&screen).len(), screen.offset), (100, 0));
    act(&mut screen, &api, Action::Page(false)).await;
    assert_eq!(screen.offset, 0);
    act(&mut screen, &api, Action::Page(true)).await;
    assert_eq!((rows(&screen).len(), screen.offset), (1, 100));
    let third = screen.dispatch(Action::Page(true));
    assert!(third.is_none(), "there is no third page");
    let last = rows(&screen)[0].review_id;
    act(&mut screen, &api, Action::Review(last)).await;
    act(&mut screen, &api, Action::Confirm).await;
    assert_eq!((rows(&screen).len(), screen.offset), (100, 0));
    assert!(screen.notice.is_some());
}

#[tokio::test]
async fn an_emptied_page_steps_back_to_the_last_page_that_is_left() {
    for (total, expected) in [(300, 200), (200, 100), (101, 100), (100, 0), (0, 0)] {
        let (mut screen, api) = opened(Scenario::OwnerReview(AnomalyEdge::Many)).await;
        screen.offset = 300;
        let refresh = screen.dispatch(Action::Refresh).unwrap();
        let mut answer = transport::execute(&api, fixture::TOKEN, refresh).await;
        let Outcome::Page(Ok(result)) = &mut answer.outcome else {
            panic!("the fixture answers with a page")
        };
        let page = result.page.as_mut().unwrap();
        assert!(page.rows.is_empty());
        page.total = total;
        let next = screen.complete(answer).unwrap();
        assert!(
            matches!(next.kind, Kind::Page { offset, .. } if offset == expected),
            "{total} customers are left"
        );
    }
}

#[tokio::test]
async fn another_operator_forgets_the_rows_and_a_late_answer() {
    let (mut screen, api) = opened(Scenario::CustomerRaw).await;
    let id = rows(&screen)[0].review_id;
    screen.dispatch(Action::Reveal(true));
    screen.dispatch(Action::Review(id));
    let refresh = screen.dispatch(Action::Refresh).unwrap();
    assert!(screen.page.is_none() && screen.review.is_none() && !screen.reveal);
    screen.dispatch(Action::Review(id));
    assert!(screen.review.is_none(), "no review waits for the next rows");
    let late = transport::execute(&api, fixture::TOKEN, refresh).await;
    let change = screen.dispatch(Action::Operator("operator_02".into()));
    assert!(screen.complete(late).is_none());
    assert!(screen.page.is_none(), "the first operator's rows stay out");
    settle(&mut screen, &api, change).await;
    assert_eq!(screen.operator.as_deref(), Some("operator_02"));
    let page = screen.page.as_ref().unwrap();
    assert_eq!((page.recording, page.total), (Recording::Collecting, 0));
    assert!(
        screen
            .dispatch(Action::Operator("operator_99".into()))
            .is_none()
    );
}

#[tokio::test]
async fn nothing_else_starts_while_a_decision_is_sent() {
    let (mut screen, api) = opened(Scenario::Populated).await;
    let id = rows(&screen)[0].review_id;
    screen.dispatch(Action::Review(id));
    let decision = screen.dispatch(Action::Confirm);
    for action in [
        Action::Confirm,
        Action::Refresh,
        Action::Hide,
        Action::Review(id),
        Action::Operator("operator_02".into()),
    ] {
        assert!(screen.dispatch(action).is_none());
    }
    assert!(screen.active && screen.sending && screen.review.is_none());
    assert_eq!(screen.operator.as_deref(), Some("operator_01"));
    settle(&mut screen, &api, decision).await;
    assert_eq!(sent(&api).await.len(), 1);
}

#[tokio::test]
async fn leaving_and_locking_forget_the_customers() {
    let (mut screen, api) = opened(Scenario::CustomerRaw).await;
    let id = rows(&screen)[0].review_id;
    screen.dispatch(Action::Reveal(true));
    screen.dispatch(Action::Review(id));
    let decision = screen.dispatch(Action::Confirm).unwrap();
    screen.leave();
    assert!(!screen.active && screen.page.is_none() && !screen.reveal && !screen.busy);
    let answer = transport::execute(&api, fixture::TOKEN, decision).await;
    assert!(screen.complete(answer).is_none(), "the tab is closed");
    assert!(screen.notice.is_none());
    assert_eq!(screen.operator.as_deref(), Some("operator_01"));
    act(&mut screen, &api, Action::Show).await;
    assert_eq!(rows(&screen).len(), 2, "the list shows what happened");
    screen.lock();
    assert!(!screen.active && screen.page.is_none() && screen.operator.is_none());
}

#[tokio::test]
async fn a_refused_token_ends_a_decision_without_another_read() {
    let (mut screen, _) = opened(Scenario::Populated).await;
    let id = rows(&screen)[0].review_id;
    screen.dispatch(Action::Review(id));
    let decision = screen.dispatch(Action::Confirm).unwrap();
    let refused = Failure::Problem(Problem::Unauthorized);
    let next = screen.complete(Response {
        ticket: decision.ticket,
        outcome: Outcome::Returned(Err(refused)),
    });
    assert!(next.is_none() && screen.notice.is_none());
    assert_eq!(screen.problem, Some(Problem::Unauthorized));
}

#[tokio::test]
async fn numbers_open_only_when_the_setting_and_the_owner_allow_it() {
    let (mut screen, api) = opened(Scenario::Populated).await;
    screen.dispatch(Action::Reveal(true));
    assert!(!screen.allows_reveal && !screen.reveal, "masking is on");
    assert!(rows(&screen).iter().all(|row| row.customer.nik.is_empty()));

    let (conflict, _) = opened(Scenario::CustomerRawDespiteMask).await;
    assert!(!conflict.allows_reveal);
    assert!(
        rows(&conflict)
            .iter()
            .all(|row| row.customer.nik.is_empty())
    );

    let (mut raw, raw_api) = opened(Scenario::CustomerRaw).await;
    assert!(raw.allows_reveal && !raw.reveal);
    let mut view = harness(raw);
    view.run();
    assert!(view.query_by_label("9999999900000000").is_none());
    let id = rows(view.state())[0].review_id;
    view.state_mut().dispatch(Action::Review(id));
    view.run();
    assert!(view.query_by_label("9999999900000000").is_none());
    view.state_mut().dispatch(Action::Cancel);
    view.run();
    view.get_by_label("Show full NIK").click();
    view.run();
    view.get_by_label("9999999900000000");
    raw = std::mem::take(view.state_mut());
    for action in [Action::Refresh, Action::Operator("operator_01".into())] {
        act(&mut raw, &raw_api, action).await;
        assert!(!raw.reveal);
        raw.dispatch(Action::Reveal(true));
        assert!(raw.reveal);
    }
    act(&mut raw, &raw_api, Action::Operator("operator_02".into())).await;
    assert!(rows(&raw).is_empty() && !raw.allows_reveal);
    drop((screen, api));
}

#[tokio::test]
async fn every_recording_state_says_whether_the_rule_works() {
    for (scenario, operator, text, guide) in [
        (
            Scenario::Populated,
            "operator_02",
            "Recording since 1 Apr 2027. This operator has three complete months on 1 Aug 2027 at the earliest.",
            false,
        ),
        (
            Scenario::OwnerReview(AnomalyEdge::Stopped),
            "operator_01",
            "The monthly recording of this operator is stopped.",
            false,
        ),
        (
            Scenario::OwnerReview(AnomalyEdge::NotInstalled),
            "operator_01",
            "The monthly history is not installed on this database, so the rule holds nobody back.",
            true,
        ),
        (
            Scenario::OwnerReview(AnomalyEdge::Unreadable),
            "operator_01",
            "The preview login cannot read the monthly history, so this list stays empty. \
             Once three complete months exist, there is no database queue without it.",
            true,
        ),
    ] {
        let (mut screen, api) = opened(scenario).await;
        act(&mut screen, &api, Action::Operator(operator.into())).await;
        let mut view = harness(screen);
        view.run();
        view.get_by_label(text);
        assert!(
            view.query_by_label_contains("is waiting").is_none(),
            "an empty list proves nothing here"
        );
        assert_eq!(view.query_by_label("Setup guide").is_some(), guide);
    }
    let (screen, _) = opened(Scenario::CustomerEmpty).await;
    let mut view = harness(screen);
    view.run();
    view.get_by_label("Recording since 1 Nov 2026.");
    view.get_by_label("No customer of this operator is waiting.");
}

#[tokio::test]
async fn a_customer_of_the_other_operator_can_wait_in_every_state() {
    const WHY: &str = "These customers wait because of months recorded for the other operator.";
    for (operator, state) in [
        ("operator_01", Recording::Stopped),
        ("operator_02", Recording::Collecting),
    ] {
        let (mut screen, api) = opened(Scenario::OwnerReview(AnomalyEdge::Moved)).await;
        act(&mut screen, &api, Action::Operator(operator.into())).await;
        assert_eq!(screen.page.as_ref().unwrap().recording, state);
        let mut view = harness(screen);
        view.run();
        view.get_by_label(WHY);
        view.get_by_label("Review row 1");
        for denial in ["nobody", "No customer"] {
            assert!(view.query_by_label_contains(denial).is_none(), "{denial}");
        }
    }
    let (screen, _) = opened(Scenario::Populated).await;
    let mut view = harness(screen);
    view.run();
    assert!(view.query_by_label(WHY).is_none(), "the rule works here");
}

#[tokio::test]
async fn a_failed_read_says_why_and_can_be_tried_again() {
    for (scenario, operator, text) in [
        (
            Scenario::OwnerReview(AnomalyEdge::NoRoute),
            "operator_01",
            "This backend has no owner review yet. Update TaskBot on this PC and restart the backend.",
        ),
        (
            Scenario::PreviewUnavailable,
            "operator_01",
            Problem::PreviewUnavailable.label(),
        ),
        (
            Scenario::DbDown,
            "operator_01",
            Problem::DatabaseUnavailable.label(),
        ),
        (
            Scenario::Populated,
            "operator_03",
            Problem::UnsupportedOperatorTable.label(),
        ),
        (Scenario::Empty, "operator_01", "No active operators"),
    ] {
        let (mut screen, api) = opened(scenario).await;
        act(&mut screen, &api, Action::Operator(operator.into())).await;
        assert!(screen.page.is_none() && !screen.busy);
        let mut view = harness(screen);
        view.run();
        view.get_by_label(text);
        assert!(
            view.query_by_label_contains("is waiting").is_none(),
            "{text}"
        );
        assert!(!view.get_by_label("Refresh").accesskit_node().is_disabled());
    }
}

#[tokio::test]
async fn an_answer_about_another_page_or_review_is_not_believed() {
    let (known, _) = opened(Scenario::Populated).await;
    let (screen, api) = opened(Scenario::OwnerReview(AnomalyEdge::Foreign)).await;
    assert!(screen.page.is_none());
    assert_eq!(screen.problem, Some(Problem::Response));

    let row = &rows(&known)[0];
    let request = Request {
        ticket: 1,
        kind: Kind::Return {
            operator: "operator_01".into(),
            review_id: row.review_id,
            fingerprint: row.fingerprint.clone(),
        },
    };
    let answer = transport::execute(&api, fixture::TOKEN, request).await;
    assert!(matches!(
        answer.outcome,
        Outcome::Returned(Err(Failure::Problem(Problem::Response)))
    ));
}

#[tokio::test]
async fn an_operator_with_a_failed_read_can_be_changed() {
    let (mut screen, api) = opened(Scenario::Populated).await;
    act(&mut screen, &api, Action::Operator("operator_03".into())).await;
    assert_eq!(screen.problem, Some(Problem::UnsupportedOperatorTable));
    assert_eq!(screen.operator.as_deref(), Some("operator_03"));
    act(&mut screen, &api, Action::Operator("operator_01".into())).await;
    assert!(screen.problem.is_none());
    assert_eq!(rows(&screen).len(), 3);
}

#[tokio::test]
async fn the_confirmation_starts_on_the_safe_choice() {
    let (screen, _) = opened(Scenario::Populated).await;
    let mut view = harness(screen);
    view.run();
    view.get_by_label("Review row 2").click();
    view.run();
    view.get_by_label("Return this customer to the queue?");
    view.get_by_label("operator_01");
    view.get_by_label_contains("three-month count starts again on 1 Jun 2027");
    let keep = view.get_by_label("Keep waiting");
    assert!(keep.accesskit_node().is_focused());
    view.key_press(egui::Key::Enter);
    view.run();
    assert!(view.state().review.is_none() && !view.state().busy);

    view.get_by_label("Review row 1").click();
    view.run();
    assert!(
        view.get_by_label("Keep waiting")
            .accesskit_node()
            .is_focused()
    );
    view.key_press(egui::Key::Escape);
    view.run();
    assert!(view.query_by_label("Keep waiting").is_none());
    assert!(!view.state().busy, "closing sends nothing");

    view.get_by_label("Review row 1").click();
    view.run();
    view.key_press(egui::Key::Tab);
    view.run();
    assert!(
        view.get_by_label("Return to queue")
            .accesskit_node()
            .is_focused()
    );
    view.key_press(egui::Key::Enter);
    view.step();
    view.step();
    assert!(view.state().sending);
    view.get_by_label("Returning the customer…");
    assert!(view.query_by_label("Return to queue").is_none());
    assert!(
        view.get_by_label("Review row 1")
            .accesskit_node()
            .is_disabled()
    );
}

#[tokio::test]
async fn the_decision_stays_in_reach_in_a_narrow_window() {
    for size in [egui::vec2(520., 420.), egui::vec2(1600., 900.)] {
        let (screen, _) = opened(Scenario::Populated).await;
        let mut view = sized(screen, size);
        view.run();
        let window = egui::Rect::from_min_size(egui::Pos2::ZERO, size);
        assert!(window.contains_rect(view.get_by_label("Review row 1").rect()));
        view.get_by_label("Review row 1").click();
        view.run();
        for label in ["Keep waiting", "Return to queue"] {
            assert!(
                window.contains_rect(view.get_by_label(label).rect()),
                "{label}"
            );
        }
    }
}

#[tokio::test]
async fn the_background_task_carries_a_request() {
    let origin = fixture::serve_test(Scenario::Populated, now()).await;
    let token = std::sync::Arc::new(zeroize::Zeroizing::new(fixture::TOKEN.to_owned()));
    let mut screen = Screen::default();
    let request = screen.dispatch(Action::Show).unwrap();
    let task = transport::spawn(Api::new(&origin).unwrap(), token, request, 7, || {});
    assert_eq!(task.session(), 7);
    for _ in 0..500 {
        if let Some(reply) = task.poll() {
            screen.complete(*reply.expect("an answer"));
            break;
        }
        // Yield so the loopback server on this runtime can answer.
        tokio::time::sleep(std::time::Duration::from_millis(10)).await;
    }
    assert_eq!(rows(&screen).len(), 3);
}

#[tokio::test]
async fn a_task_that_dies_frees_the_screen() {
    let mut screen = Screen::default();
    assert!(screen.dispatch(Action::Show).is_some());
    assert!(screen.abandon().is_none());
    assert_eq!(screen.problem, Some(Problem::Response));
    assert!(!screen.busy);

    let (mut screen, api) = opened(Scenario::Populated).await;
    assert!(screen.abandon().is_none(), "nothing was on its way");
    assert!(screen.problem.is_none() && screen.page.is_some());
    let id = rows(&screen)[0].review_id;
    screen.dispatch(Action::Review(id));
    assert!(screen.dispatch(Action::Confirm).is_some());
    let reload = screen.abandon();
    assert!(reload.is_some(), "the owner sees what happened");
    settle(&mut screen, &api, reload).await;
    assert_eq!(rows(&screen).len(), 3);
    assert!(
        screen
            .notice
            .as_ref()
            .unwrap()
            .text
            .starts_with("TaskBot did not confirm")
    );
}

#[test]
fn the_count_starts_again_with_the_next_full_month() {
    assert_eq!(counts_again_from(day("2027-05-01")), day("2027-06-01"));
    assert_eq!(counts_again_from(day("2027-12-31")), day("2028-01-01"));
}
