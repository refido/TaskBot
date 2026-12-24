use std::time::Duration;

use chrono::{DateTime, NaiveDate, TimeDelta, Utc};
use eframe::egui;
use egui_kittest::{
    Harness,
    kittest::{NodeT, Queryable},
};
use serde_json::{Value, json};
use uuid::Uuid;

use super::{Action, Kind, Outcome, Response, Screen, folder, reason, stopped, transport, view};
use crate::{
    client::Api,
    controller::{Clock, Completion, Controller, Intent},
    fixture::{self, OwnerActionEdge, PASSPHRASE, RekapCaptureEdge, Scenario},
    model::Page,
    owner_action,
    session_export::{self, Access, Failure, Runs, State},
};

/// Both cards of the page, one below the other.
const TALL: egui::Vec2 = egui::vec2(1100., 1500.);
const START: &str = "Start Rekap capture";
const SEARCH: &str = "Search one customer number";
const NUMBER: &str = "9900000000000001";
const QUEUED: &str = "Capture queued · operator_01 · 2026-12-24";
const MADE: &str = "20261224_100000_000000";

fn now() -> DateTime<Utc> {
    "2026-12-24T03:00:00Z".parse().unwrap()
}

fn today() -> NaiveDate {
    "2026-12-24".parse().unwrap()
}

fn clock(seconds: u64) -> Clock {
    Clock {
        elapsed: Duration::from_secs(seconds),
        utc: now() + TimeDelta::seconds(seconds as i64),
    }
}

/// The app with its requests answered by the fixture, on the page Shop tools.
struct Desk {
    controller: Controller,
    api: Api,
    second: u64,
    visible: bool,
    /// The backend is a launcher of this user.
    local: bool,
}

impl Desk {
    async fn new(scenario: Scenario) -> Self {
        let mut desk = Self {
            controller: Controller::default(),
            api: Api::new(&fixture::serve_test(scenario, now()).await).unwrap(),
            second: 0,
            visible: true,
            local: true,
        };
        desk.unlock();
        desk.pass(1).await;
        desk
    }

    fn unlock(&mut self) {
        self.controller.drafts.token.push_str(fixture::TOKEN);
        self.send(Intent::Unlock);
        self.send(Intent::Navigate(Page::ShopTools));
    }

    fn send(&mut self, intent: Intent) {
        self.controller.dispatch(intent, &clock(self.second));
    }

    fn act(&mut self, action: Action) {
        self.send(Intent::RekapCapture(action));
    }

    fn screen(&mut self) -> &mut Screen {
        &mut self.controller.drafts.rekap_capture
    }

    fn dialog(&mut self) -> &mut owner_action::Dialog {
        &mut self.controller.drafts.owner_action
    }

    /// One turn of the app: its polls, and the answers to them.
    async fn turn(&mut self) -> bool {
        let clock = clock(self.second);
        let mut worked = false;
        if let Some(poll) = self.controller.advance(&clock, self.visible) {
            let result = crate::transport::request(&self.api, &poll).await;
            let done = Completion {
                session: poll.session,
                generation: poll.generation,
                day: poll.day,
                result,
            };
            self.controller.complete(done, &clock);
        }
        if let Some((token, request)) = self.controller.owner_action_take_request() {
            let ticket = request.ticket;
            let reply = owner_action::transport::execute(&self.api, token.as_str(), request).await;
            self.controller
                .owner_action_reply(ticket, Some(reply), &clock);
            worked = true;
        }
        if let Some((token, request)) = self.controller.session_export_take_request() {
            let ticket = request.ticket;
            let reply =
                session_export::transport::execute(&self.api, token.as_str(), request).await;
            self.controller
                .session_export_reply(ticket, Some(Box::new(reply)), &clock);
            worked = true;
        }
        worked | self.answer().await
    }

    /// Answer the next request of the capture.
    async fn answer(&mut self) -> bool {
        let Some((token, request)) = self.controller.rekap_capture_take_request() else {
            return false;
        };
        let ticket = request.ticket;
        let reply = transport::execute(&self.api, token.as_str(), request).await;
        self.controller
            .rekap_capture_reply(ticket, Some(Box::new(reply)), &clock(self.second));
        true
    }

    async fn settle(&mut self) {
        while self.turn().await {}
    }

    /// Let seconds go by, like a visible window does.
    async fn pass(&mut self, seconds: u64) {
        for _ in 0..seconds {
            self.settle().await;
            self.second += 1;
        }
        self.settle().await;
    }

    /// The owner chooses the operator, maybe a number to search, and is asked to confirm.
    async fn asked(scenario: Scenario, number: Option<&str>) -> Self {
        let mut desk = Self::new(scenario).await;
        desk.ask("operator_01", number).await;
        desk
    }

