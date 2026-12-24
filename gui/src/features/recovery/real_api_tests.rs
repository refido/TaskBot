//! The recovery page against the real API, database, journals and worker handler.
//!
//! `tests/contract/test_gui_recovery_postgres.py` starts each test, serves the API and
//! answers every `ask`. The page is drawn in egui's headless test window: a click here
//! presses the drawn button, but no Windows window opens.

use std::time::Duration;

use chrono::{DateTime, Utc};
use eframe::egui::{self, accesskit::Role};
use egui_kittest::{
    Harness,
    kittest::{By, NodeT, Queryable},
};
use uuid::Uuid;

use crate::{
    client::Api,
    controller::{Clock, Completion, Controller, Intent, Payload, Poll},
    model::{Page, Problem},
    read::{Data, Query as ReadQuery},
    recovery::{self, Query, Reply, Step},
    shell, transport,
};

const UNSURE: &str = "Recovery response uncertain. Checking job status without resubmitting.";
const NO_JOB: &str = "No recovery job found. Refresh and verify the event before resubmitting.";
const QUEUED: &str = "Queued. The worker handles recovery between runs.";
const LOST: &str = "Not sure the request arrived.";
const GONE: &str = "TaskBot no longer lists this event as open. It may already have a decision, or its \
                    journal cannot be read now. Check the refreshed events before you decide again.";
const OFF: &str =
    "The API does not offer corrections now. TASKBOT_REKAP_MANUAL_CORRECTION may be off.";
const DONE: &str = "Recovery completed. Refreshing events.";

/// Ask the Python side for a fact or an action. It answers with one line.
fn ask(what: &str) -> String {
    println!("\nGUI_RECOVERY_ASK {what}");
    let mut answer = String::new();
    std::io::stdin().read_line(&mut answer).unwrap();
    assert!(!answer.is_empty(), "nobody answered: {what}");
    answer.trim().to_owned()
}

fn job(reply: Reply) -> (Uuid, String) {
    match reply {
        Reply::Job(job) => (job.job_id, job.status),
        Reply::CorrectionJob(job) => (job.job_id, job.status),
        _ => panic!("the API sent no job"),
    }
}

/// One open TaskBot window on the Recovery page.
struct Window {
    api: Api,
    token: String,
    view: Harness<'static, Controller>,
    opened: DateTime<Utc>,
    elapsed: Duration,
}

impl Window {
    async fn open() -> Self {
        let origin = std::env::var("TASKBOT_GUI_REHEARSAL_ORIGIN").expect("the rehearsal's API");
        let port: u16 = origin
            .strip_prefix("http://127.0.0.1:")
            .and_then(|port| port.parse().ok())
            .expect("a literal loopback origin");
        assert!(port != 0 && port != 8765, "never the live API");
        let token = std::env::var("TASKBOT_GUI_REHEARSAL_TOKEN").expect("the synthetic token");
        let opened = Utc::now();
        let start = move || Clock {
            elapsed: Duration::ZERO,
            utc: opened,
        };
        let mut controller = Controller::default();
        controller.drafts.token.push_str(&token);
        controller.dispatch(Intent::Unlock, &start());
        controller.dispatch(Intent::Navigate(Page::Recovery), &start());
        let view = Harness::builder()
            .with_size(egui::vec2(1250., 3200.))
            .build_state(
                move |ctx, controller: &mut Controller| {
                    for intent in
                        shell::render(ctx, &controller.model, &mut controller.drafts, None)
                    {
                        controller.dispatch(intent, &start());
                    }
                },
                controller,
            );
        let mut window = Self {
            api: Api::new(&origin).unwrap(),
            token,
            view,
            opened,
            elapsed: Duration::ZERO,
        };
        assert_eq!(window.read().await, Query::Refresh(None));
        window
    }

    fn clock(&self) -> Clock {
        Clock {
            elapsed: self.elapsed,
            utc: self.opened,
        }
    }

    /// Send the page's next request over HTTP, without showing the page its reply yet. The
    /// page reads again after 30 seconds, so every request comes 31 seconds later.
    async fn send(&mut self) -> (Poll, Result<Payload, Problem>) {
        self.elapsed += Duration::from_secs(31);
        let clock = self.clock();
        let poll = self.view.state_mut().advance(&clock, true).unwrap();
        let result = transport::request(&self.api, &poll).await;
        (poll, result)
    }

    fn receive(&mut self, poll: Poll, result: Result<Payload, Problem>) -> Query {
        let ReadQuery::Recovery(query) = poll.query else {
            panic!("the page left Recovery");
        };
        let clock = self.clock();
        self.view.state_mut().complete(
            Completion {
                session: poll.session,
                generation: poll.generation,
                day: poll.day,
                result,
            },
            &clock,
        );
        self.view.run();
        query
    }

    async fn read(&mut self) -> Query {
        let (poll, result) = self.send().await;
        self.receive(poll, result)
    }

