use std::time::Duration;

use chrono::{DateTime, Utc};
use eframe::egui;
use egui_kittest::{
    Harness,
    kittest::{NodeT, Queryable},
};
use uuid::Uuid;

use super::{
    Access, Action, Counts, Kind, Provenance, Request, Review, Screen, Status, Tables, Target,
    reason, transport, view,
};
use crate::{
    client::Api,
    controller::{BrowseIntent, Clock, Controller, Intent},
    fixture::{self, MaintenanceEdge, Scenario, run_id},
    model::Page,
};

fn now() -> DateTime<Utc> {
    "2026-12-23T03:00:00Z".parse().unwrap()
}

/// A finished run of the fixture.
fn run() -> Uuid {
    run_id(0)
}

async fn api(scenario: Scenario) -> Api {
    Api::new(&fixture::serve_test(scenario, now()).await).unwrap()
}

async fn settle(screen: &mut Screen, api: &Api, request: Option<Request>) {
    if let Some(request) = request {
        screen.complete(transport::execute(api, fixture::TOKEN, request).await);
    }
}

async fn act(screen: &mut Screen, api: &Api, action: Action) {
    let request = screen.dispatch(action);
    settle(screen, api, request).await;
}

/// Let the automatic reads run for some seconds, like a visible window does.
async fn wait(screen: &mut Screen, api: &Api, seconds: std::ops::Range<u64>) {
    for second in seconds {
        let request = screen.tick(Duration::from_secs(second));
        settle(screen, api, request).await;
    }
}

async fn opened(scenario: Scenario) -> (Screen, Api) {
    let api = api(scenario).await;
    let mut screen = Screen::default();
    wait(&mut screen, &api, 0..1).await;
    (screen, api)
}

async fn asked(scenario: Scenario, target: Target) -> (Screen, Api) {
    let (mut screen, api) = opened(scenario).await;
    act(&mut screen, &api, Action::Review(target)).await;
    act(&mut screen, &api, Action::Confirm).await;
    (screen, api)
}

async fn submits(api: &Api) -> Vec<(String, String)> {
    api.get(fixture::TOKEN, &["__maintenance_submits"], &[])
        .await
        .unwrap_or_else(|_| panic!("the fixture lists its requests"))
}

fn status(screen: &Screen) -> Option<Status> {
    screen.job.as_ref().map(|job| job.status)
}

fn notice(screen: &Screen) -> &str {
    screen.notice.as_ref().map_or("", |notice| &notice.text)
}

#[tokio::test]
async fn tables_are_created_after_a_review() {
    let (mut screen, api) = opened(Scenario::Populated).await;
    assert_eq!(screen.access, Access::Ready);
    act(&mut screen, &api, Action::Confirm).await;
    assert!(submits(&api).await.is_empty(), "no review, no request");
    act(&mut screen, &api, Action::Review(Target::Tables)).await;
    assert_eq!(screen.review, Some(Review::Tables));
    act(&mut screen, &api, Action::Close).await;
    act(&mut screen, &api, Action::Confirm).await;
    assert!(submits(&api).await.is_empty(), "the review was closed");
    act(&mut screen, &api, Action::Review(Target::Tables)).await;
    act(&mut screen, &api, Action::Confirm).await;
    assert_eq!(status(&screen), Some(Status::Queued));
    // The first read is three seconds later, and the reading stops with the end of the job.
    wait(&mut screen, &api, 1..3).await;
    assert_eq!(status(&screen), Some(Status::Queued));
    wait(&mut screen, &api, 3..30).await;
    let job = screen.job.as_ref().unwrap();
    let tables = Tables {
        created: 1,
        existing: 1,
    };
    assert_eq!(
        (job.status, &job.tables),
        (Status::Succeeded, &Some(tables))
    );
    assert!(screen.wake(Duration::from_secs(30)).is_none());
    assert_eq!(submits(&api).await.len(), 1);
}

