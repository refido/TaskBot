//! Behaviour added by the GUI usability plan: numbers stay hidden after the window was
//! hidden, filter controls send nothing, and the review before a live run stays safe to leave.
use std::time::Duration;

use chrono::Utc;
use eframe::egui;
use egui_kittest::{
    Harness,
    kittest::{By, NodeT, Queryable},
};

use crate::{
    client::Api,
    controller::{Clock, Completion, Controller, Intent, Poll},
    customer, dedupe,
    fixture::{self, DedupeScenario, Scenario},
    model::{Counts, Page, Problem, RunStatus},
    run_queue,
    search::{self, Area, Filter},
    shell, transport, write_transport,
};

pub(crate) fn at(seconds: u64) -> Clock {
    Clock {
        elapsed: Duration::from_secs(seconds),
        utc: Utc::now(),
    }
}

pub(crate) async fn open(scenario: Scenario, page: Page) -> (Api, Controller) {
    let api = Api::new(&fixture::serve_test(scenario, Utc::now()).await).unwrap();
    let mut controller = Controller::default();
    controller.drafts.token.push_str(fixture::TOKEN);
    controller.dispatch(Intent::Unlock, &at(0));
    controller.dispatch(Intent::Navigate(page), &at(0));
    if let Some(poll) = controller.advance(&at(0), true) {
        answer(&api, &mut controller, poll, 0).await;
    }
    (api, controller)
}

pub(crate) async fn answer(api: &Api, controller: &mut Controller, poll: Poll, seconds: u64) {
    let result = transport::request(api, &poll).await;
    controller.complete(
        Completion {
            session: poll.session,
            generation: poll.generation,
            day: poll.day,
            result,
        },
        &at(seconds),
    );
}

pub(crate) async fn read(api: &Api, controller: &mut Controller, seconds: u64) {
    let poll = controller.advance(&at(seconds), true).unwrap();
    answer(api, controller, poll, seconds).await;
}

pub(crate) fn window(controller: Controller, size: (f32, f32)) -> Harness<'static, Controller> {
    Harness::builder()
        .with_size(egui::vec2(size.0, size.1))
        .build_state(
            |ctx, controller: &mut Controller| {
                for intent in shell::render(ctx, &controller.model, &mut controller.drafts, None) {
                    controller.dispatch(intent, &at(0));
                }
            },
            controller,
        )
}

/// Sixteen digits anywhere in the accessibility tree, as a label or a value.
pub(crate) fn exposed(h: &Harness<'_, Controller>) -> bool {
    let full = |text: Option<String>| {
        text.is_some_and(|text| {
            text.split(|c: char| !c.is_ascii_digit())
                .any(|run| run.len() == 16)
        })
    };
    h.query_all(By::new().predicate(move |node| full(node.label()) || full(node.value())))
        .next()
        .is_some()
}

#[tokio::test]
async fn hiding_the_window_ends_reveal_on_queue_and_daily_pages() {
    for page in [Page::QueuePreview, Page::DailyList] {
        let (_, mut controller) = open(Scenario::CustomerRaw, page).await;
        let reveal = Intent::Customers(customer::Action::Reveal(true));
        controller.dispatch(reveal, &at(0));
        let mut h = window(controller, (1400., 900.));
        h.run();
        assert!(exposed(&h), "the reveal itself must work");
        assert!(h.state_mut().advance(&at(1), false).is_none());
        h.run();
        assert!(!h.state().model.customers.reveal);
        assert!(!exposed(&h));
    }
}

#[tokio::test]
async fn a_search_reveal_answered_after_hiding_grants_nothing() {
    let (api, mut controller) = open(Scenario::CustomerRaw, Page::CustomerSearch).await;
    controller.dispatch(Intent::Search(search::Action::Search), &at(0));
    read(&api, &mut controller, 0).await;
    controller.dispatch(Intent::Search(search::Action::Reveal(true)), &at(1));
    let late = controller.advance(&at(1), true).unwrap();
    controller.advance(&at(2), false);
    controller.advance(&at(3), true);
    answer(&api, &mut controller, late, 3).await;
    let state = &controller.model.search;
    assert!(!state.reveal && state.reveal_until.is_none());
    assert!(!state.busy, "the page must stay usable");
    // A new request after the window came back works as before.
    controller.dispatch(Intent::Search(search::Action::Reveal(true)), &at(4));
    read(&api, &mut controller, 4).await;
    assert!(controller.model.search.reveal);
}

