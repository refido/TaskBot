use std::time::Duration;

use crate::{
    client::Api,
    controller::{Clock, Completion, Controller, Intent, Poll},
    customer::{Action, ResultPage, Rows, View},
    fixture::{self, Scenario},
    model::{Page, Problem},
    read::{Data, Query},
    shell, transport,
};
use eframe::egui;
use egui_kittest::{
    Harness,
    kittest::{By, NodeT, Queryable},
};

const RAW_FIRST: &str = "9999999900000000";

fn clock(seconds: u64) -> Clock {
    Clock {
        elapsed: Duration::from_secs(seconds),
        utc: "2026-12-01T17:01:00Z".parse().unwrap(),
    }
}

fn open(page: Page) -> Controller {
    let mut controller = Controller::default();
    controller.model.page = page;
    controller.drafts.token.push_str(fixture::TOKEN);
    controller.dispatch(Intent::Unlock, &clock(0));
    controller
}

async fn api(scenario: Scenario) -> Api {
    Api::new(&fixture::serve_test(scenario, clock(0).utc).await).unwrap()
}

async fn complete(controller: &mut Controller, api: &Api, poll: Poll, at: u64) {
    let result = transport::request(api, &poll).await;
    controller.complete(
        Completion {
            session: poll.session,
            generation: poll.generation,
            day: poll.day,
            result,
        },
        &clock(at),
    );
}

async fn poll(controller: &mut Controller, api: &Api, at: u64) {
    let request = controller.advance(&clock(at), true).unwrap();
    complete(controller, api, request, at).await;
}

fn data(controller: &Controller) -> &ResultPage {
    let Some(Data::Customers(data)) = &controller.model.read else {
        panic!("missing customer page")
    };
    data
}

fn rows(controller: &Controller) -> &Rows {
    data(controller).result.as_ref().unwrap().as_ref().unwrap()
}

fn action(controller: &mut Controller, action: Action, at: u64) {
    controller.dispatch(Intent::Customers(action), &clock(at));
}

async fn wire_queue(api: &Api) -> crate::wire::QueuePreview {
    api.get(
        fixture::TOKEN,
        &["v1", "operators", "operator_01", "queue-preview"],
        &[("limit", "100"), ("first_processing_day", "false")],
    )
    .await
    .ok()
    .unwrap()
}

async fn conflicting_raw_api() -> Api {
    let api = api(Scenario::CustomerRawDespiteMask).await;
    let (settings, _) = api.settings(fixture::TOKEN).await.ok().unwrap();
    assert!(settings.mask_nik);
    assert!(wire_queue(&api).await.rows[0].customer.nik.as_str() == RAW_FIRST);
    api
}

#[tokio::test]
async fn masking_setting_blocks_reveal_even_if_the_api_returns_raw_numbers() {
    let api = conflicting_raw_api().await;
    let mut controller = open(Page::QueuePreview);
    poll(&mut controller, &api, 0).await;
    assert!(!data(&controller).allows_reveal);
    action(&mut controller, Action::Reveal(true), 0);
    assert!(!controller.model.customers.reveal);
    assert!(
        harness_for_model(&controller)
            .query_by_label("Show full NIK")
            .is_none()
    );
}

#[tokio::test]
async fn disallowed_raw_numbers_are_removed_before_entering_the_model() {
    let api = conflicting_raw_api().await;
    let mut controller = open(Page::QueuePreview);
    poll(&mut controller, &api, 0).await;
    let rows = &rows(&controller).rows;
    assert!(!rows.is_empty());
    assert!(rows.iter().all(|row| row.nik.is_empty()));
}