#[tokio::test]
async fn a_report_shows_where_it_comes_from_before_it_is_sent() {
    let (mut screen, api) = opened(Scenario::Populated).await;
    act(&mut screen, &api, Action::Review(Target::Report(run()))).await;
    let Some(Review::Report(from)) = &screen.review else {
        panic!("no review: {}", notice(&screen));
    };
    assert_eq!(from.run, run());
    assert_eq!(
        (from.operator.as_str(), from.table.as_str()),
        ("operator_01", "OPERATOR_1")
    );
    assert!(!from.report.is_empty());
    assert!(submits(&api).await.is_empty());
    // A review does not wait on a page that the owner left.
    screen.leave();
    act(&mut screen, &api, Action::Confirm).await;
    assert!(submits(&api).await.is_empty());
    act(&mut screen, &api, Action::Review(Target::Report(run()))).await;
    act(&mut screen, &api, Action::Confirm).await;
    wait(&mut screen, &api, 1..20).await;
    let counts = Counts {
        rows: 100,
        updated: 6,
        sales_added: 2,
        unchanged: 91,
        held: 1,
    };
    assert_eq!(screen.job.as_ref().unwrap().report, Some(counts));
    assert_eq!(submits(&api).await[0].0, run().to_string());
}

#[tokio::test]
async fn a_run_without_a_report_has_nothing_to_review() {
    let (mut screen, api) = opened(Scenario::Populated).await;
    // Index 2 is queued in the fixture.
    act(&mut screen, &api, Action::Review(Target::Report(run_id(2)))).await;
    assert!(screen.review.is_none());
    assert_eq!(notice(&screen), reason("run_has_no_report"));
    act(
        &mut screen,
        &api,
        Action::Review(Target::Report(Uuid::max())),
    )
    .await;
    assert!(screen.review.is_none() && screen.access == Access::Ready);
    assert!(notice(&screen).contains("Resource unavailable"));
}

#[tokio::test]
async fn a_masked_report_is_refused_without_advice_to_unmask() {
    let edge = MaintenanceEdge::Rejected("report_masked");
    let (screen, _) = asked(Scenario::Maintenance(edge), Target::Report(run())).await;
    assert!(screen.sent.is_none() && screen.job.is_none());
    let text = notice(&screen);
    assert!(text.starts_with("Nothing was changed.") && text.contains("masked"));
    for word in ["turn off", "disable", "Settings", "mask_nik"] {
        assert!(!text.contains(word), "{text}");
    }
}

#[tokio::test]
async fn a_lost_answer_is_checked_with_the_same_key() {
    let lost = Scenario::Maintenance(MaintenanceEdge::LostReply);
    for target in [Target::Tables, Target::Report(run())] {
        let (mut screen, api) = asked(lost, target).await;
        let (sent, key) = screen.sent.unwrap();
        assert_eq!(sent, target);
        assert!(notice(&screen).contains("did not confirm"));
        // Leaving the page keeps the open question, and nothing else can start.
        screen.leave();
        act(&mut screen, &api, Action::Review(Target::Tables)).await;
        assert!(screen.review.is_none());
        act(&mut screen, &api, Action::Check).await;
        assert!(screen.sent.is_none());
        assert_eq!(status(&screen), Some(Status::Queued));
        let keys: Vec<_> = submits(&api).await.into_iter().map(|row| row.1).collect();
        assert_eq!(keys, [key.to_string(), key.to_string()]);
    }
}

/// The API's switch can go off while the worker still does what was asked before.
#[tokio::test]
async fn a_switch_that_goes_off_does_not_answer_an_open_question() {
    let off = api(Scenario::Maintenance(MaintenanceEdge::Off)).await;
    for target in [Target::Tables, Target::Report(run())] {
        let lost = Scenario::Maintenance(MaintenanceEdge::LostReply);
        let (mut screen, on) = asked(lost, target).await;
        let sent = screen.sent;
        act(&mut screen, &off, Action::Check).await;
        assert_eq!(screen.access, Access::Off);
        assert_eq!(screen.sent, sent, "the key stays");
        assert!(notice(&screen).starts_with("TaskBot cannot tell"));
        let view = harness(screen, WIDE);
        view.get_by_label_contains("TaskBot cannot tell");
        view.get_by_label("Check what happened");

        let (mut screen, _) = asked(lost, target).await;
        act(&mut screen, &off, Action::Check).await;
        screen.sent = sent;
        act(&mut screen, &on, Action::Check).await;
        assert_eq!(screen.access, Access::Ready);
        assert_eq!(submits(&on).await.len(), 2);

        // The same for a job that is known to be queued.
        act(&mut screen, &off, Action::Refresh).await;
        assert!(notice(&screen).starts_with("TaskBot cannot tell"));
        assert_eq!(screen.open(), Some(target));
        let view = harness(screen, WIDE);
        view.get_by_label("Request queued");
    }
    // A first request that finds the switch off was never accepted.
    let (mut screen, _) = opened(Scenario::Populated).await;
    act(&mut screen, &off, Action::Review(Target::Tables)).await;
    act(&mut screen, &off, Action::Confirm).await;
    assert!(notice(&screen).starts_with("Nothing was changed"));
    assert!(screen.sent.is_none());
}

