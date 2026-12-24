//! Standalone run history screen (parity P12, G02) against the synthetic fixture routes.
use std::time::Duration;

use chrono::Utc;
use eframe::egui;
use egui_kittest::{Harness, kittest::Queryable};

use crate::{
    client::Api,
    controller::{Clock, Completion, Controller, Intent, Payload, Poll},
    fixture::{
        self, Scenario,
        standalone_runs::{FAILED, FIRST, HOSTILE, UNREADABLE},
    },
    model::{Page, Problem},
    read::Data,
    shell,
    standalone_runs::{
        Action, DAYS, List, Loaded, PAGE_SIZE, Query as RunsQuery, Reply, Row, RunState, valid_name,
    },
    transport,
};

fn clock() -> Clock {
    Clock {
        elapsed: Duration::ZERO,
        utc: "2026-12-06T02:00:00Z"
            .parse::<chrono::DateTime<Utc>>()
            .unwrap(),
    }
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
    let poll = controller
        .advance(clock, true)
        .expect("a standalone read is due");
    finish(api, controller, clock, poll).await;
}

async fn open() -> (Api, Controller, Clock) {
    let clock = clock();
    let api = Api::new(&fixture::serve_test(Scenario::Populated, clock.utc).await).unwrap();
    let mut controller = Controller::default();
    controller.drafts.token.push_str(fixture::TOKEN);
    controller.dispatch(Intent::Unlock, &clock);
    controller.dispatch(Intent::Navigate(Page::Runs), &clock);
    read(&api, &mut controller, &clock).await; // the API runs
    probe_now(&api, &mut controller).await;
    controller.dispatch(Intent::StandaloneRuns(Action::Show), &clock);
    read(&api, &mut controller, &clock).await;
    (api, controller, clock)
}

fn names(controller: &Controller) -> Vec<String> {
    controller
        .model
        .standalone_runs
        .list
        .as_ref()
        .map(|list| {
            list.rows
                .iter()
                .map(|row| row.report_run_id.clone())
                .collect()
        })
        .unwrap_or_default()
}

fn harness(controller: Controller, clock: Clock) -> Harness<'static, Controller> {
    Harness::builder()
        .with_size(egui::vec2(1250., 2600.))
        .build_state(
            move |ctx, controller: &mut Controller| {
                for intent in shell::render(ctx, &controller.model, &mut controller.drafts, None) {
                    controller.dispatch(intent, &clock);
                }
            },
            controller,
        )
}

// --- Reading ---------------------------------------------------------------------------

#[tokio::test]
async fn standalone_running_detail_refreshes_while_visible() {
    let (api, mut controller, mut clock) = open().await;
    let name = controller
        .model
        .standalone_runs
        .list
        .as_ref()
        .unwrap()
        .rows
        .iter()
        .find(|row| row.status == RunState::Running)
        .unwrap()
        .report_run_id
        .clone();
    controller.dispatch(Intent::StandaloneRuns(Action::Open(name)), &clock);
    read(&api, &mut controller, &clock).await;
    assert_eq!(
        controller.wake_after(&clock),
        Some(std::time::Duration::from_secs(3))
    );
    clock.elapsed += std::time::Duration::from_secs(3);
    assert!(controller.advance(&clock, false).is_none());
    assert!(controller.advance(&clock, true).is_some());
}

#[tokio::test]
async fn the_first_read_lists_the_default_window_with_counts_only() {
    let (_, controller, _) = open().await;
    let state = &controller.model.standalone_runs;
    assert!(state.active && !state.loading && state.list_problem.is_none());
    assert_eq!((state.days, state.status, state.offset), (7, "", 0));
    let list = state.list.as_ref().unwrap();
    assert_eq!(
        (list.window_days, list.total, list.truncated),
        (7, 5, false)
    );
    assert_eq!(names(&controller)[0], FIRST);
    let first = &list.rows[0];
    assert_eq!(
        (first.completed, first.skipped, first.failed),
        (Some(3), Some(2), Some(2))
    );
    assert_eq!(first.status, RunState::Completed);
    let unreadable = list
        .rows
        .iter()
        .find(|row| row.report_run_id == UNREADABLE)
        .unwrap();
    assert_eq!(unreadable.status, RunState::Unreadable);
    assert_eq!(unreadable.completed, None);
}

