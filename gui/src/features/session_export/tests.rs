use std::time::Duration;

use chrono::{DateTime, TimeDelta, Utc};
use eframe::egui;
use egui_kittest::{
    Harness,
    kittest::{NodeT, Queryable},
};
use serde_json::Value;
use uuid::Uuid;

use super::{
    Access, Action, Failure, Kind, Outcome, Response, Runs, Screen, State, folder, reason,
    transport, view,
};
use crate::{
    client::Api,
    controller::{Clock, Completion, Controller, Intent},
    fixture::{self, JOB, OwnerActionEdge, PASSPHRASE, Scenario, SessionExportEdge},
    model::{Page, Problem},
    owner_action,
};

const WIDE: egui::Vec2 = egui::vec2(1100., 900.);
const EXPORT: &str = "Export session";
const FIELD: &str = "Type this text to confirm:";
const SECRET: &str = "Owner passphrase";
/// The fixture keeps this older export of operator_04.
const OLDER: &str = "operator_04.20261223-070000";

fn now() -> DateTime<Utc> {
    "2026-12-23T03:00:00Z".parse().unwrap()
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
    /// The backend is a launcher of this user.
    local: bool,
}

impl Desk {
    async fn new(scenario: Scenario) -> Self {
        let mut desk = Self {
            controller: Controller::default(),
            api: Api::new(&fixture::serve_test(scenario, now()).await).unwrap(),
            second: 0,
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
        self.send(Intent::SessionExport(action));
    }

    fn screen(&mut self) -> &mut Screen {
        &mut self.controller.model.session_export
    }

    /// One turn of the app: its polls, and the answers to them.
    async fn turn(&mut self) -> bool {
        let clock = clock(self.second);
        let mut worked = false;
        if let Some(poll) = self.controller.advance(&clock, true) {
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
            let reply = transport::execute(&self.api, token.as_str(), request).await;
            self.controller
                .session_export_reply(ticket, Some(Box::new(reply)), &clock);
            worked = true;
        }
        worked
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

    /// The owner chooses the operator and is asked to confirm.
    async fn asked(scenario: Scenario, operator: &str) -> Self {
        let mut desk = Self::new(scenario).await;
        desk.ask(operator).await;
        desk
    }

    async fn ask(&mut self, operator: &str) {
        self.act(Action::Choose(operator.into()));
        self.act(Action::Export);
        self.settle().await;
    }

    /// The owner confirmed, and the request is answered.
    async fn started(scenario: Scenario) -> Self {
        let mut desk = Self::asked(scenario, "operator_01").await;
        desk.confirm(PASSPHRASE).await;
        desk
    }

    async fn confirm(&mut self, passphrase: &str) {
        let operator = self.screen().operator.clone().unwrap();
        let dialog = &mut self.controller.drafts.owner_action;
        dialog.fill(&format!("export {operator}"), passphrase);
        self.send(Intent::OwnerAction(owner_action::Action::Confirm));
        self.settle().await;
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

    fn names(&mut self) -> Vec<String> {
        let exports = self.screen().exports.iter().flatten();
        exports.map(|export| export.export_name.clone()).collect()
    }

    fn dialog(&self) -> bool {
        self.controller.drafts.owner_action.open()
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

fn disabled(view: &Harness<'static, Desk>, label: &str) -> bool {
    view.get_by_label(label).accesskit_node().is_disabled()
}

// --- From the page to the shop ------------------------------------------------------------

#[tokio::test]
async fn the_owner_exports_a_session_with_mouse_and_keyboard() {
    let mut view = Desk::new(Scenario::Populated).await.window(WIDE);
    assert!(disabled(&view, EXPORT), "no operator is chosen");
    click(&mut view, "Operator");
    // Inactive operators, or operators without credentials, cannot sign in.
    assert!(view.query_by_label_contains("operator_07 ·").is_none());
    click(&mut view, "operator_01 · Fixture Operator 01");
    click(&mut view, EXPORT);
    view.get_by_label("Checking the runs…");
    view.state_mut().settle().await;
    frames(&mut view);
    view.get_by_label("Export this shop session?");
    view.get_by_label_contains("signs out every other session of the account");
    view.get_by_label_contains("Another operator is selling now.");
    assert!(view.query_by_label_contains("has a queued run").is_none());
    view.get_by_label(FIELD).type_text("export operator_01");
    frames(&mut view);
    view.get_by_label(SECRET).focus();
    view.step();
    view.get_by_label(SECRET).type_text(PASSPHRASE);
    frames(&mut view);
    assert!(
        view.state().sent().await.is_empty(),
        "not before the owner says so"
    );
    view.key_press(egui::Key::Enter);
    frames(&mut view);
    view.state_mut().settle().await;
    frames(&mut view);
    assert!(!view.state().dialog());
    view.get_by_label("Export queued · operator_01");
    view.get_by_label_contains("before 23 Dec 2026 10:05:00 WIB, it expires.");
    assert!(disabled(&view, EXPORT), "one job at a time");
    view.state_mut().pass(4).await;
    frames(&mut view);
    view.get_by_label("Export running · operator_01");
    view.state_mut().pass(4).await;
    frames(&mut view);
    view.get_by_label("Export finished · operator_01");
    assert!(!disabled(&view, EXPORT));
    let made = "operator_01.20261223-100000";
    assert_eq!(view.state_mut().names(), [made, OLDER]);
    view.get_by_label(r"%LOCALAPPDATA%\TaskBot\session-exports\operator_01\20261223-100000");
    let sent = view.state().sent().await;
    assert_eq!(sent.len(), 1);
    assert_eq!(sent[0]["path"], "operator_01");
    assert_eq!(sent[0]["body"].as_object().unwrap().len(), 3);
}

#[tokio::test]
async fn the_owner_can_still_stop_before_the_confirmation() {
    let mut view = Desk::asked(Scenario::Populated, "operator_01")
        .await
        .window(WIDE);
    click(&mut view, "Cancel");
    view.state_mut().pass(10).await;
    assert!(!view.state().dialog());
    assert!(view.state().sent().await.is_empty());
    assert_eq!(view.state_mut().state(), None);
    frames(&mut view);
    assert!(!disabled(&view, EXPORT));
}

/// operator_02 is selling in the fixture, and operator_03 has a queued run.
#[tokio::test]
async fn the_owner_hears_about_the_runs_first() {
    let mut desk = Desk::asked(Scenario::Populated, "operator_02").await;
    assert!(!desk.dialog(), "the run uses the same session");
    let mut view = desk.window(WIDE);
    view.get_by_label_contains("Nothing was started. The operator is selling");
    desk = Desk::asked(Scenario::Populated, "operator_03").await;
    view = desk.window(WIDE);
    view.get_by_label_contains("This operator has a queued run.");
    view.get_by_label_contains("Another operator is selling now.");
}

#[test]
fn a_quiet_backend_gets_no_warning_about_runs() {
    let text = view::effect(Runs::default());
    assert!(text.contains("manual sale") && text.contains("24 hours"));
    assert!(!text.contains("queued run") && !text.contains("selling now"));
}

// --- What can go wrong on the way ---------------------------------------------------------

/// Sending the request again would sign in to the shop for a second time.
#[tokio::test]
async fn a_lost_answer_is_looked_up_and_never_sent_again() {
    for (edge, arrived) in [
        (OwnerActionEdge::LostReply, true),
        (OwnerActionEdge::LostRequest, false),
    ] {
        let mut desk = Desk::started(Scenario::OwnerAction(edge)).await;
        desk.pass(10).await;
        assert!(desk.dialog() && desk.state().is_none());
        desk.send(Intent::OwnerAction(owner_action::Action::Check));
        desk.settle().await;
        assert_eq!(desk.screen().open(), arrived);
        desk.send(Intent::OwnerAction(owner_action::Action::Close));
        desk.pass(10).await;
        assert_eq!(desk.state(), arrived.then_some(State::Succeeded));
        assert_eq!(desk.sent().await.len(), 1);
    }
}

#[tokio::test]
async fn a_background_thread_that_ends_is_a_lost_answer() {
    let mut desk = Desk::started(Scenario::Populated).await;
    desk.pass(10).await;
    assert_eq!(desk.state(), Some(State::Succeeded));
    desk.ask("operator_01").await;
    let dialog = &mut desk.controller.drafts.owner_action;
    dialog.fill("export operator_01", PASSPHRASE);
    desk.send(Intent::OwnerAction(owner_action::Action::Confirm));
    let (_, request) = desk.controller.session_export_take_request().unwrap();
    assert!(matches!(request.kind, Kind::Send(_)) && desk.screen().busy());
    assert!(desk.state().is_none(), "the earlier export says nothing");
    desk.controller
        .session_export_reply(request.ticket, None, &clock(1));
    let mut view = desk.window(WIDE);
    view.get_by_label_contains("The request may have started.");
    click(&mut view, "Check what happened");
    view.state_mut().settle().await;
    frames(&mut view);
    view.get_by_label(owner_action::view::NOT_ARRIVED);
}

#[tokio::test]
async fn a_wrong_passphrase_starts_nothing() {
    let mut desk = Desk::asked(Scenario::Populated, "operator_01").await;
    desk.confirm("synthetic wrong phrase").await;
    desk.pass(10).await;
    assert!(desk.dialog() && desk.state().is_none() && !desk.screen().open());
}

#[tokio::test]
async fn an_answer_about_another_operator_or_job_is_not_shown() {
    let foreign = Scenario::SessionExport(SessionExportEdge::Foreign);
    let mut desk = Desk::started(foreign).await;
    assert!(desk.dialog() && desk.state().is_none(), "it says nothing");
    desk.send(Intent::OwnerAction(owner_action::Action::Check));
    desk.settle().await;
    desk.send(Intent::OwnerAction(owner_action::Action::Close));
    desk.pass(10).await;
    assert!(desk.screen().open() && desk.state().is_none());
}

#[tokio::test]
async fn a_job_that_is_no_longer_known_ends_the_wait() {
    let mut screen = Screen {
        access: Access::Ready,
        ..Screen::default()
    };
    screen.follow(JOB, Duration::ZERO);
    let api = Api::new(&fixture::serve_test(Scenario::Populated, now()).await).unwrap();
    let request = screen.tick(Duration::ZERO).unwrap();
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
async fn an_export_survives_navigation_and_lock_forgets_it() {
    let mut desk = Desk::asked(Scenario::Populated, "operator_01").await;
    let dialog = &mut desk.controller.drafts.owner_action;
    dialog.fill("export operator_01", PASSPHRASE);
    desk.send(Intent::OwnerAction(owner_action::Action::Confirm));
    desk.send(Intent::Navigate(Page::Dashboard));
    desk.pass(20).await;
    assert_eq!(desk.sent().await.len(), 1, "what was confirmed is sent");
    assert_eq!(desk.state(), Some(State::Queued), "no other page reads it");
    desk.send(Intent::Navigate(Page::ShopTools));
    desk.pass(4).await;
    assert_eq!(desk.state(), Some(State::Succeeded));

    desk.send(Intent::Lock);
    assert!(desk.state().is_none() && desk.names().is_empty());
    assert_eq!(desk.screen().access, Access::Unknown);
    desk.unlock();
    desk.pass(1).await;
    assert_eq!(desk.names().len(), 2, "the list still has it");
}

#[tokio::test]
async fn late_answers_from_before_a_lock_are_dropped() {
    let mut desk = Desk::new(Scenario::Populated).await;
    desk.act(Action::Choose("operator_01".into()));
    desk.act(Action::Export);
    let (token, request) = desk.controller.session_export_take_request().unwrap();
    let ticket = request.ticket;
    desk.send(Intent::Lock);
    let late = transport::execute(&desk.api, token.as_str(), request).await;
    desk.unlock();
    desk.controller
        .session_export_reply(ticket, Some(Box::new(late)), &clock(1));
    assert!(!desk.dialog());
    // The same for a page that was left: no dialog opens over another page.
    desk.pass(1).await;
    desk.act(Action::Choose("operator_01".into()));
    desk.act(Action::Export);
    let (token, request) = desk.controller.session_export_take_request().unwrap();
    let ticket = request.ticket;
    desk.send(Intent::Navigate(Page::Dashboard));
    let late = transport::execute(&desk.api, token.as_str(), request).await;
    desk.controller
        .session_export_reply(ticket, Some(Box::new(late)), &clock(1));
    assert!(!desk.dialog() && !desk.screen().busy());
    // Also while the next request of the same kind is on its way.
    let mut screen = Screen::default();
    let ticket = screen.tick(Duration::ZERO).unwrap().ticket;
    screen.lock();
    assert!(screen.tick(Duration::ZERO).is_some());
    let outcome = Outcome::Probed(Ok(()));
    screen.complete(Response { ticket, outcome }, Duration::ZERO);
    assert_eq!(screen.access, Access::Unknown);
}

// --- How an export ends -------------------------------------------------------------------

#[tokio::test]
async fn each_end_says_whether_taskbot_may_have_signed_in() {
    for (state, code, title, signed_in) in [
        (
            "failed",
            "export_failed",
            "Export failed · operator_01",
            true,
        ),
        (
            "interrupted",
            "worker_stopped",
            "Export interrupted · operator_01",
            true,
        ),
        (
            "refused",
            "operator_changed",
            "Export refused · operator_01",
            false,
        ),
        ("expired", "expired", "Export expired · operator_01", false),
    ] {
        let edge = SessionExportEdge::Ended(state, code);
        let mut desk = Desk::started(Scenario::SessionExport(edge)).await;
        desk.pass(10).await;
        assert_eq!(desk.names(), [OLDER]);
        assert_eq!(desk.sent().await.len(), 1, "nothing is tried again");
        let view = desk.window(WIDE);
        view.get_by_label(title);
        view.get_by_label(reason(code));
        let maybe = view
            .query_by_label_contains("It may have signed in")
            .is_some();
        let never = view
            .query_by_label_contains("TaskBot did not sign in")
            .is_some();
        assert_eq!((maybe, never), (signed_in, !signed_in), "{state}");
        assert!(
            !disabled(&view, EXPORT),
            "the owner decides about another try"
        );
    }
}

#[tokio::test]
async fn a_queued_export_blocks_another_one() {
    let queued = Scenario::SessionExport(SessionExportEdge::Queued);
    let mut desk = Desk::started(queued).await;
    desk.pass(20).await;
    assert_eq!(desk.state(), Some(State::Queued));
    desk.ask("operator_04").await;
    assert!(!desk.dialog());
    let view = desk.window(WIDE);
    assert!(disabled(&view, EXPORT));
}

#[test]
fn every_code_of_the_api_has_its_own_words() {
    let document: Value = serde_json::from_str(include_str!(
        "../../../../docs/api/openapi-all-switches.json"
    ))
    .unwrap();
    let schemas = &document["components"]["schemas"];
    let results = schemas["SessionExportResult"]["enum"].as_array().unwrap();
    assert!(results.len() > 15);
    let unknown = reason("");
    for code in results.iter().map(|code| code.as_str().unwrap()) {
        assert_eq!(reason(code) == unknown, code == "exported", "{code}");
    }
    // What the routes themselves refuse.
    let source = [
        include_str!("../../../../src/controllers/session_export_job.py"),
        include_str!("../../../../src/controllers/shop_login_jobs.py"),
    ]
    .concat();
    let mut found = 0;
    for code in source.split("code=\"").skip(1) {
        let code = code.split('"').next().unwrap();
        if code == "interrupted" {
            continue; // How a job ends, not what a route refuses.
        }
        let known = [reason(code), owner_action::reason(code)];
        let other = [unknown, owner_action::reason("")];
        assert!(known[0] != other[0] || known[1] != other[1], "{code}");
        found += 1;
    }
    assert_eq!(found, 7);
}

// --- The exports on this PC ---------------------------------------------------------------

#[tokio::test]
async fn an_export_is_deleted_after_a_second_question() {
    let mut view = Desk::new(Scenario::Populated).await.window(WIDE);
    view.get_by_label(
        "8 files with 14 cookies, 4 storage items from 2 sites, and 25 recorded requests.",
    );
    view.get_by_label(
        "Made 23 Dec 2026 07:00:00 WIB. TaskBot deletes it after 24 Dec 2026 07:00:00 WIB.",
    );
    click(&mut view, "Delete now");
    let keep = view.get_by_label("Keep them");
    assert!(keep.accesskit_node().is_focused(), "Enter must not delete");
    view.key_press(egui::Key::Enter);
    frames(&mut view);
    view.state_mut().settle().await;
    assert_eq!(view.state_mut().names(), [OLDER]);
    frames(&mut view);
    click(&mut view, "Delete now");
    click(&mut view, "Delete files");
    view.get_by_label("Deleting…");
    view.state_mut().settle().await;
    frames(&mut view);
    view.get_by_label(&format!("Export {OLDER} was deleted."));
    view.get_by_label_contains("No session export is stored.");
}

#[tokio::test]
async fn a_deletion_that_does_not_work_says_so() {
    let in_use = Scenario::SessionExport(SessionExportEdge::InUse);
    let mut desk = Desk::new(in_use).await;
    desk.act(Action::Discard(Some(OLDER.into())));
    desk.act(Action::Delete);
    desk.settle().await;
    assert_eq!(desk.names(), [OLDER]);
    let mut view = desk.window(WIDE);
    view.get_by_label(reason("session_export_in_use"));
    // The worker was faster.
    let mut desk = Desk::new(Scenario::Populated).await;
    for _ in 0..2 {
        desk.act(Action::Discard(Some(OLDER.into())));
        desk.act(Action::Delete);
        desk.settle().await;
    }
    view = desk.window(WIDE);
    view.get_by_label(reason("session_export_not_found"));
}

/// The worker deletes exports by itself, also while the owner is asked.
#[tokio::test]
async fn the_list_is_read_again_and_an_old_question_goes() {
    let mut desk = Desk::new(Scenario::Populated).await;
    desk.act(Action::Discard(Some(OLDER.into())));
    let gone = desk
        .api
        .delete(fixture::TOKEN, &["v1", "session-exports", OLDER])
        .await;
    assert!(gone.is_ok());
    desk.pass(30).await;
    assert_eq!(desk.names(), [OLDER]);
    desk.pass(40).await;
    assert!(desk.names().is_empty() && desk.screen().discard.is_none());
}

#[tokio::test]
async fn an_export_with_a_foreign_name_is_never_used() {
    for name in [
        r"operator_04\..\..\Windows.20261223-030000",
        "operator_04.20261223-0300",
        "operator_04.20261223-03000x",
        "operator_04.20261223_030000",
        "operator_04.20261223-030000.zip",
        "../operator_04.20261223-030000",
        "operator_04",
        ".20261223-030000",
        "C:.20261223-030000",
    ] {
        assert_eq!(folder::parts(name), None, "{name}");
    }
    assert_eq!(
        folder::parts(OLDER),
        Some(("operator_04", "20261223-070000"))
    );
    let hostile = Scenario::SessionExport(SessionExportEdge::Hostile);
    let mut desk = Desk::new(hostile).await;
    assert!(desk.screen().exports.is_none());
    let view = desk.window(WIDE);
    view.get_by_label_contains("Unexpected API response");
    assert!(view.query_by_label("Open folder").is_none());
}

#[test]
fn only_a_real_folder_of_an_export_is_opened() {
    let root = std::env::temp_dir().join(format!("taskbot-gui-exports-{}", Uuid::new_v4()));
    let operator = root.join("TaskBot").join("session-exports");
    let operator = operator.join("operator_04");
    let made = operator.join("20261223-070000");
    assert_eq!(folder::find(&root, OLDER), None);
    std::fs::create_dir_all(&made).unwrap();
    assert_eq!(folder::find(&root, OLDER), Some(made.clone()));
    assert_eq!(folder::find(&root, "operator_04.20261223-070001"), None);
    #[cfg(windows)]
    {
        // A junction needs no rights, so any program of this user could put one there.
        let target = root.join("elsewhere");
        std::fs::create_dir(&target).unwrap();
        std::fs::remove_dir(&made).unwrap();
        let link = std::process::Command::new("cmd")
            .args(["/c", "mklink", "/J"])
            .args([&made, &target])
            .output()
            .unwrap();
        assert!(link.status.success() && made.is_dir());
        assert_eq!(folder::find(&root, OLDER), None);
        std::fs::remove_dir(&made).unwrap();
    }
    std::fs::remove_dir_all(&root).unwrap();
}

#[tokio::test]
async fn the_folder_opens_only_beside_a_local_launcher() {
    for local in [true, false] {
        let mut desk = Desk::new(Scenario::Populated).await;
        desk.local = local;
        let view = desk.window(WIDE);
        assert_eq!(view.query_by_label("Open folder").is_some(), local);
        view.get_by_label(r"%LOCALAPPDATA%\TaskBot\session-exports\operator_04\20261223-070000");
    }
    let mut desk = Desk::new(Scenario::Populated).await;
    desk.screen().no_folder();
    let view = desk.window(WIDE);
    view.get_by_label(view::NO_FOLDER);
}

// --- A backend without exports ------------------------------------------------------------

#[tokio::test]
async fn the_page_says_why_there_are_no_exports() {
    for (edge, access, text) in [
        (SessionExportEdge::Off, Access::Off, view::OFF),
        (
            SessionExportEdge::NotInstalled,
            Access::NotInstalled,
            view::NOT_INSTALLED,
        ),
    ] {
        let mut desk = Desk::new(Scenario::SessionExport(edge)).await;
        assert_eq!(desk.screen().access, access);
        assert_eq!(desk.screen().wake(), None, "it is asked once");
        desk.act(Action::Choose("operator_01".into()));
        desk.act(Action::Export);
        assert!(!desk.screen().busy());
        let mut view = desk.window(WIDE);
        view.get_by_label(text);
        view.get_by_label("Open the guide");
        assert!(view.query_by_label(EXPORT).is_none());
        assert!(view.query_by_label("Exports on this PC").is_none());
        click(&mut view, "Check again");
        assert!(matches!(
            view.state_mut().controller.session_export_take_request(),
            Some((_, request)) if matches!(request.kind, Kind::Probe)
        ));
    }
}

#[tokio::test]
async fn a_folder_that_cannot_be_used_is_a_reason_and_not_an_empty_list() {
    let unavailable = Scenario::SessionExport(SessionExportEdge::Unavailable);
    let mut desk = Desk::new(unavailable).await;
    assert!(desk.screen().exports.is_none());
    let view = desk.window(WIDE);
    view.get_by_label(reason("session_exports_unavailable"));
    assert!(
        view.query_by_label_contains("No session export is stored")
            .is_none()
    );
}

/// The API can lose its switch while the worker still does the export.
#[tokio::test]
async fn a_switch_that_goes_off_does_not_answer_an_open_export() {
    let mut desk = Desk::started(Scenario::SessionExport(SessionExportEdge::Queued)).await;
    desk.screen().due = Duration::ZERO;
    let request = desk.screen().tick(Duration::from_secs(1)).unwrap();
    let lost = Response {
        ticket: request.ticket,
        outcome: Outcome::Job(Err(Failure::Off)),
    };
    desk.screen().complete(lost, Duration::from_secs(1));
    let view = desk.window(WIDE);
    view.get_by_label("TaskBot cannot tell what happened to the export.");
    view.get_by_label("Export queued · operator_01");
}

#[tokio::test]
async fn an_unreachable_backend_is_asked_again_later() {
    let mut screen = Screen::default();
    let request = screen.tick(Duration::ZERO).unwrap();
    screen.abandon(request.ticket, Duration::ZERO);
    assert_eq!(screen.access, Access::Unknown);
    assert!(
        screen
            .notice
            .as_ref()
            .unwrap()
            .1
            .contains(Problem::Response.label())
    );
    assert!(screen.tick(Duration::from_secs(9)).is_none());
    assert_eq!(screen.wake(), Some(Duration::from_secs(10)));
    assert!(screen.tick(Duration::from_secs(10)).is_some());
}

/// An old failure must not stand above a list that was read since.
#[tokio::test]
async fn a_failure_goes_with_the_next_answer() {
    let second = Duration::from_secs;
    let mut screen = Screen::default();
    let done = |screen: &mut Screen, now, outcome| {
        let ticket = screen.tick(second(now)).unwrap().ticket;
        screen.complete(Response { ticket, outcome }, second(now));
    };
    let lost = || Failure::Problem(Problem::Response);
    done(&mut screen, 10, Outcome::Probed(Err(lost())));
    assert!(screen.notice.is_some());
    done(&mut screen, 20, Outcome::Probed(Ok(())));
    assert!(screen.notice.is_none());
    done(&mut screen, 20, Outcome::Listed(Err(lost())));
    assert!(screen.listed.is_some());
    done(&mut screen, 30, Outcome::Listed(Ok(vec![])));
    assert!(screen.listed.is_none());
    // How a deletion ended is news until the owner does something else.
    screen.listed = Some((crate::status::Tone::Good, "deleted".into()));
    done(&mut screen, 90, Outcome::Listed(Ok(vec![])));
    assert!(screen.listed.is_some());
}

#[tokio::test]
async fn only_the_visible_page_asks_the_backend() {
    let mut controller = Controller::default();
    controller.drafts.token.push_str(fixture::TOKEN);
    controller.dispatch(Intent::Unlock, &clock(0));
    controller.advance(&clock(0), true);
    assert!(
        controller.session_export_take_request().is_none(),
        "Dashboard"
    );
    controller.dispatch(Intent::Navigate(Page::ShopTools), &clock(1));
    controller.advance(&clock(1), false);
    assert!(controller.session_export_take_request().is_none(), "hidden");
    controller.advance(&clock(1), true);
    assert!(controller.session_export_take_request().is_some());
}

// --- In a small window --------------------------------------------------------------------

#[tokio::test]
async fn everything_fits_the_smallest_window() {
    let mut desk = Desk::started(Scenario::Populated).await;
    desk.pass(10).await;
    let size = egui::vec2(720., 520.);
    let view = desk.window(size);
    for text in [
        EXPORT,
        "Export finished · operator_01",
        "8 files with 14 cookies, 4 storage items from 2 sites, and 25 recorded requests.",
        "Open folder",
        "Delete now",
    ] {
        for node in view.query_all_by_label(text) {
            let rect = node.rect();
            assert!(
                rect.left() >= 0. && rect.right() <= size.x,
                "{text} {rect:?}"
            );
        }
    }
}