    async fn ask(&mut self, operator: &str, number: Option<&str>) {
        self.act(Action::Choose(operator.into()));
        if let Some(number) = number {
            self.screen().enter(number);
        }
        self.act(Action::Start);
        self.settle().await;
    }

    /// The owner confirmed, and the request is answered.
    async fn started(scenario: Scenario, number: Option<&str>) -> Self {
        let mut desk = Self::asked(scenario, number).await;
        desk.confirm(PASSPHRASE);
        desk.settle().await;
        desk
    }

    fn confirm(&mut self, passphrase: &str) {
        let text = format!(
            "capture {} {}",
            self.screen().operator.clone().unwrap(),
            self.screen().day
        );
        self.dialog().fill(&text, passphrase);
        self.send(Intent::OwnerAction(owner_action::Action::Confirm));
    }

    async fn sent(&self) -> Vec<Value> {
        self.api
            .get(fixture::TOKEN, &["__owner_action_sent"], &[])
            .await
            .unwrap_or_else(|_| panic!("the fixture lists its requests"))
    }

    fn state(&mut self) -> Option<State> {
        self.screen().job.as_ref().map(|job| job.state)
    }

    fn notice(&mut self) -> String {
        let notice = self.screen().notice.as_ref();
        notice.map_or_else(String::new, |(_, text)| text.clone())
    }

    fn window(self, size: egui::Vec2) -> Harness<'static, Self> {
        let mut harness = Harness::builder().with_size(size).build_state(draw, self);
        frames(&mut harness);
        harness
    }
}

/// The real shell, so a click passes everything between it and the request.
fn draw(context: &egui::Context, desk: &mut Desk) {
    let local = desk.local;
    desk.screen().local = local;
    let Controller { model, drafts, .. } = &mut desk.controller;
    for intent in crate::shell::render(context, model, drafts, None) {
        desk.send(intent);
    }
}

fn frames(view: &mut Harness<'static, Desk>) {
    for _ in 0..3 {
        view.step();
    }
}

fn click(view: &mut Harness<'static, Desk>, label: &str) {
    view.get_by_label(label).click();
    frames(view);
}

fn write(view: &mut Harness<'static, Desk>, label: &str, text: &str) {
    view.get_by_label(label).focus();
    view.step();
    view.get_by_label(label).type_text(text);
    frames(view);
}

fn disabled(view: &Harness<'static, Desk>, label: &str) -> bool {
    view.get_by_label(label).accesskit_node().is_disabled()
}

/// Everything that a screen reader, or another program, can read in the window.
fn readable(view: &Harness<'static, Desk>) -> String {
    fn collect(node: &egui_kittest::Node<'_>, found: &mut String) {
        let node_data = node.accesskit_node();
        found.push_str(&node_data.value().unwrap_or_default());
        found.push_str(&node_data.label().unwrap_or_default());
        found.push('\n');
        for child in node.children() {
            collect(&child, found);
        }
    }
    let mut found = String::new();
    collect(&view.root(), &mut found);
    found
}

// --- From the page to the shop ------------------------------------------------------------

#[tokio::test]
async fn the_owner_captures_a_day_with_a_search() {
    let mut view = Desk::new(Scenario::Populated).await.window(TALL);
    view.get_by_label("Choose an operator.");
    assert!(disabled(&view, START));
    click(&mut view, "Operator to capture");
    // Inactive operators, or operators without credentials, cannot sign in.
    assert!(view.query_by_label_contains("operator_07 ·").is_none());
    click(&mut view, "operator_01 · Fixture Operator 01");
    assert!(!disabled(&view, START), "the day is today at first");
    click(&mut view, SEARCH);
    assert!(disabled(&view, START));
    write(&mut view, "Customer number", &NUMBER[..15]);
    view.get_by_label("Enter all 16 digits of the customer number.");
    write(&mut view, "Customer number", &NUMBER[15..]);
    assert_eq!(view.state_mut().screen().number.as_str(), NUMBER);
    assert!(!readable(&view).contains(NUMBER));
    click(&mut view, START);
    view.get_by_label("Checking the runs before the capture…");
    view.state_mut().settle().await;
    frames(&mut view);
    view.get_by_label("Start this Rekap capture?");
    for text in [
        "signs out every other session of the account, also a manual sale",
        "sends no request that could change something",
        "Only you start a capture (DEC-051). Review its files",
        "It does not open the customer.",
        "Another operator is selling now.",
    ] {
        view.get_by_label_contains(text);
    }
    assert!(view.query_by_label_contains("has a queued run").is_none());
    assert!(view.state_mut().screen().number.is_empty());
    assert!(!readable(&view).contains(NUMBER));
    write(
        &mut view,
        "Type this text to confirm:",
        "capture operator_01 2026-12-24",
    );
    write(&mut view, "Owner passphrase", PASSPHRASE);
    assert!(view.state().sent().await.is_empty(), "nothing goes alone");
    view.key_press(egui::Key::Enter);
    frames(&mut view);
    view.state_mut().settle().await;
    frames(&mut view);
    assert!(!view.state_mut().dialog().open());
    view.get_by_label(&format!("{QUEUED} · with a search"));
    view.get_by_label_contains("before 24 Dec 2026 10:05:00 WIB, it expires.");
    assert!(disabled(&view, START), "one job at a time");
    view.state_mut().pass(4).await;
    frames(&mut view);
    view.get_by_label("Capture running · operator_01 · 2026-12-24 · with a search");
    view.state_mut().pass(4).await;
    frames(&mut view);
    view.get_by_label("Capture finished · operator_01 · 2026-12-24 · with a search");
    view.get_by_label(
        "9 pages and 34 requests recorded. 7 requests that could change something did not \
         leave the browser.",
    );
    view.get_by_label("The search showed 1 row.");
    view.get_by_label(&format!(r"%LOCALAPPDATA%\TaskBot\rekap-capture\{MADE}"));
    view.get_by_label_contains("Review both files before you share them.");
    // The next capture is another decision, and needs the number again.
    view.get_by_label("Enter all 16 digits of the customer number.");
    assert!(disabled(&view, START));

    let sent = view.state().sent().await;
    assert_eq!(sent.len(), 1);
    assert_eq!(
        (&sent[0]["action"], &sent[0]["path"], &sent[0]["client"]),
        (
            &json!("rekap_capture"),
            &json!("operator_01"),
            &json!("gui")
        )
    );
    assert_eq!(sent[0]["body"].as_object().unwrap().len(), 5);
    assert_eq!(sent[0]["body"]["day"], "2026-12-24");
    assert_eq!(sent[0]["body"]["search"], NUMBER);
}