#[tokio::test]
async fn window_filter_and_paging_each_send_a_new_read() {
    let (api, mut controller, clock) = open().await;
    controller.dispatch(Intent::StandaloneRuns(Action::Days(30)), &clock);
    assert_eq!(controller.model.standalone_runs.offset, 0);
    read(&api, &mut controller, &clock).await;
    let list = controller.model.standalone_runs.list.as_ref().unwrap();
    assert_eq!((list.total, list.rows.len()), (30, PAGE_SIZE));
    assert!(controller.model.standalone_runs.has_next());

    controller.dispatch(Intent::StandaloneRuns(Action::Next), &clock);
    read(&api, &mut controller, &clock).await;
    let state = &controller.model.standalone_runs;
    assert_eq!(
        (state.offset, state.list.as_ref().unwrap().rows.len()),
        (PAGE_SIZE, 5)
    );
    assert!(!state.has_next());

    controller.dispatch(Intent::StandaloneRuns(Action::Next), &clock);
    assert_eq!(
        controller.model.standalone_runs.offset, PAGE_SIZE,
        "no page past the end"
    );

    controller.dispatch(Intent::StandaloneRuns(Action::Previous), &clock);
    assert_eq!(controller.model.standalone_runs.offset, 0);

    controller.dispatch(Intent::StandaloneRuns(Action::Status("failed")), &clock);
    read(&api, &mut controller, &clock).await;
    assert_eq!(names(&controller), [FAILED]);
    assert_eq!(controller.model.standalone_runs.offset, 0);
}

#[tokio::test]
async fn a_full_scan_says_so() {
    let (api, mut controller, clock) = open().await;
    controller.dispatch(Intent::StandaloneRuns(Action::Days(92)), &clock);
    read(&api, &mut controller, &clock).await;
    let list = controller.model.standalone_runs.list.as_ref().unwrap();
    assert!(list.truncated);
    let mut harness = harness(controller, clock);
    harness.run();
    harness.get_by_label_contains("More than 1,000 run folders");
}

#[tokio::test]
async fn details_open_and_close_without_leaving_a_selection() {
    let (api, mut controller, clock) = open().await;
    controller.dispatch(Intent::StandaloneRuns(Action::Open(FIRST.into())), &clock);
    read(&api, &mut controller, &clock).await;
    let state = &controller.model.standalone_runs;
    let detail = state.detail.as_ref().expect("details were read");
    assert_eq!((detail.run_id.as_str(), detail.completed), (FIRST, 3));
    assert_eq!(detail.operators[0].operator_id, "operator_01");
    controller.dispatch(Intent::StandaloneRuns(Action::Back), &clock);
    let state = &controller.model.standalone_runs;
    assert!(state.selection.is_none() && state.detail.is_none());
}

#[tokio::test]
async fn an_unreadable_folder_shows_a_problem_not_a_blank_card() {
    let (api, mut controller, clock) = open().await;
    controller.dispatch(
        Intent::StandaloneRuns(Action::Open(UNREADABLE.into())),
        &clock,
    );
    read(&api, &mut controller, &clock).await;
    let state = &controller.model.standalone_runs;
    assert!(state.detail.is_none());
    assert_eq!(state.detail_problem, Some(Problem::Response));
    assert!(state.list.is_some(), "the list survives a failed detail");
}

