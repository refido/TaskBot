use chrono::Utc;
use eframe::egui::{self, accesskit::Role};
use egui_kittest::{
    Harness,
    kittest::{By, Queryable},
};
use std::{sync::Arc, time::Duration};
use zeroize::Zeroizing;

use crate::{
    client::Api,
    controller::{BrowseIntent, Clock, Completion, Controller, Intent, Poll},
    fixture::{self, Scenario, run_id},
    model::{Model, Page, Problem, wib},
    read::{Data, Query, Report, ReportItems},
    read_transport, shell, transport,
};

async fn api(scenario: Scenario) -> Api {
    Api::new(&fixture::serve_test(scenario, Utc::now()).await).unwrap()
}

fn poll(query: Query) -> Poll {
    Poll {
        summary: Default::default(),
        numbers: false,
        query,
        finished_totals: Default::default(),
        generation: 1,
        session: 1,
        token: Arc::new(Zeroizing::new(fixture::TOKEN.into())),
        day: wib(Utc::now()).date_naive(),
    }
}

async fn get(api: &Api, query: Query) -> Data {
    read_transport::read(api, &poll(query)).await.unwrap()
}

#[tokio::test]
async fn summary_polls_only_visible_running_runs_and_reads_final_once() {
    use crate::runs::summary::Response;

    let api = api(Scenario::SummaryLifecycle).await;
    let mut controller = Controller::default();
    let mut clock = Clock {
        elapsed: Duration::ZERO,
        utc: Utc::now(),
    };
    controller.drafts.token.push_str(fixture::TOKEN);
    controller.dispatch(Intent::Unlock, &clock);
    controller.dispatch(Intent::Navigate(Page::Runs), &clock);
    controller.dispatch(Intent::Browse(BrowseIntent::Run(run_id(1))), &clock);

    for step in 0..8 {
        assert!(controller.advance(&clock, false).is_none());
        let poll = controller.advance(&clock, true).unwrap();
        let payload = transport::request(&api, &poll).await;
        let Ok(crate::controller::Payload::Read(data)) = &payload else {
            panic!("Expected run details");
        };
        let Data::Run(detail) = &**data else {
            panic!("Expected a run");
        };
        assert!(detail.summary.page.is_none());
        assert!(matches!(
            (step, &detail.summary.snapshot),
            (0, Some(Response::NotReady))
                | (1, Some(Response::Updated(_, _)))
                | (2, Some(Response::Unchanged))
                | (3, Some(Response::Failed))
                | (4, Some(Response::NotReady))
                | (5, Some(Response::Failed))
                | (6, Some(Response::Updated(_, _)))
                | (7, None)
        ));
        controller.complete(
            Completion {
                result: payload,
                session: poll.session,
                generation: poll.generation,
                day: poll.day,
            },
            &clock,
        );
        let state = &controller.model.run_summary;
        assert_eq!(state.not_ready, matches!(step, 0 | 4));
        assert_eq!(state.stale, matches!(step, 0 | 3..=5));
        assert_eq!(state.final_read, step >= 6);
        let processed = state
            .snapshot
            .as_ref()
            .map(|snapshot| snapshot.progress["total_niks"].as_u64().unwrap());
        assert_eq!(
            processed,
            match step {
                0 => None,
                1..=5 => Some(4_990),
                _ => Some(5_000),
            }
        );
        let delay = if step < 6 { 3 } else { 10 };
        assert_eq!(
            controller.wake_after(&clock),
            Some(Duration::from_secs(delay))
        );
        clock.elapsed += Duration::from_secs(delay);
    }
}

#[tokio::test]
async fn summary_customer_pages_are_lazy_bounded_masked_and_dropped() {
    use crate::runs::summary::Action;

    for (scenario, reveal) in [
        (Scenario::ReadOnly, false),
        (Scenario::CustomerRaw, true),
        (Scenario::CustomerRawDespiteMask, false),
    ] {
        let api = api(scenario).await;
        let mut controller = Controller::default();
        let clock = Clock {
            elapsed: Duration::ZERO,
            utc: Utc::now(),
        };
        controller.drafts.token.push_str(fixture::TOKEN);
        controller.dispatch(Intent::Unlock, &clock);
        controller.dispatch(Intent::Navigate(Page::Runs), &clock);
        controller.dispatch(Intent::Browse(BrowseIntent::Run(run_id(0))), &clock);
        for (step, action) in [
            None,
            Some(Action::Open("successful".into())),
            Some(Action::Offset(50)),
        ]
        .into_iter()
        .enumerate()
        {
            if let Some(action) = action {
                controller.dispatch(Intent::Summary(action), &clock);
            }
            let poll = controller.advance(&clock, true).unwrap();
            assert_eq!(poll.summary.page.is_some(), step > 0);
            let result = transport::request(&api, &poll).await;
            controller.complete(
                Completion {
                    result,
                    session: poll.session,
                    generation: poll.generation,
                    day: poll.day,
                },
                &clock,
            );
            assert!(!controller.model.run_summary.reveal);
            if step > 0 {
                let page = controller.model.run_summary.page.as_ref().unwrap();
                assert_eq!(page.customers.len(), 50);
                assert_eq!(page.offset, (step - 1) * 50);
                assert_eq!(page.customers[0].is_some(), reveal);
                if step == 1 {
                    assert!(page.customers[1].is_none());
                }
                controller.dispatch(Intent::Summary(Action::Reveal(true)), &clock);
                assert_eq!(controller.model.run_summary.reveal, reveal);
            }
        }
        controller.dispatch(Intent::Browse(BrowseIntent::Back), &clock);
        assert!(controller.model.run_summary.snapshot.is_none());
        assert!(controller.model.run_summary.page.is_none());
        controller.dispatch(Intent::Browse(BrowseIntent::Run(run_id(0))), &clock);
        controller.dispatch(Intent::Summary(Action::Open("successful".into())), &clock);
        let poll = controller.advance(&clock, true).unwrap();
        let result = transport::request(&api, &poll).await;
        controller.dispatch(Intent::Lock, &clock);
        controller.complete(
            Completion {
                result,
                session: poll.session,
                generation: poll.generation,
                day: poll.day,
            },
            &clock,
        );
        assert!(controller.model.run_summary.selection.is_none());
        assert!(controller.model.run_summary.page.is_none());
    }
}

fn accept_run_poll(
    controller: &mut Controller,
    poll: Poll,
    result: Result<crate::controller::Payload, Problem>,
    clock: &Clock,
) {
    controller.complete(
        Completion {
            result,
            session: poll.session,
            generation: poll.generation,
            day: poll.day,
        },
        clock,
    );
}