#[tokio::test]
async fn a_capture_without_a_search_says_so_to_nobody() {
    let mut desk = Desk::started(Scenario::Populated, None).await;
    desk.pass(10).await;
    assert_eq!(desk.state(), Some(State::Succeeded));
    let sent = desk.sent().await;
    assert!(sent[0]["body"].get("search").is_none());
    let view = desk.window(TALL);
    view.get_by_label("Capture finished · operator_01 · 2026-12-24");
    assert!(view.query_by_label_contains("The search").is_none());
}

/// Half past midnight in Jakarta is still the day before in UTC.
#[test]
fn the_page_starts_with_the_day_of_jakarta() {
    let mut controller = Controller::default();
    controller.drafts.token.push_str(fixture::TOKEN);
    let night = Clock {
        elapsed: Duration::from_secs(1),
        utc: "2026-12-24T17:30:00Z".parse().unwrap(),
    };
    controller.dispatch(Intent::Unlock, &night);
    controller.dispatch(Intent::Navigate(Page::ShopTools), &night);
    controller.advance(&night, true);
    assert_eq!(controller.drafts.rekap_capture.day, "2026-12-25");
}

#[tokio::test]
async fn only_a_day_that_the_api_takes_can_be_captured() {
    let mut desk = Desk::new(Scenario::Populated).await;
    desk.act(Action::Choose("operator_01".into()));
    for (day, allowed) in [
        ("2026-12-24", true),
        ("2026-11-23", true),
        (" 2026-12-01 ", true),
        ("2026-11-22", false),
        ("2026-12-25", false),
        ("24-12-2026", false),
        ("", false),
    ] {
        desk.screen().day = day.into();
        assert_eq!(desk.screen().missing().is_none(), allowed, "{day}");
        desk.act(Action::Start);
        assert_eq!(desk.screen().busy(), allowed, "{day}");
        desk.settle().await;
        desk.send(Intent::OwnerAction(owner_action::Action::Close));
    }
    let view = desk.window(TALL);
    view.get_by_label("Enter a WIB day from 2026-11-23 to 2026-12-24.");
    let mut screen = Screen::default();
    screen.tick(Duration::ZERO, today());
    assert_eq!(screen.day, "2026-12-24");
    // Midnight changes what is allowed, and not what the owner sees.
    screen.tick(Duration::ZERO, "2026-12-25".parse().unwrap());
    assert_eq!(screen.day, "2026-12-24");
    assert!(screen.chosen_day().is_some());
}

