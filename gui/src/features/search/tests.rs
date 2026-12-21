use std::time::Duration;

use chrono::Utc;
use eframe::egui;
use egui_kittest::{
    Harness,
    kittest::{By, Queryable},
};
use zeroize::Zeroizing;

use crate::{
    client::Api,
    controller::{Clock, Completion, Controller, Intent, write_policy::SettingsBaseline},
    fixture::{self, Scenario},
    model::{Page, Problem},
    search::{Action, Area, Preset, Sort},
    shell, transport, wire,
};

const SYNTHETIC: &str = "9999000000000001";

async fn setup(scenario: Scenario) -> (Api, Controller, Clock) {
    let api = Api::new(&fixture::serve_test(scenario, Utc::now()).await).unwrap();
    let clock = Clock {
        elapsed: Duration::ZERO,
        utc: Utc::now(),
    };
    let mut controller = Controller::default();
    controller.drafts.token.push_str(fixture::TOKEN);
    controller.dispatch(Intent::Unlock, &clock);
    controller.dispatch(Intent::Navigate(Page::CustomerSearch), &clock);
    read(&api, &mut controller, &clock).await;
    (api, controller, clock)
}

async fn read(api: &Api, controller: &mut Controller, clock: &Clock) {
    let poll = controller.advance(clock, true).unwrap();
    let result = transport::request(api, &poll).await;
    controller.complete(
        Completion {
            session: poll.session,
            generation: poll.generation,
            day: poll.day,
            result,
        },
        clock,
    );
}

fn paste(controller: &mut Controller, clock: &Clock, text: &str) {
    controller.drafts.search_paste = Some(Zeroizing::new(text.to_owned()));
    controller.dispatch(Intent::Search(Action::Paste), clock);
}

#[test]
fn search_number_buffer_is_bounded_and_debug_is_masked() {
    let mut input = crate::search::Numbers::default();
    for separator in [",", ",\r\n", ", \t\r\n", " ", "\t", "\u{00a0}\u{2003}"] {
        let valid = [SYNTHETIC; 100].join(separator);
        input.replace(Zeroizing::new(valid)).unwrap();
        assert_eq!(input.values().count(), 100);
    }
    assert!(!format!("{input:?}").contains(SYNTHETIC));
    assert_eq!(
        input.replace(Zeroizing::new([SYNTHETIC; 101].join(","))),
        Err("Paste up to 100 customer numbers.")
    );
    let cap = format!("{SYNTHETIC}{}", " ".repeat(4096 - SYNTHETIC.len()));
    input.replace(Zeroizing::new(cap.clone())).unwrap();
    assert_eq!(input.values().count(), 1);
    assert_eq!(
        input.replace(Zeroizing::new(format!("{cap} "))),
        Err("Paste up to 4,096 bytes, including separators.")
    );
}

#[tokio::test]
async fn search_sends_exact_filters_in_body_and_pages_without_polling() {
    let (api, mut controller, mut clock) = setup(Scenario::SearchExactFilters).await;
    assert_eq!(controller.model.search.operators.len(), 2);
    assert!(controller.model.search.counts.is_none());
    let draft = &mut controller.drafts.search;
    draft.operator = Some("operator_02".into());
    draft.area = Area::Outside;
    draft.statuses = "Stock".into();
    draft.exclude_statuses = "Closed".into();
    draft.blank_status = true;
    draft.exclude_blank = true;
    draft.status_codes = "409, 422".into();
    draft.quota_min = "1".into();
    draft.quota_max = "5".into();
    draft.max_quota_min = "2".into();
    draft.max_quota_max = "7".into();
    draft.updated_from = "2026-12-01".into();
    draft.updated_to = "2026-12-03".into();
    draft.sort = Sort::MaxQuotaAsc;
    paste(
        &mut controller,
        &clock,
        &format!("{SYNTHETIC},9999000000000002"),
    );
    controller.dispatch(Intent::Search(Action::Search), &clock);
    read(&api, &mut controller, &clock).await;
    let records = controller.model.search.records.as_ref().unwrap();
    assert_eq!((records.offset, records.total), (0, 101));
    assert_eq!(records.rows[0].source_table, "OPERATOR_2");
    controller.dispatch(Intent::Search(Action::Page(true)), &clock);
    read(&api, &mut controller, &clock).await;
    assert_eq!(
        controller.model.search.records.as_ref().unwrap().offset,
        100
    );
    controller.dispatch(Intent::Search(Action::Page(false)), &clock);
    read(&api, &mut controller, &clock).await;
    assert_eq!(controller.model.search.records.as_ref().unwrap().offset, 0);
    controller.dispatch(Intent::Search(Action::Counts), &clock);
    read(&api, &mut controller, &clock).await;
    assert_eq!(
        controller.model.search.counts.as_ref().unwrap().totals["OPERATOR_2"],
        7
    );
    clock.elapsed = Duration::from_secs(300);
    assert!(controller.advance(&clock, true).is_none());
    assert!(controller.wake_after(&clock).is_none());
}