#[tokio::test]
async fn summary_final_pages_revalidate_masking_and_clear_reveal_on_stale() {
    use crate::runs::summary::{Action, Response, Update};

    let api = api(Scenario::CustomerRaw).await;
    let mut controller = Controller::default();
    let mut clock = Clock {
        elapsed: Duration::ZERO,
        utc: Utc::now(),
    };
    controller.drafts.token.push_str(fixture::TOKEN);
    controller.dispatch(Intent::Unlock, &clock);
    controller.dispatch(Intent::Navigate(Page::Runs), &clock);
    controller.dispatch(Intent::Browse(BrowseIntent::Run(run_id(0))), &clock);
    controller.dispatch(Intent::Summary(Action::Open("successful".into())), &clock);
    let poll = controller.advance(&clock, true).unwrap();
    let result = transport::request(&api, &poll).await;
    accept_run_poll(&mut controller, poll, result, &clock);
    assert!(controller.model.run_summary.final_read);
    controller.model.run_summary.page_current = false;
    controller.dispatch(Intent::Summary(Action::Reveal(true)), &clock);
    assert!(!controller.model.run_summary.reveal);
    controller.model.run_summary.page_current = true;
    controller.dispatch(Intent::Summary(Action::Reveal(true)), &clock);
    assert!(controller.model.run_summary.reveal);
    assert!(controller.advance(&clock, false).is_none());
    assert!(!controller.model.run_summary.reveal);
    controller.dispatch(Intent::Summary(Action::Reveal(true)), &clock);
    assert!(controller.model.run_summary.reveal);

    let (_, tag) = api.settings(fixture::TOKEN).await.ok().unwrap();
    let tag = crate::controller::write_policy::SettingsBaseline::capture(tag);
    api.patch_settings(fixture::TOKEN, &tag, &crate::wire::SettingsPatch::default())
        .await
        .ok()
        .unwrap();
    clock.elapsed += Duration::from_secs(3);
    let poll = controller.advance(&clock, true).unwrap();
    assert!(!controller.model.run_summary.page_current);
    let result = transport::request(&api, &poll).await;
    accept_run_poll(&mut controller, poll, result, &clock);
    assert!(controller.model.run_summary.page_current);
    assert!(!controller.model.run_summary.reveal);
    assert!(
        controller
            .model
            .run_summary
            .page
            .as_ref()
            .unwrap()
            .allows_reveal
    );

    controller.dispatch(Intent::Summary(Action::Reveal(true)), &clock);
    assert!(controller.model.run_summary.reveal);
    controller.model.run_summary.apply(Update {
        snapshot: Some(Response::Failed),
        ..Default::default()
    });
    assert!(!controller.model.run_summary.reveal);
    controller.model.run_summary.apply(Update {
        snapshot: Some(Response::Unchanged),
        ..Default::default()
    });
    controller.dispatch(Intent::Summary(Action::Reveal(true)), &clock);
    assert!(controller.model.run_summary.reveal);

    let (_, tag) = api.settings(fixture::TOKEN).await.ok().unwrap();
    let tag = crate::controller::write_policy::SettingsBaseline::capture(tag);
    api.patch_settings(
        fixture::TOKEN,
        &tag,
        &crate::wire::SettingsPatch {
            mask_nik: Some(true),
            ..Default::default()
        },
    )
    .await
    .ok()
    .unwrap();
    clock.elapsed += Duration::from_secs(3);
    let poll = controller.advance(&clock, true).unwrap();
    let result = transport::request(&api, &poll).await;
    accept_run_poll(&mut controller, poll, result, &clock);
    assert!(!controller.model.run_summary.reveal);
    assert!(
        controller
            .model
            .run_summary
            .page
            .as_ref()
            .unwrap()
            .customers
            .iter()
            .all(Option::is_none)
    );

    controller.model.run_summary.reveal = true;
    clock.elapsed += Duration::from_secs(6);
    assert!(controller.advance(&clock, true).is_some());
    assert!(controller.model.stale);
    assert!(!controller.model.run_summary.reveal);
}

#[test]
fn summary_terminal_retries_stop_after_three_failures() {
    use crate::runs::summary::{Response, State, Update};
    let mut state = State::default();
    for response in [Response::NotReady, Response::Failed, Response::NotReady] {
        assert!(state.request().read_snapshot);
        state.apply(Update {
            snapshot: Some(response),
            terminal: true,
            ..Default::default()
        });
        assert!(!state.final_read);
    }
    assert!(!state.request().read_snapshot);
    assert!(state.unavailable);
    assert!(state.stale);
    assert!(!state.fast_refresh());

    let mut state = State::default();
    state.apply(Update {
        snapshot: Some(Response::Unchanged),
        terminal: true,
        ..Default::default()
    });
    assert!(state.final_read);
    assert!(!state.request().read_snapshot);
}

#[tokio::test]
async fn summary_rejects_customer_page_for_another_run() {
    use crate::runs::summary::{Response, Selection};
    let api = api(Scenario::SummaryWrongPageRun).await;
    let mut request = poll(Query::Run {
        id: run_id(0),
        load_report: false,
    });
    request.summary.page = Some((
        Selection {
            group: "successful".into(),
            offset: 0,
        },
        None,
    ));
    let Data::Run(detail) = read_transport::read(&api, &request).await.unwrap() else {
        panic!("Expected run details");
    };
    assert!(matches!(detail.summary.page, Some(Response::Failed)));
}

#[tokio::test]
async fn accessible_rekap_shadow_shows_read_only_run_evidence_when_present() {
    let browse = || Some(BrowseIntent::Run(run_id(0)));
    let old_api = api(Scenario::ReadOnly).await;
    let old = show(model_for(&old_api, Page::Runs, browse()).await);
    assert!(old.query(By::new().label("Rekap shadow check")).is_none());

    let shadow_api = api(Scenario::RekapShadow).await;
    let mut harness = show(model_for(&shadow_api, Page::Runs, browse()).await);
    harness.get_by_label("Rekap shadow check").click();
    for _ in 0..20 {
        harness.run();
    }
    for label in [
        "Match",
        "No match yet",
        "Ambiguous",
        "Error",
        "Confirmed matched",
        "Confirmed missing",
        "Rereads",
        "Longest visibility delay",
        "12.5 s",
    ] {
        harness.get_by_label(label);
    }
}