/// A pasted text that is too long must not become the number of another customer.
#[tokio::test]
async fn only_a_whole_number_is_searched() {
    for number in [
        "",
        "990000000000000",
        "99000000000000012",
        "99000000O0000001",
    ] {
        let mut desk = Desk::asked(Scenario::Populated, Some(number)).await;
        assert!(!desk.dialog().open() && !desk.screen().busy(), "{number}");
        assert_eq!(desk.notice(), "", "nothing was asked for: {number}");
    }
    // The number got lost while TaskBot looked at the runs. It must not go on without it.
    let mut desk = Desk::new(Scenario::Populated).await;
    desk.act(Action::Choose("operator_01".into()));
    desk.screen().enter(NUMBER);
    desk.act(Action::Start);
    desk.screen().enter("99");
    desk.settle().await;
    assert!(!desk.dialog().open());
    assert!(desk.notice().contains("forgotten the customer number"));
    let mut view = Desk::new(Scenario::Populated).await.window(TALL);
    click(&mut view, SEARCH);
    write(&mut view, "Customer number", "990000000000000123");
    assert_eq!(
        view.state_mut().screen().number.as_str(),
        "990000000000000123"
    );
    // Without the search the number is not needed any more.
    click(&mut view, SEARCH);
    assert!(view.state_mut().screen().number.is_empty());
}

/// operator_02 is selling in the fixture, and operator_03 has a queued run.
#[tokio::test]
async fn the_owner_hears_about_the_runs_first() {
    let mut desk = Desk::new(Scenario::Populated).await;
    desk.ask("operator_02", Some(NUMBER)).await;
    assert!(!desk.dialog().open(), "the run uses the same session");
    assert_eq!(desk.screen().number.as_str(), NUMBER, "still for this try");
    let view = desk.window(TALL);
    view.get_by_label_contains("Nothing was started. The operator is selling");
    let mut desk = Desk::new(Scenario::Populated).await;
    desk.ask("operator_03", None).await;
    let view = desk.window(TALL);
    view.get_by_label_contains("This operator has a queued run.");
    view.get_by_label_contains("Another operator is selling now.");
}

#[test]
fn the_question_only_says_what_is_true() {
    let text = view::effect(Runs::default(), false);
    assert!(text.contains("manual sale") && text.contains("DEC-051"));
    for absent in ["queued run", "selling now", "customer number"] {
        assert!(!text.contains(absent), "{absent}");
    }
}

// --- Where the number must not stay -------------------------------------------------------

/// Whatever ends the owner's work at this page also ends the number, at each step on its way.
#[tokio::test]
async fn every_way_out_wipes_the_number() {
    type Way = fn(&mut Desk);
    let ways: [(&str, Way); 4] = [
        ("another page", |desk| {
            desk.send(Intent::Navigate(Page::Dashboard))
        }),
        ("lock", |desk| desk.send(Intent::Lock)),
        ("hidden window", |desk| {
            desk.visible = false;
            desk.controller.advance(&clock(desk.second), false);
        }),
        ("operator read-only page and back", |desk| {
            desk.send(Intent::Navigate(Page::Operators));
            desk.send(Intent::Navigate(Page::ShopTools));
        }),
    ];
    for (name, leave) in ways {
        // Typed only.
        let mut desk = Desk::new(Scenario::Populated).await;
        desk.act(Action::Choose("operator_01".into()));
        desk.screen().enter(NUMBER);
        leave(&mut desk);
        assert!(desk.screen().number.is_empty(), "typed, {name}");
        // While the screen looks at the runs. No question may open without the number.
        let mut desk = Desk::new(Scenario::Populated).await;
        desk.act(Action::Choose("operator_01".into()));
        desk.screen().enter(NUMBER);
        desk.act(Action::Start);
        let (token, request) = desk.controller.rekap_capture_take_request().unwrap();
        leave(&mut desk);
        assert!(desk.screen().number.is_empty(), "looking, {name}");
        assert!(!desk.screen().busy(), "{name}");
        let ticket = request.ticket;
        let late = transport::execute(&desk.api, token.as_str(), request).await;
        desk.controller
            .rekap_capture_reply(ticket, Some(Box::new(late)), &clock(1));
        assert!(!desk.dialog().open(), "{name}");
        // In the open question.
        let mut desk = Desk::asked(Scenario::Populated, Some(NUMBER)).await;
        assert!(desk.dialog().open());
        leave(&mut desk);
        desk.visible = true;
        desk.confirm_anyway();
        desk.pass(10).await;
        assert!(desk.sent().await.is_empty(), "{name}");
    }
}

impl Desk {
    /// Somebody who comes later tries to go on with the open question.
    fn confirm_anyway(&mut self) {
        let text = "capture operator_01 2026-12-24";
        self.dialog().fill(text, PASSPHRASE);
        for action in [
            owner_action::Action::Confirm,
            owner_action::Action::Again,
            owner_action::Action::Confirm,
        ] {
            self.send(Intent::OwnerAction(action));
        }
    }
}

#[tokio::test]
async fn cancel_wipes_the_number_and_the_owner_enters_it_again() {
    let mut view = Desk::asked(Scenario::Populated, Some(NUMBER))
        .await
        .window(TALL);
    click(&mut view, "Cancel");
    view.state_mut().pass(5).await;
    frames(&mut view);
    assert!(view.state().sent().await.is_empty());
    assert!(view.state_mut().screen().searches, "it stays a search");
    view.get_by_label("Enter all 16 digits of the customer number.");
    assert!(disabled(&view, START));
}

