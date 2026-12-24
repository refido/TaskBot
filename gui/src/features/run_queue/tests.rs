use std::time::Duration;

use chrono::Utc;
use eframe::egui;
use egui_kittest::{Harness, kittest::Queryable};

use crate::{
    client::Api,
    controller::{Clock, Completion, Controller, Intent},
    fixture::{self, Scenario},
    model::{Page, RunStatus},
    read::Data,
    run_queue::{Action, Waiting},
    shell, transport, write_transport,
};

struct Flow {
    controller: Controller,
    api: Api,
    seconds: u64,
}

impl Flow {
    async fn open(scenario: Scenario) -> Self {
        let origin = fixture::serve_test(scenario, Utc::now()).await;
        Self::connect(&origin, fixture::TOKEN).await
    }

    async fn connect(origin: &str, token: &str) -> Self {
        let mut flow = Self {
            controller: Controller::default(),
            api: Api::new(origin).unwrap(),
            seconds: 0,
        };
        flow.controller.set_origin(origin.into());
        flow.controller.drafts.token.push_str(token);
        flow.send(Intent::Unlock);
        flow.send(Intent::Navigate(Page::Runs));
        flow.refresh().await;
        flow.act(Action::Open).await;
        flow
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

    async fn act(&mut self, action: Action) {
        self.send(Intent::RunQueue(action));
        if let Some(job) = self.controller.take_write() {
            let completion = write_transport::perform(&self.api, job).await;
            let clock = self.clock();
            self.controller.complete_write(completion, &clock);
        }
    }

    async fn refresh(&mut self) {
        self.seconds += 65;
        let clock = self.clock();
        let poll = self.controller.advance(&clock, true).unwrap();
        let result = transport::request(&self.api, &poll).await;
        self.controller.complete(
            Completion {
                generation: poll.generation,
                session: poll.session,
                day: poll.day,
                result,
            },
            &clock,
        );
    }
}

#[test]
fn a_sale_that_rekap_already_settled_does_not_wait_for_the_owner() {
    let event = |state: &str, hold_reason: Option<&str>| {
        serde_json::from_value(serde_json::json!({
            "event_id": "00000000-0000-0000-0000-000000000111",
            "state": state,
            "attempt_started_at": null,
            "attempt_finished_at": null,
            "run_reference": null,
            "last_four_digits": "0001",
            "name": {"available": false, "value": null},
            "customer_type": {"available": false, "value": null},
            "hold_reason": hold_reason,
        }))
        .unwrap()
    };
    let events = [
        event("needs_receipt_check", None),
        event("needs_receipt_check", Some("search_ambiguous")),
        event("needs_receipt_check", Some("decision_recorded")),
        event("confirmed", None),
    ];
    assert_eq!(
        super::transport::waits_for(&events),
        Waiting {
            undecided: 2,
            known: 2
        }
    );
}

#[tokio::test]
async fn review_names_the_operator_that_waits_and_opens_its_recovery() {
    let mut flow = Flow::open(Scenario::RunQueue).await;
    flow.act(Action::Review).await;
    let review = flow.controller.model.run_queue.review.as_ref().unwrap();
    assert_eq!(
        review.preview.waiting,
        [(
            "operator_01".to_owned(),
            Waiting {
                undecided: 1,
                known: 2
            }
        )]
        .into()
    );
    let clock = flow.clock();
    let mut harness = Harness::builder()
        .with_size(egui::vec2(1100., 1200.))
        .build_state(
            move |ctx, controller: &mut Controller| {
                for intent in shell::render(ctx, &controller.model, &mut controller.drafts, None) {
                    controller.dispatch(intent, &clock);
                }
            },
            flow.controller,
        );
    harness.get_by_label("Waits for your decision on 1 sale");
    harness.get_by_label("This run stays queued until you settle them in Recovery. The other operators start without it.");
    harness
        .get_by_label("Open Recovery for operator_01")
        .click();
    harness.run();
    let controller = harness.state_mut();
    assert!(controller.model.run_queue.review.is_none());
    assert!(controller.model.page == Page::Recovery);
    assert_eq!(
        controller
            .model
            .recovery
            .focus
            .as_ref()
            .unwrap()
            .operator_id,
        "operator_01"
    );
    assert!(controller.take_write().is_none());
}

#[test]
fn an_operator_with_a_journal_that_cannot_be_verified_needs_attention() {
    for (state, expected) in [
        ("empty", false),
        ("busy", false),
        ("outstanding", true),
        ("unreadable", true),
        ("identity_mismatch", true),
    ] {
        let operator = serde_json::from_value(serde_json::json!({
            "operator_id": "operator_01", "journal_state": state, "events": []
        }))
        .unwrap();
        assert_eq!(
            super::transport::needs_attention(&operator),
            expected,
            "{state}"
        );
    }
}

#[tokio::test]
async fn review_validates_and_dismissal_sends_nothing() {
    let mut flow = Flow::open(Scenario::RunQueue).await;
    assert_eq!(flow.controller.drafts.queue.selected.len(), 7);
    flow.controller.drafts.queue.cap = "50001".into();
    flow.act(Action::Review).await;
    assert!(flow.controller.model.run_queue.review.is_none());
    assert!(
        flow.controller
            .model
            .run_queue
            .notice
            .as_ref()
            .unwrap()
            .contains("50,000")
    );

    flow.controller.drafts.queue.cap = "4000".into();
    flow.controller.drafts.queue.outside = true;
    flow.act(Action::Review).await;
    assert!(flow.controller.model.run_queue.review.is_none());
    flow.controller.drafts.queue.outside = false;
    flow.act(Action::Review).await;
    let review = flow.controller.model.run_queue.review.as_ref().unwrap();
    assert_eq!(review.preview.operators.len(), 7);
    assert_eq!(review.preview.attention.len(), 1);
    assert_eq!(review.request.cap, Some(4000));

    let mut harness = Harness::builder()
        .with_size(egui::vec2(1100., 760.))
        .build_state(
            |ctx, controller: &mut Controller| {
                for intent in shell::render(ctx, &controller.model, &mut controller.drafts, None) {
                    controller.dispatch(
                        intent,
                        &Clock {
                            elapsed: Duration::from_secs(65),
                            utc: Utc::now(),
                        },
                    );
                }
            },
            flow.controller,
        );
    harness.get_by_label("Start live run");
    harness.get_by_label("This can make real sales at the configured shop.");
    harness.get_by_label("Dismiss").click();
    harness.run();
    assert!(harness.state_mut().model.run_queue.review.is_none());
    assert!(harness.state_mut().take_write().is_none());
    assert_eq!(
        flow.api
            .runs(fixture::TOKEN, None, 100)
            .await
            .ok()
            .unwrap()
            .len(),
        8
    );
}

#[tokio::test]
async fn new_group_renders_skips_and_filters_live_rows_by_id() {
    let mut flow = Flow::open(Scenario::RunQueue).await;
    flow.controller.drafts.queue.server_all = true;
    flow.act(Action::Review).await;
    flow.act(Action::Confirm).await;
    let result = flow.controller.model.run_queue.result.as_ref().unwrap();
    assert!(!result.replayed);
    assert_eq!(result.runs.len(), 2);
    assert_eq!(
        result.skipped,
        [("operator_07".into(), "operator_inactive".into())]
    );
    flow.refresh().await;
    assert!(matches!(&flow.controller.model.read, Some(Data::Runs(rows)) if rows.len() == 2));
    let harness = rendered(flow.controller);
    harness.get_by_label("Database queue · 202 · Queued");
    harness.get_by_label("operator_07 · Skipped · operator_inactive");
    harness.get_by_label("Submitted runs (2)");
}

#[tokio::test]
async fn changing_shop_after_review_requires_a_fresh_confirmation() {
    use crate::{controller::write_policy::SettingsBaseline, wire::SettingsPatch};
    let mut flow = Flow::open(Scenario::RunQueue).await;
    flow.act(Action::Review).await;
    let original = &flow
        .controller
        .model
        .run_queue
        .review
        .as_ref()
        .unwrap()
        .preview
        .shop;
    let (_, etag) = flow.api.settings(fixture::TOKEN).await.ok().unwrap();
    let shop = "http://127.0.0.1:9501";
    assert_ne!(original, shop);
    assert!(
        flow.api
            .patch_settings(
                fixture::TOKEN,
                &SettingsBaseline::capture(etag),
                &SettingsPatch {
                    url_application: Some(shop.into()),
                    ..Default::default()
                }
            )
            .await
            .is_ok()
    );
    flow.act(Action::Confirm).await;
    let state = &flow.controller.model.run_queue;
    assert!(state.result.is_none());
    assert_eq!(state.review.as_ref().unwrap().preview.shop, shop);
    assert_eq!(
        flow.api
            .runs(fixture::TOKEN, None, 100)
            .await
            .ok()
            .unwrap()
            .len(),
        8
    );
    flow.act(Action::Confirm).await;
    assert!(flow.controller.model.run_queue.result.is_some());
}

#[tokio::test]
async fn gateway_error_remains_replayable_through_lock_and_unlock_for_same_origin() {
    let mut flow = Flow::open(Scenario::RunServerError).await;
    flow.act(Action::Review).await;
    flow.act(Action::Confirm).await;
    let retry = flow.controller.model.run_queue.retry.as_ref().unwrap();
    let key = retry.key;
    let body = retry.review.request.body.to_vec();
    flow.send(Intent::RunQueue(Action::Replay));
    let interrupted_replay = flow.controller.take_write().unwrap();
    flow.send(Intent::Lock);
    drop(interrupted_replay);
    flow.act(Action::Replay).await;
    flow.controller.drafts.token.push_str(fixture::TOKEN);
    flow.send(Intent::Unlock);
    flow.refresh().await;
    let retry = flow.controller.model.run_queue.retry.as_ref().unwrap();
    assert_eq!(retry.key, key);
    assert_eq!(retry.review.request.body.as_slice(), body);
    flow.act(Action::Replay).await;
    let state = &flow.controller.model.run_queue;
    assert!(!state.reconcile && state.result.as_ref().unwrap().replayed);
}

#[tokio::test]
async fn changing_origin_drops_an_ambiguous_request() {
    let mut flow = Flow::open(Scenario::LostRunReply).await;
    flow.act(Action::Review).await;
    flow.act(Action::Confirm).await;
    assert!(flow.controller.model.run_queue.retry.is_some());
    flow.controller.set_origin("http://127.0.0.1:9550".into());
    assert!(flow.controller.model.run_queue.retry.is_none());
}

#[tokio::test]
async fn run_list_reserves_actions_only_for_pages_with_queued_runs() {
    let mut flow = Flow::open(Scenario::ReadOnly).await;
    flow.act(Action::Dismiss).await;
    flow.refresh().await;
    for queued in [true, false] {
        if !queued {
            let Some(Data::Runs(rows)) = &mut flow.controller.model.read else {
                panic!()
            };
            rows.retain(|row| !matches!(row.status, RunStatus::Queued));
            assert!(!rows.is_empty());
        }
        let h = Harness::builder()
            .with_size(egui::vec2(1040., 760.))
            .build(|ctx| {
                let _ = shell::render(ctx, &flow.controller.model, &mut Default::default(), None);
            });
        assert_eq!(h.query_by_label("Action").is_some(), queued);
        assert_eq!(h.query_by_label("Cancel…").is_some(), queued);
    }
}

#[tokio::test]
async fn only_queued_run_details_show_cancel() {
    use crate::controller::BrowseIntent;
    let mut flow = Flow::open(Scenario::ReadOnly).await;
    for (index, can_cancel) in [(0, false), (1, false), (2, true), (6, false), (7, false)] {
        flow.send(Intent::Browse(BrowseIntent::Run(fixture::run_id(index))));
        flow.refresh().await;
        let harness = Harness::builder()
            .with_size(egui::vec2(1100., 760.))
            .build(|ctx| {
                let mut drafts = crate::model::Drafts::default();
                let _ = shell::render(ctx, &flow.controller.model, &mut drafts, None);
            });
        assert_eq!(harness.query_by_label("Cancel…").is_some(), can_cancel);
    }
}

#[tokio::test]
async fn exact_replay_recovers_lost_reply_and_new_confirmation_uses_a_new_key() {
    let mut flow = Flow::open(Scenario::LostRunReply).await;
    flow.controller.drafts.queue.selected = ["operator_01".into(), "operator_02".into()].into();
    flow.act(Action::Review).await;
    flow.act(Action::Confirm).await;
    let retained = flow.controller.model.run_queue.retry.as_ref().unwrap();
    let key = retained.key;
    let body = retained.review.request.body.to_vec();
    flow.send(Intent::RunQueue(Action::Replay));
    let job = flow.controller.take_write().unwrap();
    let crate::controller::WriteAction::RunQueue(action) = &job.action else {
        panic!()
    };
    let crate::run_queue::transport::Job::Replay(replay) = action.as_ref() else {
        panic!()
    };
    assert_eq!(replay.key, key);
    assert_eq!(replay.review.request.body.as_slice(), body);
    let reply = write_transport::perform(&flow.api, job).await;
    let clock = flow.clock();
    flow.controller.complete_write(reply, &clock);
    let result = flow.controller.model.run_queue.result.as_ref().unwrap();
    assert!(result.replayed && result.runs.len() == 2);
    flow.refresh().await;
    flow.act(Action::Open).await;
    flow.controller.drafts.queue.selected = ["operator_01".into()].into();
    flow.controller.drafts.queue.cap = "1".into();
    flow.act(Action::Review).await;
    let clock = flow.clock();
    let review = flow.controller.model.run_queue.review.as_ref().unwrap();
    assert_ne!(review.request.body.as_slice(), body);
    flow.controller
        .dispatch(Intent::RunQueue(Action::Confirm), &clock);
    let job = flow.controller.take_write().unwrap();
    let crate::controller::WriteAction::RunQueue(action) = &job.action else {
        panic!()
    };
    let crate::run_queue::transport::Job::Submit(submission) = action.as_ref() else {
        panic!()
    };
    assert_ne!(submission.key, key);
    let harness = rendered(flow.controller);
    harness.get_by_label("Database queue · 200 · Existing runs");
}

#[tokio::test]
async fn batch_shortcut_prepares_only_the_reviewed_operator_and_never_submits() {
    let mut flow = Flow::open(Scenario::RunQueue).await;
    let batch = &flow
        .controller
        .model
        .run_queue
        .setup
        .as_ref()
        .unwrap()
        .batches[0];
    let (id, operator) = (batch.batch_id, batch.operator_id.clone());
    flow.send(Intent::Navigate(Page::Batches));
    flow.send(Intent::Browse(crate::controller::BrowseIntent::Batch(id)));
    flow.refresh().await;
    flow.send(Intent::PrepareBatch(uuid::Uuid::nil()));
    assert!(flow.controller.take_write().is_none());
    flow.controller.model.stale = true;
    flow.send(Intent::PrepareBatch(id));
    assert!(flow.controller.take_write().is_none());
    flow.controller.model.stale = false;
    flow.send(Intent::PrepareBatch(id));
    assert!(flow.controller.model.page == Page::Runs);
    let job = flow.controller.take_write().unwrap();
    let result = write_transport::perform(&flow.api, job).await;
    flow.controller.complete_write(result, &flow.clock());
    let draft = &flow.controller.drafts.queue;
    assert!(draft.single && draft.batch_source);
    assert_eq!(draft.batches, [(operator.clone(), id)].into());
    assert_eq!(draft.selected, [operator.clone()].into());
    assert!(flow.controller.take_write().is_none());
    flow.act(Action::Review).await;
    let queue = &flow.controller.model.run_queue;
    assert_eq!(
        queue.review.as_ref().unwrap().request.batches,
        [(operator, id)].into()
    );
    assert!(queue.result.is_none() && !queue.pending_submission);
}

#[tokio::test]
async fn batch_for_one_operator_and_cancel_claim_race() {
    for scenario in [Scenario::RunQueue, Scenario::RunClaimRace] {
        let mut flow = Flow::open(scenario).await;
        let draft = &mut flow.controller.drafts.queue;
        draft.single = true;
        draft.batch_source = true;
        let open = flow
            .controller
            .model
            .run_queue
            .setup
            .as_ref()
            .unwrap()
            .batches
            .iter()
            .find(|batch| batch.pending_count > 0)
            .unwrap();
        draft.selected = [open.operator_id.clone()].into();
        draft.batches = [(open.operator_id.clone(), open.batch_id)].into();
        flow.act(Action::Review).await;
        flow.act(Action::Confirm).await;
        let result = flow.controller.model.run_queue.result.as_ref().unwrap();
        assert_eq!(result.runs.len(), 1);
        assert!(matches!(result.mode, crate::run_queue::Mode::Batch));
        let id = result.runs[0].0;
        flow.refresh().await;
        flow.act(Action::AskCancel(id)).await;
        assert_eq!(flow.controller.model.run_queue.cancel, Some(id));
        flow.act(Action::Cancel).await;
        flow.refresh().await;
        let rows = match &flow.controller.model.read {
            Some(Data::Runs(rows)) => rows,
            _ => panic!(),
        };
        assert_eq!(rows.len(), 1);
        if matches!(scenario, Scenario::RunClaimRace) {
            assert!(matches!(rows[0].status, RunStatus::Running));
            assert!(
                flow.controller
                    .model
                    .run_queue
                    .notice
                    .as_ref()
                    .unwrap()
                    .contains("conflicted")
            );
        } else {
            assert!(matches!(rows[0].status, RunStatus::Cancelled));
        }
        flow.act(Action::AskCancel(id)).await;
        assert!(flow.controller.model.run_queue.cancel.is_none());
    }
}

fn rendered(controller: Controller) -> Harness<'static, Controller> {
    Harness::builder()
        .with_size(egui::vec2(1100., 760.))
        .build_state(
            |ctx, controller: &mut Controller| {
                let _ = shell::render(ctx, &controller.model, &mut controller.drafts, None);
            },
            controller,
        )
}