#[tokio::test]
async fn accessible_rekap_check_settings_show_the_recorded_limits_read_only() {
    let browse = || Some(BrowseIntent::Run(run_id(0)));
    let old_api = api(Scenario::ReadOnly).await;
    let old = show(model_for(&old_api, Page::Runs, browse()).await);
    old.get_by_label("Rekap check settings · Not recorded");
    assert!(
        old.query(By::new().label("Rekap check settings · Off"))
            .is_none()
    );

    let shadow_api = api(Scenario::RekapShadow).await;
    let mut harness = show(model_for(&shadow_api, Page::Runs, browse()).await);
    harness.get_by_label("Rekap check settings · On").click();
    for _ in 0..20 {
        harness.run();
    }
    harness.get_by_label("The check started to read Rekap Penjualan with these limits.");
    // The short numbers also stand elsewhere on the page; the unit test checks each pair.
    for text in [
        "Total time limit",
        "90 s",
        "Most data requests",
        "Least time between requests",
        "750 ms",
        "Most repeat reads",
        "Wait before a repeat read",
        "12 s",
        "Extra time on each side of a sale",
        "7 s",
        "Longest sale that can match",
        "240 s",
    ] {
        harness.get_by_label(text);
    }
    let hint = "Its results are shown only while the backend runs with TASKBOT_REKAP_SHADOW=1.";
    assert!(harness.query(By::new().label(hint)).is_none());

    // The backend now runs with the check off, so it leaves the results out.
    let snapshot = harness.state_mut().run_summary.snapshot.as_mut().unwrap();
    snapshot.rekap_shadow = None;
    for _ in 0..20 {
        harness.run();
    }
    harness.get_by_label(hint);
}

#[tokio::test]
async fn accessible_summary_customer_masking_and_collapse() {
    use crate::runs::summary::{Action, Page as CustomerPage, Response, Update, WirePage};
    let api = api(Scenario::CustomerRaw).await;
    let mut controller = Controller::default();
    let clock = Clock {
        elapsed: Duration::ZERO,
        utc: Utc::now(),
    };
    controller.drafts.token.push_str(fixture::TOKEN);
    controller.dispatch(Intent::Unlock, &clock);
    controller.dispatch(Intent::Navigate(Page::Runs), &clock);
    controller.dispatch(Intent::Browse(BrowseIntent::Run(run_id(0))), &clock);
    let poll = controller.advance(&clock, true).unwrap();
    let result = transport::request(&api, &poll).await;
    accept_run_poll(&mut controller, poll, result, &clock);
    let mut harness = Harness::builder()
        .with_size(egui::vec2(1100., 1200.))
        .build_state(
            move |ctx, controller: &mut Controller| {
                for intent in shell::render(ctx, &controller.model, &mut controller.drafts, None) {
                    controller.dispatch(intent, &clock);
                }
            },
            controller,
        );
    assert!(
        harness
            .query(By::new().label("Customer outcome group"))
            .is_none()
    );
    harness.get_by_label("Summary customer lists").click();
    harness.run();
    let controller = harness.state_mut();
    let clock = Clock {
        elapsed: Duration::ZERO,
        utc: Utc::now(),
    };
    controller.dispatch(Intent::Summary(Action::Open("successful".into())), &clock);
    let raw = format!("{:016}", 0);
    controller.model.run_summary.apply(Update {
        page: Some(Response::Updated(
            CustomerPage::from_wire(WirePage {
                run_id: run_id(0),
                group: "successful".into(),
                offset: 0,
                total: 1,
                allows_reveal: true,
                settings_version: 1,
                customers: vec![raw.clone()],
            }),
            "\"fixture\"".into(),
        )),
        ..Default::default()
    });
    harness.run();
    assert!(harness.query(By::new().label(&raw)).is_none());
    harness
        .get_by_label("Reveal summary customer numbers")
        .click();
    harness.run();
    assert!(harness.query(By::new().label(&raw)).is_some());
    harness
        .get_by_label("Reveal summary customer numbers")
        .focus();
    harness.run();
    harness.state_mut().model.run_summary.page_current = false;
    harness.run();
    assert!(harness.query(By::new().label(&raw)).is_none());
    assert!(
        harness
            .get_by_label("Reveal summary customer numbers")
            .is_focused()
    );
    harness.state_mut().model.run_summary.page_current = true;
    harness.run();
    assert!(harness.query(By::new().label(&raw)).is_some());
    harness.state_mut().model.run_summary.apply(Update {
        snapshot: Some(Response::Failed),
        ..Default::default()
    });
    harness.run();
    harness.get_by_label("Summary is stale. Showing the last successful read.");
    assert!(harness.query(By::new().label(&raw)).is_none());
    harness.get_by_label("Summary customer lists").click();
    for _ in 0..20 {
        harness.run();
    }
    assert!(harness.state().model.run_summary.page.is_none());
    assert!(harness.state().model.run_summary.selection.is_none());
}

#[tokio::test]
async fn accessible_live_and_interrupted_totals_are_partial() {
    let api = api(Scenario::ReadOnly).await;
    for (index, status) in [(1, "Running"), (7, "Needs review")] {
        let mut model = model_for(&api, Page::Runs, Some(BrowseIntent::Run(run_id(index)))).await;
        let Some(Data::Run(detail)) = &mut model.read else {
            panic!()
        };
        detail.report = Report::Totals(crate::model::Counts::default());
        let harness = show(model);
        harness.get_by_label(status);
        harness.get_by_label("Partial report totals");
    }
}

#[tokio::test]
async fn phase_two_settings_operators_and_failure_envelopes() {
    let api = api(Scenario::ReadOnly).await;
    let Data::Settings(settings) = get(&api, Query::Settings).await else {
        panic!()
    };
    assert_eq!(settings.version, 1);
    assert_eq!(settings.concurrency, None);
    assert_eq!(settings.max_batch_size, 25_000);
    assert!(matches!(
        get(&api, Query::Intake(None)).await,
        Data::Intake(data) if data.limit == 25_000
    ));
    assert_eq!(settings.history[0].fields, ["Concurrency"]);
    let Data::Operators(list) = get(&api, Query::Operators).await else {
        panic!()
    };
    assert_eq!(list.len(), 8);
    let Data::Operator(operator) = get(&api, Query::Operator("operator_07".into())).await else {
        panic!()
    };
    assert!(!operator.active && !operator.has_credentials);
    assert_eq!(operator.table, "OPERATOR_7");

    let rejected = Poll {
        token: Arc::new(Zeroizing::new("rejected-fixture-token".into())),
        ..poll(Query::Operators)
    };
    assert!(matches!(
        transport::request(&api, &rejected).await,
        Err(Problem::Unauthorized)
    ));
    assert!(matches!(
        read_transport::read(&self::api(Scenario::DbDown).await, &poll(Query::Settings)).await,
        Err(Problem::DatabaseUnavailable)
    ));
    assert!(matches!(
        read_transport::read(
            &self::api(Scenario::DependencyDown).await,
            &poll(Query::Settings)
        )
        .await,
        Err(Problem::Dependency)
    ));
}