#[tokio::test]
async fn search_presets_set_filters_without_submitting_or_retaining_numbers() {
    let (_, mut controller, mut clock) = setup(Scenario::ReadOnly).await;
    clock.utc = "2026-12-02T17:05:00Z".parse().unwrap();
    paste(&mut controller, &clock, SYNTHETIC);
    controller.drafts.search.operator = Some("operator_02".into());
    for (preset, field, expected) in [
        (Preset::Outside, "area", serde_json::json!("outside")),
        (Preset::Both, "sort", serde_json::json!("max_quota_asc")),
        (Preset::Both, "area", serde_json::json!("inside")),
        (Preset::Number, "area", serde_json::json!("all")),
        (Preset::Quota, "quota_max", serde_json::json!(4)),
        (
            Preset::Status,
            "status_codes",
            serde_json::json!([409, 422]),
        ),
        (
            Preset::Recent,
            "updated_from",
            serde_json::json!("2026-12-03"),
        ),
    ] {
        controller.dispatch(Intent::Search(Action::Preset(preset)), &clock);
        let values = serde_json::to_value(controller.drafts.search.filters(0).unwrap()).unwrap();
        assert_eq!(values[field], expected);
        assert_eq!(controller.drafts.search.numbers.values().count(), 0);
        assert!(controller.advance(&clock, true).is_none());
    }
}

#[tokio::test]
async fn search_rejects_a_response_for_the_wrong_page() {
    let (api, mut controller, clock) = setup(Scenario::SearchWrongOffset).await;
    controller.dispatch(Intent::Search(Action::Search), &clock);
    read(&api, &mut controller, &clock).await;
    assert_eq!(controller.model.search.records.as_ref().unwrap().offset, 0);
    controller.dispatch(Intent::Search(Action::Page(true)), &clock);
    read(&api, &mut controller, &clock).await;
    assert_eq!(controller.model.search.problem, Some(Problem::Response));
    assert!(controller.model.search.stale);
    assert_eq!(controller.model.search.records.as_ref().unwrap().offset, 0);
}

async fn change_settings(api: &Api, mask_nik: bool) {
    let (_, etag) = api.settings(fixture::TOKEN).await.ok().unwrap();
    api.patch_settings(
        fixture::TOKEN,
        &SettingsBaseline::capture(etag),
        &wire::SettingsPatch {
            mask_nik: Some(mask_nik),
            ..Default::default()
        },
    )
    .await
    .ok()
    .unwrap();
}

#[tokio::test]
async fn search_requires_a_raw_number_to_offer_reveal() {
    let (api, mut controller, clock) = setup(Scenario::SearchMaskedDespiteSetting).await;
    change_settings(&api, false).await;
    assert!(!api.settings(fixture::TOKEN).await.ok().unwrap().0.mask_nik);
    controller.dispatch(Intent::Search(Action::Search), &clock);
    read(&api, &mut controller, &clock).await;
    let page = controller.model.search.records.as_ref().unwrap();
    assert!(!page.rows[0].customer.has_full_nik());
    assert!(!page.allows_reveal);
    controller.dispatch(Intent::Search(Action::Reveal(true)), &clock);
    assert!(controller.advance(&clock, true).is_none());
}