#[tokio::test]
async fn a_background_thread_that_ends_leaves_the_question_open() {
    let (mut screen, api) = opened(Scenario::Populated).await;
    act(&mut screen, &api, Action::Review(Target::Tables)).await;
    assert!(screen.dispatch(Action::Confirm).is_some());
    assert!(screen.busy());
    assert!(screen.dispatch(Action::Check).is_none(), "one at a time");
    screen.abandon(screen.ticket);
    assert!(screen.sent.is_some() && !screen.busy());
}

#[tokio::test]
async fn one_request_is_open_at_a_time() {
    let queued = Scenario::Maintenance(MaintenanceEdge::Queued);
    let (mut screen, api) = asked(queued, Target::Report(run())).await;
    wait(&mut screen, &api, 1..20).await;
    assert_eq!(status(&screen), Some(Status::Queued));
    assert_eq!(screen.open(), Some(Target::Report(run())));
    act(&mut screen, &api, Action::Review(Target::Tables)).await;
    assert!(screen.review.is_none());
    act(&mut screen, &api, Action::Cancel).await;
    assert_eq!(
        (status(&screen), screen.open()),
        (Some(Status::Cancelled), None)
    );
    act(&mut screen, &api, Action::Review(Target::Tables)).await;
    assert!(screen.review.is_some());
    // A new request gets a new key.
    act(&mut screen, &api, Action::Confirm).await;
    let sent = submits(&api).await;
    assert_ne!(sent[0].1, sent[1].1);
}

#[tokio::test]
async fn the_owner_can_cancel_while_the_status_is_read() {
    let queued = Scenario::Maintenance(MaintenanceEdge::Queued);
    let (mut screen, api) = asked(queued, Target::Tables).await;
    screen.tick(Duration::from_secs(1));
    let read = screen.tick(Duration::from_secs(9)).unwrap();
    assert!(matches!(read.kind, Kind::Job(_)) && !screen.busy());
    let cancel = screen.dispatch(Action::Cancel).unwrap();
    screen.complete(transport::execute(&api, fixture::TOKEN, cancel).await);
    // The replaced read answers late, and its older status is dropped.
    let mut late = transport::execute(&api, fixture::TOKEN, read).await;
    if let super::Outcome::Job(Ok(job)) = &mut late.outcome {
        job.status = Status::Queued;
    }
    screen.complete(late);
    assert_eq!(status(&screen), Some(Status::Cancelled));
}

#[tokio::test]
async fn work_that_started_cannot_be_cancelled() {
    let edge = MaintenanceEdge::Ended("refused", "journal_busy");
    let (mut screen, api) = asked(Scenario::Maintenance(edge), Target::Tables).await;
    act(&mut screen, &api, Action::Cancel).await;
    assert_eq!(notice(&screen), reason("maintenance_job_not_queued"));
    // Once the screen knows that the work runs, it does not even ask.
    act(&mut screen, &api, Action::Refresh).await;
    assert_eq!(status(&screen), Some(Status::Running));
    assert!(screen.dispatch(Action::Cancel).is_none());
    // Its status is still read, and says how it ended.
    wait(&mut screen, &api, 1..40).await;
    assert_eq!(status(&screen), Some(Status::Refused));
}

#[tokio::test]
async fn an_answer_about_another_run_is_not_shown() {
    let foreign = Scenario::Maintenance(MaintenanceEdge::Foreign);
    let (screen, _) = asked(foreign, Target::Report(run())).await;
    assert!(screen.job.is_none() && screen.sent.is_some());
    assert!(notice(&screen).contains("Unexpected API response"));
}