#[tokio::test]
async fn changing_operator_day_filter_or_refresh_clears_reveal_immediately() {
    let api = api(Scenario::CustomerRaw).await;
    for (page, change, case) in [
        (
            Page::QueuePreview,
            Action::Operator("operator_02".into()),
            "operator",
        ),
        (Page::DailyList, Action::StepDay(false), "day"),
        (
            Page::QueuePreview,
            Action::FirstDay(true),
            "first processing day",
        ),
        (Page::QueuePreview, Action::Refresh, "refresh"),
    ] {
        let mut controller = open(page);
        poll(&mut controller, &api, 0).await;
        action(&mut controller, Action::Reveal(true), 0);
        assert!(controller.model.customers.reveal);
        action(&mut controller, change, 1);
        assert!(
            !controller.model.customers.reveal,
            "{case} must clear reveal before a reply"
        );
        poll(&mut controller, &api, 1).await;
        assert!(
            !controller.model.customers.reveal,
            "{case} must stay masked after a reply"
        );
    }
}

#[tokio::test]
async fn a_new_settings_version_clears_reveal_even_when_masking_stays_off() {
    let api = api(Scenario::CustomerRaw).await;
    let mut controller = open(Page::QueuePreview);
    poll(&mut controller, &api, 0).await;
    let original_version = data(&controller).settings_version;
    let (settings, etag) = api.settings(fixture::TOKEN).await.ok().unwrap();
    assert!(!settings.mask_nik);
    api.patch_settings(
        fixture::TOKEN,
        &crate::controller::write_policy::SettingsBaseline::capture(etag),
        &crate::wire::SettingsPatch {
            headless: Some(!settings.headless),
            ..Default::default()
        },
    )
    .await
    .ok()
    .unwrap();

    action(&mut controller, Action::Refresh, 1);
    let pending = controller.advance(&clock(1), true).unwrap();
    // Isolate the completion guard independently of the earlier Refresh reset.
    controller.model.customers.reveal = true;
    complete(&mut controller, &api, pending, 1).await;
    assert!(data(&controller).settings_version > original_version);
    assert!(data(&controller).allows_reveal);
    assert!(!controller.model.customers.reveal);
}

#[tokio::test]
async fn interleaved_held_rows_follow_all_eligible_rows() {
    let api = api(Scenario::CustomerInterleaved).await;
    let wire = wire_queue(&api).await;
    assert_eq!(wire.rows[1].position, None);
    assert_eq!(wire.rows[2].position, Some(2));
    let mut controller = open(Page::QueuePreview);
    poll(&mut controller, &api, 0).await;
    let visible = &rows(&controller).rows;
    let positions: Vec<_> = visible.iter().map(|row| row.position).collect();
    let expected: Vec<_> = (1..=96).map(Some).chain([None; 4]).collect();
    assert_eq!(positions, expected);
    assert_eq!(
        visible[96].name.as_deref().map(String::as_str),
        Some("Synthetic customer 96")
    );
    assert_eq!(
        visible[99].name.as_deref().map(String::as_str),
        Some("Synthetic customer 99")
    );
}

#[tokio::test]
async fn stale_customer_view_explains_disabled_reveal() {
    let api = api(Scenario::CustomerRaw).await;
    let mut controller = open(Page::QueuePreview);
    poll(&mut controller, &api, 0).await;
    action(&mut controller, Action::Reveal(true), 0);
    assert!(controller.model.customers.reveal);
    assert!(controller.advance(&clock(60), true).is_none());
    let harness = harness(controller);
    assert!(
        harness
            .get_by_label("Show full NIK")
            .accesskit_node()
            .is_disabled()
    );
    harness.get_by_label("Refresh to reveal NIKs from current data.");
    assert!(harness.query_by_label(RAW_FIRST).is_none());
}