#[tokio::test]
async fn hostile_labels_and_numbers_are_hidden_on_screen() {
    let (api, mut controller, clock) = open().await;
    controller.dispatch(Intent::StandaloneRuns(Action::Open(HOSTILE.into())), &clock);
    read(&api, &mut controller, &clock).await;
    let mut harness = harness(controller, clock);
    harness.run();
    assert!(
        harness
            .query_by_label_contains("alice@example.invalid")
            .is_none()
    );
    assert!(
        harness
            .query_by_label_contains("9999000000000001")
            .is_none()
    );
    harness.get_by_label_contains("Operator (label hidden)");
    assert!(
        harness
            .query_all_by_label_contains("Status unknown")
            .count()
            >= 1
    );
}

// --- Intents that must do nothing -------------------------------------------------------

#[tokio::test]
async fn intents_outside_their_screen_or_range_are_ignored() {
    let clock = clock();
    let mut controller = Controller::default();
    controller.dispatch(Intent::StandaloneRuns(Action::Show), &clock);
    assert!(!controller.model.standalone_runs.active, "locked");

    let (_, mut controller, clock) = open().await;
    let before = controller.model.standalone_runs.query();
    for action in [
        Action::Days(0),
        Action::Days(93),
        Action::Days(8),
        Action::Status("bogus"),
        Action::Open("../../x".into()),
        Action::Open("20200101_000000_aaaa".into()),
        Action::Previous,
        Action::Back,
    ] {
        controller.dispatch(Intent::StandaloneRuns(action), &clock);
        assert_eq!(controller.model.standalone_runs.query(), before);
    }
    controller.dispatch(Intent::Navigate(Page::Settings), &clock);
    controller.dispatch(Intent::StandaloneRuns(Action::Days(30)), &clock);
    assert_eq!(controller.model.standalone_runs.days, 7);
    assert!(
        !controller.model.standalone_runs.active,
        "navigation resets the tab"
    );
}

#[tokio::test]
async fn hide_returns_to_the_api_runs() {
    let (api, mut controller, clock) = open().await;
    controller.dispatch(Intent::StandaloneRuns(Action::Hide), &clock);
    assert!(!controller.model.standalone_runs.active);
    assert!(controller.model.standalone_runs.list.is_none());
    read(&api, &mut controller, &clock).await;
    assert!(matches!(controller.model.read, Some(Data::Runs(_))));
}

#[test]
fn the_window_choices_match_the_api_range() {
    assert!(DAYS.iter().all(|days| (1..=92).contains(days)));
    assert!(DAYS.contains(&7) && DAYS.contains(&92));
}

// --- Replies that must not be kept -----------------------------------------------------

fn empty_list(days: u32) -> List {
    List {
        window_days: days,
        folders_examined: 0,
        truncated: false,
        total: 0,
        rows: vec![],
    }
}

fn reply(query: RunsQuery) -> Reply {
    Reply::Loaded(Box::new(Loaded {
        list: empty_list(query.days),
        query,
        detail: None,
    }))
}

#[tokio::test]
async fn a_reply_for_an_older_query_is_dropped() {
    let (_, mut controller, _) = open().await;
    let later = clock_at(40);
    let kept = names(&controller);
    let poll = controller
        .advance(&later, true)
        .expect("the list is due again");
    let stale = RunsQuery {
        days: 30,
        status: "",
        offset: 0,
        selection: None,
    };
    controller.complete(
        Completion {
            session: poll.session,
            generation: poll.generation,
            day: poll.day,
            result: Ok(Payload::Read(Box::new(Data::StandaloneRuns(Box::new(
                reply(stale),
            ))))),
        },
        &later,
    );
    assert_eq!(names(&controller), kept);
    assert_eq!(
        controller
            .model
            .standalone_runs
            .list
            .as_ref()
            .unwrap()
            .window_days,
        7
    );
}