#[tokio::test]
async fn a_dedupe_reveal_answered_after_hiding_grants_nothing() {
    let scenario = Scenario::Deduplication(DedupeScenario::Reveal);
    let (api, mut controller) = open(scenario, Page::Deduplication).await;
    controller.dispatch(Intent::Dedupe(dedupe::Action::Load), &at(0));
    read(&api, &mut controller, 0).await;
    controller.dispatch(Intent::Dedupe(dedupe::Action::Reveal(true)), &at(1));
    let late = controller.advance(&at(1), true).unwrap();
    controller.advance(&at(2), false);
    controller.advance(&at(3), true);
    answer(&api, &mut controller, late, 3).await;
    assert!(controller.model.dedupe.reveal_until.is_none());
    assert!(!controller.model.dedupe.busy);
    controller.dispatch(Intent::Dedupe(dedupe::Action::Reveal(true)), &at(4));
    read(&api, &mut controller, 4).await;
    assert!(controller.model.dedupe.reveal_until.is_some());
}

#[tokio::test]
async fn filter_chips_and_reset_change_only_the_form() {
    let (_, mut controller) = open(Scenario::CustomerRaw, Page::CustomerSearch).await;
    let draft = &mut controller.drafts.search;
    draft.area = Area::CHOICES[1].0;
    draft.quota_min = "2".into();
    draft.updated_from = "2026-12-05".into();
    draft.updated_to = "2026-12-01".into();
    controller.drafts.search_paste = Some("9999000000000001".to_owned().into());
    controller.dispatch(Intent::Search(search::Action::Paste), &at(0));
    let chips = controller.drafts.search.active();
    assert_eq!(chips.len(), 5);
    assert!(
        chips
            .iter()
            .any(|(filter, text)| *filter == Filter::Numbers && text == "1 pasted number")
    );
    let mut h = window(controller, (1100., 1460.));
    h.run();
    assert!(!exposed(&h));
    h.get_by_label("Updated from is later than Updated to. No customer can match.");
    h.get_by_label("Remove filter Quota from 2").click();
    h.run();
    assert!(h.state().drafts.search.quota_min.is_empty());
    assert_eq!(h.state().drafts.search.active().len(), 4);
    h.get_by_label("Reset all filters").click();
    h.run();
    h.get_by_label("No active filters");
    let controller = h.state_mut();
    assert!(controller.drafts.search.active().is_empty());
    assert!(controller.drafts.search.numbers.values().next().is_none());
    assert!(
        controller.advance(&at(0), true).is_none(),
        "nothing is sent"
    );
}

async fn review(size: (f32, f32)) -> Harness<'static, Controller> {
    let (api, mut controller) = open(Scenario::RunQueue, Page::Runs).await;
    for action in [run_queue::Action::Open, run_queue::Action::Review] {
        controller.dispatch(Intent::RunQueue(action), &at(0));
        let job = controller.take_write().unwrap();
        let done = write_transport::perform(&api, job).await;
        controller.complete_write(done, &at(0));
    }
    let review = controller.model.run_queue.review.as_mut().unwrap();
    review.preview.shop = format!("http://127.0.0.1/{}", "long-path/".repeat(40));
    let mut h = window(controller, size);
    h.run();
    h
}

#[tokio::test]
async fn the_review_starts_on_dismiss_and_no_way_out_sends_a_run() {
    for (key, sends) in [
        (egui::Key::Escape, false),
        (egui::Key::Enter, false),
        (egui::Key::Tab, true),
    ] {
        let mut h = review((1100., 760.)).await;
        assert!(h.get_by_label("Dismiss").is_focused());
        h.key_press(key);
        h.run();
        if sends {
            // One Tab reaches the live button. Pressing twice still prepares one request.
            assert!(h.get_by_label("Start live run").is_focused());
            h.key_press(egui::Key::Enter);
            h.key_press(egui::Key::Enter);
            // The progress spinner keeps repainting, so `run` would never settle.
            h.run_steps(3);
            assert!(h.state_mut().take_write().is_some());
        } else {
            assert!(h.state().model.run_queue.review.is_none());
        }
        assert!(h.state_mut().take_write().is_none());
    }
}

#[tokio::test]
async fn the_review_keeps_both_choices_on_screen_in_a_short_window() {
    for size in [(1100., 760.), (420., 420.), (700., 360.)] {
        let h = review(size).await;
        let screen = egui::Rect::from_min_size(egui::Pos2::ZERO, size.into());
        for label in [
            "This can make real sales at the configured shop.",
            "Dismiss",
            "Start live run",
        ] {
            let rect = h.get_by_label(label).rect();
            assert!(screen.contains_rect(rect), "{label} at {size:?}: {rect:?}");
        }
    }
}

