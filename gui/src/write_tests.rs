use std::time::Duration;

use chrono::Utc;
use eframe::egui::{self, accesskit::Role};
use egui_kittest::{
    Harness,
    kittest::{By, Queryable},
};
use zeroize::Zeroizing;

use crate::{
    client::Api,
    controller::{
        BrowseIntent, Clock, Completion, Controller, EditIntent, Intent, WriteAction, WriteJob,
        write_policy::SettingsBaseline,
    },
    edit::{FieldIssue, Form},
    fixture::{self, Scenario},
    model::{Page, Problem},
    read::{Data, WaitTime, Waits},
    shell, transport, wire, write_transport,
};

struct Flow {
    controller: Controller,
    api: Api,
    seconds: u64,
}

impl Flow {
    async fn fixture(scenario: Scenario) -> Self {
        Self::new(&fixture::serve_test(scenario, Utc::now()).await)
    }

    fn new(origin: &str) -> Self {
        let api = Api::new(origin).unwrap();
        let mut this = Self {
            controller: Controller::default(),
            api,
            seconds: 0,
        };
        this.unlock();
        this
    }

    fn unlock(&mut self) {
        self.controller.drafts.token.push_str(fixture::TOKEN);
        self.send(Intent::Unlock);
    }

    fn clock(&self) -> Clock {
        Clock {
            elapsed: Duration::from_secs(self.seconds),
            utc: Utc::now(),
        }
    }

    fn send(&mut self, intent: Intent) {
        let clock = self.clock();
        self.controller.dispatch(intent, &clock);
    }

    fn edit(&mut self, intent: EditIntent) {
        self.send(Intent::Edit(intent));
    }

    async fn refresh(&mut self) {
        self.seconds += 65;
        let clock = self.clock();
        let poll = self
            .controller
            .advance(&clock, true)
            .expect("expected a read");
        let result = transport::request(&self.api, &poll).await;
        self.controller.complete(
            Completion {
                session: poll.session,
                generation: poll.generation,
                day: poll.day,
                result,
            },
            &clock,
        );
    }

    async fn do_write(&mut self, job: WriteJob) {
        let reply = write_transport::perform(&self.api, job).await;
        self.controller.complete_write(reply, &self.clock());
    }

    async fn confirm(&mut self) {
        self.edit(EditIntent::Confirm);
        let job = self
            .controller
            .take_write()
            .expect("explicit confirmation should dispatch a write");
        self.do_write(job).await;
    }

    async fn choose(&mut self, id: &str) {
        self.send(Intent::Browse(BrowseIntent::PasteSurface));
        self.refresh().await;
        self.edit(EditIntent::ChooseOperator(id.into()));
        self.refresh().await;
        assert!(self.controller.model.intake_verified());
    }
}