#[tokio::test]
async fn a_failed_read_keeps_the_last_list_and_says_so() {
    let (_, mut controller, clock) = open().await;
    let kept = names(&controller);
    let later = clock_at(40);
    let poll = controller
        .advance(&later, true)
        .expect("the list is due again");
    controller.complete(
        Completion {
            session: poll.session,
            generation: poll.generation,
            day: poll.day,
            result: Err(Problem::DatabaseUnavailable),
        },
        &later,
    );
    let state = &controller.model.standalone_runs;
    assert_eq!(state.list_problem, Some(Problem::DatabaseUnavailable));
    assert_eq!(names(&controller), kept);
    let mut harness = harness(controller, clock);
    harness.run();
    harness.get_by_label_contains("Showing the last list that was read.");
}

fn clock_at(seconds: u64) -> Clock {
    Clock {
        elapsed: Duration::from_secs(seconds),
        ..clock()
    }
}

#[test]
fn folder_names_are_checked_before_use() {
    assert!(valid_name("20261206_090000_beef"));
    for bad in [
        "",
        "../x",
        "20261206_090000_BEEF",
        "20261206_090000_beef/",
        "20261206_090000_bee",
        "2026120_6090000_beef",
        "20261206-090000-beef",
        "20261206_090000_beeg",
    ] {
        assert!(!valid_name(bad), "{bad}");
    }
}

fn row(name: &str) -> Row {
    Row {
        report_run_id: name.into(),
        started_at: None,
        ended_at: None,
        status: RunState::Completed,
        finished: true,
        operators: vec![],
        completed: Some(1),
        skipped: Some(0),
        failed: Some(0),
    }
}

#[test]
fn replies_that_do_not_fit_the_request_are_rejected() {
    use crate::standalone_runs::transport::check_list;
    let query = RunsQuery {
        days: 7,
        status: "",
        offset: 0,
        selection: None,
    };
    let ok = || List {
        rows: vec![row(FIRST)],
        total: 1,
        folders_examined: 1,
        ..empty_list(7)
    };
    assert!(check_list(&ok(), &query).is_ok());
    let cases = [
        List {
            window_days: 30,
            ..ok()
        },
        List {
            rows: vec![row("../escape")],
            ..ok()
        },
        List { total: 0, ..ok() },
        List {
            folders_examined: 1001,
            ..ok()
        },
        List {
            total: 2,
            folders_examined: 1,
            ..ok()
        },
        List {
            rows: (0..PAGE_SIZE + 1).map(|_| row(FIRST)).collect(),
            total: 99,
            folders_examined: 99,
            ..ok()
        },
    ];
    for list in cases {
        assert!(check_list(&list, &query).is_err());
    }
}

// --- View ------------------------------------------------------------------------------

#[tokio::test]
async fn the_screen_labels_every_row_with_a_status_and_a_details_button() {
    let (_, controller, clock) = open().await;
    let mut harness = harness(controller, clock);
    harness.run();
    harness.get_by_label("Started outside the API");
    harness.get_by_label("API runs");
    harness.get_by_label_contains(&format!("Run folder {FIRST}"));
    harness.get_by_label_contains("Completed 3 · Skipped 2 · Failed 2");
    harness.get_by_label_contains("Counts unavailable");
}

#[tokio::test]
async fn clicking_the_tab_and_a_details_button_dispatches_the_intents() {
    let (_, controller, clock) = open().await;
    let mut harness = harness(controller, clock);
    harness.run();
    harness
        .get_by_label(&format!("Details for {FIRST}"))
        .click();
    harness.run();
    assert_eq!(
        harness.state().model.standalone_runs.selection.as_deref(),
        Some(FIRST)
    );
    harness.get_by_label("Close details").click();
    harness.run();
    assert!(harness.state().model.standalone_runs.selection.is_none());
    harness.get_by_label("API runs").click();
    harness.run();
    assert!(!harness.state().model.standalone_runs.active);
    harness.get_by_label("Started outside the API").click();
    harness.run();
    assert!(harness.state().model.standalone_runs.active);
}