pub(crate) async fn rehearse_two_operators(origin: &str, token: &str, shop: &str) {
    use crate::{
        controller::write_policy::SettingsBaseline,
        wire::{OperatorCreate, SettingsPatch},
    };
    let api = Api::new(origin).unwrap();
    let (_, etag) = api.settings(token).await.ok().unwrap();
    let (settings, _) = api
        .patch_settings(
            token,
            &SettingsBaseline::capture(etag),
            &SettingsPatch {
                url_application: Some(shop.into()),
                headless: Some(true),
                mask_nik: Some(true),
                max_concurrent_accounts: Some(Some(2)),
                customer_update_min_interval_seconds: Some(0.0),
                customer_update_jitter_seconds: Some(0.0),
                database_queue_enabled: Some(true),
                ..Default::default()
            },
        )
        .await
        .ok()
        .unwrap();
    assert_eq!(settings.url_application, shop);
    for index in 1..=2 {
        assert!(
            api.create_operator(
                token,
                &OperatorCreate {
                    operator_id: format!("operator_{index:02}"),
                    display_name: format!("Fixture {index}"),
                    legacy_table: Some(format!("OPERATOR_{index}")),
                    active: Some(true),
                    email: Some(format!("operator{index}@example.invalid")),
                    pin: Some(format!("fixture-{index}")),
                }
            )
            .await
            .is_ok()
        );
    }
    let mut flow = Flow::connect(origin, token).await;
    assert_eq!(flow.controller.drafts.queue.selected.len(), 2);
    flow.controller.drafts.queue.cap = "1".into();
    flow.act(Action::Review).await;
    let review = flow.controller.model.run_queue.review.as_ref().unwrap();
    assert_eq!(review.preview.shop, shop);
    assert_eq!(review.preview.operators.len(), 2);
    flow.act(Action::Confirm).await;
    let result = flow.controller.model.run_queue.result.as_ref().unwrap();
    assert!(!result.replayed && result.runs.len() == 2 && result.skipped.is_empty());
    println!("GUI_RUNS_STEP queued_two");
    let deadline = std::time::Instant::now() + Duration::from_secs(140);
    loop {
        flow.refresh().await;
        if let Some(Data::Runs(rows)) = &flow.controller.model.read {
            assert_eq!(rows.len(), 2);
            assert!(
                rows.iter().all(|run| matches!(
                    run.status,
                    RunStatus::Queued | RunStatus::Running | RunStatus::Completed
                )),
                "fixture run ended without completing: {:?}",
                rows.iter()
                    .map(|row| row.status.label())
                    .collect::<Vec<_>>()
            );
            if rows
                .iter()
                .all(|run| matches!(run.status, RunStatus::Completed))
            {
                println!("GUI_RUNS_STEP completed_two");
                return;
            }
        }
        assert!(
            std::time::Instant::now() < deadline,
            "fixture runs timed out"
        );
        tokio::time::sleep(Duration::from_millis(500)).await;
    }
}