#[tokio::test]
async fn a_backend_without_maintenance_is_asked_once() {
    for (edge, access) in [
        (MaintenanceEdge::Off, Access::Off),
        (MaintenanceEdge::NotInstalled, Access::NotInstalled),
    ] {
        let (mut screen, api) = opened(Scenario::Maintenance(edge)).await;
        assert_eq!(screen.access, access);
        assert!(screen.wake(Duration::from_secs(60)).is_none());
        act(&mut screen, &api, Action::Review(Target::Tables)).await;
        assert!(screen.review.is_none());
    }
}

#[tokio::test]
async fn an_unreachable_backend_is_asked_again_later() {
    let mut screen = Screen::default();
    assert!(screen.tick(Duration::ZERO).is_some());
    screen.abandon(screen.ticket);
    assert_eq!(screen.access, Access::Unknown);
    assert!(screen.tick(Duration::from_secs(1)).is_none());
    assert_eq!(
        screen.wake(Duration::from_secs(1)),
        Some(Duration::from_secs(11))
    );
    assert!(screen.tick(Duration::from_secs(11)).is_some());
}

#[test]
fn every_code_has_its_own_words() {
    let sources = [
        include_str!("../../../../src/controllers/database_maintenance.py"),
        include_str!("../../../../src/controllers/maintenance_jobs.py"),
        include_str!("../../../../src/database/report_resync.py"),
    ]
    .concat();
    let unknown = reason("");
    let mut found = 0;
    // Every quoted word that the backend raises or returns as a code.
    for part in [
        "Refused(\"",
        "Wait(\"",
        "code=\"",
        "\"refused\", \"",
        "\"failed\", \"",
    ] {
        for rest in sources.split(part).skip(1) {
            let code = rest.split('"').next().unwrap();
            if matches!(
                code,
                // Our keys are never reused, the next one is `NotInstalled`, and the last one
                // only answers an action that the owner confirms (`owner_action`).
                "idempotency_key_reused" | "maintenance_unavailable" | "shop_login_busy"
            ) {
                continue;
            }
            assert_ne!(reason(code), unknown, "{code}");
            found += 1;
        }
    }
    assert!(found > 25, "{found}");
}

// --- The screen --------------------------------------------------------------------------

fn draw(ctx: &egui::Context, screen: &mut Screen) {
    egui::CentralPanel::default().show(ctx, |ui| {
        let mut intents = Vec::new();
        view::settings(ui, screen, &mut intents);
        view::report(ui, screen, run(), |_, _| {}, &mut intents);
        for intent in intents {
            if let Intent::Maintenance(action) = intent {
                screen.dispatch(action);
            }
        }
    });
}

fn harness(screen: Screen, size: egui::Vec2) -> Harness<'static, Screen> {
    let mut harness = Harness::builder().with_size(size).build_state(draw, screen);
    harness.step();
    harness.step();
    harness
}

const WIDE: egui::Vec2 = egui::vec2(1100., 760.);

#[tokio::test]
async fn nothing_is_shown_before_the_backend_answered() {
    let view = harness(Screen::default(), WIDE);
    assert!(view.query_by_label("Administration").is_none());
    assert!(view.query_by_label("Re-sync report").is_none());
}

#[tokio::test]
async fn settings_explain_why_maintenance_is_not_there() {
    for (edge, text) in [
        (MaintenanceEdge::Off, view::OFF),
        (MaintenanceEdge::NotInstalled, view::NOT_INSTALLED),
    ] {
        let (screen, _) = opened(Scenario::Maintenance(edge)).await;
        let view = harness(screen, WIDE);
        view.get_by_label(text);
        view.get_by_label("Open the guide");
        for button in ["Initialize tables", "Re-sync report"] {
            assert!(view.query_by_label(button).is_none(), "{button}");
        }
    }
}