#[tokio::test]
async fn manual_reads_defaults_wib_and_orders_held_after_eligible() {
    let api = api(Scenario::Populated).await;
    let mut controller = open(Page::QueuePreview);
    poll(&mut controller, &api, 0).await;
    assert_eq!(
        (
            rows(&controller).total,
            rows(&controller).eligible,
            rows(&controller).rows.len()
        ),
        (125, Some(96), 100)
    );
    assert_eq!(rows(&controller).rows[95].position, Some(96));
    assert_eq!(rows(&controller).rows[96].position, None);
    assert_eq!(
        rows(&controller).rows[96].reason.as_deref(),
        Some("Quota reached")
    );
    assert!(data(&controller).operators.iter().all(|row| row.active));
    assert!(controller.advance(&clock(60), true).is_none());
    assert!(controller.model.stale);
    action(&mut controller, Action::FirstDay(true), 61);
    poll(&mut controller, &api, 61).await;
    assert_eq!(
        rows(&controller).rows[0].reason.as_deref(),
        Some("First processing day")
    );
    action(&mut controller, Action::Operator("operator_02".into()), 62);
    poll(&mut controller, &api, 62).await;
    assert_eq!(data(&controller).operator.as_deref(), Some("operator_02"));

    controller.dispatch(Intent::Navigate(Page::DailyList), &clock(63));
    let first = controller.advance(&clock(63), true).unwrap();
    let Query::Customers(query) = &first.query else {
        panic!("expected customer query")
    };
    assert!(
        matches!(query.view, View::Daily { day, offset: 0 } if day.to_string() == "2026-12-02")
    );
    complete(&mut controller, &api, first, 63).await;
    assert_eq!(rows(&controller).rows.len(), 100);
    action(&mut controller, Action::Page(true), 64);
    poll(&mut controller, &api, 64).await;
    assert_eq!(rows(&controller).rows.len(), 25);
    assert_eq!(controller.model.customers.offset, 100);
    action(&mut controller, Action::Page(false), 65);
    poll(&mut controller, &api, 65).await;
    assert_eq!(controller.model.customers.offset, 0);
    action(&mut controller, Action::StepDay(false), 66);
    poll(&mut controller, &api, 66).await;
    assert!(rows(&controller).rows.is_empty());
}

#[tokio::test]
async fn empty_and_dependency_errors_are_distinct_and_retry_is_manual() {
    for (scenario, expected) in [
        (
            Scenario::PreviewUnavailable,
            Some(Problem::PreviewUnavailable),
        ),
        (Scenario::DbDown, Some(Problem::DatabaseUnavailable)),
        (Scenario::CustomerEmpty, None),
    ] {
        let api = api(scenario).await;
        let mut controller = open(Page::QueuePreview);
        poll(&mut controller, &api, 0).await;
        assert_eq!(controller.model.problem, expected);
        assert!(controller.advance(&clock(60), true).is_none());
        if expected.is_none() {
            assert!(rows(&controller).rows.is_empty());
        } else if expected == Some(Problem::PreviewUnavailable) {
            let harness = harness(controller);
            harness.get_by_label("Preview login setup");
        }
    }
    let api = api(Scenario::Populated).await;
    let mut controller = open(Page::DailyList);
    poll(&mut controller, &api, 0).await;
    action(&mut controller, Action::Operator("operator_03".into()), 1);
    poll(&mut controller, &api, 1).await;
    assert_eq!(
        controller.model.problem,
        Some(Problem::UnsupportedOperatorTable)
    );
    action(&mut controller, Action::Operator("operator_01".into()), 1);
    poll(&mut controller, &api, 1).await;
    assert!(controller.model.problem.is_none());
}

