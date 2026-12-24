use std::time::Duration;

use chrono::{DateTime, TimeDelta, Utc};
use eframe::egui;
use egui_kittest::{
    Harness,
    kittest::{NodeT, Queryable},
};
use serde::Serialize;
use serde_json::{Value, json};
use uuid::Uuid;
use zeroize::Zeroizing;

use super::{
    Action, Ask, Closed, Confirmation, Dialog, Failure, Response, Search, Step, Work, reason,
    transport, view,
};
use crate::{
    client::{Api, Error},
    controller::{Clock, Controller, Intent},
    fixture::{self, JOB, OwnerActionEdge, PASSPHRASE, Scenario},
    model::{Page, Problem},
    wire::ErrorBody,
};

const WIDE: egui::Vec2 = egui::vec2(1100., 760.);
const FIELD: &str = "Type this text to confirm:";
const SECRET: &str = "Owner passphrase";
const NUMBER: &str = "9900000000000001";

fn now() -> DateTime<Utc> {
    "2026-12-23T03:00:00Z".parse().unwrap()
}

fn clock(seconds: u64) -> Clock {
    Clock {
        elapsed: Duration::from_secs(seconds),
        utc: now() + TimeDelta::seconds(seconds as i64),
    }
}

fn export() -> Ask {
    Ask {
        work: Work::SessionExport,
        operator: "operator_01".into(),
        day: None,
        search: Search::Nothing,
        title: "Export the session?",
        effect: "TaskBot signs in to the shop as this operator and stores the session.".into(),
        start: "Export session",
    }
}

fn capture() -> Ask {
    Ask {
        work: Work::RekapCapture,
        day: "2026-12-06".parse().ok(),
        title: "Capture Rekap Penjualan?",
        effect: "TaskBot signs in to the shop as this operator and reads one day.".into(),
        start: "Capture this day",
        ..export()
    }
}

/// The app around the dialog, with a screen that sends what the owner confirmed, as the
/// session export will.
struct Desk {
    controller: Controller,
    api: Api,
    second: u64,
    visible: bool,
}

impl Desk {
    async fn new(scenario: Scenario) -> Self {
        let api = Api::new(&fixture::serve_test(scenario, now()).await).unwrap();
        let mut desk = Self {
            controller: Controller::default(),
            api,
            second: 0,
            visible: true,
        };
        desk.unlock();
        desk
    }

    fn unlock(&mut self) {
        self.controller.drafts.token.push_str(fixture::TOKEN);
        self.send(Intent::Unlock);
        self.send(Intent::Navigate(Page::Operators));
    }

    fn send(&mut self, intent: Intent) {
        self.controller.dispatch(intent, &clock(self.second));
    }

    fn act(&mut self, action: Action) {
        self.send(Intent::OwnerAction(action));
    }

    fn dialog(&mut self) -> &mut Dialog {
        &mut self.controller.drafts.owner_action
    }

    fn at(&mut self, second: u64) {
        self.second = second;
        self.controller.advance(&clock(second), self.visible);
    }

    /// Answer the open request of the dialog itself, if there is one.
    async fn challenge(&mut self) {
        if let Some((token, request)) = self.controller.owner_action_take_request() {
            let ticket = request.ticket;
            let reply = transport::execute(&self.api, token.as_str(), request).await;
            self.controller
                .owner_action_reply(ticket, Some(reply), &clock(self.second));
        }
    }

    async fn opened(scenario: Scenario, ask: Ask) -> Self {
        let mut desk = Self::new(scenario).await;
        desk.act(Action::Ask(ask));
        desk.challenge().await;
        desk.at(1);
        desk
    }

    fn fill(&mut self, text: &str, passphrase: &str) {
        let dialog = self.dialog();
        dialog.typed = text.into();
        dialog.passphrase.clear();
        dialog.passphrase.push_str(passphrase);
    }