#[tokio::test]
async fn batch_list_shortcut_opens_review_without_submitting() {
    let mut flow = Flow::open(Scenario::RunQueue).await;
    flow.send(Intent::Navigate(Page::Batches));
    flow.refresh().await;
    let Some(Data::Batches(rows)) = &flow.controller.model.read else {
        panic!()
    };
    let id = rows
        .iter()
        .find(|r| r.status == "Open" && r.pending > 0)
        .unwrap()
        .id;
    flow.send(Intent::PrepareBatch(uuid::Uuid::nil()));
    assert!(flow.controller.take_write().is_none());
    flow.send(Intent::PrepareBatch(id));
    let job = flow.controller.take_write().unwrap();
    let result = write_transport::perform(&flow.api, job).await;
    flow.controller.complete_write(result, &flow.clock());
    let draft = &flow.controller.drafts.queue;
    assert!(draft.single && draft.batches.values().eq([&id]));
    assert!(flow.controller.take_write().is_none());
    assert!(!flow.controller.model.run_queue.pending_submission);
}

/// Draw the screen, let the test act on it, and hand the controller back to the flow.
fn on_screen(flow: &mut Flow, act: impl FnOnce(&mut Harness<'_, Controller>)) {
    let clock = Duration::from_secs(flow.seconds);
    let mut harness = Harness::builder()
        .with_size(egui::vec2(1240., 1000.))
        .build_state(
            move |ctx, controller: &mut Controller| {
                for intent in shell::render(ctx, &controller.model, &mut controller.drafts, None) {
                    controller.dispatch(
                        intent,
                        &Clock {
                            elapsed: clock,
                            utc: Utc::now(),
                        },
                    );
                }
            },
            std::mem::take(&mut flow.controller),
        );
    act(&mut harness);
    flow.controller = std::mem::take(harness.state_mut());
}

async fn add_batch(flow: &Flow, operator: &str) -> uuid::Uuid {
    let submission = crate::controller::write_policy::BatchSubmission::confirm(
        operator.into(),
        "9999000000000001".to_owned().into(),
    );
    let (batch, _, _) = flow
        .api
        .create_batch(fixture::TOKEN, &submission)
        .await
        .ok()
        .unwrap();
    batch.batch_id
}

/// The runnable batches the Batches page shows, by operator, with that page open.
async fn batches_page(flow: &mut Flow) -> Vec<(String, uuid::Uuid)> {
    flow.send(Intent::Navigate(Page::Batches));
    flow.refresh().await;
    let Some(Data::Batches(rows)) = &flow.controller.model.read else {
        panic!()
    };
    rows.iter()
        .filter(|row| row.runnable())
        .map(|row| (row.operator.clone(), row.id))
        .collect()
}

async fn finish_write(flow: &mut Flow) {
    let job = flow.controller.take_write().unwrap();
    let result = write_transport::perform(&flow.api, job).await;
    flow.controller.complete_write(result, &flow.clock());
}

fn sent(flow: &Flow) -> serde_json::Value {
    let review = flow.controller.model.run_queue.review.as_ref().unwrap();
    serde_json::from_slice(&review.request.body).unwrap()
}

#[tokio::test]
async fn ticked_batches_of_two_operators_start_as_one_reviewed_request() {
    let mut flow = Flow::open(Scenario::RunQueue).await;
    let extra = add_batch(&flow, "operator_01").await;
    let rows = batches_page(&mut flow).await;
    let of = |operator: &str, except: uuid::Uuid| {
        rows.iter()
            .find(|(id, batch)| id == operator && *batch != except)
            .unwrap()
            .1
    };
    let (first, second) = (of("operator_01", extra), of("operator_02", extra));
    let tick = |id: uuid::Uuid, operator: &str| format!("Tick batch {id} of {operator}");
    on_screen(&mut flow, |h| {
        assert!(h.query_by_label("Run ticked batches…").is_none());
        for (id, operator) in [(first, "operator_01"), (second, "operator_02")] {
            h.get_by_label(&tick(id, operator)).click();
            h.run();
        }
        // The other batch of operator_01 cannot join or replace the ticked one.
        h.get_by_label(&tick(extra, "operator_01")).click();
        h.run();
        assert_eq!(
            h.state().drafts.batch_picks,
            [
                ("operator_01".to_owned(), first),
                ("operator_02".into(), second)
            ]
            .into()
        );
        h.get_by_label("Ticked batches (2)");
        h.get_by_label("Run ticked batches…").click();
        h.run_steps(2);
    });
    assert!(flow.controller.model.page == Page::Runs);
    assert!(flow.controller.drafts.batch_picks.is_empty());
    finish_write(&mut flow).await;
    assert!(!flow.controller.drafts.queue.single);
    flow.controller.drafts.queue.cap = "5".into();
    on_screen(&mut flow, |h| {
        h.get_by_label("Batch of operator_01");
        h.get_by_label("Batch of operator_02");
        h.get_by_label("Review live run").click();
        h.run_steps(2);
    });
    assert!(!flow.controller.model.run_queue.pending_submission);
    finish_write(&mut flow).await;
    let expected = serde_json::json!({
        "batch_ids": {"operator_01": first, "operator_02": second},
        "max_items": 5,
    });
    assert_eq!(sent(&flow), expected);
    on_screen(&mut flow, |h| {
        h.get_by_label("Operators (2)");
        h.get_by_label(&first.to_string());
        h.get_by_label(&second.to_string());
        h.get_by_label("At the same time");
    });
    let count = flow.api.runs(fixture::TOKEN, None, 100).await.ok().unwrap();
    flow.act(Action::Confirm).await;
    let result = flow.controller.model.run_queue.result.as_ref().unwrap();
    assert!(matches!(result.mode, crate::run_queue::Mode::Batch));
    let ids: Vec<_> = result.runs.iter().map(|(id, _, _)| *id).collect();
    let runs = flow.api.runs(fixture::TOKEN, None, 100).await.ok().unwrap();
    assert_eq!(runs.len(), count.len() + 2);
    let mut queued: Vec<_> = runs
        .iter()
        .filter(|run| ids.contains(&run.run_id))
        .map(|run| (run.operator_id.as_str(), run.batch_id, run.max_items))
        .collect();
    queued.sort();
    assert_eq!(
        queued,
        [
            ("operator_01", Some(first), Some(5)),
            ("operator_02", Some(second), Some(5))
        ]
    );
}

#[tokio::test]
async fn a_named_batch_that_changes_before_the_start_queues_nothing() {
    let mut flow = Flow::open(Scenario::RunQueue).await;
    let rows = batches_page(&mut flow).await;
    let picks: std::collections::BTreeMap<_, _> = rows.into_iter().take(2).collect();
    assert_eq!(picks.len(), 2);
    let before = flow.api.runs(fixture::TOKEN, None, 100).await.ok().unwrap();
    flow.controller.drafts.batch_picks = picks.clone();
    flow.send(Intent::PrepareBatches);
    finish_write(&mut flow).await;
    flow.act(Action::Review).await;
    let (operator, gone) = picks.iter().next_back().unwrap();
    assert!(flow.api.delete_batch(fixture::TOKEN, *gone).await.is_ok());
    flow.act(Action::Confirm).await;
    let queue = &flow.controller.model.run_queue;
    assert!(queue.result.is_none() && queue.retry.is_none());
    assert!(
        queue
            .notice
            .as_ref()
            .unwrap()
            .contains("open_batch_changed")
    );
    // Preparing them again names the operator and opens no form.
    batches_page(&mut flow).await;
    flow.controller.drafts.batch_picks = picks.clone();
    flow.send(Intent::PrepareBatches);
    finish_write(&mut flow).await;
    let queue = &flow.controller.model.run_queue;
    assert!(queue.setup.is_none());
    let notice = queue.notice.as_ref().unwrap();
    assert!(notice.contains(&format!("unavailable for {operator}.")));
    let after = flow.api.runs(fixture::TOKEN, None, 100).await.ok().unwrap();
    assert_eq!(after.len(), before.len());
}

#[tokio::test]
async fn the_form_takes_only_a_batch_of_the_operator_itself() {
    let mut flow = Flow::open(Scenario::RunQueue).await;
    // Seven operators are selected. Only the four with a batch to run stay.
    on_screen(&mut flow, |h| {
        h.get_by_label("Batch").click();
        h.run();
    });
    let draft = &flow.controller.drafts.queue;
    assert!(draft.batch_source && !draft.single);
    assert_eq!(draft.selected.len(), 4);
    assert!(draft.batches.is_empty());
    let setup = flow.controller.model.run_queue.setup.as_ref().unwrap();
    let batch = |operator: &str| setup.runnable(operator).next().unwrap().batch_id;
    let (first, second) = (batch("operator_01"), batch("operator_02"));
    let form = |batches: &[(&str, uuid::Uuid)]| {
        let mut draft = crate::run_queue::Draft::for_batches(
            batches
                .iter()
                .map(|(operator, id)| ((*operator).into(), *id))
                .collect(),
        );
        draft.selected = ["operator_01".into(), "operator_02".into()].into();
        draft.single = false;
        draft
    };
    // One missing, swapped, and one batch for both.
    for batches in [
        vec![("operator_01", first)],
        vec![("operator_01", second), ("operator_02", first)],
        vec![("operator_01", first), ("operator_02", first)],
    ] {
        assert!(setup.request(&form(&batches)).is_err());
    }
    let mut draft = form(&[("operator_01", first), ("operator_02", second)]);
    // Letting the API pick operators has no meaning with named batches.
    draft.server_all = true;
    let request = setup.request(&draft).ok().unwrap();
    assert!(request.operator.is_none());
    assert_eq!(
        serde_json::from_slice::<serde_json::Value>(&request.body).unwrap(),
        serde_json::json!({"batch_ids": {"operator_01": first, "operator_02": second}})
    );
}

#[tokio::test]
async fn ticks_do_not_outlive_the_page_the_lock_or_the_batch() {
    let mut flow = Flow::open(Scenario::RunQueue).await;
    let pick = batches_page(&mut flow).await.remove(0);
    let ticked = |flow: &mut Flow| {
        flow.controller.drafts.batch_picks.extend([pick.clone()]);
    };
    ticked(&mut flow);
    let Some(Data::Batches(rows)) = &mut flow.controller.model.read else {
        panic!()
    };
    rows.iter_mut()
        .find(|row| row.id == pick.1)
        .unwrap()
        .pending = 0;
    on_screen(&mut flow, |h| {
        h.run();
    });
    assert!(flow.controller.drafts.batch_picks.is_empty());
    ticked(&mut flow);
    flow.controller.model.stale = true;
    flow.send(Intent::PrepareBatches);
    assert!(flow.controller.take_write().is_none());
    flow.send(Intent::Navigate(Page::Operators));
    assert!(flow.controller.drafts.batch_picks.is_empty());
    ticked(&mut flow);
    flow.send(Intent::Lock);
    assert!(flow.controller.drafts.batch_picks.is_empty());
}