#[tokio::test]
async fn phase_two_batch_status_state_reason_and_offset_filters() {
    let api = api(Scenario::ReadOnly).await;
    let Data::Batches(open) = get(
        &api,
        Query::Batches {
            status: "open",
            offset: 0,
        },
    )
    .await
    else {
        panic!()
    };
    assert!(open.iter().all(|batch| batch.status == "Open"));
    assert_eq!(open.len(), 4);
    let id = open[0].id;
    for (reason, label) in crate::read::SKIP_REASONS.iter().skip(1) {
        let Data::Batch(info) = get(
            &api,
            Query::Batch {
                id,
                state: "skipped",
                reason,
                offset: 0,
            },
        )
        .await
        else {
            panic!()
        };
        assert_eq!(info.items.len(), 1);
        assert_eq!(info.items[0].reason, Some(*label));
    }
    let Data::Batch(page) = get(
        &api,
        Query::Batch {
            id,
            state: "pending",
            reason: "",
            offset: 50,
        },
    )
    .await
    else {
        panic!()
    };
    assert_eq!(page.items.len(), 4);
    assert_eq!(page.items[0].position, 57);
    let Data::Batches(finished) = get(
        &api,
        Query::Batches {
            status: "finished",
            offset: 0,
        },
    )
    .await
    else {
        panic!()
    };
    assert_eq!(finished.len(), 1);
    let Data::Batch(finished) = get(
        &api,
        Query::Batch {
            id: finished[0].id,
            state: "",
            reason: "",
            offset: 0,
        },
    )
    .await
    else {
        panic!()
    };
    assert!(finished.items.is_empty());
    assert_eq!(
        (
            finished.batch.total,
            finished.batch.skipped,
            finished.batch.pending
        ),
        (6, 6, 0)
    );
}

#[tokio::test]
async fn phase_two_run_filters_details_report_availability_and_masking() {
    let api = api(Scenario::ReadOnly).await;
    for (key, label) in crate::read::RUN_STATUSES.iter().skip(1) {
        let Data::Runs(list) = get(
            &api,
            Query::Runs {
                status: key,
                operator: String::new(),
                offset: 0,
            },
        )
        .await
        else {
            panic!()
        };
        assert!(!list.is_empty());
        assert!(list.iter().all(|run| run.status.label() == *label));
    }
    let Data::Runs(filtered) = get(
        &api,
        Query::Runs {
            status: "running",
            operator: "operator_02".into(),
            offset: 0,
        },
    )
    .await
    else {
        panic!()
    };
    assert_eq!(filtered.len(), 1);
    let Data::Runs(no_rows) = get(
        &api,
        Query::Runs {
            status: "running",
            operator: "operator_02".into(),
            offset: 50,
        },
    )
    .await
    else {
        panic!()
    };
    assert!(no_rows.is_empty());
    for (index, matcher) in [(2, "unlinked"), (3, "missing"), (4, "unreadable")] {
        let Data::Run(detail) = get(
            &api,
            Query::Run {
                id: run_id(index),
                load_report: false,
            },
        )
        .await
        else {
            panic!()
        };
        assert!(matches!(
            (matcher, detail.report),
            ("unlinked", Report::Unlinked)
                | ("missing", Report::Missing)
                | ("unreadable", Report::Unreadable)
        ));
        assert!(detail.items.is_none());
    }
    let Data::Run(detail) = get(
        &api,
        Query::Run {
            id: run_id(0),
            load_report: false,
        },
    )
    .await
    else {
        panic!()
    };
    assert!(matches!(detail.report, Report::Totals(_)));
    assert_eq!(detail.run.settings_version, Some(1));
    assert_eq!(detail.run.persistence, "Successful");
    assert!(detail.items.is_none());
    let raw = api.run_items(fixture::TOKEN, run_id(0)).await.ok().unwrap();
    assert!(
        raw[0]
            .nik
            .as_deref()
            .is_some_and(|number| number == fixture::raw_report_number())
    );
    let Data::Run(detail) = get(
        &api,
        Query::Run {
            id: run_id(0),
            load_report: true,
        },
    )
    .await
    else {
        panic!()
    };
    let Some(ReportItems::Rows(rows)) = detail.items else {
        panic!()
    };
    assert_eq!(rows[0].customer.as_deref(), Some("••••••••••••••••"));
    let Data::Run(empty) = get(
        &api,
        Query::Run {
            id: run_id(5),
            load_report: true,
        },
    )
    .await
    else {
        panic!()
    };
    assert!(matches!(empty.items, Some(ReportItems::Rows(rows)) if rows.is_empty()));
}

fn show(model: Model) -> Harness<'static, Model> {
    let mut drafts = crate::model::Drafts {
        origin: "http://127.0.0.1:9100".into(),
        ..Default::default()
    };
    Harness::builder()
        .with_size(egui::vec2(1100.0, 760.0))
        .build_state(
            move |ctx, model| {
                let _ = shell::render(ctx, model, &mut drafts, None);
            },
            model,
        )
}

async fn model_for(api: &Api, page: Page, browse: Option<BrowseIntent>) -> Model {
    let clock = Clock {
        elapsed: Duration::ZERO,
        utc: Utc::now(),
    };
    let mut controller = Controller::default();
    controller.drafts.token.push_str(fixture::TOKEN);
    controller.dispatch(Intent::Unlock, &clock);
    controller.dispatch(Intent::Navigate(page), &clock);
    if let Some(intent) = browse {
        controller.dispatch(Intent::Browse(intent), &clock);
    }
    let request = controller.advance(&clock, true).unwrap();
    let result = transport::request(api, &request).await;
    controller.complete(
        Completion {
            generation: request.generation,
            session: request.session,
            day: request.day,
            result,
        },
        &clock,
    );
    controller.model
}

fn named_focus(harness: &mut Harness<'_, Model>, name: &str) {
    harness.get_by_label(name).focus();
    harness.run();
    assert!(harness.get_by_label(name).is_focused(), "{name}");
}