/// Undo would bring a wiped number back. egui remembers a text after one second.
#[tokio::test]
async fn undo_does_not_bring_the_number_back() {
    let mut view = Desk::new(Scenario::Populated).await.window(TALL);
    click(&mut view, SEARCH);
    write(&mut view, "Customer number", NUMBER);
    view.run_steps(8);
    view.state_mut().screen().hide();
    view.step();
    view.key_press_modifiers(egui::Modifiers::COMMAND, egui::Key::Z);
    frames(&mut view);
    assert!(view.state_mut().screen().number.is_empty());
}

/// `String` moves to a new buffer when it grows, and the old one is not wiped.
#[tokio::test]
async fn typing_never_moves_the_number() {
    let mut desk = Desk::new(Scenario::Populated).await;
    for _ in 0..2 {
        let start = desk.screen().number.as_ptr();
        desk.screen().enter(&"\u{1f511}".repeat(super::LONGEST));
        assert_eq!(desk.screen().number.as_ptr(), start);
        // The field that comes after a question has the same room.
        desk.ask("operator_01", Some(NUMBER)).await;
        desk.send(Intent::OwnerAction(owner_action::Action::Close));
    }
}

// --- What can go wrong on the way ---------------------------------------------------------

/// Sending the request again would sign in twice, and send the number for the second time.
#[tokio::test]
async fn a_lost_answer_is_looked_up_and_never_sent_again() {
    for (edge, arrived) in [
        (OwnerActionEdge::LostReply, true),
        (OwnerActionEdge::LostRequest, false),
    ] {
        let scenario = Scenario::OwnerAction(edge);
        let mut desk = Desk::started(scenario, Some(NUMBER)).await;
        desk.pass(10).await;
        assert!(desk.dialog().open() && desk.state().is_none());
        desk.send(Intent::OwnerAction(owner_action::Action::Check));
        desk.settle().await;
        assert_eq!(desk.screen().open(), arrived);
        assert!(!desk.controller.model.session_export.open(), "not its job");
        desk.confirm_anyway();
        desk.send(Intent::OwnerAction(owner_action::Action::Close));
        desk.pass(10).await;
        assert_eq!(desk.state(), arrived.then_some(State::Succeeded));
        assert_eq!(desk.sent().await.len(), 1);
    }
}

#[tokio::test]
async fn an_export_and_a_capture_never_take_the_answer_of_each_other() {
    let mut desk = Desk::started(Scenario::Populated, None).await;
    let export = session_export::Action::Choose("operator_04".into());
    desk.send(Intent::SessionExport(export));
    desk.send(Intent::SessionExport(session_export::Action::Export));
    desk.settle().await;
    desk.dialog().fill("export operator_04", PASSPHRASE);
    desk.send(Intent::OwnerAction(owner_action::Action::Confirm));
    assert!(
        desk.controller.rekap_capture_take_request().is_none(),
        "the export's confirmation"
    );
    desk.settle().await;
    let exported = desk.controller.model.session_export.job.clone().unwrap();
    let captured = desk.screen().job.clone().unwrap();
    assert_ne!(exported.job_id, captured.job_id);
    desk.pass(10).await;
    assert_eq!(desk.state(), Some(State::Succeeded));
    let exported = desk.controller.model.session_export.job.clone().unwrap();
    assert_eq!(exported.state, State::Succeeded);
    let sent = desk.sent().await;
    let actions: Vec<_> = sent.iter().map(|sent| &sent["action"]).collect();
    assert_eq!(actions, ["rekap_capture", "session_export"]);
}

#[tokio::test]
async fn a_background_thread_that_ends_is_a_lost_answer() {
    let mut desk = Desk::started(Scenario::Populated, None).await;
    desk.pass(10).await;
    desk.ask("operator_01", None).await;
    desk.confirm(PASSPHRASE);
    let (_, request) = desk.controller.rekap_capture_take_request().unwrap();
    assert!(matches!(request.kind, Kind::Send(_)) && desk.screen().busy());
    assert!(desk.state().is_none(), "the earlier capture says nothing");
    desk.controller
        .rekap_capture_reply(request.ticket, None, &clock(1));
    let mut view = desk.window(TALL);
    view.get_by_label_contains("The request may have started.");
    click(&mut view, "Check what happened");
    view.state_mut().settle().await;
    frames(&mut view);
    view.get_by_label(owner_action::view::NOT_ARRIVED);
}