#[tokio::test]
async fn the_safe_choice_has_the_focus() {
    let (screen, _) = opened(Scenario::Populated).await;
    let mut view = harness(screen, WIDE);
    view.get_by_label("Initialize tables").click();
    view.run();
    view.get_by_label("Create the missing operator tables?");
    let keep = view.get_by_label("Keep as is");
    assert!(keep.accesskit_node().is_focused());
    view.key_press(egui::Key::Enter);
    view.run();
    assert!(view.query_by_label("Keep as is").is_none());
    assert!(!view.state().busy() && view.state().sent.is_none());
    view.get_by_label("Initialize tables").click();
    view.run();
    view.key_press(egui::Key::Escape);
    view.run();
    assert!(view.query_by_label("Keep as is").is_none() && view.state().sent.is_none());
    view.get_by_label("Initialize tables").click();
    view.run();
    view.key_press(egui::Key::Tab);
    view.run();
    view.key_press(egui::Key::Enter);
    view.step();
    view.step();
    assert!(view.state().busy());
    view.get_by_label("Sending the request…");
}

#[tokio::test]
async fn the_review_names_the_table_and_fits_a_narrow_window() {
    for size in [egui::vec2(560., 520.), egui::vec2(1600., 900.)] {
        let (mut screen, _) = opened(Scenario::Populated).await;
        screen.review = Some(Review::Report(Provenance {
            run: run(),
            report: "20261223_090000_beef".into(),
            operator: "operator_01".into(),
            table: "OPERATOR_1".into(),
        }));
        let view = harness(screen, size);
        let window = egui::Rect::from_min_size(egui::Pos2::ZERO, size);
        for text in ["OPERATOR_1", "20261223_090000_beef", "Keep as is"] {
            let rect = view.get_by_label(text).rect();
            assert!(window.contains_rect(rect), "{text} {rect:?} in {size:?}");
        }
    }
}

#[tokio::test]
async fn a_finished_report_shows_its_counts_and_what_held_means() {
    let (mut screen, api) = asked(Scenario::Populated, Target::Report(run())).await;
    wait(&mut screen, &api, 1..20).await;
    let view = harness(screen, WIDE);
    view.get_by_label("Request finished");
    view.get_by_label("100 report rows compared with OPERATOR_1.");
    for text in [
        "Sales added",
        "Statuses updated",
        "Already known",
        "Held back",
    ] {
        view.get_by_label(text);
    }
    view.get_by_label_contains("Held rows were not changed");
}

#[tokio::test]
async fn each_end_says_that_nothing_was_changed_and_why() {
    for (status, code, title) in [
        (
            "refused",
            "report_changed",
            "Request refused. Nothing was changed.",
        ),
        (
            "failed",
            "database_timeout",
            "Request failed. Nothing was changed.",
        ),
        (
            "expired",
            "expired",
            "Request expired. Nothing was changed.",
        ),
        (
            "interrupted",
            "interrupted",
            "Request interrupted. Nothing was changed.",
        ),
    ] {
        let edge = MaintenanceEdge::Ended(status, code);
        let (mut screen, api) = asked(Scenario::Maintenance(edge), Target::Tables).await;
        wait(&mut screen, &api, 1..20).await;
        let view = harness(screen, WIDE);
        view.get_by_label(title);
        view.get_by_label(reason(code));
        assert!(view.query_by_label("Refresh status").is_none());
        // The owner can ask again at once.
        assert!(
            !view
                .get_by_label("Initialize tables")
                .accesskit_node()
                .is_disabled()
        );
    }
}

#[tokio::test]
async fn existing_tables_are_not_a_change() {
    let same = Scenario::Maintenance(MaintenanceEdge::NothingToDo);
    let (mut screen, api) = asked(same, Target::Tables).await;
    wait(&mut screen, &api, 1..20).await;
    let view = harness(screen, WIDE);
    view.get_by_label("Both operator tables were already there. Nothing was changed.");
    assert!(view.query_by_label_contains("login rights").is_none());
}

#[tokio::test]
async fn the_other_place_says_what_it_waits_for() {
    let queued = Scenario::Maintenance(MaintenanceEdge::Queued);
    let (screen, _) = asked(queued, Target::Report(run())).await;
    let view = harness(screen, WIDE);
    view.get_by_label("Request queued");
    view.get_by_label("Cancel request");
    view.get_by_label_contains(&format!("Wait for the report of run {}", run()));
    for button in ["Initialize tables", "Re-sync report"] {
        assert!(view.get_by_label(button).accesskit_node().is_disabled());
    }
}