#[tokio::test]
async fn accessible_settings_operators_batches_runs_and_help() {
    let api = api(Scenario::ReadOnly).await;
    let mut settings = show(model_for(&api, Page::Settings, None).await);
    settings.get_by_label("Settings version 1");
    settings.get_by_label("No configured limit");
    settings.get_by_label("Settings history");
    named_focus(&mut settings, "API origin");
    settings.key_press(egui::Key::Tab);
    settings.run();
    assert!(settings.get_by_label("Use origin").is_focused());

    let mut operators = show(model_for(&api, Page::Operators, None).await);
    named_focus(&mut operators, "operator_01");
    operators.key_press(egui::Key::Tab);
    operators.run();
    assert!(operators.get_by_label("operator_02").is_focused());
    let operator = show(
        model_for(
            &api,
            Page::Operators,
            Some(BrowseIntent::Operator("operator_07".into())),
        )
        .await,
    );
    operator.get_by_label("Inactive");
    operator.get_by_label("Not configured");
    operator.get_by_label("OPERATOR_7");

    let mut batches = show(model_for(&api, Page::Batches, None).await);
    batches.get_by_label("Batch status");
    named_focus(&mut batches, "Paste measurement");
    let Data::Batches(rows) = batches.state().read.as_ref().unwrap() else {
        panic!()
    };
    let finished_id = rows
        .iter()
        .find(|batch| batch.status == "Finished")
        .unwrap()
        .id;
    let first_batch = rows[0].id.to_string();
    batches.key_press(egui::Key::Tab);
    batches.run();
    assert!(batches.get_by_label(&first_batch).is_focused());
    let batch = show(model_for(&api, Page::Batches, Some(BrowseIntent::Batch(finished_id))).await);
    batch.get_by_label("Item state");
    batch.get_by_label("Skip reason");
    batch.get_by_label("Finished batch retains counts. Item rows have been removed.");

    let mut runs = show(model_for(&api, Page::Runs, None).await);
    runs.get_by_label("Run status");
    for title in ["Submitted · WIB", "Started · WIB", "Ended · WIB", "Run ID"] {
        runs.get_by_label(title);
    }
    let Data::Runs(rows) = runs.state().read.as_ref().unwrap() else {
        panic!()
    };
    let first = wib(rows[0].submitted).format("%d %b %H:%M:%S").to_string();
    assert!(runs.query_all(By::new().label(&first)).next().is_some());
    runs.get_by_label(&rows[0].id.to_string());
    named_focus(&mut runs, "Operator ID");
    runs.key_press(egui::Key::Tab);
    runs.run();
    assert!(runs.get_by_label("Apply operator filter").is_focused());
    let review = show(model_for(&api, Page::Runs, Some(BrowseIntent::Run(run_id(7)))).await);
    review.get_by_label("Needs review");
    review.get_by_label("Check the sale in Rekap Penjualan before queueing again.");
    review.get_by_label("Open the Rekap Penjualan procedure");
    review.get_by_label("Settings version (claim-time)");

    let mut help = show(Model {
        unlocked: true,
        page: Page::Help,
        ..Default::default()
    });
    named_focus(&mut help, "Operator API guide");
    help.key_press(egui::Key::Tab);
    help.run();
    assert!(help.get_by_label("Desktop GUI plan").is_focused());
}

#[tokio::test]
async fn report_reveal_checks_mask_and_discards_late_and_hidden_numbers() {
    let api = api(Scenario::CustomerRaw).await;
    let clock = Clock {
        elapsed: Duration::ZERO,
        utc: Utc::now(),
    };
    let mut c = Controller::default();
    c.drafts.token.push_str(fixture::TOKEN);
    c.dispatch(Intent::Unlock, &clock);
    c.dispatch(Intent::Navigate(Page::Runs), &clock);
    c.dispatch(Intent::Browse(BrowseIntent::Run(run_id(0))), &clock);
    c.dispatch(Intent::Browse(BrowseIntent::LoadReport), &clock);
    let disclosed = |c: &Controller| {
        let Some(Data::Run(d)) = &c.model.read else {
            panic!()
        };
        let Some(ReportItems::Rows(rows)) = &d.items else {
            panic!()
        };
        rows[0].revealed.is_some()
    };
    for reveal in [false, true] {
        if reveal {
            c.dispatch(Intent::Browse(BrowseIntent::RevealReport(true)), &clock);
        }
        let poll = c.advance(&clock, true).unwrap();
        let result = transport::request(&api, &poll).await;
        accept_run_poll(&mut c, poll, result, &clock);
        assert_eq!(disclosed(&c), reveal);
        let mut h = show(std::mem::take(&mut c.model));
        h.get_by_label("Show full NIK");
        assert_eq!(
            h.query(By::new().label(&fixture::raw_report_number()))
                .is_some(),
            reveal
        );
        c.model = std::mem::take(h.state_mut());
    }
    c.advance(&clock, false);
    assert!(!disclosed(&c));
    c.dispatch(Intent::Browse(BrowseIntent::RevealReport(true)), &clock);
    let poll = c.advance(&clock, true).unwrap();
    let result = transport::request(&api, &poll).await;
    c.dispatch(Intent::Browse(BrowseIntent::RevealReport(false)), &clock);
    accept_run_poll(&mut c, poll, result, &clock);
    assert!(!disclosed(&c));
    let (_, tag) = api.settings(fixture::TOKEN).await.ok().unwrap();
    let baseline = crate::controller::write_policy::SettingsBaseline::capture(tag);
    api.patch_settings(
        fixture::TOKEN,
        &baseline,
        &crate::wire::SettingsPatch {
            mask_nik: Some(true),
            ..Default::default()
        },
    )
    .await
    .ok()
    .unwrap();
    c.dispatch(Intent::Browse(BrowseIntent::RevealReport(true)), &clock);
    let poll = c.advance(&clock, true).unwrap();
    let result = transport::request(&api, &poll).await;
    accept_run_poll(&mut c, poll, result, &clock);
    assert!(!disclosed(&c));
    assert!(!c.model.browse.reveal_report);
    show(c.model).get_by_label("Customer-number masking is enabled in Settings.");
}