#[tokio::test]
async fn a_refusal_starts_nothing_and_says_what_to_do() {
    let no_worker = Scenario::RekapCapture(RekapCaptureEdge::NoWorker);
    let mut desk = Desk::started(no_worker, Some(NUMBER)).await;
    desk.pass(10).await;
    assert!(desk.dialog().open() && desk.state().is_none() && !desk.screen().open());
    let mut view = desk.window(TALL);
    view.get_by_label_contains("No worker takes the customer number.");
    view.get_by_label(owner_action::view::FORGOTTEN);
    click(&mut view, "Close");
    // The same worker can still capture without a search.
    click(&mut view, SEARCH);
    click(&mut view, START);
    view.state_mut().settle().await;
    view.state_mut().confirm("synthetic wrong phrase");
    view.state_mut().settle().await;
    frames(&mut view);
    view.get_by_label("The passphrase is wrong. Nothing was started.");
    view.get_by_label("Try again");
    assert!(view.state_mut().state().is_none());
}

/// A backend that did not understand the request must not look like one that did.
#[tokio::test]
async fn an_answer_about_something_else_is_not_shown() {
    let wrong = |field, from| Scenario::RekapCapture(RekapCaptureEdge::Wrong(field, from));
    for field in ["operator_id", "day", "search", "capture_name"] {
        let mut desk = Desk::started(wrong(field, 0), Some(NUMBER)).await;
        desk.pass(10).await;
        assert!(desk.dialog().open() && desk.state().is_none(), "{field}");
    }
    for (field, from, last_good) in [
        ("job_id", 1, State::Queued),
        ("capture_name", 2, State::Running),
    ] {
        let mut desk = Desk::started(wrong(field, from), None).await;
        desk.pass(10).await;
        assert_eq!(desk.state(), Some(last_good), "{field}");
        assert!(desk.notice().contains("Unexpected API response"), "{field}");
        let view = desk.window(TALL);
        assert!(view.query_by_label("Open capture folder").is_none());
    }
}

#[tokio::test]
async fn a_job_that_is_no_longer_known_ends_the_wait() {
    let mut screen = Screen {
        access: Access::Ready,
        ..Screen::default()
    };
    screen.follow(fixture::JOB, Duration::ZERO);
    let api = Api::new(&fixture::serve_test(Scenario::Populated, now()).await).unwrap();
    let request = screen.tick(Duration::ZERO, today()).unwrap();
    // The fixture does not know this job.
    screen.complete(
        transport::execute(&api, fixture::TOKEN, request).await,
        Duration::ZERO,
    );
    assert!(!screen.open() && screen.job.is_none());
    assert_eq!(
        screen.notice.as_ref().unwrap().1,
        reason("maintenance_job_not_found")
    );
}

/// The page may have been left, or the window hidden, while the request was on its way.
#[tokio::test]
async fn a_capture_survives_navigation_and_lock_forgets_it() {
    let mut desk = Desk::asked(Scenario::Populated, Some(NUMBER)).await;
    desk.confirm(PASSPHRASE);
    desk.send(Intent::Navigate(Page::Dashboard));
    desk.pass(20).await;
    assert_eq!(desk.sent().await.len(), 1, "what was confirmed is sent");
    assert_eq!(desk.state(), Some(State::Queued), "no other page reads it");
    desk.send(Intent::Navigate(Page::ShopTools));
    desk.pass(4).await;
    assert_eq!(desk.state(), Some(State::Succeeded));

    desk.send(Intent::Lock);
    assert!(desk.state().is_none() && desk.screen().operator.is_none());
    assert_eq!(desk.screen().access, Access::Unknown);
    // What was confirmed before a lock is not sent after it.
    let mut desk = Desk::asked(Scenario::Populated, Some(NUMBER)).await;
    desk.confirm(PASSPHRASE);
    desk.send(Intent::Lock);
    desk.unlock();
    desk.pass(5).await;
    assert!(desk.sent().await.is_empty());
}

#[test]
fn late_answers_from_before_a_lock_are_dropped() {
    let mut screen = Screen::default();
    let ticket = screen.tick(Duration::ZERO, today()).unwrap().ticket;
    screen.lock();
    assert!(screen.tick(Duration::ZERO, today()).is_some());
    let outcome = Outcome::Probed(Ok(()));
    screen.complete(Response { ticket, outcome }, Duration::ZERO);
    assert_eq!(screen.access, Access::Unknown);
}

// --- How a capture ends -------------------------------------------------------------------

#[tokio::test]
async fn a_capture_that_stopped_early_is_stored_and_says_why() {
    let early = Scenario::RekapCapture(RekapCaptureEdge::Incomplete);
    let mut desk = Desk::started(early, Some(NUMBER)).await;
    desk.pass(10).await;
    let view = desk.window(TALL);
    view.get_by_label("Capture incomplete · operator_01 · 2026-12-24 · with a search");
    view.get_by_label(
        "It stopped early: the shop did not show the chosen day. The files show how far it came.",
    );
    view.get_by_label("The search gave no clear answer.");
    view.get_by_label("Open capture folder");
}