    /// What the export screen does with a confirmation.
    async fn deliver(&mut self) -> bool {
        #[derive(Serialize)]
        struct Body<'a> {
            #[serde(flatten)]
            confirmation: &'a Confirmation,
        }
        let Some(confirmation) = self.dialog().take_confirmation(Work::SessionExport) else {
            return false;
        };
        let path = &["v1", "operators", "operator_01", "session-exports"];
        let key = confirmation.key;
        let body = Body {
            confirmation: &confirmation,
        };
        let answer = self
            .api
            .confirmed_post::<Value>(fixture::TOKEN, path, key, &body)
            .await;
        let answer = answer.map(|_| ()).map_err(transport::failure);
        self.dialog().answered(key, answer);
        true
    }

    async fn sent(&self) -> Vec<Value> {
        self.api
            .get(fixture::TOKEN, &["__owner_action_sent"], &[])
            .await
            .unwrap_or_else(|_| panic!("the fixture lists its requests"))
    }

    fn message(&mut self) -> String {
        let message = self.dialog().message.as_ref();
        message.map_or_else(String::new, |(_, text)| text.clone())
    }

    fn harness(self, size: egui::Vec2) -> Harness<'static, Self> {
        let mut harness = Harness::builder().with_size(size).build_state(draw, self);
        harness.step();
        harness.step();
        harness
    }
}

/// The real shell, so a click passes everything that the app has between it and the dialog.
fn draw(context: &egui::Context, desk: &mut Desk) {
    let Controller { model, drafts, .. } = &mut desk.controller;
    for intent in crate::shell::render(context, model, drafts, None) {
        desk.send(intent);
    }
}

// --- What the dialog does ----------------------------------------------------------------

#[tokio::test]
async fn a_confirmation_is_sent_once_with_all_that_the_api_checks() {
    let mut desk = Desk::opened(Scenario::Populated, export()).await;
    desk.fill("export operator_01", PASSPHRASE);
    desk.act(Action::Confirm);
    desk.act(Action::Confirm);
    assert!(desk.deliver().await);
    assert!(!desk.deliver().await, "a confirmation is given out once");
    assert!(!desk.dialog().open());
    let sent = desk.sent().await;
    assert_eq!(sent.len(), 1);
    assert_eq!(sent[0]["client"], "gui");
    assert!(sent[0]["key"].as_str().unwrap().parse::<Uuid>().is_ok());
    assert_eq!(
        sent[0]["body"],
        json!({
            "challenge_id": Uuid::from_u128(0x0a00_0001),
            "confirmation_text": "export operator_01",
            "owner_passphrase": PASSPHRASE,
        })
    );
}

#[tokio::test]
async fn nothing_is_confirmed_before_text_and_passphrase_are_there() {
    let mut desk = Desk::opened(Scenario::Populated, capture()).await;
    for (text, passphrase) in [
        ("", PASSPHRASE),
        ("capture operator_01", PASSPHRASE),
        ("Capture operator_01 2026-12-06", PASSPHRASE),
        ("capture operator_01 2026-12-06 ", PASSPHRASE),
        ("capture operator_01 2026-12-06", ""),
        ("capture operator_01 2026-12-06", "elevenchars"),
        ("capture operator_01 2026-12-06", "ééééééééééé"),
    ] {
        desk.fill(text, passphrase);
        desk.act(Action::Confirm);
        assert!(!desk.deliver().await, "{text:?} {passphrase:?}");
    }
    desk.act(Action::Check);
    let request = desk.dialog().take_request();
    assert!(request.is_none(), "there is nothing to look for yet");
    desk.fill("capture operator_01 2026-12-06", "twelve chars");
    desk.act(Action::Confirm);
    assert_eq!(desk.dialog().step, Step::Sending);
}

#[tokio::test]
async fn a_wrong_passphrase_needs_a_new_confirmation() {
    let mut desk = Desk::opened(Scenario::Populated, export()).await;
    desk.fill("export operator_01", "synthetic wrong phrase");
    desk.act(Action::Confirm);
    desk.deliver().await;
    assert_eq!(
        desk.message(),
        "The passphrase is wrong. Nothing was started."
    );
    desk.act(Action::Confirm);
    assert!(!desk.deliver().await, "the used challenge is gone");
    desk.act(Action::Again);
    desk.challenge().await;
    assert_eq!(desk.message(), "");
    desk.fill("export operator_01", PASSPHRASE);
    desk.act(Action::Confirm);
    desk.deliver().await;
    assert!(!desk.dialog().open());
    let sent = desk.sent().await;
    assert_ne!(sent[0]["key"], sent[1]["key"], "another request");
}