#[tokio::test]
async fn a_mixed_report_names_why_each_number_stays_hidden() {
    let api = api(Scenario::CustomerRaw).await;
    let clock = Clock {
        elapsed: Duration::ZERO,
        utc: Utc::now(),
    };
    let mut c = Controller::default();
    c.drafts.token.push_str(fixture::TOKEN);
    c.dispatch(Intent::Unlock, &clock);
    c.dispatch(Intent::Navigate(Page::Runs), &clock);
    c.dispatch(Intent::Browse(BrowseIntent::Run(run_id(0))), &clock);
    for reveal in [false, true] {
        c.dispatch(
            Intent::Browse(if reveal {
                BrowseIntent::RevealReport(true)
            } else {
                BrowseIntent::LoadReport
            }),
            &clock,
        );
        let poll = c.advance(&clock, true).unwrap();
        let result = transport::request(&api, &poll).await;
        accept_run_poll(&mut c, poll, result, &clock);
        let mut h = show(std::mem::take(&mut c.model));
        h.get_by_label_contains("1 of 3 numbers on this page can be shown. 1 came from the API");
        let shown = |h: &Harness<'_, Model>, text: &str| h.query_all_by_label(text).count();
        assert_eq!(
            shown(&h, &fixture::raw_report_number()),
            usize::from(reveal)
        );
        assert_eq!(shown(&h, "Masked by the API"), usize::from(reveal));
        assert_eq!(shown(&h, "Unavailable"), usize::from(reveal));
        assert!(h.query_by_label_contains("999900").is_none());
        c.model = std::mem::take(h.state_mut());
    }
    // Hiding the window drops the number and the labels together.
    c.advance(&clock, false);
    let h = show(std::mem::take(&mut c.model));
    for hidden in [fixture::raw_report_number().as_str(), "Masked by the API"] {
        assert!(h.query_by_label(hidden).is_none());
    }
}

#[tokio::test]
async fn accessible_report_errors_and_masked_report_table() {
    let api = api(Scenario::ReadOnly).await;
    for (index, status, report) in [
        (0, "Completed", None),
        (1, "Running", Some("Report is not available yet")),
        (2, "Queued", Some("Report not linked yet")),
        (3, "Completed with errors", Some("Report folder is missing")),
        (4, "Failed", Some("Report cannot be read")),
        (6, "Cancelled", None),
        (7, "Needs review", None),
    ] {
        let harness =
            show(model_for(&api, Page::Runs, Some(BrowseIntent::Run(run_id(index)))).await);
        // The status dot and execution row can share the same text.
        assert!(
            harness.query_all(By::new().label(status)).next().is_some(),
            "{status}"
        );
        if let Some(report) = report {
            harness.get_by_label(report);
        }
    }
    for (index, label) in [(5, "No rows returned"), (0, "••••••••••••••••")]
    {
        let mut model = model_for(&api, Page::Runs, Some(BrowseIntent::Run(run_id(index)))).await;
        model.read = Some(
            get(
                &api,
                Query::Run {
                    id: run_id(index),
                    load_report: true,
                },
            )
            .await,
        );
        let harness = show(model);
        harness.get_by_label(label);
        assert!(
            harness
                .query(By::new().label(&fixture::raw_report_number()))
                .is_none()
        );
        assert!(harness.query(By::new().label("Synthetic name")).is_none());
        assert!(
            harness
                .query(By::new().label("Synthetic raw error"))
                .is_none()
        );
    }
    for (scenario, problem) in [
        (Scenario::DbDown, "Database unavailable"),
        (Scenario::DependencyDown, "API dependency unavailable"),
    ] {
        let harness = show(model_for(&self::api(scenario).await, Page::Operators, None).await);
        harness.get_by_label(problem);
        harness.get(By::new().label_contains("Last checked").role(Role::Label));
    }
}

#[tokio::test]
async fn accessible_summary_progress_and_collapsed_sections() {
    let api = api(Scenario::ReadOnly).await;
    let mut harness = show(model_for(&api, Page::Runs, Some(BrowseIntent::Run(run_id(0)))).await);
    harness.get_by_label("Summary");
    harness.get_by_label("Processed 5000");
    harness.get_by_label("Performance");
    assert!(
        harness
            .query(By::new().label("Total runtime seconds"))
            .is_none()
    );
    harness.get_by_label("Performance").click();
    harness.run();
    harness.get_by_label("Total runtime seconds");
}

#[test]
fn every_page_reports_staleness_and_last_check() {
    let now = Utc::now();
    for page in Page::ALL {
        let harness = show(Model {
            unlocked: true,
            page,
            stale: true,
            problem: Some(Problem::Unreachable),
            checked_at: Some(now),
            last_success: Some(now),
            ..Default::default()
        });
        harness.get_by_label("API unreachable");
        harness.get(By::new().label_contains("Last checked").role(Role::Label));
        harness.get(By::new().label_contains("Stale").role(Role::Label));
    }
}

#[tokio::test]
async fn run_total_service_error_and_raw_batch_number_accessibility() {
    let failure = api(Scenario::TotalsDown).await;
    let model = model_for(&failure, Page::Runs, Some(BrowseIntent::Run(run_id(0)))).await;
    assert_eq!(model.problem, Some(Problem::DatabaseUnavailable));
    show(model).get_by_label("Database unavailable");

    let api = api(Scenario::ReadOnly).await;
    let Data::Batches(rows) = get(
        &api,
        Query::Batches {
            status: "open",
            offset: 0,
        },
    )
    .await
    else {
        panic!()
    };
    let id = rows[0].id;
    let model = model_for(&api, Page::Batches, Some(BrowseIntent::Batch(id))).await;
    let harness = show(model);
    assert!(
        harness
            .query_all(By::new().label("••••••••••••••••"))
            .next()
            .is_some()
    );
    assert!(
        harness
            .query_all(By::new().label_contains(&format!("{:016}", 3)))
            .next()
            .is_none()
    );
    let Data::Batches(rows) = get(
        &api,
        Query::Batches {
            status: "expired",
            offset: 0,
        },
    )
    .await
    else {
        panic!()
    };
    let model = model_for(&api, Page::Batches, Some(BrowseIntent::Batch(rows[0].id))).await;
    show(model).get_by_label("Expired batch retains counts. Item rows have been removed.");
}

// ---- P2 · Desktop API docs action (G03) ----

mod api_docs {
    use super::*;
    use crate::read_transport::docs::{
        DocsAvailability, DocsPage, DocsProbe, docs_url, probe_docs,
    };

    const PAGES: [(DocsPage, &str); 2] = [
        (DocsPage::Swagger, "/v1/docs"),
        (DocsPage::Schema, "/v1/openapi.json"),
    ];

    #[test]
    fn urls_are_exactly_the_loopback_origin_plus_the_docs_path() {
        for origin in [
            "http://127.0.0.1:5000",
            "http://localhost:5000",
            "http://[::1]:5000",
            "https://127.0.0.1:5443",
            "http://127.0.0.1",
        ] {
            for (page, path) in PAGES {
                assert_eq!(
                    docs_url(origin, page).as_deref(),
                    Some(format!("{origin}{path}").as_str())
                );
            }
        }
    }