#[tokio::test]
async fn a_capture_with_customer_data_shows_only_how_much_the_check_found() {
    let leak = Scenario::RekapCapture(RekapCaptureEdge::Leak);
    let mut desk = Desk::started(leak, None).await;
    desk.pass(10).await;
    let view = desk.window(TALL);
    view.get_by_label("Capture failed · operator_01 · 2026-12-24");
    view.get_by_label(reason("leak_refused"));
    view.get_by_label("Found: private values 1, source dom text 2.");
    assert!(view.query_by_label("Open capture folder").is_none());
    assert!(view.query_by_label_contains("rekap-capture").is_none());
}

#[tokio::test]
async fn each_end_says_whether_taskbot_may_have_signed_in() {
    for (state, code, title, signed_in) in [
        ("failed", "capture_failed", "failed", true),
        ("interrupted", "worker_stopped", "interrupted", true),
        ("refused", "search_lost", "refused", false),
        ("refused", "target_refused", "refused", false),
        ("expired", "expired", "expired", false),
    ] {
        let edge = RekapCaptureEdge::Ended(state, code);
        let mut desk = Desk::started(Scenario::RekapCapture(edge), None).await;
        desk.pass(10).await;
        assert_eq!(desk.sent().await.len(), 1, "nothing is tried again");
        let view = desk.window(TALL);
        view.get_by_label(&format!("Capture {title} · operator_01 · 2026-12-24"));
        view.get_by_label(reason(code));
        let maybe = view
            .query_by_label_contains("It may have signed in")
            .is_some();
        let never = view
            .query_by_label_contains("TaskBot did not sign in")
            .is_some();
        assert_eq!((maybe, never), (signed_in, !signed_in), "{state}");
        assert!(!disabled(&view, START), "the owner decides about another");
    }
}

#[tokio::test]
async fn a_queued_capture_blocks_another_one() {
    let queued = Scenario::RekapCapture(RekapCaptureEdge::Queued);
    let mut desk = Desk::started(queued, None).await;
    desk.pass(20).await;
    assert_eq!(desk.state(), Some(State::Queued));
    desk.ask("operator_04", None).await;
    assert!(!desk.dialog().open());
    let view = desk.window(TALL);
    assert!(disabled(&view, START));
}

#[test]
fn every_code_of_the_api_has_its_own_words() {
    let document: Value = serde_json::from_str(include_str!(
        "../../../../docs/api/openapi-all-switches.json"
    ))
    .unwrap();
    let schemas = &document["components"]["schemas"];
    let listed = |value: &Value| -> Vec<String> {
        let codes = value["enum"].as_array().unwrap().iter();
        codes.map(|code| code.as_str().unwrap().into()).collect()
    };
    let results = listed(&schemas["RekapCaptureResult"]);
    assert!(results.len() > 20);
    for code in results {
        let plain = ["completed", "incomplete"].contains(&code.as_str());
        assert_eq!(reason(&code) == reason(""), plain, "{code}");
        // The words of the export are only for what is the same in both.
        assert!(plain || !reason(&code).contains("export"), "{code}");
    }
    let reasons = listed(&schemas["StoppedReason"]);
    assert_eq!(reasons.len(), 8);
    for code in reasons {
        assert_eq!(stopped(&code) == stopped(""), code == "none", "{code}");
    }
    // What the routes themselves refuse.
    let source = [
        include_str!("../../../../src/controllers/rekap_capture_job.py"),
        include_str!("../../../../src/controllers/shop_login_jobs.py"),
    ]
    .concat();
    let mut found = 0;
    for code in source.split("code=\"").skip(1) {
        let code = code.split('"').next().unwrap();
        if code == "interrupted" {
            continue; // How a job ends, not what a route refuses.
        }
        assert_ne!(owner_action::reason(code), owner_action::reason(""));
        found += 1;
    }
    assert_eq!(found, 6);
}

// --- The files on this PC -----------------------------------------------------------------

#[test]
fn only_a_real_folder_of_a_capture_is_opened() {
    for name in [
        r"..\..\Windows",
        "20261224_100000",
        "20261224_100000_00000",
        "20261224_100000_00000x",
        "20261224-100000-000000",
        "2026122_4100000_000000",
        "20261224_100000_000000_1",
        "",
    ] {
        assert!(!folder::valid(name), "{name}");
    }
    let root = std::env::temp_dir().join(format!("taskbot-gui-captures-{}", Uuid::new_v4()));
    let made = root.join("TaskBot").join("rekap-capture").join(MADE);
    assert_eq!(folder::find(&root, MADE), None);
    std::fs::create_dir_all(&made).unwrap();
    assert_eq!(folder::find(&root, MADE), Some(made));
    assert_eq!(folder::find(&root, "20261224_100000_000001"), None);
    std::fs::remove_dir_all(&root).unwrap();
}