#[tokio::test]
async fn search_hides_an_active_reveal_when_the_window_hides() {
    let (api, mut controller, clock) = setup(Scenario::CustomerRaw).await;
    controller.dispatch(Intent::Search(Action::Search), &clock);
    read(&api, &mut controller, &clock).await;
    controller.dispatch(Intent::Search(Action::Reveal(true)), &clock);
    read(&api, &mut controller, &clock).await;
    assert!(controller.model.search.reveal);
    assert!(controller.advance(&clock, false).is_none());
    assert!(!controller.model.search.reveal);
    assert!(controller.model.search.reveal_until.is_none());
    assert!(controller.advance(&clock, true).is_none());
    assert!(!controller.model.search.reveal);
}

#[tokio::test]
async fn search_masks_by_default_and_rechecks_settings_before_reveal() {
    for scenario in [Scenario::CustomerRaw, Scenario::CustomerRawDespiteMask] {
        let (api, mut controller, mut clock) = setup(scenario).await;
        let can_reveal = matches!(scenario, Scenario::CustomerRaw);
        controller.dispatch(Intent::Search(Action::Search), &clock);
        read(&api, &mut controller, &clock).await;
        let page = controller.model.search.records.as_ref().unwrap();
        assert_eq!(page.allows_reveal, can_reveal);
        assert!(!controller.model.search.reveal);
        if !can_reveal {
            assert!(page.rows[0].customer.nik.is_empty());
            controller.dispatch(Intent::Search(Action::Reveal(true)), &clock);
            assert!(controller.advance(&clock, true).is_none());
            continue;
        }
        controller.dispatch(Intent::Search(Action::Reveal(true)), &clock);
        read(&api, &mut controller, &clock).await;
        assert!(controller.model.search.reveal);
        assert_eq!(controller.wake_after(&clock), Some(Duration::from_secs(10)));
        clock.elapsed += Duration::from_secs(10);
        assert!(controller.advance(&clock, true).is_none());
        assert!(!controller.model.search.reveal);
        controller.dispatch(Intent::Search(Action::Reveal(true)), &clock);
        read(&api, &mut controller, &clock).await;
        assert!(controller.model.search.reveal);
        controller.dispatch(Intent::Search(Action::Refresh), &clock);
        assert!(!controller.model.search.reveal);
        read(&api, &mut controller, &clock).await;
        controller.dispatch(Intent::Search(Action::Reveal(true)), &clock);
        read(&api, &mut controller, &clock).await;
        controller.dispatch(Intent::Search(Action::Edited), &clock);
        assert!(!controller.model.search.reveal && controller.model.search.records.is_none());
        controller.dispatch(Intent::Search(Action::Search), &clock);
        read(&api, &mut controller, &clock).await;
        change_settings(&api, false).await;
        controller.dispatch(Intent::Search(Action::Reveal(true)), &clock);
        read(&api, &mut controller, &clock).await;
        assert!(!controller.model.search.reveal && controller.model.search.stale);
        controller.dispatch(Intent::Search(Action::Refresh), &clock);
        read(&api, &mut controller, &clock).await;
        change_settings(&api, true).await;
        controller.dispatch(Intent::Search(Action::Reveal(true)), &clock);
        read(&api, &mut controller, &clock).await;
        assert!(!controller.model.search.reveal);
        assert!(controller.model.search.stale);
        assert!(
            controller.model.search.records.as_ref().unwrap().rows[0]
                .customer
                .nik
                .is_empty()
        );
    }
}