    #[test]
    fn urls_refuse_non_loopback_origins_paths_queries_and_credentials() {
        for origin in [
            "",
            "127.0.0.1:5000",
            "http://example.com",
            "http://example.com:5000",
            "http://127.0.0.2:5000",
            "http://0.0.0.0:5000",
            "http://127.0.0.1.example.com:5000",
            "http://localhost.example.com:5000",
            "http://127.0.0.1:5000/",
            "http://127.0.0.1:5000/v1",
            "http://127.0.0.1:5000?token=secret",
            "http://127.0.0.1:5000#token=secret",
            "http://user:secret@127.0.0.1:5000",
            "http://secret@127.0.0.1:5000",
            "ftp://127.0.0.1:5000",
            "file:///C:/docs",
            "javascript:alert(1)",
        ] {
            for (page, _) in PAGES {
                assert_eq!(docs_url(origin, page), None, "{origin}");
            }
        }
    }

    #[test]
    fn urls_never_carry_the_token_or_a_query() {
        for (page, _) in PAGES {
            let url = docs_url("http://127.0.0.1:5000", page).unwrap();
            assert!(!url.contains(fixture::TOKEN));
            assert!(!url.contains('?') && !url.contains('#') && !url.contains('@'));
        }
    }

    #[test]
    fn only_a_served_docs_page_enables_the_actions() {
        assert!(DocsAvailability::Available.enabled());
        for state in [
            DocsAvailability::Checking,
            DocsAvailability::Disabled,
            DocsAvailability::Unavailable,
        ] {
            assert!(!state.enabled());
        }
    }

    async fn closed_origin() -> String {
        let listener = fixture::bind(0).await.unwrap();
        let port = listener.local_addr().unwrap().port();
        drop(listener);
        format!("http://127.0.0.1:{port}")
    }

    #[tokio::test]
    async fn probe_reports_docs_on_off_and_backend_down() {
        let on = fixture::serve_test(Scenario::Populated, Utc::now()).await;
        assert_eq!(probe_docs(&on).await, DocsAvailability::Available);
        let off = fixture::serve_test(Scenario::DocsOff, Utc::now()).await;
        assert_eq!(probe_docs(&off).await, DocsAvailability::Disabled);
        assert_eq!(
            probe_docs(&closed_origin().await).await,
            DocsAvailability::Unavailable
        );
    }

    #[tokio::test]
    async fn probe_does_not_need_the_database_or_follow_other_statuses() {
        // The backend serves docs without the database, like `/v1/health`.
        let db_down = fixture::serve_test(Scenario::DbDown, Utc::now()).await;
        assert_eq!(probe_docs(&db_down).await, DocsAvailability::Available);
        // A non-loopback origin is never contacted.
        assert_eq!(
            probe_docs("http://example.com:80").await,
            DocsAvailability::Unavailable
        );
    }

    #[tokio::test]
    async fn probe_follows_no_redirect_and_counts_a_redirect_as_unavailable() {
        use std::sync::atomic::{AtomicUsize, Ordering};

        // A second loopback server that answers 200 to anything and counts the hits.
        let hits = Arc::new(AtomicUsize::new(0));
        let counter = hits.clone();
        let target = fixture::bind(0).await.unwrap();
        let port = target.local_addr().unwrap().port();
        let counting = axum::Router::new().fallback(move || {
            let counter = counter.clone();
            async move {
                counter.fetch_add(1, Ordering::SeqCst);
                "counted"
            }
        });
        tokio::spawn(async move { axum::serve(target, counting).await.unwrap() });
        let origin = fixture::serve_test(Scenario::DocsRedirect(port), Utc::now()).await;

        // The fixture really redirects there, and the target really counts.
        let http = reqwest::Client::builder()
            .no_proxy()
            .redirect(reqwest::redirect::Policy::none())
            .build()
            .unwrap();
        let reply = http.get(format!("{origin}/v1/docs")).send().await.unwrap();
        assert_eq!(reply.status(), reqwest::StatusCode::TEMPORARY_REDIRECT);
        let location = format!("http://127.0.0.1:{port}/v1/docs");
        assert_eq!(
            reply.headers()[reqwest::header::LOCATION].to_str().unwrap(),
            location
        );
        http.get(&location).send().await.unwrap();
        assert_eq!(hits.swap(0, Ordering::SeqCst), 1);

        assert_eq!(probe_docs(&origin).await, DocsAvailability::Unavailable);
        assert_eq!(
            hits.load(Ordering::SeqCst),
            0,
            "the probe followed a redirect"
        );
    }

    #[tokio::test]
    async fn fixture_docs_refuse_a_token_or_query_so_the_probe_test_can_see_one() {
        let origin = fixture::serve_test(Scenario::Populated, Utc::now()).await;
        let http = reqwest::Client::builder().no_proxy().build().unwrap();
        let clean = http.get(format!("{origin}/v1/docs")).send().await.unwrap();
        assert_eq!(clean.status(), reqwest::StatusCode::OK);
        let schema = http
            .get(format!("{origin}/v1/openapi.json"))
            .send()
            .await
            .unwrap();
        assert_eq!(schema.status(), reqwest::StatusCode::OK);
        let document: serde_json::Value = schema.json().await.unwrap();
        assert_eq!(document["info"]["title"], "TaskBot operator API");
        let bearer = http
            .get(format!("{origin}/v1/docs"))
            .bearer_auth(fixture::TOKEN)
            .send()
            .await
            .unwrap();
        assert_eq!(bearer.status(), reqwest::StatusCode::BAD_REQUEST);
        let query = http
            .get(format!("{origin}/v1/docs?token=x"))
            .send()
            .await
            .unwrap();
        assert_eq!(query.status(), reqwest::StatusCode::BAD_REQUEST);
    }