#[tokio::test]
async fn the_folder_opens_only_beside_a_local_launcher() {
    for local in [true, false] {
        let mut desk = Desk::started(Scenario::Populated, None).await;
        desk.pass(10).await;
        desk.local = local;
        let view = desk.window(TALL);
        let open = view.query_by_label("Open capture folder");
        assert_eq!(open.is_some(), local);
        view.get_by_label(&format!(r"%LOCALAPPDATA%\TaskBot\rekap-capture\{MADE}"));
    }
    let mut desk = Desk::new(Scenario::Populated).await;
    desk.screen().no_folder();
    assert_eq!(desk.notice(), view::NO_FOLDER);
}

// --- A backend without captures -----------------------------------------------------------

#[tokio::test]
async fn the_page_says_why_there_are_no_captures() {
    for (edge, access, text) in [
        (RekapCaptureEdge::Off, Access::Off, view::OFF),
        (
            RekapCaptureEdge::NotInstalled,
            Access::NotInstalled,
            view::NOT_INSTALLED,
        ),
    ] {
        let mut desk = Desk::new(Scenario::RekapCapture(edge)).await;
        assert_eq!(desk.screen().access, access);
        assert_eq!(desk.screen().wake(), None, "it is asked once");
        desk.act(Action::Choose("operator_01".into()));
        desk.act(Action::Start);
        assert!(!desk.screen().busy());
        let mut view = desk.window(TALL);
        view.get_by_label(text);
        view.get_by_label("Export session");
        assert!(view.query_by_label(START).is_none());
        click(&mut view, "Check capture again");
        assert!(matches!(
            view.state_mut().controller.rekap_capture_take_request(),
            Some((_, request)) if matches!(request.kind, Kind::Probe)
        ));
    }
}

/// The API can lose its switch while the worker still makes the capture.
#[tokio::test]
async fn a_switch_that_goes_off_does_not_answer_an_open_capture() {
    let queued = Scenario::RekapCapture(RekapCaptureEdge::Queued);
    let mut desk = Desk::started(queued, None).await;
    desk.screen().due = Duration::ZERO;
    let request = desk.screen().tick(Duration::from_secs(1), today()).unwrap();
    let lost = Response {
        ticket: request.ticket,
        outcome: Outcome::Job(Err(Failure::Off)),
    };
    desk.screen().complete(lost, Duration::from_secs(1));
    let view = desk.window(TALL);
    view.get_by_label("TaskBot cannot tell what happened to the capture.");
    view.get_by_label(view::OFF);
    view.get_by_label(QUEUED);
}

#[tokio::test]
async fn an_unreachable_backend_is_asked_again_later() {
    let mut screen = Screen::default();
    let request = screen.tick(Duration::ZERO, today()).unwrap();
    screen.abandon(request.ticket, Duration::ZERO);
    assert_eq!(screen.access, Access::Unknown);
    assert!(screen.notice.is_some());
    assert!(screen.tick(Duration::from_secs(9), today()).is_none());
    assert_eq!(screen.wake(), Some(Duration::from_secs(10)));
    let request = screen.tick(Duration::from_secs(10), today()).unwrap();
    let ready = Response {
        ticket: request.ticket,
        outcome: Outcome::Probed(Ok(())),
    };
    screen.complete(ready, Duration::from_secs(10));
    assert!(screen.notice.is_none());
    assert_eq!(screen.wake(), None, "there is nothing to wait for");
}

#[tokio::test]
async fn only_the_visible_page_asks_the_backend() {
    let mut controller = Controller::default();
    controller.drafts.token.push_str(fixture::TOKEN);
    controller.dispatch(Intent::Unlock, &clock(0));
    controller.advance(&clock(0), true);
    assert!(
        controller.rekap_capture_take_request().is_none(),
        "Dashboard"
    );
    controller.dispatch(Intent::Navigate(Page::ShopTools), &clock(1));
    controller.advance(&clock(1), false);
    assert!(controller.rekap_capture_take_request().is_none(), "hidden");
    controller.advance(&clock(1), true);
    assert!(controller.rekap_capture_take_request().is_some());
}

// --- In a small window --------------------------------------------------------------------

#[tokio::test]
async fn everything_fits_the_smallest_window() {
    let mut desk = Desk::started(Scenario::Populated, Some(NUMBER)).await;
    desk.pass(10).await;
    let size = egui::vec2(720., 520.);
    let view = desk.window(size);
    for text in [
        "Operator to capture",
        "WIB day",
        "Open calendar for WIB day",
        "Customer number",
        START,
        "Capture finished · operator_01 · 2026-12-24 · with a search",
        "Open capture folder",
    ] {
        let mut found = 0;
        for node in view.query_all_by_label(text) {
            let rect = node.rect();
            assert!(
                rect.left() >= 0. && rect.right() <= size.x,
                "{text} {rect:?}"
            );
            found += 1;
        }
        assert!(found > 0, "{text}");
    }
}