#[tokio::test]
async fn search_drops_scoped_numbers_on_navigation_and_lock_and_ignores_late_results() {
    let (api, mut controller, clock) = setup(Scenario::CustomerRaw).await;
    paste(&mut controller, &clock, SYNTHETIC);
    assert_eq!(controller.drafts.search.numbers.values().count(), 1);
    controller.dispatch(Intent::Search(Action::Search), &clock);
    let poll = controller.advance(&clock, true).unwrap();
    let result = transport::request(&api, &poll).await;
    controller.dispatch(Intent::Navigate(Page::QueuePreview), &clock);
    assert_eq!(controller.drafts.search.numbers.values().count(), 0);
    controller.complete(
        Completion {
            session: poll.session,
            generation: poll.generation,
            day: poll.day,
            result,
        },
        &clock,
    );
    assert!(controller.model.search.records.is_none());
    controller.dispatch(Intent::Navigate(Page::CustomerSearch), &clock);
    read(&api, &mut controller, &clock).await;
    paste(&mut controller, &clock, SYNTHETIC);
    controller.dispatch(Intent::Lock, &clock);
    assert_eq!(controller.drafts.search.numbers.values().count(), 0);
    assert!(controller.drafts.search_paste.is_none());
}

#[tokio::test]
async fn search_validation_preview_and_network_errors_do_not_leave_revealed_rows() {
    let (api, mut controller, clock) = setup(Scenario::SearchInvalidField).await;
    controller.drafts.search.updated_from = "2026-12-01".into();
    controller.drafts.search.updated_to = "2026-11-30".into();
    controller.dispatch(Intent::Search(Action::Search), &clock);
    assert!(controller.model.search.issues.contains_key("updated_to"));
    assert!(controller.advance(&clock, true).is_none());
    controller.drafts.search.updated_to = "2026-12-02".into();
    paste(&mut controller, &clock, "123");
    assert!(
        controller
            .model
            .search
            .issues
            .contains_key("customer_numbers")
    );
    assert!(controller.advance(&clock, true).is_none());
    controller.dispatch(Intent::Search(Action::ClearNumbers), &clock);
    controller.dispatch(Intent::Search(Action::Search), &clock);
    read(&api, &mut controller, &clock).await;
    assert!(controller.model.search.issues.contains_key("quota_min"));

    let (api, mut controller, clock) = setup(Scenario::PreviewUnavailable).await;
    for action in [Action::Search, Action::Counts] {
        controller.dispatch(Intent::Search(action), &clock);
        read(&api, &mut controller, &clock).await;
        assert_eq!(
            controller.model.search.problem,
            Some(Problem::PreviewUnavailable)
        );
    }
    let (api, mut controller, clock) = setup(Scenario::CustomerRaw).await;
    controller.dispatch(Intent::Search(Action::Search), &clock);
    read(&api, &mut controller, &clock).await;
    for error in [Problem::Unreachable, Problem::TimedOut] {
        controller.dispatch(Intent::Search(Action::Refresh), &clock);
        let poll = controller.advance(&clock, true).unwrap();
        controller.complete(
            Completion {
                session: poll.session,
                generation: poll.generation,
                day: poll.day,
                result: Err(error),
            },
            &clock,
        );
        assert_eq!(controller.model.search.problem, Some(error));
        assert!(controller.model.search.stale && controller.model.search.records.is_some());
        assert!(!controller.model.search.reveal);
    }
    assert!(
        controller
            .model
            .search
            .records
            .as_ref()
            .unwrap()
            .allows_reveal
    );
    controller.dispatch(Intent::Search(Action::Reveal(true)), &clock);
    assert!(controller.advance(&clock, true).is_none());
    assert!(!controller.model.search.reveal);
}