#[tokio::test]
async fn the_draft_summary_follows_the_form_without_customer_numbers() {
    let (api, mut controller) = open(Scenario::RunQueue, Page::Runs).await;
    controller.dispatch(Intent::RunQueue(run_queue::Action::Open), &at(0));
    let job = controller.take_write().unwrap();
    let done = write_transport::perform(&api, job).await;
    controller.complete_write(done, &at(0));
    let mut setup = controller.model.run_queue.setup.take().unwrap();
    let draft = &mut controller.drafts.queue;
    let value = |setup: &run_queue::Setup, draft: &run_queue::Draft, name: &str| {
        setup
            .summary(draft)
            .into_iter()
            .find_map(|(label, value)| (label == name).then_some(value))
    };
    assert_eq!(
        value(&setup, draft, "Operators").as_deref(),
        Some("7 selected")
    );
    draft.cap = "0".into();
    assert!(
        value(&setup, draft, "Item cap")
            .unwrap()
            .contains("Not valid")
    );
    draft.cap = "25".into();
    assert_eq!(
        value(&setup, draft, "Item cap").as_deref(),
        Some("25 per run")
    );
    setup.settings.database_queue_enabled = false;
    let operator = draft.selected.first().unwrap().clone();
    draft
        .numbers
        .insert(operator, "9999000000000001".to_owned().into());
    assert_eq!(
        value(&setup, draft, "Inline lists").as_deref(),
        Some("1 operator")
    );
    assert!(
        setup
            .summary(draft)
            .iter()
            .all(|(_, value)| !value.contains("9999"))
    );
    draft.single = true;
    draft.batch_source = true;
    draft.batches.clear();
    assert_eq!(
        value(&setup, draft, "Batch").as_deref(),
        Some("None selected")
    );
}

#[tokio::test]
async fn the_dashboard_puts_attention_first_and_never_turns_unknown_into_zero() {
    let (_, mut controller) = open(Scenario::Populated, Page::Dashboard).await;
    let rows = &mut controller.model.snapshot.as_mut().unwrap().operators;
    let mut running = rows.iter_mut().filter_map(|row| row.latest.as_mut());
    let first = running
        .find(|run| matches!(run.status, RunStatus::Running))
        .unwrap();
    first.progress = Some(Counts {
        completed: 3,
        skipped: 1,
        failed: 0,
    });
    rows[0].latest.as_mut().unwrap().status = RunStatus::NeedsReview;
    let id = rows[0].id.clone();
    let mut h = window(controller, (1400., 2400.));
    h.run();
    let top = |label: &str| h.get_by_label(label).rect().top();
    assert!(top("Needs attention (2)") < top("Active now (4)"));
    assert!(top("Active now (4)") < top("Service health"));
    h.get_by_label("So far 3 completed, 1 skipped, 0 failed");
    h.get_by_label("Progress unknown. No outcome could be read yet.");
    h.get_by_label("Based on each operator's latest run. Open Runs for older ones.");
    h.get_by_label(&format!("Review {id}")).click();
    h.run();
    assert!(h.state().model.page == Page::Runs && h.state().model.browse.run.is_some());
}

#[tokio::test]
async fn run_progress_fails_only_on_a_rejected_token() {
    let api = Api::new(&fixture::serve_test(Scenario::ReadOnly, Utc::now()).await).unwrap();
    let runs = api
        .runs(fixture::TOKEN, None, 100)
        .await
        .ok()
        .expect("fixture runs");
    let mut counted = 0;
    let mut unknown = 0;
    for run in &runs {
        match transport::progress(&api, fixture::TOKEN, run).await {
            Ok(Some(counts)) => {
                assert_eq!(counts.completed, 8);
                counted += 1;
            }
            Ok(None) => unknown += 1,
            Err(_) => panic!("missing totals must not fail the Dashboard"),
        }
    }
    assert!(counted > 0 && unknown > 0);
    let wrong = transport::progress(&api, "wrong", &runs[0]).await;
    assert!(matches!(wrong, Err(Problem::Unauthorized)));
}

#[tokio::test]
async fn disabled_run_controls_name_the_reason() {
    let (_, mut controller) = open(Scenario::RunQueue, Page::Runs).await;
    assert!(controller.model.run_block().is_none());
    controller.model.problem = Some(Problem::Unreachable);
    let mut h = window(controller, (1100., 760.));
    h.run();
    assert!(h.get_by_label("Start a run").accesskit_node().is_disabled());
    let reason = "The last check failed. Changes are possible again after a successful refresh.";
    h.get_by_label(reason);
    h.state_mut().model.run_queue.reconcile = true;
    assert!(h.state().model.run_block().unwrap().contains("Runs first"));
}