    /// Send the next request, but lose its reply. Returns the job it made and the request.
    async fn lose_the_reply(&mut self) -> (Uuid, Query) {
        let (poll, result) = self.send().await;
        let Ok(Payload::Read(data)) = result else {
            panic!("the API refused the request");
        };
        let Data::Recovery(reply) = *data else {
            panic!("not a recovery reply");
        };
        let (id, status) = job(*reply);
        assert_eq!(status, "queued");
        (id, self.receive(poll, Err(Problem::Unreachable)))
    }

    /// Send exactly the same request again, behind the page's back.
    async fn repeat(&self, query: &Query) -> (Uuid, String) {
        let reply = recovery::transport::read(&self.api, &self.token, query.clone()).await;
        job(reply.expect("the same job"))
    }

    /// Send the next request, but lose whatever the API answers.
    async fn lose_any_reply(&mut self) -> Query {
        let (poll, _) = self.send().await;
        self.receive(poll, Err(Problem::Unreachable))
    }

    #[track_caller]
    fn click(&mut self, label: &str) {
        self.view.run();
        let button = self.view.get_by_label(label);
        assert!(!button.accesskit_node().is_disabled(), "disabled: {label}");
        button.click();
        self.view.run();
    }

    #[track_caller]
    fn see(&self, label: &str) {
        assert!(self.shows(label), "the page does not show: {label}");
    }

    fn shows(&self, label: &str) -> bool {
        self.view.query_all(By::new().label(label)).next().is_some()
    }

    /// Open the event of the customer with these last four digits.
    async fn review(&mut self, digits: &str) {
        let state = &self.view.state().model.recovery;
        let operator = &state.inventory.as_ref().unwrap().operators[0];
        let index = operator
            .events
            .iter()
            .position(|event| event.last_four_digits.as_deref() == Some(digits))
            .expect("the event is listed");
        let id = operator.events[index].event_id;
        let label = format!("Review event {} for {}", index + 1, operator.operator_id);
        self.click(&label);
        assert_eq!(self.read().await, Query::Refresh(Some(id)));
    }

    fn enter_receipt(&mut self, wib: &str) {
        self.view.get_by_role(Role::TextInput).focus();
        self.view.run();
        self.view.get_by_role(Role::TextInput).type_text(wib);
        self.view.run();
    }

    /// The worker has answered: follow the job, then read the events again.
    async fn finish(&mut self, notice: &str) {
        assert!(matches!(self.read().await, Query::Job(_)));
        self.see(notice);
        assert_eq!(self.read().await, Query::Refresh(None));
    }

    /// The API refused this window's decision, and the page never sends it again.
    async fn refused(&mut self) {
        assert!(matches!(self.read().await, Query::Submit(..)));
        self.see(UNSURE);
        assert!(matches!(self.read().await, Query::Job(_)));
        self.see(NO_JOB);
    }

    fn step(&self) -> Step {
        let state = &self.view.state().model.recovery;
        state.correction.as_ref().unwrap().step
    }

    /// Tick every check that the page asks for.
    fn tick_all(&mut self) {
        let state = &self.view.state().model.recovery;
        let preview = state.correction.as_ref().unwrap().preview.as_ref().unwrap();
        let checks = preview.required_checks.clone();
        assert!(!checks.is_empty());
        for check in checks {
            self.click(recovery::check_text(&check));
        }
    }
}

#[tokio::test]
#[ignore = "Requires the isolated API and worker of test_gui_recovery_postgres.py"]
async fn owner_decisions_reach_the_worker_once() {
    let mut owner = Window::open().await;
    let mut during = Window::open().await;
    let mut late = Window::open().await;

    // Two other windows review the same sale before the owner decides it.
    for other in [&mut during, &mut late] {
        other.review("0001").await;
        other.click("Record no sale");
    }

    // A verified sale. Its reply gets lost, so the page follows the job and sends no second
    // decision. The API answers the same request again with the same job.
    owner.review("0001").await;
    let sold_at = ask("receipt 0001");
    owner.enter_receipt(&sold_at);
    owner.click("Record verified sale");
    owner.see(&format!("Record a verified sale at {sold_at} +07:00?"));
    owner.click("Confirm decision");
    let (sale, again) = owner.lose_the_reply().await;
    owner.see(UNSURE);
    assert_eq!(owner.read().await, Query::Job(sale));
    owner.see(QUEUED);
    let repeated = owner.repeat(&again).await;
    assert_eq!(repeated, (sale, "queued".to_owned()));

    // A conflicting decision while the sale is queued, and a stale one after it is recorded.
    during.click("Confirm decision");
    during.refused().await;
    ask("work");
    late.click("Confirm decision");
    assert!(matches!(late.read().await, Query::Submit(..)));
    late.see(GONE);
    assert!(!late.shows(UNSURE) && !late.shows("Confirm decision"));
    assert_eq!(late.read().await, Query::Refresh(None));
    assert!(!late.shows("Event evidence"));
    owner.finish(DONE).await;
    let repeated = owner.repeat(&again).await;
    assert_eq!(repeated, (sale, "succeeded".to_owned()));

    // No sale.
    owner.review("0002").await;
    owner.click("Record no sale");
    owner.see("Continue only if Rekap Penjualan shows no sale for this attempt.");
    owner.click("Confirm decision");
    assert!(matches!(owner.read().await, Query::Submit(..)));
    owner.see(QUEUED);
    ask("work");
    owner.finish(DONE).await;

    // A sale that is recorded but not delivered. The drain delivers it.
    owner.review("0003").await;
    let sold_at = ask("receipt 0003");
    owner.enter_receipt(&sold_at);
    owner.click("Record verified sale");
    owner.click("Confirm decision");
    assert!(matches!(owner.read().await, Query::Submit(..)));
    ask("work with a broken delivery");
    owner
        .finish("Delivery uncertain. Refresh and check Rekap and pending outcomes before acting.")
        .await;
    owner.see("Pending delivery");
    owner.review("0003").await;
    owner.click("Deliver recorded outcomes");
    owner.click("Confirm decision");
    assert!(matches!(owner.read().await, Query::Submit(..)));
    ask("work");
    owner.finish(DONE).await;
    owner.see("No outstanding journal events.");
}

