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
    run_queue::Action,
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
    assert_eq!(draft.batch_id, Some(id));
    assert_eq!(draft.selected, [operator].into());
    assert!(flow.controller.take_write().is_none());
    flow.act(Action::Review).await;
    let queue = &flow.controller.model.run_queue;
    assert_eq!(queue.review.as_ref().unwrap().request.batch, Some(id));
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
        draft.batch_id = Some(open.batch_id);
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
    assert_eq!(flow.controller.drafts.queue.batch_id, Some(id));
    assert!(flow.controller.take_write().is_none());
    assert!(!flow.controller.model.run_queue.pending_submission);
}