#[tokio::test]
async fn search_accesskit_names_masked_paste_and_focus_order() {
    let (api, mut controller, clock) = setup(Scenario::CustomerRaw).await;
    controller.dispatch(Intent::Search(Action::Search), &clock);
    read(&api, &mut controller, &clock).await;
    let raw_result = fixture::raw_report_number();
    let mut harness = Harness::builder()
        .with_size(egui::vec2(1100., 1460.))
        .build_state(
            move |ctx, controller: &mut Controller| {
                for intent in shell::render(ctx, &controller.model, &mut controller.drafts, None) {
                    controller.dispatch(intent, &clock);
                }
            },
            controller,
        );
    assert_eq!(
        harness
            .query_all(By::new().label("Customer search"))
            .count(),
        2
    );
    harness.get_by_label("Today's Lowokwaru queue preview");
    harness.get_by_label("Search operators");
    harness.get_by_label("Include statuses");
    harness.get_by_label("Maximum max quota");
    harness.get_by_label("Updated from (WIB)");
    harness.get_by_label("Load status counts");
    assert!(harness.query(By::new().label(&raw_result)).is_none());
    harness
        .get_by_label("Reveal search customer numbers")
        .click();
    harness.run();
    let clock = Clock {
        elapsed: Duration::ZERO,
        utc: Utc::now(),
    };
    read(&api, harness.state_mut(), &clock).await;
    harness.run();
    assert!(harness.query(By::new().label(&raw_result)).is_some());
    harness.get_by_label("Paste customer numbers").focus();
    harness.run();
    harness.event(egui::Event::Paste(SYNTHETIC.into()));
    harness.run();
    assert!(harness.query(By::new().label(SYNTHETIC)).is_none());
    assert!(harness.query(By::new().label(&raw_result)).is_none());
    harness.get_by_label("1 customer number entered (masked)");
    assert!(harness.get_by_label("Paste customer numbers").is_focused());
    harness.key_press(egui::Key::Tab);
    harness.run();
    assert!(harness.get_by_label("Clear customer numbers").is_focused());
    harness.key_press(egui::Key::Tab);
    harness.run();
    assert!(harness.get_by_label("Search customers").is_focused());
}

#[tokio::test]
async fn search_advanced_filters_can_be_opened_in_a_short_window() {
    let (_, controller, _) = setup(Scenario::CustomerRaw).await;
    let mut drafts = controller.drafts;
    let mut h = Harness::builder()
        .with_size(egui::vec2(1100., 760.))
        .build(|ctx| {
            shell::render(ctx, &controller.model, &mut drafts, None);
        });
    h.get_by_label("Search customers");
    assert!(h.query_by_label("Minimum quota").is_none());
    h.get_by_label_contains("Status, quota and dates").click();
    h.run();
    h.get_by_label("Minimum quota");
    h.get_by_label("Updated to (WIB)");
}

#[tokio::test]
async fn status_picker_filters_by_code_and_description_without_submitting() {
    let (api, mut c, clock) = setup(Scenario::CustomerRaw).await;
    c.dispatch(Intent::Search(Action::Counts), &clock);
    read(&api, &mut c, &clock).await;
    let mut h = Harness::builder()
        .with_size(egui::vec2(1200., 940.))
        .build_state(
            move |ctx, c: &mut Controller| {
                for intent in shell::render(ctx, &c.model, &mut c.drafts, None) {
                    c.dispatch(intent, &clock);
                }
            },
            c,
        );
    for (query, button) in [("409", "Include description"), ("sToCk", "Filter by code")] {
        h.get_by_label("Status filter").click();
        h.run();
        h.get_by_label("Search status list").click();
        h.run();
        h.get_by_label("Search status list").type_text(query);
        h.run();
        assert_eq!(h.state_mut().drafts.search.status_lookup, query);
        h.get_by_label_contains("409 · Fixture stock");
        h.get_by_label(button).click();
        h.run();
    }
    let c = h.state_mut();
    assert_eq!(c.drafts.search.statuses, "Fixture stock");
    assert_eq!(c.drafts.search.status_codes, "409");
    assert!(!c.model.search.busy && c.model.search.records.is_none());
}

#[tokio::test]
async fn revealed_search_explains_rows_without_a_full_number() {
    let (api, mut c, clock) = setup(Scenario::CustomerRaw).await;
    for action in [Action::Search, Action::Reveal(true)] {
        c.dispatch(Intent::Search(action), &clock);
        read(&api, &mut c, &clock).await;
    }
    let rows = &mut c.model.search.records.as_mut().unwrap().rows;
    rows[0].customer.nik.clear();
    let h = Harness::builder()
        .with_size(egui::vec2(1200., 960.))
        .build(|ctx| {
            shell::render(ctx, &c.model, &mut c.drafts, None);
        });
    h.get_by_label("Unavailable");
    h.get_by_label_contains("a full 16-digit NIK");
}