#[tokio::test]
async fn late_customer_rows_are_dropped_and_reveal_requires_current_settings() {
    let api = api(Scenario::CustomerRaw).await;
    let mut controller = open(Page::QueuePreview);
    poll(&mut controller, &api, 0).await;
    action(&mut controller, Action::Reveal(true), 0);
    assert!(controller.model.customers.reveal);
    let (settings, etag) = api.settings(fixture::TOKEN).await.ok().unwrap();
    assert!(!settings.mask_nik);
    api.patch_settings(
        fixture::TOKEN,
        &crate::controller::write_policy::SettingsBaseline::capture(etag),
        &crate::wire::SettingsPatch {
            mask_nik: Some(true),
            ..Default::default()
        },
    )
    .await
    .ok()
    .unwrap();
    action(&mut controller, Action::Refresh, 1);
    poll(&mut controller, &api, 1).await;
    action(&mut controller, Action::Reveal(true), 1);
    assert!(!controller.model.customers.reveal);
    assert!(!data(&controller).allows_reveal);
    assert!(
        harness_for_model(&controller)
            .query_by_label("Show full NIK")
            .is_none()
    );

    action(&mut controller, Action::Refresh, 2);
    let late = controller.advance(&clock(2), true).unwrap();
    controller.dispatch(Intent::Navigate(Page::DailyList), &clock(2));
    complete(&mut controller, &api, late, 2).await;
    assert!(controller.model.read.is_none());
    assert!(!controller.model.customers.reveal);
    poll(&mut controller, &api, 2).await;
    action(&mut controller, Action::Refresh, 3);
    let late = controller.advance(&clock(3), true).unwrap();
    controller.dispatch(Intent::Lock, &clock(3));
    complete(&mut controller, &api, late, 3).await;
    assert!(controller.model.read.is_none());
    assert!(!controller.model.customers.reveal);
}

fn harness_for_model(controller: &Controller) -> Harness<'_, ()> {
    let mut drafts = crate::model::Drafts::default();
    Harness::builder().build(move |ctx| {
        shell::render(ctx, &controller.model, &mut drafts, None);
    })
}

fn harness(controller: Controller) -> Harness<'static, Controller> {
    Harness::builder()
        .with_size(egui::vec2(1400.0, 600.0))
        .build_state(
            |ctx, controller: &mut Controller| {
                let intents = shell::render(ctx, &controller.model, &mut controller.drafts, None);
                for intent in intents {
                    controller.dispatch(intent, &clock(0));
                }
            },
            controller,
        )
}

#[tokio::test]
async fn accesskit_masks_raw_nik_and_exposes_refresh_filters_and_reveal() {
    let api = api(Scenario::CustomerRaw).await;
    for page in [Page::QueuePreview, Page::DailyList] {
        let mut controller = open(page);
        poll(&mut controller, &api, 0).await;
        let mut harness = harness(controller);
        harness.get_by_label("Active operator");
        harness.get_by_label("Synthetic customer 0");
        assert!(
            harness
                .query_all(By::new().label("02 Dec 2026 00:01:00"))
                .next()
                .is_some()
        );
        assert!(harness.query_by_label(RAW_FIRST).is_none());
        assert!(harness.query_by_label("Synthetic customer 60").is_none());
        if page == Page::QueuePreview {
            harness.get_by_label("100 shown of 125 (96 eligible)");
            harness.get_by_label("Business day 2026-12-02 WIB");
            harness.get_by_label("First processing day").focus();
        } else {
            harness.get_by_label("Rows 1–100 of 125");
            harness.get_by_label("WIB day");
            harness.get_by_label("Next page");
            harness.get_by_label("Next day").focus();
        }
        harness.run();
        harness.key_press(egui::Key::Tab);
        harness.run();
        assert!(harness.get_by_label("Refresh").is_focused());

        harness
            .get(
                By::new()
                    .role(egui::accesskit::Role::CheckBox)
                    .label("Show full NIK"),
            )
            .click();
        harness.run();
        harness.get_by_label(RAW_FIRST);
        let label = if page == Page::QueuePreview {
            "Daily list"
        } else {
            "Lock"
        };
        harness
            .get(By::new().role(egui::accesskit::Role::Button).label(label))
            .click();
        harness.run();
        assert!(harness.query_by_label(RAW_FIRST).is_none());
        assert!(!harness.state().model.customers.reveal);
        assert!(harness.state().model.read.is_none());
    }
}