#[tokio::test]
#[ignore = "Requires the isolated API and worker of test_gui_recovery_postgres.py"]
async fn a_manual_no_sale_is_corrected_once() {
    const REVIEW: &str = "Review customer ****0001 for operator operator_01";
    let mut owner = Window::open().await;

    // Too early: the page names the wait and keeps Continue off.
    owner.click(REVIEW);
    assert!(matches!(owner.read().await, Query::Preview(_)));
    owner.see("Wait until 60 minutes after the attempt, then check Rekap again.");
    owner.tick_all();
    let button = owner.view.get_by_label("Continue");
    assert!(button.accesskit_node().is_disabled());
    owner.click("Cancel");
    ask("an hour later");

    // A third window only has the list open.
    let mut list = Window::open().await;

    // Two windows reach the last confirmation with the same evidence.
    let mut other = Window::open().await;
    for window in [&mut owner, &mut other] {
        window.click(REVIEW);
        assert!(matches!(window.read().await, Query::Preview(_)));
        window.tick_all();
        window.click("Continue");
    }

    // The switch is turned off meanwhile. That 404 says nothing about the event.
    ask("switch off");
    other.click("Record no sale");
    let Query::Correct(unsure) = other.read().await else {
        panic!("expected a correction");
    };
    other.see(LOST);
    other.see(OFF);
    assert!(!other.shows(GONE));
    list.click(REVIEW);
    assert!(matches!(list.read().await, Query::Preview(_)));
    list.see("Correction read failed. Resource unavailable");
    assert!(!list.shows(GONE));
    list.click("Cancel");
    ask("switch on");

    // The evidence changes first: the page shows the new evidence and asks again.
    ask("new evidence");
    owner.click("Record no sale");
    assert!(matches!(owner.read().await, Query::Correct(_)));
    owner.see("The evidence changed since your review. Review it again.");
    assert!(owner.step() == Step::Review);
    owner.tick_all();
    owner.click("Continue");
    owner.click("Record no sale");

    // A reply gets lost. The owner's button sends the same request and gets the same job.
    let (correction, _) = owner.lose_the_reply().await;
    owner.see(LOST);
    assert!(!owner.shows(OFF) && !owner.shows(GONE));
    owner.click("Check what happened");
    let Query::Correct(request) = owner.read().await else {
        panic!("expected the same correction again");
    };
    assert_eq!(request.key, correction);
    owner.see("Waiting for the worker");

    // The other window asks what happened to its own request, and meets the queued correction.
    other.click("Check what happened");
    assert_eq!(other.read().await, Query::Correct(unsure));
    other.see("Another correction for this event is in progress.");

    ask("work");
    assert_eq!(owner.read().await, Query::CorrectionJob(correction));
    owner.see("No sale recorded. Report and batch corrected.");
    owner.see("Operator operator_01 can run again.");
    owner.click("Close");
    assert_eq!(owner.read().await, Query::Refresh(None));
    owner.see("Nothing needs your decision.");
    owner.see("No outstanding journal events.");

    // It still shows the old review of the settled sale. While its reply is lost, nobody knows
    // what happened. Then the API says that the event is gone, and the page says so too.
    other.click("Continue");
    other.click("Record no sale");
    let Query::Correct(first) = other.lose_any_reply().await else {
        panic!("expected a correction");
    };
    other.see(LOST);
    assert!(!other.shows(GONE));
    other.click("Check what happened");
    assert_eq!(other.read().await, Query::Correct(first));
    other.see(GONE);
    assert!(!other.shows(LOST) && !other.shows("Check what happened"));
    assert_eq!(other.read().await, Query::Refresh(None));
    other.see("Nothing needs your decision.");
    other.click("Close");
    assert!(!other.shows(GONE) && !other.shows("Review changes"));

    // The old list still offers the review. The message stays through a refresh until it is closed.
    list.click(REVIEW);
    assert!(matches!(list.read().await, Query::Preview(_)));
    list.see(GONE);
    list.click("Refresh recovery");
    assert_eq!(list.read().await, Query::Refresh(None));
    list.see("Nothing needs your decision.");
    list.see(GONE);
    list.click("Close");
    assert!(!list.shows(GONE));
}