async fn settings_conflict(flow: &mut Flow, step: impl Fn(&'static str)) {
    flow.send(Intent::Navigate(Page::Settings));
    flow.refresh().await;
    flow.edit(EditIntent::Open(Form::Settings));
    let (original, etag) = flow.api.settings(fixture::TOKEN).await.ok().unwrap();
    let baseline = SettingsBaseline::capture(etag);
    flow.controller.drafts.settings.limited = original.max_concurrent_accounts.is_none();
    flow.controller.drafts.settings.concurrency = 3;
    flow.edit(EditIntent::Preview);
    assert_eq!(flow.controller.model.editor.review.len(), 1);
    assert_eq!(flow.controller.model.editor.review[0].field, "Concurrency");
    let concurrent_jitter = if original.customer_update_jitter_seconds == 0.25 {
        0.5
    } else {
        0.25
    };
    let concurrent = wire::SettingsPatch {
        customer_update_jitter_seconds: Some(concurrent_jitter),
        ..Default::default()
    };
    let (changed, _) = flow
        .api
        .patch_settings(fixture::TOKEN, &baseline, &concurrent)
        .await
        .ok()
        .unwrap();
    assert_eq!(changed.version, original.version + 1);
    step("ifMatchPatch");
    flow.edit(EditIntent::Confirm);
    let job = flow.controller.take_write().unwrap();
    let WriteAction::Settings(header, body) = &job.action else {
        panic!("expected conditional settings patch");
    };
    assert_eq!(header.if_match(), baseline.if_match());
    let encoded = serde_json::to_value(body).unwrap();
    assert_eq!(encoded.as_object().unwrap().len(), 1);
    if original.max_concurrent_accounts.is_none() {
        assert_eq!(encoded["max_concurrent_accounts"], 3);
    } else {
        assert!(
            encoded
                .get("max_concurrent_accounts")
                .is_some_and(|value| value.is_null())
        );
    }
    flow.edit(EditIntent::Confirm);
    assert!(flow.controller.take_write().is_none());
    flow.do_write(job).await;
    assert_eq!(
        flow.controller
            .model
            .editor
            .conflict
            .as_ref()
            .unwrap()
            .version,
        changed.version
    );
    step("forced412");
    flow.edit(EditIntent::Confirm);
    assert!(
        flow.controller.take_write().is_none(),
        "412 must not automatically send"
    );
    flow.edit(EditIntent::ReapplySettings);
    assert_eq!(flow.controller.drafts.settings.jitter, concurrent_jitter);
    assert!(flow.controller.take_write().is_none());
    flow.edit(EditIntent::Preview);
    flow.confirm().await;
    let Some(Data::Settings(saved)) = &flow.controller.model.read else {
        panic!("expected saved settings");
    };
    assert_eq!(saved.version, changed.version + 1);
    assert_eq!(saved.jitter, concurrent_jitter);
    if original.max_concurrent_accounts.is_some() {
        assert_eq!(saved.concurrency, None);
    }
    step("explicitReapply");
}

#[tokio::test]
async fn conditional_preview_412_and_explicit_reapply() {
    settings_conflict(&mut Flow::fixture(Scenario::Populated).await, |_| {}).await;
}

#[tokio::test]
async fn settings_confirm_requires_preview_of_the_current_draft() {
    let mut flow = Flow::fixture(Scenario::Populated).await;
    flow.send(Intent::Navigate(Page::Settings));
    flow.refresh().await;
    flow.edit(EditIntent::Open(Form::Settings));
    flow.controller.drafts.settings.headless = false;
    flow.edit(EditIntent::Preview);
    assert!(!flow.controller.model.editor.review.is_empty());
    flow.controller.drafts.settings.jitter = 0.5;
    flow.edit(EditIntent::Confirm);
    assert!(flow.controller.take_write().is_none());
    flow.edit(EditIntent::Preview);
    flow.confirm().await;
    assert_eq!(flow.controller.model.editor.notice, Some("Settings saved."));
}

#[tokio::test]
async fn a_stale_or_locked_session_cannot_send_and_dismiss_sends_nothing() {
    let mut flow = Flow::fixture(Scenario::Populated).await;
    flow.send(Intent::Navigate(Page::Operators));
    flow.refresh().await;
    flow.edit(EditIntent::Open(Form::CreateOperator));
    flow.controller.drafts.operator.id = "operator_fixture".into();
    flow.controller.drafts.operator.name = "Fixture Operator".into();
    for problem in [
        Some(Problem::Unreachable),
        Some(Problem::DatabaseUnavailable),
        None,
    ] {
        flow.controller.model.problem = problem;
        flow.controller.model.stale = problem.is_none();
        flow.edit(EditIntent::Confirm);
        assert!(flow.controller.take_write().is_none());
    }
    flow.controller.model.stale = false;
    flow.edit(EditIntent::Dismiss);
    flow.edit(EditIntent::Confirm);
    assert!(flow.controller.take_write().is_none());
    flow.send(Intent::Lock);
    flow.edit(EditIntent::Open(Form::CreateOperator));
    flow.edit(EditIntent::Confirm);
    assert!(flow.controller.take_write().is_none());
}

async fn create_and_credential(flow: &mut Flow, id: &str, step: impl Fn(&'static str)) {
    flow.send(Intent::Navigate(Page::Operators));
    flow.refresh().await;
    flow.edit(EditIntent::Open(Form::CreateOperator));
    flow.controller.drafts.operator.id = id.into();
    flow.controller.drafts.operator.name = "Synthetic rehearsal operator".into();
    flow.confirm().await;
    assert_eq!(
        flow.controller.model.editor.notice,
        Some("Operator created.")
    );
    step("operatorCreated");
    flow.refresh().await;
    flow.edit(EditIntent::Open(Form::EditOperator));
    flow.controller.drafts.operator.name.push_str(" updated");
    flow.confirm().await;
    flow.refresh().await;
    let Some(Data::Operator(row)) = &flow.controller.model.read else {
        panic!("operator is missing");
    };
    assert!(row.name.ends_with("updated"));
    step("operatorPatched");
    flow.edit(EditIntent::Open(Form::Credentials));
    assert!(
        flow.controller.drafts.credentials.email.is_empty()
            && flow.controller.drafts.credentials.pin.is_empty()
    );
    flow.controller
        .drafts
        .credentials
        .email
        .push_str("synthetic.operator@example.invalid");
    flow.controller.drafts.credentials.pin.push_str("123456");
    flow.edit(EditIntent::Confirm);
    let job = flow.controller.take_write().unwrap();
    assert!(
        flow.controller.drafts.credentials.email.is_empty()
            && flow.controller.drafts.credentials.pin.is_empty()
    );
    flow.do_write(job).await;
    assert_eq!(
        flow.controller.model.editor.notice,
        Some("Credentials updated.")
    );
    flow.refresh().await;
    let Some(Data::Operator(row)) = &flow.controller.model.read else {
        panic!("operator is missing");
    };
    assert!(row.has_credentials);
    step("credentialsUpdated");
}

#[tokio::test]
async fn operator_write_results_and_credential_fields_clear_on_every_exit() {
    let mut flow = Flow::fixture(Scenario::Populated).await;
    create_and_credential(&mut flow, "operator_fixture", |_| {}).await;
    for intent in [Intent::Edit(EditIntent::Dismiss), Intent::Lock] {
        flow.edit(EditIntent::Open(Form::Credentials));
        flow.controller
            .drafts
            .credentials
            .email
            .push_str("synthetic.operator@example.invalid");
        flow.controller.drafts.credentials.pin.push_str("123456");
        flow.send(intent);
        assert!(
            flow.controller.drafts.credentials.email.is_empty()
                && flow.controller.drafts.credentials.pin.is_empty()
        );
        flow.unlock();
        flow.send(Intent::Browse(BrowseIntent::Operator(
            "operator_fixture".into(),
        )));
        flow.refresh().await;
    }
    flow.edit(EditIntent::Open(Form::DeleteOperator));
    flow.confirm().await;
    assert_eq!(
        flow.controller.model.editor.notice,
        Some("Operator deleted.")
    );
    flow.send(Intent::Browse(BrowseIntent::Operator("operator_01".into())));
    flow.refresh().await;
    flow.edit(EditIntent::Open(Form::DeleteOperator));
    flow.confirm().await;
    assert_eq!(
        flow.controller.model.editor.notice,
        Some("Operator deactivated because it has history.")
    );
}

fn numbers() -> String {
    let value = format!("{:016}", 9217);
    format!("{value},,{value}, invalid")
}

async fn submit(flow: &mut Flow, id: &str) -> WriteJob {
    flow.choose(id).await;
    flow.controller.drafts.incoming_paste = Some(Zeroizing::new(numbers()));
    flow.send(Intent::AcceptPaste);
    flow.edit(EditIntent::ReviewBatch);
    // Even a stale confirm action must still be gated by reconciliation.
    flow.controller.model.editor.batch_confirm = true;
    flow.edit(EditIntent::SubmitBatch);
    assert!(
        flow.controller.take_write().is_none(),
        "reconcile before enqueueing intake"
    );
    flow.edit(EditIntent::Reconciled);
    flow.edit(EditIntent::ReviewBatch);
    flow.edit(EditIntent::Dismiss);
    flow.edit(EditIntent::SubmitBatch);
    assert!(
        flow.controller.take_write().is_none(),
        "dismissed confirmation must not enqueue"
    );
    flow.edit(EditIntent::ReviewBatch);
    flow.edit(EditIntent::SubmitBatch);
    let job = flow.controller.take_write().unwrap();
    flow.edit(EditIntent::SubmitBatch);
    assert!(
        flow.controller.take_write().is_none(),
        "duplicate click must not enqueue"
    );
    job
}

#[tokio::test]
async fn lost_batch_reply_requires_explicit_exact_key_replay() {
    let mut flow = Flow::fixture(Scenario::LostBatchReply).await;
    let job = submit(&mut flow, "operator_01").await;
    let WriteAction::Batch(body) = &job.action else {
        panic!()
    };
    let key = body.idempotency_key().to_owned();
    flow.do_write(job).await;
    assert!(flow.controller.model.editor.batch_ambiguous);
    assert!(flow.controller.take_write().is_none());
    flow.edit(EditIntent::ReplayBatch);
    assert!(
        flow.controller.take_write().is_none(),
        "stale intake cannot replay"
    );
    flow.refresh().await;
    assert!(
        flow.controller.take_write().is_none(),
        "reads must never trigger replay"
    );
    assert_eq!(
        flow.controller
            .model
            .editor
            .intake
            .as_ref()
            .unwrap()
            .open_batches
            .len(),
        2
    );
    let intake = flow.controller.model.editor.intake.take();
    flow.edit(EditIntent::ReplayBatch);
    assert!(
        flow.controller.take_write().is_none(),
        "unverified intake cannot replay"
    );
    flow.controller.model.editor.intake = intake;
    flow.controller.model.editor.batch_ambiguous = false;
    flow.edit(EditIntent::ReplayBatch);
    assert!(
        flow.controller.take_write().is_none(),
        "replay also needs an ambiguous result"
    );
    flow.controller.model.editor.batch_ambiguous = true;
    flow.edit(EditIntent::ReplayBatch);
    let replay = flow.controller.take_write().unwrap();
    let WriteAction::Batch(body) = &replay.action else {
        panic!()
    };
    assert!(
        body.idempotency_key() == key
            && body.text() == numbers()
            && body.operator() == "operator_01"
    );
    flow.do_write(replay).await;
    let result = flow.controller.model.editor.batch_result.as_ref().unwrap();
    assert!(result.replayed);
    assert_eq!(result.batch.skipped, 3);
    assert_eq!(result.batch.pending, 1);
    let id = result.batch.id;
    flow.edit(EditIntent::ReplayBatch);
    assert!(
        flow.controller.take_write().is_none(),
        "a definite success cannot replay"
    );
    flow.edit(EditIntent::OpenCreatedBatch);
    flow.refresh().await;
    let Some(Data::Batch(detail)) = &flow.controller.model.read else {
        panic!()
    };
    assert_eq!(detail.batch.id, id);
}

#[tokio::test]
async fn lock_drops_the_ambiguous_batch_key_and_warns_after_an_interrupted_write() {
    let mut flow = Flow::fixture(Scenario::LostBatchReply).await;
    let first = submit(&mut flow, "operator_01").await;
    let WriteAction::Batch(batch) = &first.action else {
        panic!()
    };
    let key = batch.idempotency_key().to_owned();
    flow.do_write(first).await;
    assert!(flow.controller.model.editor.batch_ambiguous);
    flow.send(Intent::Lock);
    flow.unlock();
    assert!(flow.controller.model.local_notice.is_none());
    let new = submit(&mut flow, "operator_01").await;
    let WriteAction::Batch(batch) = &new.action else {
        panic!()
    };
    assert_ne!(key, batch.idempotency_key());
    flow.send(Intent::Lock);
    flow.unlock();
    assert!(flow.controller.model.local_notice.is_some_and(|notice| {
        notice.contains("A save was in progress") && notice.contains("existing open batches")
    }));
    let late = write_transport::not_sent(new);
    flow.controller.complete_write(late, &flow.clock());
    assert!(flow.controller.model.local_notice.is_some());
    assert!(!flow.controller.model.editor.busy);
    assert!(!flow.controller.model.editor.batch_ambiguous);
}

#[tokio::test]
async fn corrected_drafts_keep_their_buffers_and_batch_delete_refreshes_conflict() {
    for scenario in [Scenario::BatchValidation, Scenario::BatchBodyLimit] {
        let mut flow = Flow::fixture(scenario).await;
        let job = submit(&mut flow, "operator_01").await;
        flow.do_write(job).await;
        assert!(flow.controller.model.paste.text.as_str() == numbers());
        if matches!(scenario, Scenario::BatchValidation) {
            assert_eq!(flow.controller.model.editor.issues[0].position, Some(2));
        }
    }
    let mut flow = Flow::fixture(Scenario::BatchInUse).await;
    flow.send(Intent::Navigate(Page::Batches));
    flow.refresh().await;
    let Some(Data::Batches(rows)) = &flow.controller.model.read else {
        panic!()
    };
    let id = rows[0].id;
    flow.send(Intent::Browse(BrowseIntent::Batch(id)));
    flow.refresh().await;
    flow.edit(EditIntent::Open(Form::DeleteBatch(id)));
    flow.edit(EditIntent::Dismiss);
    flow.edit(EditIntent::Confirm);
    assert!(flow.controller.take_write().is_none());
    flow.edit(EditIntent::Open(Form::DeleteBatch(id)));
    flow.confirm().await;
    assert_eq!(
        flow.controller.model.editor.notice,
        Some("The batch is in use. Its current state is being refreshed.")
    );
    flow.refresh().await;
    assert!(matches!(&flow.controller.model.read,Some(Data::Batch(row)) if row.batch.id==id));
}

#[tokio::test]
async fn settings_validation_uses_the_exact_field() {
    let mut flow = Flow::fixture(Scenario::Populated).await;
    flow.send(Intent::Navigate(Page::Settings));
    flow.refresh().await;
    flow.edit(EditIntent::Open(Form::Settings));
    flow.controller.drafts.settings.shop_url = "not a url".into();
    flow.edit(EditIntent::Preview);
    flow.confirm().await;
    assert_eq!(flow.controller.model.editor.issues[0].field, "Shop URL");
    assert_eq!(flow.controller.drafts.settings.shop_url, "not a url");
}

// --- Wait times (#25, DEC-107) -----------------------------------------------------------

async fn open_settings(scenario: Scenario) -> Flow {
    let mut flow = Flow::fixture(scenario).await;
    flow.send(Intent::Navigate(Page::Settings));
    flow.refresh().await;
    flow
}

/// Draws the page as the app does, at the smallest window or a larger one.
fn drawn(flow: Flow, size: [f32; 2]) -> Harness<'static, Controller> {
    let mut harness = Harness::builder().with_size(size).build_state(
        |ctx, controller: &mut Controller| {
            let _ = shell::render(ctx, &controller.model, &mut controller.drafts, None);
        },
        flow.controller,
    );
    harness.run();
    harness
}

fn typed(flow: &mut Flow, texts: [&str; 4]) {
    for (draft, text) in flow.controller.drafts.settings.waits.iter_mut().zip(texts) {
        draft.text = text.into();
    }
}

#[tokio::test]
async fn an_invalid_wait_is_announced_before_it_is_saved_as_the_default() {
    let mut flow = open_settings(Scenario::Populated).await;
    flow.edit(EditIntent::Open(Form::Settings));
    flow.edit(EditIntent::Preview);
    assert!(flow.controller.model.editor.review.is_empty());

    typed(&mut flow, ["7.5", "synthetic-secret", "99", "5.0"]);
    flow.controller.drafts.settings.headless = false;
    flow.edit(EditIntent::Preview);
    let review: Vec<_> = flow
        .controller
        .model
        .editor
        .review
        .iter()
        .map(|change| (change.field, &*change.before, &*change.after))
        .collect();
    assert_eq!(
        review,
        [
            ("Headless", "true", "false"),
            ("Puzzle result wait", "3.5 s", "7.5 s"),
            (
                "Puzzle picture wait",
                "5 s",
                "5 s (the default, because the value typed is not allowed)"
            ),
            (
                "Sale result wait",
                "17.5 s",
                "10 s (the default, because the value typed is not allowed)"
            ),
        ]
    );
    flow.edit(EditIntent::Confirm);
    let job = flow.controller.take_write().unwrap();
    let WriteAction::Settings(_, patch) = &job.action else {
        panic!("expected a settings patch");
    };
    assert_eq!(
        serde_json::to_value(patch).unwrap(),
        serde_json::json!({
            "headless": false,
            "wait_puzzle_result_seconds": 7.5,
            "wait_puzzle_image_seconds": null,
            "wait_sale_result_seconds": 99.0,
        })
    );
    flow.do_write(job).await;
    assert_eq!(flow.controller.model.editor.notice, Some("Settings saved."));
    // The next read has no warnings any more, but the owner still needs them.
    flow.refresh().await;
    let Some(Data::Settings(saved)) = &flow.controller.model.read else {
        panic!("expected the saved settings");
    };
    let Waits::Known(waits) = &saved.waits else {
        panic!("expected the wait times");
    };
    let seconds: Vec<_> = waits.iter().map(|wait| wait.seconds).collect();
    assert_eq!(seconds, [7.5, 5., 10., 5.]);
    let page = drawn(flow, [1100., 760.]);
    for words in [
        "Settings saved.",
        "Puzzle picture wait: that value is not allowed, so the default of 5 s was saved.",
        "Sale result wait: that value is not allowed, so the default of 10 s was saved.",
        "7.5 s. Suggested when slow: 6 to 8 s",
        "10 s (default). Suggested when slow: 15 to 20 s",
    ] {
        page.get_by_label(words);
    }
    assert!(page.query(By::new().label_contains("synthetic")).is_none());

    // The next change starts without the old warnings.
    let mut flow = open_settings(Scenario::Populated).await;
    flow.edit(EditIntent::Open(Form::Settings));
    typed(&mut flow, ["", "5", "17.5", "5"]);
    flow.edit(EditIntent::Preview);
    flow.confirm().await;
    assert_eq!(flow.controller.model.editor.replaced.len(), 1);
    flow.refresh().await;
    flow.edit(EditIntent::Open(Form::Settings));
    typed(&mut flow, ["8", "5", "17.5", "5"]);
    flow.edit(EditIntent::Preview);
    flow.confirm().await;
    assert!(flow.controller.model.editor.replaced.is_empty());
}

/// Also run against the real API by `isolated_gui_api_rehearsal`.
async fn wait_round_trip(flow: &mut Flow, step: impl Fn(&'static str)) {
    flow.send(Intent::Navigate(Page::Settings));
    flow.refresh().await;
    flow.edit(EditIntent::Open(Form::Settings));
    typed(flow, ["7.5", "7,5", "99", "12"]);
    flow.edit(EditIntent::Preview);
    flow.confirm().await;
    assert_eq!(flow.controller.model.editor.notice, Some("Settings saved."));
    assert_eq!(
        flow.controller.model.editor.replaced,
        [(WaitTime::PuzzlePicture, 5.), (WaitTime::SaleResult, 10.)]
    );
    flow.refresh().await;
    let Some(Data::Settings(saved)) = &flow.controller.model.read else {
        panic!("expected the saved settings");
    };
    let Waits::Known(waits) = &saved.waits else {
        panic!("expected the wait times");
    };
    let read: Vec<_> = waits.iter().map(|wait| (wait.time, wait.seconds)).collect();
    assert_eq!(
        read,
        [
            (WaitTime::PuzzleResult, 7.5),
            (WaitTime::PuzzlePicture, 5.),
            (WaitTime::SaleResult, 10.),
            (WaitTime::LoginStock, 12.),
        ]
    );
    step("waitTimes");
}

#[tokio::test]
async fn waits_are_saved_and_read_again() {
    wait_round_trip(&mut Flow::fixture(Scenario::Populated).await, |_| {}).await;
}

#[tokio::test]
async fn the_wait_fields_show_their_range_and_follow_the_keyboard() {
    for size in [[1100., 760.], [720., 520.]] {
        let mut flow = open_settings(Scenario::Populated).await;
        flow.edit(EditIntent::Open(Form::Settings));
        let mut form = drawn(flow, size);
        for words in [
            "Default 3.5 s. Suggested for a slow connection or shop: 6 to 8 s. At most 10 s.",
            "Default 5 s. Suggested for a slow connection or shop: 10 to 15 s. At most 20 s.",
            "Default 10 s. Suggested for a slow connection or shop: 15 to 20 s. At most 30 s.",
            "Default 5 s. Suggested for a slow connection or shop: 10 to 20 s. At most 30 s.",
        ] {
            form.get_by_label(words);
        }
        form.get_by_label_contains("A longer wait does not prove that no sale happened.");
        assert!(form.query_by_label_contains("Enter a number").is_none());

        let field = |name| By::new().label(name).role(Role::TextInput);
        form.get(field("Puzzle result wait")).focus();
        form.run();
        for name in ["Puzzle picture wait", "Sale result wait"] {
            form.key_press(egui::Key::Tab);
            form.run();
            assert!(form.get(field(name)).is_focused(), "{name} at {size:?}");
        }
        form.key_press_modifiers(egui::Modifiers::COMMAND, egui::Key::A);
        form.get(field("Sale result wait")).type_text("7,5");
        form.run();
        assert_eq!(form.state().drafts.settings.waits[2].text, "7,5");
        form.get_by_label(
            "Enter a number from 10 to 30, with a point for decimals. Otherwise the default of 10 s is saved.",
        );
    }
}

#[tokio::test]
async fn a_conflict_keeps_the_waits_that_were_typed() {
    let mut flow = open_settings(Scenario::Populated).await;
    flow.edit(EditIntent::Open(Form::Settings));
    let (_, etag) = flow.api.settings(fixture::TOKEN).await.ok().unwrap();
    let elsewhere = wire::SettingsPatch {
        wait_login_stock_seconds: Some(Some(12.)),
        wait_sale_result_seconds: Some(Some(20.)),
        ..Default::default()
    };
    let baseline = SettingsBaseline::capture(etag);
    let answer = flow
        .api
        .patch_settings(fixture::TOKEN, &baseline, &elsewhere)
        .await;
    assert!(answer.is_ok());
    typed(&mut flow, ["6", "5", "wrong", "5"]);
    flow.edit(EditIntent::Preview);
    flow.confirm().await;
    assert!(flow.controller.model.editor.conflict.is_some());
    assert!(flow.controller.model.editor.replaced.is_empty());
    flow.edit(EditIntent::ReapplySettings);
    let texts: Vec<_> = flow
        .controller
        .drafts
        .settings
        .waits
        .iter()
        .map(|draft| draft.text.clone())
        .collect();
    assert_eq!(texts, ["6", "5", "wrong", "12"]);
    flow.edit(EditIntent::Preview);
    flow.confirm().await;
    let Some(Data::Settings(saved)) = &flow.controller.model.read else {
        panic!("expected the saved settings");
    };
    let Waits::Known(waits) = &saved.waits else {
        panic!("expected the wait times");
    };
    let seconds: Vec<_> = waits.iter().map(|wait| wait.seconds).collect();
    assert_eq!(seconds, [6., 5., 10., 12.]);
    assert_eq!(saved.version, 3);
}

#[tokio::test]
async fn without_the_migration_the_page_says_what_to_do() {
    let mut flow = open_settings(Scenario::ReadOnly).await;
    let (_, etag) = flow.api.settings(fixture::TOKEN).await.ok().unwrap();
    let patch = wire::SettingsPatch {
        wait_sale_result_seconds: Some(Some(20.)),
        ..Default::default()
    };
    // The columns can also be removed while the form is open.
    flow.edit(EditIntent::Open(Form::Settings));
    assert!(flow.controller.drafts.settings.waits.is_empty());
    flow.controller.model.editor.busy = true;
    let job = WriteJob {
        session: flow.controller.session(),
        token: std::sync::Arc::new(Zeroizing::new(fixture::TOKEN.into())),
        action: WriteAction::Settings(SettingsBaseline::capture(etag), Box::new(patch)),
    };
    flow.do_write(job).await;
    assert!(
        flow.controller
            .model
            .editor
            .notice
            .is_some_and(|notice| notice.contains("013-wait-times.sql"))
    );
    flow.edit(EditIntent::Dismiss);
    flow.refresh().await;
    let page = drawn(flow, [720., 520.]);
    page.get_by_label(
        "Runs use the defaults. To change them, apply the database migration 013-wait-times.sql first.",
    );
    assert!(page.query_by_label("Sale result wait").is_none());
}

#[tokio::test]
async fn an_api_from_before_the_waits_shows_none() {
    let flow = open_settings(Scenario::Populated).await;
    let (settings, _) = flow.api.settings(fixture::TOKEN).await.ok().unwrap();
    let mut older = serde_json::to_value(settings).unwrap();
    older
        .as_object_mut()
        .unwrap()
        .retain(|field, _| !field.starts_with("wait_") && field != "warnings");
    let older = serde_json::from_value(older).unwrap();
    let mut flow = flow;
    flow.controller.model.read = Some(Data::Settings(crate::read_transport::settings_view(
        older,
        "\"1\"".into(),
        vec![],
    )));
    let page = drawn(flow, [1100., 760.]);
    page.get_by_label("Pacing interval");
    assert!(page.query_by_label("Wait times").is_none());
}

#[test]
fn credential_and_settings_forms_expose_named_controls_without_raw_pin() {
    let pin = "synthetic-pin-probe";
    let mut controller = Controller::default();
    controller.model.unlocked = true;
    controller.model.page = Page::Operators;
    controller.model.editor.form = Some(Form::Credentials);
    controller.model.last_success = Some(Utc::now());
    controller.drafts.credentials.pin.push_str(pin);
    let mut harness = Harness::builder()
        .with_size(egui::vec2(1100.0, 760.0))
        .build_state(
            |ctx, controller: &mut Controller| {
                let _ = shell::render(ctx, &controller.model, &mut controller.drafts, None);
            },
            controller,
        );
    let email = harness.get_by_label("Email");
    email.focus();
    harness.run();
    harness.key_press(egui::Key::Tab);
    harness.run();
    let pin_widget = harness.get(By::new().label("PIN").role(Role::PasswordInput));
    assert!(pin_widget.is_focused());
    assert!(pin_widget.value().is_none_or(|value| !value.contains(pin)));
    assert!(harness.query(By::new().label_contains(pin)).is_none());
    harness.get_by_label("Save credentials");
    let mut controller = Controller::default();
    controller.model.unlocked = true;
    controller.model.page = Page::Settings;
    controller.model.editor.form = Some(Form::Settings);
    controller.model.editor.issues = vec![FieldIssue {
        field: "Shop URL",
        position: None,
        reason: "Enter an HTTPS URL or a local HTTP URL.",
    }];
    let mut harness = Harness::builder()
        .with_size(egui::vec2(1100.0, 760.0))
        .build_state(
            |ctx, controller: &mut Controller| {
                let _ = shell::render(ctx, &controller.model, &mut controller.drafts, None);
            },
            controller,
        );
    harness.get_by_label("Shop URL — Enter an HTTPS URL or a local HTTP URL.");
    harness.get_by_label("Shop URL").focus();
    harness.run();
    harness.key_press(egui::Key::Tab);
    harness.run();
    assert!(
        harness
            .get(By::new().label("Headless").role(Role::CheckBox))
            .is_focused()
    );
    harness.get_by_label("Concurrency").click();
    harness.run();
    harness.get_by_label("No configured limit");
    harness.get_by_label("Set limit");
}

#[tokio::test]
#[ignore = "Requires the isolated harness-owned API and cluster slot"]
async fn isolated_gui_api_rehearsal() {
    let step = |name| println!("GUI_REHEARSAL_STEP {name} pass");
    let origin = std::env::var("TASKBOT_GUI_REHEARSAL_ORIGIN").expect("harness API origin");
    let port: u16 = origin
        .strip_prefix("http://127.0.0.1:")
        .and_then(|port| port.parse().ok())
        .expect("literal harness origin");
    assert!(port != 0 && port != 8765);
    let db = std::env::var("TASKBOT_GUI_REHEARSAL_DB_NAME").expect("verified disposable database");
    let suffix = db
        .strip_prefix("taskbot_quota_test_")
        .expect("disposable DB name");
    assert!(
        (8..=12).contains(&suffix.len())
            && suffix
                .bytes()
                .all(|byte| byte.is_ascii_hexdigit() && !byte.is_ascii_uppercase())
    );
    let mut flow = Flow::new(&origin);
    settings_conflict(&mut flow, step).await;
    wait_round_trip(&mut flow, step).await;
    let operator = "operator_gui_probe";
    create_and_credential(&mut flow, operator, step).await;
    let job = submit(&mut flow, operator).await;
    let WriteAction::Batch(body) = &job.action else {
        panic!()
    };
    let (created, _, is_new) = flow
        .api
        .create_batch(fixture::TOKEN, body)
        .await
        .ok()
        .unwrap();
    assert!(is_new && created.counts.skipped == 3 && created.pending_count == 1);
    step("batch201AndSkipCounts");
    // Reproduce a successful write with a discarded reply. The controller sees
    // only the transport ambiguity and can send again only by explicit intent.
    flow.controller.complete_write(
        crate::controller::WriteCompletion {
            session: job.session,
            result: Err(crate::controller::WriteIssue::Uncertain(
                Problem::Unreachable,
            )),
            batch: match job.action {
                WriteAction::Batch(batch) => Some(batch),
                _ => None,
            },
        },
        &flow.clock(),
    );
    flow.refresh().await;
    flow.edit(EditIntent::ReplayBatch);
    let replay = flow.controller.take_write().expect("explicit replay");
    flow.do_write(replay).await;
    let result = flow.controller.model.editor.batch_result.as_ref().unwrap();
    assert!(result.replayed && result.batch.id == created.batch_id);
    step("sameKeyReplay200");
    flow.edit(EditIntent::OpenCreatedBatch);
    flow.refresh().await;
    flow.edit(EditIntent::Open(Form::DeleteBatch(created.batch_id)));
    flow.confirm().await;
    assert_eq!(flow.controller.model.editor.notice, Some("Batch deleted."));
    step("delete204");
    assert!(
        matches!(flow.api.batch(fixture::TOKEN,created.batch_id).await,Err(crate::client::Error::Http {status,..}) if status.as_u16()==404)
    );
    step("get404");
    println!(
        "GUI rehearsal passed: conditional settings, operator and credentials, skip counts, exact replay, and batch removal"
    );
}

// --- P3 · settings-history limit (G04, Parity Q6) ---------------------------------------

#[test]
fn history_limit_choices_stay_within_the_route_range() {
    use crate::edit::{HISTORY_LIMITS, HistoryLimit};
    // `GET /v1/settings/history` accepts `limit` from 1 to 1000 (default 50).
    assert!(!HISTORY_LIMITS.is_empty());
    for &rows in HISTORY_LIMITS {
        assert!((1..=1000).contains(&rows), "{rows}");
        assert_eq!(HistoryLimit::new(rows).map(HistoryLimit::rows), Some(rows));
    }
    assert!(HISTORY_LIMITS.windows(2).all(|pair| pair[0] < pair[1]));
    assert!(HISTORY_LIMITS.contains(&1000));
    for rows in [0, 7, 49, 1001, 5000, u16::MAX] {
        assert_eq!(HistoryLimit::new(rows), None, "{rows}");
    }
}

#[tokio::test]
async fn history_transport_sends_only_the_chosen_limit() {
    use crate::edit::HistoryLimit;
    use axum::{extract::RawQuery, http::HeaderMap, routing::get};
    use std::sync::{Arc, Mutex};

    type Seen = Arc<Mutex<Vec<(Option<String>, Option<String>)>>>;
    let seen: Seen = Arc::default();
    let record = Arc::clone(&seen);
    let router = axum::Router::new().route(
        "/v1/settings/history",
        get(move |RawQuery(query): RawQuery, headers: HeaderMap| {
            let record = Arc::clone(&record);
            async move {
                let auth = headers
                    .get("authorization")
                    .and_then(|value| value.to_str().ok())
                    .map(str::to_owned);
                record.lock().unwrap().push((query, auth));
                axum::Json(Vec::<wire::SettingsChange>::new())
            }
        }),
    );
    let listener = fixture::bind(0).await.unwrap();
    let port = listener.local_addr().unwrap().port();
    tokio::spawn(async move { axum::serve(listener, router).await.unwrap() });
    let api = Api::new(&format!("http://127.0.0.1:{port}")).unwrap();

    // No choice keeps today's request: no query string, so the server default applies.
    assert!(
        write_transport::settings_history(&api, fixture::TOKEN, None)
            .await
            .is_ok()
    );
    assert!(
        write_transport::settings_history(&api, fixture::TOKEN, HistoryLimit::new(250))
            .await
            .is_ok()
    );
    assert!(
        write_transport::settings_history(&api, fixture::TOKEN, HistoryLimit::new(1000))
            .await
            .is_ok()
    );
    let bearer = Some(format!("Bearer {}", fixture::TOKEN));
    assert_eq!(
        *seen.lock().unwrap(),
        [
            (None, bearer.clone()),
            (Some("limit=250".into()), bearer.clone()),
            (Some("limit=1000".into()), bearer),
        ]
    );
}

#[tokio::test]
async fn history_limit_is_kept_until_lock_and_rereads_settings() {
    use crate::edit::HistoryLimit;

    let mut flow = Flow::fixture(Scenario::ReadOnly).await;
    flow.send(Intent::Navigate(Page::Settings));
    flow.refresh().await;
    assert!(matches!(
        flow.controller.model.read,
        Some(Data::Settings(_))
    ));
    assert_eq!(flow.controller.model.editor.history_limit, None);

    // Choosing the current value does not reload.
    flow.edit(EditIntent::HistoryLimit(None));
    assert!(flow.controller.advance(&flow.clock(), true).is_none());

    // A new choice is remembered and reloads Settings at once, keeping the shown data.
    let chosen = HistoryLimit::new(250);
    flow.edit(EditIntent::HistoryLimit(chosen));
    assert_eq!(flow.controller.model.editor.history_limit, chosen);
    assert!(matches!(
        flow.controller.model.read,
        Some(Data::Settings(_))
    ));
    let poll = flow
        .controller
        .advance(&flow.clock(), true)
        .expect("a new history limit reloads Settings");
    // Settings, with or without a history limit once the read path is registered.
    assert!(format!("{:?}", poll.query).starts_with("Settings"));
    let result = transport::request(&flow.api, &poll).await;
    flow.controller.complete(
        crate::controller::Completion {
            session: poll.session,
            generation: poll.generation,
            day: poll.day,
            result,
        },
        &flow.clock(),
    );

    // Opening and dismissing the settings form keeps the choice for this session.
    // With the form open, a new choice is stored but does not reload under the form.
    flow.edit(EditIntent::Open(Form::Settings));
    let while_open = HistoryLimit::new(100);
    flow.edit(EditIntent::HistoryLimit(while_open));
    assert_eq!(flow.controller.model.editor.history_limit, while_open);
    assert!(flow.controller.advance(&flow.clock(), true).is_none());
    assert!(flow.controller.model.editor.form == Some(Form::Settings));
    assert!(matches!(
        flow.controller.model.read,
        Some(Data::Settings(_))
    ));
    flow.edit(EditIntent::HistoryLimit(chosen));
    flow.edit(EditIntent::Dismiss);
    flow.send(Intent::Navigate(Page::Operators));
    flow.send(Intent::Navigate(Page::Settings));
    assert_eq!(flow.controller.model.editor.history_limit, chosen);

    // Locking ends the session and forgets it; a locked controller ignores the intent.
    flow.send(Intent::Lock);
    assert_eq!(flow.controller.model.editor.history_limit, None);
    flow.edit(EditIntent::HistoryLimit(HistoryLimit::new(500)));
    assert_eq!(flow.controller.model.editor.history_limit, None);
}

#[test]
fn history_limit_selector_is_labelled_and_reports_the_choice() {
    use crate::{edit::HistoryLimit, model::Model};

    struct State {
        model: Model,
        intents: Vec<Intent>,
    }
    let model = Model {
        unlocked: true,
        ..Model::default()
    };
    let mut harness = Harness::builder()
        .with_size(egui::vec2(800.0, 600.0))
        .build_state(
            |ctx, state: &mut State| {
                egui::CentralPanel::default().show(ctx, |ui| {
                    crate::edit::view::history_limit(ui, &state.model, 50, &mut state.intents);
                });
            },
            State {
                model,
                intents: vec![],
            },
        );
    assert_eq!(
        harness
            .get_by_label("Settings history rows")
            .value()
            .as_deref(),
        Some("Server default (50)")
    );
    harness.get_by_label("The newest 50 changes are shown. Older changes may exist.");
    harness.get_by_label("Settings history rows").click();
    harness.run();
    harness.get_by_label("1000 changes");
    harness.get_by_label("250 changes").click();
    harness.run();
    let chosen: Vec<_> = harness
        .state()
        .intents
        .iter()
        .filter_map(|intent| match intent {
            Intent::Edit(EditIntent::HistoryLimit(limit)) => Some(*limit),
            _ => None,
        })
        .collect();
    assert_eq!(chosen, [HistoryLimit::new(250)]);

    // Fewer rows than the limit means the whole history is shown.
    let mut model = Model::default();
    model.editor.history_limit = HistoryLimit::new(100);
    let harness = Harness::builder()
        .with_size(egui::vec2(800.0, 600.0))
        .build_state(
            |ctx, state: &mut State| {
                egui::CentralPanel::default().show(ctx, |ui| {
                    crate::edit::view::history_limit(ui, &state.model, 3, &mut state.intents);
                });
            },
            State {
                model,
                intents: vec![],
            },
        );
    assert_eq!(
        harness
            .get_by_label("Settings history rows")
            .value()
            .as_deref(),
        Some("100 changes")
    );
    assert!(
        harness
            .query_by_label_contains("Older changes may exist")
            .is_none()
    );
}

#[tokio::test]
async fn chosen_history_limit_reaches_the_settings_read() {
    use crate::{controller::Poll, edit::HistoryLimit, model::wib, read::Query};
    use axum::{extract::OriginalUri, routing::get};
    use std::sync::{Arc, Mutex};

    let mut flow = Flow::fixture(Scenario::ReadOnly).await;
    flow.send(Intent::Navigate(Page::Settings));
    let first = flow.controller.advance(&flow.clock(), true).unwrap();
    assert_eq!(first.query, Query::Settings);
    let result = transport::request(&flow.api, &first).await;
    flow.controller.complete(
        crate::controller::Completion {
            session: first.session,
            generation: first.generation,
            day: first.day,
            result,
        },
        &flow.clock(),
    );
    let chosen = HistoryLimit::new(500).unwrap();
    flow.edit(EditIntent::HistoryLimit(Some(chosen)));
    let poll = flow.controller.advance(&flow.clock(), true).unwrap();
    assert_eq!(poll.query, Query::SettingsWithHistory(chosen));

    let seen: Arc<Mutex<Vec<String>>> = Arc::default();
    let (a, b) = (Arc::clone(&seen), Arc::clone(&seen));
    let router = axum::Router::new()
        .route(
            "/v1/settings",
            get(move |OriginalUri(uri): OriginalUri| async move {
                a.lock().unwrap().push(uri.to_string());
                (
                    [("etag", "\"1\"")],
                    axum::Json(serde_json::json!({
                        "url_application": "http://127.0.0.1:9100",
                        "headless": true,
                        "mask_nik": true,
                        "max_concurrent_accounts": null,
                        "customer_update_min_interval_seconds": 0.0,
                        "customer_update_jitter_seconds": 0.0,
                        "max_batch_size": 100,
                        "batch_retention_days": 7,
                        "max_attempts": 3,
                        "database_queue_enabled": false,
                        "version": 1,
                        "updated_at": "2026-12-05T00:00:00Z"
                    })),
                )
            }),
        )
        .route(
            "/v1/settings/history",
            get(move |OriginalUri(uri): OriginalUri| async move {
                b.lock().unwrap().push(uri.to_string());
                axum::Json(Vec::<wire::SettingsChange>::new())
            }),
        );
    let listener = fixture::bind(0).await.unwrap();
    let port = listener.local_addr().unwrap().port();
    tokio::spawn(async move { axum::serve(listener, router).await.unwrap() });
    let api = Api::new(&format!("http://127.0.0.1:{port}")).unwrap();
    let poll_for = |query| Poll {
        query,
        summary: Default::default(),
        numbers: false,
        finished_totals: Default::default(),
        generation: 1,
        session: 1,
        token: Arc::new(Zeroizing::new(fixture::TOKEN.into())),
        day: wib(Utc::now()).date_naive(),
    };
    for query in [Query::Settings, Query::SettingsWithHistory(chosen)] {
        let data = crate::read_transport::read(&api, &poll_for(query)).await;
        assert!(matches!(data, Ok(Data::Settings(_))));
    }
    let mut seen = seen.lock().unwrap().clone();
    seen.sort();
    assert_eq!(
        seen,
        [
            "/v1/settings",
            "/v1/settings",
            "/v1/settings/history",
            "/v1/settings/history?limit=500",
        ]
    );
}

// ---------------------------------------------------------------------------
// Database queue switch (Parity Q7, DB6, G04). A separate card; never part of
// the normal settings save.
// ---------------------------------------------------------------------------

mod queue_switch {
    use super::*;
    use crate::edit::QueueGate;

    async fn seed_database_runs(origin: &str, count: usize) {
        let http = reqwest::Client::new();
        for n in 0..count {
            let response = http
                .post(format!("{origin}/v1/operators/operator_0{}/runs", n + 1))
                .bearer_auth(fixture::TOKEN)
                .header("Idempotency-Key", format!("seed-key-{n:04}"))
                .json(&serde_json::json!({"source": "database_queue"}))
                .send()
                .await
                .unwrap();
            assert!(response.status().is_success());
        }
    }

    async fn open(scenario: Scenario, database_runs: usize) -> Flow {
        let origin = fixture::serve_test(scenario, Utc::now()).await;
        seed_database_runs(&origin, database_runs).await;
        let mut flow = Flow::new(&origin);
        flow.controller.model.editor.queue_switch_gate = QueueGate(true);
        flow.send(Intent::Navigate(Page::Settings));
        flow.refresh().await;
        flow
    }

    impl Flow {
        async fn prepare(&mut self, target: bool) {
            self.edit(EditIntent::QueueSwitchStart(target));
            let job = self.controller.take_write().expect("prepare job");
            assert!(matches!(
                job.action,
                WriteAction::QueueSwitchPrepare(wanted) if wanted == target
            ));
            self.do_write(job).await;
        }

        fn switch_job(&mut self) -> Option<WriteJob> {
            self.edit(EditIntent::QueueSwitchConfirm);
            self.controller.take_write()
        }

        async fn queued_database_runs(&self) -> usize {
            self.api
                .runs(fixture::TOKEN, None, 100)
                .await
                .ok()
                .unwrap()
                .iter()
                .filter(|run| {
                    run.status == wire::RunStatus::Queued
                        && matches!(run.source, wire::RunSource::DatabaseQueue)
                })
                .count()
        }
    }

    fn only_switch(job: &WriteJob, enabled: bool) -> String {
        let WriteAction::QueueSwitch(_, patch) = &job.action else {
            panic!("expected the queue switch write");
        };
        let body = serde_json::to_value(patch).unwrap();
        assert_eq!(
            body,
            serde_json::json!({ "database_queue_enabled": enabled }),
            "the switch is the only field sent"
        );
        body.to_string()
    }

    fn database_enabled(flow: &Flow) -> bool {
        let Some(Data::Settings(settings)) = &flow.controller.model.read else {
            panic!("expected settings");
        };
        settings.database_queue
    }

    #[tokio::test]
    async fn switch_is_unavailable_while_the_gate_is_off() {
        let mut flow = Flow::fixture(Scenario::Populated).await;
        flow.send(Intent::Navigate(Page::Settings));
        flow.refresh().await;
        flow.controller.model.editor.queue_switch_gate = QueueGate(false);
        flow.edit(EditIntent::QueueSwitchStart(true));
        assert!(flow.controller.take_write().is_none());
        assert!(flow.controller.model.editor.queue_switch.is_none());
        flow.edit(EditIntent::QueueSwitchConfirm);
        assert!(flow.controller.take_write().is_none());
    }

    #[tokio::test]
    async fn turning_on_states_the_effect_and_sends_only_the_switch() {
        let mut flow = open(Scenario::Populated, 0).await;
        assert!(!database_enabled(&flow));
        flow.prepare(true).await;
        let review = flow.controller.model.editor.queue_switch.as_ref().unwrap();
        assert!(review.target && !review.current);
        assert_eq!(review.confirmations, 0);
        let job = flow.switch_job().expect("one confirmation turns it on");
        only_switch(&job, true);
        let WriteAction::QueueSwitch(baseline, _) = &job.action else {
            unreachable!()
        };
        let (_, etag) = flow.api.settings(fixture::TOKEN).await.ok().unwrap();
        assert_eq!(baseline.if_match(), etag, "If-Match is the fresh version");
        flow.do_write(job).await;
        assert!(database_enabled(&flow));
        assert!(flow.controller.model.editor.queue_switch.is_none());
        assert_eq!(
            flow.controller.model.editor.notice,
            Some("Database queue turned on. Database runs can now be queued.")
        );
    }

    #[tokio::test]
    async fn turning_off_lists_runs_needs_two_confirmations_and_cancels_them() {
        let mut flow = open(Scenario::RunQueue, 2).await;
        assert!(database_enabled(&flow));
        assert_eq!(flow.queued_database_runs().await, 2);
        flow.prepare(false).await;
        let review = flow.controller.model.editor.queue_switch.as_ref().unwrap();
        // The fixture also has a queued batch run, which must not be listed.
        assert_eq!(review.runs.len(), 2);
        let mut operators: Vec<_> = review.runs.iter().map(|r| r.operator_id.clone()).collect();
        operators.sort();
        assert_eq!(operators, ["operator_01", "operator_02"]);
        assert!(!review.runs_truncated);

        assert!(
            flow.switch_job().is_none(),
            "first confirmation sends nothing"
        );
        let review = flow.controller.model.editor.queue_switch.as_ref().unwrap();
        assert_eq!(review.confirmations, 1);
        assert_eq!(flow.queued_database_runs().await, 2);

        let job = flow.switch_job().expect("second confirmation sends");
        only_switch(&job, false);
        flow.do_write(job).await;
        assert!(!database_enabled(&flow));
        assert_eq!(flow.queued_database_runs().await, 0);
        assert!(flow.controller.model.editor.queue_switch.is_none());
        assert_eq!(
            flow.controller.model.editor.notice,
            Some("Database queue turned off. Queued database runs were cancelled.")
        );
    }

    #[tokio::test]
    async fn stale_version_shows_server_state_and_needs_a_fresh_review() {
        let mut flow = open(Scenario::RunQueue, 1).await;
        flow.prepare(false).await;
        let baseline = flow
            .controller
            .model
            .editor
            .queue_switch
            .as_ref()
            .unwrap()
            .baseline
            .clone();
        let concurrent = wire::SettingsPatch {
            headless: Some(false),
            ..Default::default()
        };
        let (changed, _) = flow
            .api
            .patch_settings(fixture::TOKEN, &baseline, &concurrent)
            .await
            .ok()
            .unwrap();
        assert!(flow.switch_job().is_none());
        let job = flow.switch_job().expect("sent with the old version");
        flow.do_write(job).await;
        let review = flow.controller.model.editor.queue_switch.as_ref().unwrap();
        let server = review.conflict.as_ref().expect("server state shown");
        assert_eq!(server.version, changed.version);
        assert!(server.enabled);
        assert_eq!(review.confirmations, 0);
        assert!(database_enabled(&flow), "nothing was written");
        // A 412 never resends by itself, and confirming is blocked until reviewed,
        // however many times it is pressed.
        assert!(flow.switch_job().is_none());
        assert!(flow.switch_job().is_none());
        assert!(flow.switch_job().is_none());
        // Reapply reviews again against the server state, then confirms twice.
        flow.prepare(false).await;
        let review = flow.controller.model.editor.queue_switch.as_ref().unwrap();
        assert!(review.conflict.is_none());
        assert!(flow.switch_job().is_none());
        let job = flow.switch_job().unwrap();
        only_switch(&job, false);
        flow.do_write(job).await;
        assert!(!database_enabled(&flow));
        let Some(Data::Settings(saved)) = &flow.controller.model.read else {
            unreachable!()
        };
        assert_eq!(saved.version, changed.version + 1);
    }

    #[tokio::test]
    async fn dismiss_navigation_and_lock_discard_a_half_confirmed_switch() {
        let mut flow = open(Scenario::RunQueue, 1).await;
        flow.prepare(false).await;
        assert!(flow.switch_job().is_none());
        flow.edit(EditIntent::QueueSwitchDismiss);
        assert!(flow.controller.model.editor.queue_switch.is_none());
        assert!(flow.switch_job().is_none());

        flow.prepare(false).await;
        assert!(flow.switch_job().is_none());
        flow.send(Intent::Navigate(Page::Operators));
        assert!(flow.controller.model.editor.queue_switch.is_none());

        flow.send(Intent::Navigate(Page::Settings));
        flow.refresh().await;
        flow.prepare(false).await;
        flow.send(Intent::Lock);
        assert!(flow.controller.model.editor.queue_switch.is_none());
        assert_eq!(
            flow.controller.model.editor.queue_switch_gate,
            QueueGate(crate::edit::QUEUE_SWITCH_BUILD),
            "locking resets the gate to the build value"
        );
        assert!(database_enabled_on_server(&flow).await);
    }

    async fn database_enabled_on_server(flow: &Flow) -> bool {
        flow.api
            .settings(fixture::TOKEN)
            .await
            .ok()
            .unwrap()
            .0
            .database_queue_enabled
    }

    #[tokio::test]
    async fn an_unchanged_switch_cannot_be_confirmed() {
        let mut flow = open(Scenario::RunQueue, 0).await;
        flow.prepare(true).await;
        assert!(flow.switch_job().is_none());
        assert!(flow.switch_job().is_none());
    }

    #[tokio::test]
    async fn normal_settings_save_never_carries_the_switch() {
        let mut flow = open(Scenario::Populated, 0).await;
        flow.edit(EditIntent::Open(Form::Settings));
        flow.controller.drafts.settings.headless = !flow.controller.drafts.settings.headless;
        flow.edit(EditIntent::Preview);
        flow.edit(EditIntent::Confirm);
        let job = flow.controller.take_write().unwrap();
        let WriteAction::Settings(_, patch) = &job.action else {
            panic!("expected the normal settings write");
        };
        let body = serde_json::to_value(patch).unwrap();
        assert_eq!(body.as_object().unwrap().len(), 1);
        assert!(body.get("database_queue_enabled").is_none());
        // The switch card cannot start while the settings form is open.
        flow.edit(EditIntent::Dismiss);
        flow.edit(EditIntent::Open(Form::Settings));
        flow.edit(EditIntent::QueueSwitchStart(true));
        assert!(flow.controller.take_write().is_none());
    }

    fn card_model(enabled: bool) -> crate::model::Model {
        let mut model = crate::model::Model {
            unlocked: true,
            page: Page::Settings,
            last_success: Some(Utc::now()),
            ..Default::default()
        };
        model.read = Some(Data::Settings(crate::read::Settings {
            etag: "\"1\"".into(),
            retention_days: 7,
            max_attempts: 3,
            version: 1,
            shop_url: "http://127.0.0.1:9100".into(),
            headless: true,
            mask_nik: true,
            pacing: 0.0,
            jitter: 0.0,
            concurrency: None,
            database_queue: enabled,
            max_batch_size: 100,
            waits: crate::read::Waits::Unknown,
            replaced: vec![],
            history: vec![],
        }));
        model
    }

    struct Card {
        model: crate::model::Model,
        intents: Vec<Intent>,
    }

    fn harness(model: crate::model::Model) -> Harness<'static, Card> {
        Harness::builder()
            .with_size(egui::vec2(800.0, 700.0))
            .build_state(
                |ctx, state: &mut Card| {
                    egui::CentralPanel::default().show(ctx, |ui| {
                        crate::edit::view::queue_switch(ui, &state.model, &mut state.intents);
                    });
                },
                Card {
                    model,
                    intents: vec![],
                },
            )
    }

    #[test]
    fn card_is_hidden_without_the_gate_and_starts_a_review_with_it() {
        let mut hidden_model = card_model(true);
        hidden_model.editor.queue_switch_gate = QueueGate(false);
        let hidden = harness(hidden_model);
        assert!(
            hidden
                .query_by_label_contains("Database queue switch")
                .is_none()
        );
        assert!(
            hidden
                .query_by_label_contains("Turn database queue")
                .is_none()
        );

        let mut model = card_model(true);
        model.editor.queue_switch_gate = QueueGate(true);
        let mut shown = harness(model);
        shown.get_by_label("Database queue switch");
        shown.get_by_label("Turn database queue off…").click();
        shown.run();
        assert!(
            shown
                .state()
                .intents
                .iter()
                .any(|intent| matches!(intent, Intent::Edit(EditIntent::QueueSwitchStart(false))))
        );
    }

    #[test]
    fn off_review_lists_the_runs_and_asks_twice() {
        use crate::edit::{QueueSwitchReview, QueuedRun};
        let mut model = card_model(true);
        model.editor.queue_switch_gate = QueueGate(true);
        model.editor.queue_switch = Some(QueueSwitchReview {
            target: false,
            current: true,
            baseline: SettingsBaseline::capture("\"1\"".into()),
            runs: vec![QueuedRun {
                run_id: uuid::Uuid::from_u128(7),
                operator_id: "operator_01".into(),
            }],
            runs_truncated: false,
            confirmations: 0,
            conflict: None,
        });
        let mut harness = harness(model);
        harness.get_by_label_contains("database_queue_disabled");
        harness.get_by_label_contains("1 queued database run will be cancelled");
        harness.get_by_label_contains("operator_01");
        harness
            .get_by_label("Continue to final confirmation")
            .click();
        harness.run();
        assert!(
            harness
                .state()
                .intents
                .iter()
                .any(|intent| matches!(intent, Intent::Edit(EditIntent::QueueSwitchConfirm)))
        );
        harness
            .state_mut()
            .model
            .editor
            .queue_switch
            .as_mut()
            .unwrap()
            .confirmations = 1;
        harness.run();
        harness.get_by_label("Turn database queue off and cancel 1 queued run");
        harness.get_by_label("Cancel").click();
        harness.run();
        assert!(
            harness
                .state()
                .intents
                .iter()
                .any(|intent| matches!(intent, Intent::Edit(EditIntent::QueueSwitchDismiss)))
        );
    }

    #[test]
    fn on_review_states_that_database_runs_can_be_queued() {
        use crate::edit::QueueSwitchReview;
        let mut model = card_model(false);
        model.editor.queue_switch_gate = QueueGate(true);
        model.editor.queue_switch = Some(QueueSwitchReview {
            target: true,
            current: false,
            baseline: SettingsBaseline::capture("\"1\"".into()),
            runs: vec![],
            runs_truncated: false,
            confirmations: 0,
            conflict: None,
        });
        let harness = harness(model);
        harness.get_by_label_contains("Database runs can then be queued");
        harness.get_by_label("Turn database queue on");
    }

    /// A stand-in backend: settings with the queue on, and `/v1/runs` answering
    /// with `rows` queued runs of which `database` come from the database queue,
    /// or a server error when `rows` is `None`.
    async fn stub(rows: Option<usize>, database: usize) -> Flow {
        use axum::{http::StatusCode, response::IntoResponse, routing::get};
        let settings = || async {
            (
                [("etag", "\"1\"")],
                axum::Json(serde_json::json!({
                    "url_application": "http://127.0.0.1:9100",
                    "headless": true,
                    "mask_nik": true,
                    "max_concurrent_accounts": null,
                    "customer_update_min_interval_seconds": 0.0,
                    "customer_update_jitter_seconds": 0.0,
                    "max_batch_size": 100,
                    "batch_retention_days": 7,
                    "max_attempts": 3,
                    "database_queue_enabled": true,
                    "version": 1,
                    "updated_at": "2026-12-05T00:00:00Z"
                })),
            )
        };
        let runs = move || async move {
            let Some(rows) = rows else {
                return StatusCode::INTERNAL_SERVER_ERROR.into_response();
            };
            let list: Vec<_> = (0..rows)
                .map(|n| {
                    let mut run = fixture::example_run(Utc::now(), 2);
                    run.run_id = uuid::Uuid::from_u128(n as u128 + 1);
                    if n < database {
                        run.source = wire::RunSource::DatabaseQueue;
                    }
                    run
                })
                .collect();
            axum::Json(list).into_response()
        };
        let router = axum::Router::new()
            .route("/v1/settings", get(settings))
            .route("/v1/runs", get(runs));
        let listener = fixture::bind(0).await.unwrap();
        let port = listener.local_addr().unwrap().port();
        tokio::spawn(async move { axum::serve(listener, router).await.unwrap() });
        let mut flow = Flow::new(&format!("http://127.0.0.1:{port}"));
        flow.controller.model.editor.queue_switch_gate = QueueGate(true);
        flow.controller.model.last_success = Some(Utc::now());
        flow.controller.model.page = Page::Settings;
        flow.controller.model.read = Some(Data::Settings(crate::read_transport::settings_view(
            flow.api.settings(fixture::TOKEN).await.ok().unwrap().0,
            "\"1\"".into(),
            vec![],
        )));
        flow
    }

    #[tokio::test]
    async fn a_full_page_marks_the_run_list_incomplete() {
        // 1000 queued runs and none from the database: the list is empty but incomplete.
        let mut flow = stub(Some(1000), 0).await;
        flow.prepare(false).await;
        let review = flow.controller.model.editor.queue_switch.as_ref().unwrap();
        assert!(review.runs.is_empty());
        assert!(review.runs_truncated);
        // With some database runs on the full page, they are listed and flagged.
        let mut flow = stub(Some(1000), 3).await;
        flow.prepare(false).await;
        let review = flow.controller.model.editor.queue_switch.as_ref().unwrap();
        assert_eq!(review.runs.len(), 3);
        assert!(review.runs_truncated);
        // One row short of a full page is complete.
        let mut flow = stub(Some(999), 3).await;
        flow.prepare(false).await;
        let review = flow.controller.model.editor.queue_switch.as_ref().unwrap();
        assert!(!review.runs_truncated);
    }

    #[tokio::test]
    async fn a_failed_run_read_opens_no_review_and_never_claims_zero() {
        let mut flow = stub(None, 0).await;
        flow.edit(EditIntent::QueueSwitchStart(false));
        let job = flow.controller.take_write().expect("prepare job");
        flow.do_write(job).await;
        assert!(flow.controller.model.editor.queue_switch.is_none());
        assert!(flow.controller.model.problem.is_some());
        // Nothing can be confirmed, and no write is queued.
        assert!(flow.switch_job().is_none());
        assert!(flow.switch_job().is_none());
        assert!(!flow.controller.model.can_write());
    }

    #[tokio::test]
    async fn a_failed_reread_after_a_412_closes_the_stale_review() {
        let mut flow = open(Scenario::RunQueue, 0).await;
        flow.edit(EditIntent::QueueSwitchStart(false));
        let job = flow.controller.take_write().expect("prepare job");
        let session = job.session;
        flow.do_write(job).await;
        assert!(flow.controller.model.editor.queue_switch.is_some());
        // The write got a 412 and the re-read failed: the stale review must close.
        flow.controller.model.editor.busy = true;
        flow.controller.complete_write(
            crate::controller::WriteCompletion {
                session,
                result: Err(crate::controller::WriteIssue::Problem(Problem::Unreachable)),
                batch: None,
            },
            &flow.clock(),
        );
        assert!(flow.controller.model.editor.queue_switch.is_none());
    }

    #[test]
    fn an_incomplete_empty_list_keeps_the_at_least_wording() {
        use crate::edit::QueueSwitchReview;
        let mut model = card_model(true);
        model.editor.queue_switch_gate = QueueGate(true);
        model.editor.queue_switch = Some(QueueSwitchReview {
            target: false,
            current: true,
            baseline: SettingsBaseline::capture("\"1\"".into()),
            runs: vec![],
            runs_truncated: true,
            confirmations: 0,
            conflict: None,
        });
        let mut harness = harness(model);
        harness.get_by_label_contains("The list is incomplete");
        assert!(
            harness
                .query_by_label("No queued database runs will be cancelled.")
                .is_none()
        );
        harness
            .state_mut()
            .model
            .editor
            .queue_switch
            .as_mut()
            .unwrap()
            .confirmations = 1;
        harness.run();
        harness.get_by_label("Turn database queue off; more queued runs may be cancelled");
    }

    #[test]
    fn an_incomplete_list_with_runs_says_at_least() {
        use crate::edit::{QueueSwitchReview, QueuedRun};
        let mut model = card_model(true);
        model.editor.queue_switch_gate = QueueGate(true);
        model.editor.queue_switch = Some(QueueSwitchReview {
            target: false,
            current: true,
            baseline: SettingsBaseline::capture("\"1\"".into()),
            runs: vec![QueuedRun {
                run_id: uuid::Uuid::from_u128(1),
                operator_id: "operator_01".into(),
            }],
            runs_truncated: true,
            confirmations: 1,
            conflict: None,
        });
        let harness = harness(model);
        harness.get_by_label_contains("The list is incomplete");
        harness.get_by_label("Turn database queue off and cancel at least 1 queued run");
    }
}