/// The first request may never have arrived. Sending it again would start the action, sign
/// out a manual selling session, and send a searched customer number for the second time.
#[tokio::test]
async fn a_lost_answer_is_checked_without_sending_the_action_again() {
    for (edge, arrived) in [
        (OwnerActionEdge::LostReply, true),
        (OwnerActionEdge::LostRequest, false),
    ] {
        let mut desk = Desk::opened(Scenario::OwnerAction(edge), export()).await;
        desk.fill("export operator_01", PASSPHRASE);
        desk.act(Action::Confirm);
        desk.deliver().await;
        assert_eq!(desk.dialog().step, Step::Unanswered);
        assert!(desk.message().ends_with("The request may have started."));
        assert!(!desk.message().contains("othing was started"));
        // The end of the challenge does not end the question.
        desk.at(500);
        desk.act(Action::Confirm);
        desk.act(Action::Again);
        assert_eq!(desk.dialog().step, Step::Unanswered);
        assert!(!desk.deliver().await);
        desk.act(Action::Check);
        assert_eq!(desk.dialog().step, Step::Checking);
        desk.challenge().await;
        let sent = desk.sent().await;
        assert_eq!(sent.len(), 1, "the action was sent once");
        if arrived {
            assert_eq!(desk.dialog().step, Step::Found);
            assert_eq!(desk.message(), view::ARRIVED);
            assert_eq!(desk.dialog().take_found(), None, "handed over once");
            assert!(desk.controller.model.session_export.open());
        } else {
            assert_eq!(desk.dialog().step, Step::Stopped { again: true });
            assert_eq!(desk.message(), view::NOT_ARRIVED);
            assert!(!desk.controller.model.session_export.open());
            // It stays true when the first request was only slow.
            let late = sent[0]["key"].as_str().unwrap().parse().unwrap();
            let path = &["v1", "operators", "operator_01", "session-exports"];
            let answer = desk
                .api
                .confirmed_post::<Value>(fixture::TOKEN, path, late, &sent[0]["body"])
                .await;
            let refused = answer.map(|_| ()).map_err(transport::failure);
            assert!(matches!(refused, Err(Failure::Refused(_))));
            desk.act(Action::Again);
            desk.challenge().await;
            assert_eq!(desk.dialog().step, Step::Typing);
        }
    }
}

#[tokio::test]
async fn a_check_that_fails_never_says_that_nothing_was_started() {
    let gone = Scenario::OwnerAction(OwnerActionEdge::CheckFails);
    let mut desk = Desk::opened(gone, export()).await;
    desk.fill("export operator_01", PASSPHRASE);
    desk.act(Action::Confirm);
    desk.deliver().await;
    desk.act(Action::Check);
    desk.challenge().await;
    let answers = [
        None,
        Some(Response::Challenge(Err(Failure::Off))),
        Some(Response::Closed(Err(Failure::Off))),
        Some(Response::Closed(Err(Failure::NotInstalled))),
        Some(Response::Closed(Err(Failure::Refused("x")))),
        Some(Response::Closed(Err(Failure::Locked(Duration::ZERO)))),
    ];
    for answer in answers {
        assert_eq!(desk.dialog().step, Step::Unanswered);
        assert!(desk.message().ends_with("The request may have started."));
        desk.act(Action::Check);
        let ticket = desk.dialog().take_request().unwrap().ticket;
        desk.dialog().complete(ticket, answer, now());
    }
    assert_eq!(desk.dialog().step, Step::Unanswered);
    assert!(desk.message().ends_with("The request may have started."));
}