#[tokio::test]
async fn the_screen_offers_no_write_or_reveal() {
    let (_, controller, clock) = open().await;
    let mut harness = harness(controller, clock);
    harness.run();
    for word in [
        "Delete",
        "Reveal",
        "Show number",
        "Cancel",
        "Retry",
        "Open report",
    ] {
        assert!(harness.query_by_label_contains(word).is_none(), "{word}");
    }
    harness.get_by_label_contains("never deletes these report folders");
}

// --- Switch off ------------------------------------------------------------------------

/// The route check as the app runs it: one request outside the poll, then the answer.
async fn probe_now(api: &Api, controller: &mut Controller) {
    if let Some((session, token)) = controller.standalone_runs_probe_wanted() {
        let answer = crate::standalone_runs::transport::probe(api, token.as_str())
            .await
            .ok();
        controller.standalone_runs_probe_done(session, answer);
    }
}

async fn open_off() -> (
    Controller,
    Clock,
    Api,
    std::sync::Arc<std::sync::atomic::AtomicUsize>,
) {
    let clock = clock();
    let (address, counter) = fixture::standalone_runs::serve_off().await;
    let api = Api::new(&address).unwrap();
    let mut controller = Controller::default();
    controller.drafts.token.push_str(fixture::TOKEN);
    controller.dispatch(Intent::Unlock, &clock);
    controller.dispatch(Intent::Navigate(Page::Runs), &clock);
    (controller, clock, api, counter)
}

#[tokio::test]
async fn the_tab_is_hidden_until_the_backend_has_the_route() {
    let clock = clock();
    let api = Api::new(&fixture::serve_test(Scenario::Populated, clock.utc).await).unwrap();
    let mut controller = Controller::default();
    controller.drafts.token.push_str(fixture::TOKEN);
    controller.dispatch(Intent::Unlock, &clock);
    controller.dispatch(Intent::Navigate(Page::Runs), &clock);
    assert!(!controller.model.standalone_runs.tab_visible());
    probe_now(&api, &mut controller).await;
    assert_eq!(controller.model.standalone_runs.available, Some(true));
    let mut shown = harness(controller, clock_at(0));
    shown.run();
    shown.get_by_label("Started outside the API");
}

#[tokio::test]
async fn the_check_does_not_change_the_runs_poll() {
    let (mut controller, clock, _api, _) = open_off().await;
    let first = controller
        .advance(&clock, true)
        .expect("the Runs read is due at once");
    assert!(matches!(first.query, crate::read::Query::Runs { .. }));
}

#[tokio::test]
async fn with_the_route_off_there_is_no_tab_and_it_asks_only_once() {
    let (mut controller, clock, api, asked) = open_off().await;
    probe_now(&api, &mut controller).await;
    assert_eq!(controller.model.standalone_runs.available, Some(false));
    assert!(controller.standalone_runs_probe_wanted().is_none());
    for step in 0..4u64 {
        let later = clock_at(40 * (step + 1));
        let poll = controller
            .advance(&later, true)
            .expect("the API runs poll goes on");
        assert!(!matches!(poll.query, crate::read::Query::StandaloneRuns(_)));
        finish(&api, &mut controller, &later, poll).await;
    }
    controller.dispatch(Intent::StandaloneRuns(Action::Show), &clock);
    assert!(!controller.model.standalone_runs.active);
    assert_eq!(asked.load(std::sync::atomic::Ordering::SeqCst), 1);
    let mut harness = harness(controller, clock);
    harness.run();
    assert!(harness.query_by_label("Started outside the API").is_none());
    assert!(harness.query_by_label("API runs").is_none());
}

#[tokio::test]
async fn leaving_and_returning_does_not_ask_again() {
    let (mut controller, clock, api, asked) = open_off().await;
    probe_now(&api, &mut controller).await;
    controller.dispatch(Intent::Navigate(Page::Settings), &clock);
    controller.dispatch(Intent::Navigate(Page::Runs), &clock);
    assert!(controller.standalone_runs_probe_wanted().is_none());
    assert_eq!(asked.load(std::sync::atomic::Ordering::SeqCst), 1);
}