// --- In the app --------------------------------------------------------------------------

fn clock(seconds: u64) -> Clock {
    Clock {
        elapsed: Duration::from_secs(seconds),
        utc: now(),
    }
}

fn unlocked(page: Page) -> Controller {
    let mut controller = Controller::default();
    controller.drafts.token.push_str(fixture::TOKEN);
    controller.dispatch(Intent::Unlock, &clock(0));
    controller.dispatch(Intent::Navigate(page), &clock(0));
    controller
}

async fn answer(controller: &mut Controller, api: &Api) -> Option<Kind> {
    let (token, request) = controller.maintenance_take_request()?;
    let (ticket, kind) = (request.ticket, request.kind);
    let reply = transport::execute(api, token.as_str(), request).await;
    controller.maintenance_reply(ticket, Some(Box::new(reply)));
    Some(kind)
}

fn send(controller: &mut Controller, action: Action) {
    controller.dispatch(Intent::Maintenance(action), &clock(1));
}

#[tokio::test]
async fn only_settings_and_a_run_ask_the_backend() {
    let api = api(Scenario::Populated).await;
    let mut controller = unlocked(Page::Runs);
    controller.advance(&clock(0), true);
    assert!(controller.maintenance_take_request().is_none(), "the list");
    controller.dispatch(Intent::Browse(BrowseIntent::Run(run())), &clock(1));
    controller.advance(&clock(1), false);
    assert!(controller.maintenance_take_request().is_none(), "hidden");
    controller.advance(&clock(1), true);
    assert_eq!(answer(&mut controller, &api).await, Some(Kind::Probe));
    controller.dispatch(Intent::Navigate(Page::Dashboard), &clock(2));
    send(&mut controller, Action::Review(Target::Tables));
    assert!(controller.model.maintenance.review.is_none());
}

#[tokio::test]
async fn a_job_survives_navigation_and_lock_forgets_it() {
    let api = api(Scenario::Maintenance(MaintenanceEdge::Queued)).await;
    let mut controller = unlocked(Page::Settings);
    controller.advance(&clock(0), true);
    answer(&mut controller, &api).await;
    send(&mut controller, Action::Review(Target::Tables));
    send(&mut controller, Action::Confirm);
    // The answer comes after the owner opened another page.
    let (token, request) = controller.maintenance_take_request().unwrap();
    let ticket = request.ticket;
    controller.dispatch(Intent::Navigate(Page::Dashboard), &clock(2));
    let reply = transport::execute(&api, token.as_str(), request).await;
    controller.maintenance_reply(ticket, Some(Box::new(reply)));
    assert_eq!(status(&controller.model.maintenance), Some(Status::Queued));
    controller.advance(&clock(60), true);
    assert!(controller.maintenance_take_request().is_none());
    controller.dispatch(Intent::Navigate(Page::Settings), &clock(61));
    controller.advance(&clock(61), true);
    assert!(controller.wake_after(&clock(61)).is_some());
    controller.advance(&clock(65), true);
    let (token, request) = controller.maintenance_take_request().unwrap();
    assert!(matches!(request.kind, Kind::Job(_)));
    let ticket = request.ticket;
    controller.dispatch(Intent::Lock, &clock(66));
    let late = transport::execute(&api, token.as_str(), request).await;
    controller.maintenance_reply(ticket, Some(Box::new(late)));
    assert!(controller.model.maintenance.job.is_none());
    assert!(controller.model.maintenance.access == Access::Unknown);
    assert!(controller.maintenance_take_request().is_none());
    // The end of an old request does not end the first one of the next unlock.
    controller.drafts.token.push_str(fixture::TOKEN);
    controller.dispatch(Intent::Unlock, &clock(67));
    controller.dispatch(Intent::Navigate(Page::Settings), &clock(67));
    controller.advance(&clock(67), true);
    controller.maintenance_reply(ticket, None);
    assert!(controller.model.maintenance.active == Some(Kind::Probe));
    assert_eq!(answer(&mut controller, &api).await, Some(Kind::Probe));
    assert!(controller.model.maintenance.access == Access::Ready);
}