/// An answer from something else must not read as "there is no job".
#[test]
fn an_answer_without_the_job_field_is_no_answer() {
    let read = |text: &str| serde_json::from_str::<Closed>(text).map(|closed| closed.job_id);
    assert_eq!(read(r#"{"job_id": null}"#).unwrap(), None);
    assert_eq!(
        read(&json!({"job_id": JOB}).to_string()).unwrap(),
        Some(JOB)
    );
    assert!(read("{}").is_err());
}

#[tokio::test]
async fn an_answer_to_another_request_changes_nothing() {
    let mut desk = Desk::opened(Scenario::Populated, export()).await;
    desk.dialog().answered(Uuid::nil(), Ok(()));
    assert_eq!(desk.dialog().step, Step::Typing);
    desk.fill("export operator_01", PASSPHRASE);
    desk.act(Action::Confirm);
    desk.dialog().answered(Uuid::new_v4(), Ok(()));
    assert_eq!(desk.dialog().step, Step::Sending);
}

#[tokio::test]
async fn a_challenge_about_something_else_is_never_shown() {
    let foreign = Scenario::OwnerAction(OwnerActionEdge::Foreign);
    let mut desk = Desk::opened(foreign, export()).await;
    assert_eq!(desk.dialog().step, Step::Stopped { again: true });
    assert!(desk.message().contains("Unexpected API response"));
}

#[tokio::test]
async fn an_expired_confirmation_stops_and_forgets_what_was_typed() {
    let mut desk = Desk::opened(Scenario::Populated, export()).await;
    desk.fill("export operator_01", PASSPHRASE);
    desk.at(119);
    assert_eq!(desk.dialog().step, Step::Typing);
    // The window draws the countdown each second without any input.
    assert_eq!(
        desk.controller.wake_after(&clock(119)),
        Some(Duration::from_secs(1))
    );
    desk.at(120);
    assert_eq!(desk.dialog().step, Step::Stopped { again: true });
    assert!(desk.dialog().typed.is_empty() && desk.dialog().passphrase.is_empty());
    desk.act(Action::Confirm);
    assert!(!desk.deliver().await);
    desk.act(Action::Again);
    desk.challenge().await;
    assert_eq!(desk.dialog().step, Step::Typing);
}

#[tokio::test]
async fn a_lock_counts_down_and_then_allows_a_new_try() {
    let locked = Scenario::OwnerAction(OwnerActionEdge::Locked);
    let mut desk = Desk::opened(locked, export()).await;
    assert!(desk.dialog().locked);
    desk.at(540);
    desk.act(Action::Again);
    assert!(desk.controller.owner_action_take_request().is_none());
    desk.at(541);
    desk.act(Action::Again);
    assert!(desk.controller.owner_action_take_request().is_some());
}

/// A broken `Retry-After` neither hides the lock nor makes it endless.
#[test]
fn a_lock_is_never_longer_than_fifteen_minutes() {
    let period = Duration::from_secs(900);
    for (header, lock) in [
        (None, period),
        (Some(Duration::from_secs(u64::MAX)), period),
        (Some(Duration::from_secs(30)), Duration::from_secs(30)),
    ] {
        let error = Error::Http {
            status: reqwest::StatusCode::TOO_MANY_REQUESTS,
            body: ErrorBody {
                code: "owner_actions_locked".into(),
                message: String::new(),
                items: vec![],
                retry_after: header,
            },
        };
        assert_eq!(transport::failure(error), Failure::Locked(lock));
    }
}

/// The API answered, so nobody has to look up what happened.
#[test]
fn a_missing_job_table_started_nothing() {
    let error = Error::Http {
        status: reqwest::StatusCode::SERVICE_UNAVAILABLE,
        body: ErrorBody {
            code: "maintenance_unavailable".into(),
            message: String::new(),
            items: vec![],
            retry_after: None,
        },
    };
    let why = reason("maintenance_unavailable");
    assert_eq!(transport::failure(error), Failure::Refused(why));
}

#[tokio::test]
async fn what_cannot_work_says_why() {
    for (edge, text, again) in [
        (OwnerActionEdge::Off, view::OFF, false),
        (OwnerActionEdge::NotInstalled, view::NOT_INSTALLED, false),
    ] {
        let mut desk = Desk::opened(Scenario::OwnerAction(edge), export()).await;
        assert_eq!(desk.message(), text);
        assert_eq!(desk.dialog().step, Step::Stopped { again });
    }
    let gone = Ask {
        operator: "operator_99".into(),
        ..export()
    };
    let mut desk = Desk::opened(Scenario::Populated, gone).await;
    assert!(
        desk.message()
            .starts_with("This operator no longer exists.")
    );
    let mut desk = Desk::opened(Scenario::OwnerAction(OwnerActionEdge::Busy), export()).await;
    desk.fill("export operator_01", PASSPHRASE);
    desk.act(Action::Confirm);
    desk.deliver().await;
    assert!(desk.message().starts_with("Another job that signs in"));
    // The background thread ended without an answer.
    let mut desk = Desk::new(Scenario::Populated).await;
    desk.act(Action::Ask(export()));
    let (_, request) = desk.controller.owner_action_take_request().unwrap();
    desk.controller
        .owner_action_reply(request.ticket, None, &clock(1));
    assert_eq!(desk.dialog().step, Step::Stopped { again: true });
}

#[test]
fn every_code_of_the_api_has_its_own_words() {
    let sources = [
        include_str!("../../../../src/controllers/owner_action.py"),
        include_str!("../../../../src/controllers/maintenance_jobs.py"),
    ]
    .concat();
    let unknown = reason("");
    // The refusals are the keys of one table, and the other codes are named arguments.
    let table = sources.split("_REFUSED: dict").nth(1).unwrap();
    let table = table.split("\n}").next().unwrap();
    let refusals = table
        .lines()
        .filter_map(|line| line.trim().strip_prefix('"')?.split("\":").next());
    let codes = sources
        .split("code=\"")
        .skip(1)
        .filter_map(|rest| rest.split('"').next());
    let mut found = 0;
    for code in refusals.chain(codes) {
        if matches!(
            code,
            // `NotInstalled` and `Locked`, a key that is never reused, the other kinds, and
            // how a job ends.
            "owner_actions_unavailable"
                | "owner_actions_locked"
                | "idempotency_key_reused"
                | "maintenance_unavailable"
                | "maintenance_in_progress"
                | "maintenance_job_not_found"
                | "maintenance_job_not_queued"
                | "interrupted"
                | "capability_disabled"
        ) {
            continue;
        }
        assert_ne!(reason(code), unknown, "{code}");
        found += 1;
    }
    assert_eq!(found, 8);
}

// --- Where the passphrase must not stay --------------------------------------------------

#[tokio::test]
async fn every_way_out_wipes_the_passphrase() {
    type Way = fn(&mut Desk);
    let ways: [(&str, Way, bool); 5] = [
        ("closed", |desk| desk.act(Action::Close), false),
        (
            "another page",
            |desk| desk.send(Intent::Navigate(Page::Dashboard)),
            false,
        ),
        ("lock", |desk| desk.send(Intent::Lock), false),
        (
            "hidden window",
            |desk| {
                desk.visible = false;
                desk.at(3);
            },
            true,
        ),
        ("sent", |desk| desk.act(Action::Confirm), true),
    ];
    for (name, leave, open) in ways {
        let mut desk = Desk::opened(Scenario::Populated, export()).await;
        desk.fill("export operator_01", PASSPHRASE);
        leave(&mut desk);
        assert!(desk.dialog().passphrase.is_empty(), "{name}");
        assert_eq!(desk.dialog().open(), open, "{name}");
        assert_eq!(desk.dialog().confirmed.is_some(), name == "sent", "{name}");
    }
}

fn searching() -> Ask {
    let number = Zeroizing::new(NUMBER.to_owned());
    Ask {
        search: Search::Number(number),
        ..capture()
    }
}

/// The dialog holds the only copy, so it is enough to look there.
fn number(desk: &mut Desk) -> Option<String> {
    match &desk.dialog().ask.as_ref()?.search {
        Search::Number(number) => Some(number.to_string()),
        _ => None,
    }
}

#[tokio::test]
async fn a_searched_number_goes_with_its_one_request() {
    let mut desk = Desk::opened(Scenario::Populated, searching()).await;
    assert_eq!(number(&mut desk).as_deref(), Some(NUMBER));
    desk.fill("capture operator_01 2026-12-06", PASSPHRASE);
    desk.act(Action::Confirm);
    assert_eq!(number(&mut desk), None);
    let other = desk.dialog().take_confirmation(Work::SessionExport);
    assert!(other.is_none(), "the export's screen must not send it");
    let confirmation = desk.dialog().take_confirmation(Work::RekapCapture).unwrap();
    assert_eq!(
        serde_json::to_value(&confirmation).unwrap(),
        json!({
            "challenge_id": Uuid::from_u128(0x0a00_0001),
            "confirmation_text": "capture operator_01 2026-12-06",
            "owner_passphrase": PASSPHRASE,
            "day": "2026-12-06",
            "search": NUMBER,
        })
    );
    assert!(
        desk.dialog()
            .take_confirmation(Work::RekapCapture)
            .is_none()
    );
}

/// Asked again, the action would run without the search, or need a stored number.
#[tokio::test]
async fn a_question_that_lost_its_number_cannot_be_asked_again() {
    type Way = fn(&mut Desk);
    let refused: Way = |desk| {
        desk.fill("capture operator_01 2026-12-06", PASSPHRASE);
        desk.act(Action::Confirm);
        let key = desk.dialog().key;
        desk.dialog().take_confirmation(Work::RekapCapture).unwrap();
        desk.dialog().answered(key, Err(Failure::Refused("No.")));
    };
    let ways: [(&str, Way); 3] = [
        ("expired", |desk| desk.at(200)),
        ("hidden window", |desk| {
            desk.visible = false;
            desk.at(3);
        }),
        ("refused", refused),
    ];
    for (name, way) in ways {
        let mut desk = Desk::opened(Scenario::Populated, searching()).await;
        way(&mut desk);
        assert_eq!(desk.dialog().step, Step::Stopped { again: true }, "{name}");
        assert_eq!(number(&mut desk), None, "{name}");
        desk.act(Action::Again);
        assert!(
            desk.controller.owner_action_take_request().is_none(),
            "{name}"
        );
        desk.visible = true;
        let view = desk.harness(WIDE);
        view.get_by_label(view::FORGOTTEN);
        view.get_by_label("Close");
        assert!(view.query_by_label("Try again").is_none(), "{name}");
        assert!(view.query_by_label("Open the guide").is_none(), "{name}");
    }
}

#[tokio::test]
async fn a_hidden_window_ends_a_question_with_a_number_before_its_answer_comes() {
    let mut desk = Desk::new(Scenario::Populated).await;
    desk.act(Action::Ask(searching()));
    desk.visible = false;
    desk.at(1);
    desk.challenge().await;
    assert_eq!(desk.dialog().step, Step::Stopped { again: true });
    assert_eq!(number(&mut desk), None);
    // Without a number the window may be hidden: the owner looks something up.
    let mut desk = Desk::opened(Scenario::Populated, capture()).await;
    desk.visible = false;
    desk.at(3);
    assert_eq!(desk.dialog().step, Step::Typing);
}

/// `String` moves to a new buffer when it grows, and the old one is not wiped.
#[tokio::test]
async fn typing_the_longest_passphrase_never_moves_it() {
    let mut desk = Desk::opened(Scenario::Populated, export()).await;
    let start = desk.dialog().passphrase.as_ptr();
    desk.fill("export operator_01", &"\u{1f511}".repeat(1024));
    assert_eq!(desk.dialog().passphrase.as_ptr(), start);
}

#[tokio::test]
async fn lock_forgets_the_request_and_drops_its_late_answers() {
    let mut desk = Desk::new(Scenario::Populated).await;
    desk.act(Action::Ask(export()));
    let (token, request) = desk.controller.owner_action_take_request().unwrap();
    let ticket = request.ticket;
    desk.send(Intent::Lock);
    let late = transport::execute(&desk.api, token.as_str(), request).await;
    desk.controller
        .owner_action_reply(ticket, Some(late), &clock(1));
    assert!(!desk.dialog().open());
    desk.act(Action::Ask(export()));
    assert!(
        !desk.dialog().open(),
        "nothing opens while TaskBot is locked"
    );

    desk.unlock();
    desk.act(Action::Ask(export()));
    desk.controller.owner_action_reply(ticket, None, &clock(2));
    assert_eq!(desk.dialog().step, Step::Asking, "an older answer");
    desk.challenge().await;
    desk.fill("export operator_01", PASSPHRASE);
    desk.act(Action::Confirm);
    let key = desk.dialog().key;
    desk.send(Intent::Lock);
    let confirmed = desk.dialog().take_confirmation(Work::SessionExport);
    assert!(confirmed.is_none());
    desk.dialog()
        .answered(key, Err(Failure::Problem(Problem::Response)));
    assert!(!desk.dialog().open());
}

/// Leaving the page must not turn a request on its way into "nothing happened".
#[tokio::test]
async fn a_request_on_its_way_survives_navigation() {
    let lost = Scenario::OwnerAction(OwnerActionEdge::LostReply);
    let mut desk = Desk::opened(lost, export()).await;
    desk.fill("export operator_01", PASSPHRASE);
    desk.act(Action::Confirm);
    desk.act(Action::Close);
    desk.act(Action::Ask(capture()));
    desk.send(Intent::Navigate(Page::Dashboard));
    assert_eq!(desk.dialog().step, Step::Sending);
    desk.deliver().await;
    assert_eq!(desk.dialog().step, Step::Unanswered);
}

// --- Clicks and keys in the real shell ---------------------------------------------------

fn focused(view: &Harness<'static, Desk>, label: &str) -> bool {
    view.get_by_label(label).accesskit_node().is_focused()
}

fn disabled(view: &Harness<'static, Desk>, label: &str) -> bool {
    view.get_by_label(label).accesskit_node().is_disabled()
}

fn typed(view: &mut Harness<'static, Desk>, label: &str, text: &str) {
    view.get_by_label(label).type_text(text);
    view.step();
    view.step();
}

#[tokio::test]
async fn the_owner_confirms_with_mouse_and_keyboard() {
    let mut view = Desk::opened(Scenario::Populated, capture())
        .await
        .harness(WIDE);
    for text in [
        "Capture Rekap Penjualan?",
        "capture operator_01 2026-12-06",
        "operator_01",
        "2026-12-06",
        "This confirmation ends in 1:59.",
        "Type the text exactly as it is shown.",
    ] {
        view.get_by_label(text);
    }
    assert!(focused(&view, FIELD), "the owner can type at once");
    assert!(disabled(&view, "Capture this day"));
    typed(&mut view, FIELD, "capture operator_01 2026-12-06");
    view.key_press(egui::Key::Enter);
    view.step();
    assert!(view.query_by_label("Sending the request…").is_none());
    view.get_by_label("Enter your passphrase. It has at least 12 characters.");
    assert!(disabled(&view, "Capture this day"));
    view.get_by_label(SECRET).focus();
    view.step();
    typed(&mut view, SECRET, PASSPHRASE);
    assert!(!disabled(&view, "Capture this day"));
    view.get_by_label("Capture this day").click();
    view.step();
    view.step();
    view.get_by_label("Sending the request…");
    assert!(disabled(&view, "Cancel"));
    // Neither Escape nor a click beside the dialog hides a request on its way.
    view.key_press(egui::Key::Escape);
    view.step();
    view.step();
    view.get_by_label("Sending the request…");
    let confirmed = view
        .state_mut()
        .dialog()
        .take_confirmation(Work::RekapCapture)
        .unwrap();
    assert_eq!(confirmed.owner_passphrase.as_str(), PASSPHRASE);
    view.state_mut().dialog().answered(confirmed.key, Ok(()));
    view.step();
    view.step();
    assert!(view.query_by_label("Capture Rekap Penjualan?").is_none());
}

#[tokio::test]
async fn enter_in_the_passphrase_confirms() {
    let mut view = Desk::opened(Scenario::Populated, export())
        .await
        .harness(WIDE);
    typed(&mut view, FIELD, "export operator_01");
    view.key_press(egui::Key::Tab);
    view.step();
    view.step();
    assert!(focused(&view, SECRET));
    typed(&mut view, SECRET, "too short");
    view.key_press(egui::Key::Enter);
    view.step();
    view.step();
    assert_eq!(view.state_mut().dialog().step, Step::Typing);
    view.get_by_label(SECRET).focus();
    view.step();
    typed(&mut view, SECRET, PASSPHRASE);
    view.key_press(egui::Key::Enter);
    view.step();
    view.step();
    assert_eq!(view.state_mut().dialog().step, Step::Sending);
}

#[tokio::test]
async fn cancel_and_escape_start_nothing() {
    for escape in [true, false] {
        let mut view = Desk::opened(Scenario::Populated, export())
            .await
            .harness(WIDE);
        typed(&mut view, FIELD, "export operator_01");
        if escape {
            view.key_press(egui::Key::Escape);
        } else {
            view.get_by_label("Cancel").click();
        }
        view.step();
        view.step();
        assert!(view.query_by_label(SECRET).is_none());
        let desk = view.state_mut();
        assert!(!desk.dialog().open() && !desk.deliver().await);
        assert!(desk.sent().await.is_empty());
    }
}

/// Enter, still pressed from the step before, must not start or repeat anything.
#[tokio::test]
async fn the_focus_goes_to_the_safe_choice_after_a_refusal() {
    let mut desk = Desk::opened(Scenario::Populated, export()).await;
    desk.fill("export operator_01", "synthetic wrong phrase");
    desk.act(Action::Confirm);
    desk.deliver().await;
    let mut view = desk.harness(WIDE);
    view.get_by_label("The passphrase is wrong. Nothing was started.");
    assert!(focused(&view, "Close") && !disabled(&view, "Try again"));
    view.get_by_label("Try again").click();
    view.step();
    view.step();
    view.get_by_label("Preparing the confirmation…");
    assert!(focused(&view, "Cancel") && disabled(&view, "Export session"));
    view.key_press(egui::Key::Enter);
    view.step();
    view.step();
    assert!(!view.state_mut().dialog().open());
}

#[tokio::test]
async fn a_lost_answer_is_checked_with_one_key() {
    let lost = Scenario::OwnerAction(OwnerActionEdge::LostReply);
    let mut desk = Desk::opened(lost, export()).await;
    desk.fill("export operator_01", PASSPHRASE);
    desk.act(Action::Confirm);
    desk.deliver().await;
    let mut view = desk.harness(WIDE);
    view.get_by_label_contains("The request may have started.");
    view.get_by_label("Checking starts nothing.");
    assert!(view.query_by_label(FIELD).is_none() && view.query_by_label(SECRET).is_none());
    view.key_press(egui::Key::Escape);
    view.step();
    view.step();
    // Enter, still pressed from the passphrase, must not close the warning either.
    assert!(focused(&view, "Check what happened"));
    view.key_press(egui::Key::Enter);
    view.step();
    view.step();
    view.get_by_label("Checking…");
    assert!(disabled(&view, "Check what happened"));
    view.state_mut().challenge().await;
    view.step();
    view.step();
    view.get_by_label(view::ARRIVED);
    assert!(focused(&view, "Close") && view.query_by_label("Try again").is_none());
    view.get_by_label("Close").click();
    view.step();
    view.step();
    assert!(!view.state_mut().dialog().open());
}

#[tokio::test]
async fn a_lock_shows_when_the_owner_can_try_again() {
    let locked = Scenario::OwnerAction(OwnerActionEdge::Locked);
    let mut view = Desk::opened(locked, export()).await.harness(WIDE);
    view.get_by_label("Too many wrong passphrases. Nothing was started.");
    view.get_by_label("You can try again in 9 minutes.");
    assert!(disabled(&view, "Try again"));
    view.state_mut().at(500);
    view.step();
    view.get_by_label("You can try again in 1 minute.");
    view.state_mut().at(541);
    view.step();
    assert!(!disabled(&view, "Try again"));
}

#[tokio::test]
async fn setup_that_is_missing_leads_to_the_guide() {
    for (edge, text) in [
        (OwnerActionEdge::Off, view::OFF),
        (OwnerActionEdge::NotInstalled, view::NOT_INSTALLED),
    ] {
        let desk = Desk::opened(Scenario::OwnerAction(edge), export()).await;
        let view = desk.harness(WIDE);
        view.get_by_label(text);
        view.get_by_label("Open the guide");
        assert!(view.query_by_label("Try again").is_none());
        assert!(view.query_by_label("Export session").is_none());
    }
}

/// The screen reader and every other program that reads the window see only dots.
#[tokio::test]
async fn the_passphrase_is_not_readable_in_the_window() {
    let mut view = Desk::opened(Scenario::Populated, export())
        .await
        .harness(WIDE);
    view.get_by_label(SECRET).focus();
    view.step();
    typed(&mut view, SECRET, PASSPHRASE);
    assert_eq!(view.state_mut().dialog().passphrase.as_str(), PASSPHRASE);
    fn seen(node: &egui_kittest::Node<'_>, found: &mut String) {
        let node_data = node.accesskit_node();
        found.push_str(&node_data.value().unwrap_or_default());
        found.push_str(&node_data.label().unwrap_or_default());
        for child in node.children() {
            seen(&child, found);
        }
    }
    let mut found = String::new();
    seen(&view.root(), &mut found);
    assert!(found.contains("export operator_01"));
    assert!(!found.contains(PASSPHRASE) && !found.contains("synthetic"));
    // Undo would bring back a wiped passphrase. egui remembers a text after one second.
    view.run_steps(8);
    view.state_mut().dialog().hide();
    view.step();
    view.key_press_modifiers(egui::Modifiers::COMMAND, egui::Key::Z);
    view.step();
    view.step();
    assert!(view.state_mut().dialog().passphrase.is_empty());
}

#[tokio::test]
async fn the_dialog_fits_a_small_window_and_a_long_operator() {
    let long = Ask {
        operator: format!("operator_{}", "x".repeat(55)),
        ..capture()
    };
    for (size, ask) in [
        (egui::vec2(560., 520.), capture()),
        (egui::vec2(560., 520.), long),
        (egui::vec2(1600., 900.), capture()),
    ] {
        let start = ask.start;
        let view = Desk::opened(Scenario::Populated, ask).await.harness(size);
        let window = egui::Rect::from_min_size(egui::Pos2::ZERO, size);
        for label in [FIELD, SECRET, "Cancel", start] {
            let rect = view.get_by_label(label).rect();
            assert!(window.contains_rect(rect), "{label} {rect:?} in {size:?}");
        }
    }
    // Enlarged text leaves less room. Then the fields scroll, and the buttons stay.
    let size = egui::vec2(400., 220.);
    let view = Desk::opened(Scenario::Populated, capture())
        .await
        .harness(size);
    let window = egui::Rect::from_min_size(egui::Pos2::ZERO, size);
    for label in ["Cancel", capture().start] {
        let rect = view.get_by_label(label).rect();
        assert!(window.contains_rect(rect), "{label} {rect:?} in {size:?}");
    }
}