#[tokio::test]
async fn a_new_unlock_asks_again_and_an_old_answer_is_ignored() {
    let (mut controller, clock, api, _) = open_off().await;
    let (old, _) = controller
        .standalone_runs_probe_wanted()
        .expect("the first ask");
    controller.dispatch(Intent::Lock, &clock);
    controller.drafts.token.push_str(fixture::TOKEN);
    controller.dispatch(Intent::Unlock, &clock);
    controller.dispatch(Intent::Navigate(Page::Runs), &clock);
    controller.standalone_runs_probe_done(old, Some(true));
    assert_eq!(controller.model.standalone_runs.available, None);
    probe_now(&api, &mut controller).await;
    assert_eq!(controller.model.standalone_runs.available, Some(false));
}

#[tokio::test]
async fn a_route_that_goes_off_while_open_closes_the_tab_and_stops_polling() {
    let (_, mut controller, clock) = open().await;
    let later = clock_at(40);
    let poll = controller
        .advance(&later, true)
        .expect("the list is due again");
    controller.complete(
        Completion {
            session: poll.session,
            generation: poll.generation,
            day: poll.day,
            result: Err(Problem::NotFound),
        },
        &later,
    );
    let state = &controller.model.standalone_runs;
    assert!(!state.active && state.list.is_none());
    assert_eq!(state.available, Some(false));
    assert!(
        controller
            .model
            .local_notice
            .is_some_and(|text| text.contains("TASKBOT_API_STANDALONE_RUNS"))
    );
    let next = controller.advance(&clock_at(100), true);
    assert!(next.is_none_or(|poll| !matches!(poll.query, crate::read::Query::StandaloneRuns(_))));
    let _ = clock;
}

#[tokio::test]
async fn a_failed_check_is_not_repeated_and_does_not_mean_off() {
    let (mut controller, clock, _api, _) = open_off().await;
    let (session, _) = controller
        .standalone_runs_probe_wanted()
        .expect("the first ask");
    controller.standalone_runs_probe_done(session, None);
    let state = &controller.model.standalone_runs;
    assert_eq!((state.available, state.probed), (None, true));
    assert!(controller.standalone_runs_probe_wanted().is_none());
    assert!(!controller.model.standalone_runs.tab_visible());
    // The next unlock asks again.
    controller.dispatch(Intent::Lock, &clock);
    controller.drafts.token.push_str(fixture::TOKEN);
    controller.dispatch(Intent::Unlock, &clock);
    controller.dispatch(Intent::Navigate(Page::Runs), &clock);
    assert!(controller.standalone_runs_probe_wanted().is_some());
}

#[tokio::test]
async fn the_check_reports_a_404_as_off_and_other_failures_as_failures() {
    let (_, _, api, _) = open_off().await;
    assert_eq!(
        crate::standalone_runs::transport::probe(&api, fixture::TOKEN).await,
        Ok(false)
    );
    let dead = Api::new("http://localhost:9").unwrap();
    assert!(
        crate::standalone_runs::transport::probe(&dead, fixture::TOKEN)
            .await
            .is_err()
    );
}

#[tokio::test]
async fn the_state_and_counts_of_a_run_are_in_view_at_the_default_size() {
    let (_, controller, clock) = open().await;
    let size = egui::vec2(1100., 760.);
    let mut h = harness(controller, clock);
    h.set_size(size);
    h.run();
    let details = format!("Details for {FIRST}");
    for name in [&details, "Completed 3 · Skipped 2 · Failed 2"] {
        let cell = h.get_by_label(name).rect();
        assert!(cell.right() < size.x - 20., "{name}: {cell:?}");
    }
    // The page has one title, and the filters stand above the list they change.
    h.get_by_label("Run queue");
    let filter = h.get_by_role_and_label(egui::accesskit::Role::ComboBox, "Window");
    assert!(filter.rect().bottom() < h.get_by_label(&details).rect().top());
}