    #[test]
    fn background_probe_delivers_the_result_for_its_origin() {
        let runtime = tokio::runtime::Builder::new_current_thread()
            .enable_all()
            .build()
            .unwrap();
        let (on, off) = runtime.block_on(async {
            (
                fixture::serve_test(Scenario::Populated, Utc::now()).await,
                fixture::serve_test(Scenario::DocsOff, Utc::now()).await,
            )
        });
        // Keep the fixture servers running on another thread until the probes finish.
        let (stop, stopped) = tokio::sync::oneshot::channel::<()>();
        let keep = std::thread::spawn(move || {
            runtime.block_on(async move {
                let _ = stopped.await;
            })
        });
        for (origin, expected) in [
            (on, DocsAvailability::Available),
            (off, DocsAvailability::Disabled),
        ] {
            let probe = DocsProbe::start(origin.clone(), || {});
            assert_eq!(probe.origin(), origin);
            let mut result = None;
            for _ in 0..400 {
                result = probe.poll();
                if result.is_some() {
                    break;
                }
                std::thread::sleep(Duration::from_millis(10));
            }
            assert_eq!(result, Some(expected));
        }
        stop.send(()).unwrap();
        keep.join().unwrap();
    }

    struct Help {
        origin: String,
        docs: DocsAvailability,
        recheck: bool,
    }

    fn help(origin: &str, docs: DocsAvailability) -> Harness<'static, Help> {
        let mut harness = Harness::new_ui_state(
            |ui, state: &mut Help| {
                state.recheck |= crate::help::api_docs(ui, &state.origin, state.docs);
            },
            Help {
                origin: origin.into(),
                docs,
                recheck: false,
            },
        );
        harness.run();
        harness
    }

    fn opened(harness: &mut Harness<'static, Help>, label: &str) -> Vec<String> {
        harness.get_by_label(label).click();
        let mut urls = Vec::new();
        for _ in 0..3 {
            harness.step();
            urls.extend(
                harness.output().platform_output.commands.iter().filter_map(
                    |command| match command {
                        egui::OutputCommand::OpenUrl(open) => Some(open.url.clone()),
                        _ => None,
                    },
                ),
            );
        }
        urls
    }

    #[test]
    fn accessible_actions_open_exactly_the_docs_and_schema_urls() {
        let origin = "http://127.0.0.1:5000";
        let mut harness = help(origin, DocsAvailability::Available);
        assert_eq!(
            opened(&mut harness, "API documentation"),
            [format!("{origin}/v1/docs")]
        );
        assert_eq!(
            opened(&mut harness, "API schema"),
            [format!("{origin}/v1/openapi.json")]
        );
        assert!(!harness.state().recheck);
    }

    #[test]
    fn accessible_docs_off_explains_the_switch_and_opens_nothing() {
        let mut harness = help("http://127.0.0.1:5000", DocsAvailability::Disabled);
        harness.get_by_label(
            "API docs were not found. TASKBOT_API_DOCS=0 on the backend is one possible cause.",
        );
        assert!(opened(&mut harness, "API documentation").is_empty());
        assert!(opened(&mut harness, "API schema").is_empty());
    }

    #[test]
    fn accessible_backend_down_and_checking_open_nothing_and_offer_recheck() {
        let mut harness = help("http://127.0.0.1:5000", DocsAvailability::Unavailable);
        harness.get_by_label("Backend unavailable. Start the backend, then check again.");
        assert!(opened(&mut harness, "API documentation").is_empty());
        harness.get_by_label("Check again").click();
        harness.run();
        assert!(harness.state().recheck);

        let mut harness = help("http://127.0.0.1:5000", DocsAvailability::Checking);
        harness.get_by_label("Checking whether the backend serves API docs…");
        assert!(opened(&mut harness, "API schema").is_empty());
    }

    #[test]
    fn accessible_invalid_origin_opens_nothing_even_if_marked_available() {
        let mut harness = help("http://example.com:5000", DocsAvailability::Available);
        harness.get_by_label("Set a loopback backend origin to use the API docs.");
        assert!(opened(&mut harness, "API documentation").is_empty());
        assert!(opened(&mut harness, "API schema").is_empty());
    }
}

#[test]
fn wired_help_page_shows_docs_card_and_opens_docs() {
    let help = |docs| Model {
        page: Page::Help,
        unlocked: true,
        origin: "http://127.0.0.1:9100".into(),
        api_docs: docs,
        ..Default::default()
    };
    use crate::read_transport::docs::DocsAvailability;
    show(help(DocsAvailability::Disabled)).get_by_label(
        "API docs were not found. TASKBOT_API_DOCS=0 on the backend is one possible cause.",
    );
    let mut harness = show(help(DocsAvailability::Available));
    harness.get_by_label("GUI user guide");
    harness.get_by_label("API documentation").click();
    let mut urls = Vec::new();
    for _ in 0..3 {
        harness.step();
        for command in &harness.output().platform_output.commands {
            if let egui::OutputCommand::OpenUrl(open) = command {
                urls.push(open.url.clone());
            }
        }
    }
    assert_eq!(urls, ["http://127.0.0.1:9100/v1/docs"]);
}

#[test]
fn held_batch_item_and_counts_deserialize() {
    let item: crate::wire::BatchItem = serde_json::from_value(serde_json::json!({
        "position": 2,
        "state": "held",
        "attempts": 1,
        "customer_number": null,
        "skip_reason": null,
        "outcome": "unverified"
    }))
    .unwrap();
    assert!(matches!(item.state, crate::wire::BatchItemState::Held));
    assert_eq!(crate::read::label(crate::read::ITEM_STATES, "held"), "Held");
    let counts: crate::wire::BatchCounts = serde_json::from_value(serde_json::json!({
        "pending": 0, "in_run": 0, "done": 1, "skipped": 0, "held": 1,
        "skip_reasons": {}, "outcomes": {"completed": 1}
    }))
    .unwrap();
    assert_eq!(counts.done, 1);
}

#[tokio::test]
async fn run_detail_explains_why_it_ended_and_folds_a_clean_run() {
    let api = api(Scenario::Populated).await;
    // Fixture run 3 ended completed_with_errors: skipped, out of stock and left in the queue.
    let harness = show(model_for(&api, Page::Runs, Some(BrowseIntent::Run(run_id(3)))).await);
    harness.get_by_label("Why the run ended");
    harness.get_by_label_contains("The run had no error of its own.");
    harness.get_by_label("Customers skipped · Out of stock · Customers left in the queue");
    harness.get_by_label_contains("Left in the queue 8");
    // A count the API could not read is never shown as zero.
    harness.get_by_label_contains("Unconfirmed sales Unavailable");
    assert!(
        harness
            .query_by_label_contains("Unconfirmed sales 0")
            .is_none()
    );

    // A clean run keeps the section folded, so the summary stays in view.
    let clean = show(model_for(&api, Page::Runs, Some(BrowseIntent::Run(run_id(0)))).await);
    clean.get_by_label("Why the run ended");
    assert!(clean.query_by_label_contains("Left in the queue").is_none());
}
