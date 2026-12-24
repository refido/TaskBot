//! The mode as the owner meets it: the switch in Settings, the state in the header and the
//! numbers on each page, over the loopback fixture.
use eframe::egui::accesskit::Role;
use egui_kittest::{
    Harness,
    kittest::{NodeT, Queryable},
};

use super::{Status, view};
use crate::{
    anomaly,
    client::Api,
    controller::{BrowseIntent as Browse, Controller, Intent, write_policy::SettingsBaseline},
    customer, db2_preview, dedupe,
    fixture::{self, DedupeScenario, Scenario, run_id},
    model::{Page, Problem},
    read::{Data, ReportItems},
    recovery,
    runs::summary,
    search,
    usability_tests::{answer, at, exposed, open, read, window},
    wire::SettingsPatch,
};

const SMALLEST: (f32, f32) = (720., 520.);
const WIDE: (f32, f32) = (1400., 900.);

async fn check(api: &Api, controller: &mut Controller, seconds: u64) {
    let (ticket, token) = controller.privacy_take_check(&at(seconds)).unwrap();
    let reply = super::check(api, &token).await;
    controller.privacy_reply(ticket, Some(reply), &at(seconds));
}

/// The route of the owner: Settings, the switch, the answer of the API, then the page.
async fn off(scenario: Scenario, page: Page) -> (Api, Controller) {
    let (api, mut controller) = open(scenario, Page::Settings).await;
    controller.dispatch(Intent::Privacy(false), &at(0));
    check(&api, &mut controller, 0).await;
    controller.dispatch(Intent::Navigate(page), &at(0));
    if let Some(poll) = controller.advance(&at(0), true) {
        answer(&api, &mut controller, poll, 0).await;
    }
    (api, controller)
}

fn shown(controller: Controller) -> Harness<'static, Controller> {
    let mut h = window(controller, WIDE);
    h.run();
    h
}

async fn patch(api: &Api, patch: SettingsPatch) {
    let (_, etag) = api.settings(fixture::TOKEN).await.ok().unwrap();
    api.patch_settings(fixture::TOKEN, &SettingsBaseline::capture(etag), &patch)
        .await
        .ok()
        .unwrap();
}

async fn mask(api: &Api, on: bool) {
    let change = SettingsPatch {
        mask_nik: Some(on),
        ..Default::default()
    };
    patch(api, change).await;
}

#[tokio::test]
async fn the_switch_in_settings_opens_and_closes_the_numbers_of_the_next_pages() {
    let (api, controller) = open(Scenario::CustomerRaw, Page::Settings).await;
    assert!(
        controller.model.privacy.is_on(),
        "on without a saved choice"
    );
    let mut h = window(controller, SMALLEST);
    h.run();
    h.get_by_label("Privacy mode");
    h.get_by_label_contains("On. Customer numbers stay hidden.");
    h.get_by_label_contains("never saved");
    assert!(h.query_by_label(view::OFF).is_none());
    h.get_by_role_and_label(Role::CheckBox, view::TOGGLE)
        .click();
    h.run();
    h.get_by_label_contains("numbers stay hidden until the API says");
    h.get_by_label(view::OFF);
    check(&api, h.state_mut(), 0).await;
    h.run();
    h.get_by_label("Off. Pages show full customer numbers.");

    h.get_by_label("Daily list").click();
    h.run();
    read(&api, h.state_mut(), 0).await;
    h.run();
    assert!(exposed(&h));
    h.get_by_label("Full customer numbers are shown because privacy mode is off.");
    assert!(
        h.query_by_label("Show full NIK").is_none(),
        "one switch, not one per page"
    );
    h.get_by_role_and_label(Role::Button, view::HIDE_NOW)
        .click();
    h.run();
    assert!(h.state().model.privacy.is_on());
    assert!(!exposed(&h));
    assert!(h.query_by_label(view::OFF).is_none());
    h.get_by_label("Show full NIK");
}

#[tokio::test]
async fn the_keyboard_reaches_the_switch_and_the_way_back() {
    let (_, controller) = open(Scenario::CustomerRaw, Page::Settings).await;
    let mut h = window(controller, SMALLEST);
    h.run();
    h.get_by_role_and_label(Role::CheckBox, view::TOGGLE)
        .focus();
    h.run();
    h.key_press(eframe::egui::Key::Space);
    h.run();
    assert!(!h.state().model.privacy.is_on());
    assert!(
        h.get_by_role_and_label(Role::CheckBox, view::TOGGLE)
            .is_focused(),
        "the state line below the switch does not move it"
    );
    h.get_by_role_and_label(Role::Button, view::HIDE_NOW)
        .focus();
    h.run();
    h.key_press(eframe::egui::Key::Enter);
    h.run();
    assert!(h.state().model.privacy.is_on());
}

#[tokio::test]
async fn the_header_keeps_its_parts_apart_in_the_smallest_window() {
    let (_, controller) = off(Scenario::CustomerRaw, Page::Dashboard).await;
    let mut h = window(controller, SMALLEST);
    h.run();
    let edges = ["TaskBot", view::OFF, view::HIDE_NOW, "Theme", "Lock"]
        .map(|label| h.get_by_label(label).rect());
    for pair in edges.windows(2) {
        assert!(pair[0].right() <= pair[1].left(), "{edges:?}");
    }
    assert!(edges[4].right() <= SMALLEST.0);
    assert!(
        edges[2].left() - edges[1].right() < 16.,
        "the state stands beside its button"
    );
    assert!(h.get_by_label(view::HIDE_NOW).rect().height() >= 24.);
}

#[tokio::test]
async fn lock_a_hidden_window_a_new_origin_and_a_rejected_token_turn_it_on_again() {
    for case in ["lock", "hidden", "origin", "token"] {
        let (api, controller) = off(Scenario::CustomerRaw, Page::QueuePreview).await;
        let mut h = shown(controller);
        assert!(exposed(&h), "{case}");
        let controller = h.state_mut();
        let (late, token) = controller.privacy_take_check(&at(10)).unwrap();
        match case {
            "lock" => controller.dispatch(Intent::Lock, &at(11)),
            "hidden" => assert!(controller.advance(&at(11), false).is_none()),
            "origin" => controller.set_origin("http://127.0.0.1:9101".into()),
            _ => controller.privacy_reply(late, Some(Err(Problem::Unauthorized)), &at(11)),
        }
        assert!(controller.model.privacy.is_on(), "{case}");
        let reply = super::check(&api, &token).await;
        controller.privacy_reply(late, Some(reply), &at(12));
        controller.advance(&at(12), true);
        assert!(controller.model.privacy.is_on(), "{case}: a late answer");
        assert_eq!(controller.model.unlocked, case == "hidden", "{case}");
        h.run();
        assert!(!exposed(&h), "{case}");
        assert!(h.query_by_label(view::OFF).is_none(), "{case}");
    }
}

#[tokio::test]
async fn a_locked_window_has_no_way_to_turn_it_off() {
    let mut controller = Controller::default();
    controller.dispatch(Intent::Privacy(false), &at(0));
    assert!(controller.model.privacy.is_on());
    assert!(controller.privacy_take_check(&at(0)).is_none());
}

#[tokio::test]
async fn a_failed_or_missing_check_hides_the_page_until_the_api_answers_again() {
    for reply in [Some(Err(Problem::Unreachable)), None] {
        let (api, controller) = off(Scenario::CustomerRaw, Page::QueuePreview).await;
        let mut h = shown(controller);
        assert!(exposed(&h));
        let (ticket, _) = h.state_mut().privacy_take_check(&at(10)).unwrap();
        h.state_mut().privacy_reply(ticket, reply, &at(10));
        h.run();
        assert!(!exposed(&h));
        h.get_by_label_contains("could not be checked");
        assert!(h.query_by_label("Show full NIK").is_none());
        check(&api, h.state_mut(), 20).await;
        h.run();
        assert!(exposed(&h));
    }
}

#[tokio::test]
async fn masking_that_is_turned_on_elsewhere_hides_and_forgets_the_numbers() {
    let (api, controller) = off(Scenario::CustomerRaw, Page::QueuePreview).await;
    let mut h = shown(controller);
    assert!(exposed(&h));
    mask(&api, true).await;
    check(&api, h.state_mut(), 10).await;
    assert_eq!(h.state().model.privacy.status(), Status::Masked);
    h.run();
    assert!(!exposed(&h));
    h.get_by_label_contains("Customer-number masking is on in Settings");
    let Some(Data::Customers(data)) = &h.state().model.read else {
        panic!("the page stays")
    };
    let rows = data.result.as_ref().ok().unwrap().as_ref().unwrap();
    assert!(!rows.rows.is_empty());
    assert!(rows.rows.iter().all(|row| row.nik.is_empty()));
}

#[tokio::test]
async fn a_page_from_before_a_settings_change_stays_hidden_until_it_is_read_again() {
    let (api, controller) = off(Scenario::CustomerRaw, Page::QueuePreview).await;
    let mut h = shown(controller);
    let change = SettingsPatch {
        headless: Some(false),
        ..Default::default()
    };
    patch(&api, change).await;
    check(&api, h.state_mut(), 10).await;
    h.run();
    assert!(!exposed(&h));
    h.get_by_label_contains("The settings changed after these numbers were read.");
    let refresh = Intent::Customers(customer::Action::Refresh);
    h.state_mut().dispatch(refresh, &at(10));
    read(&api, h.state_mut(), 10).await;
    h.run();
    assert!(exposed(&h));
}

#[tokio::test]
async fn a_page_that_is_newer_than_the_check_waits_for_a_new_check() {
    let (api, mut controller) = off(Scenario::CustomerRaw, Page::QueuePreview).await;
    mask(&api, true).await;
    mask(&api, false).await;
    controller.dispatch(Intent::Customers(customer::Action::Refresh), &at(1));
    read(&api, &mut controller, 1).await;
    let mut h = shown(controller);
    assert!(!exposed(&h));
    check(&api, h.state_mut(), 1).await;
    h.run();
    assert!(exposed(&h));
}

#[tokio::test]
async fn a_masked_api_is_never_bypassed_even_when_it_sends_full_numbers() {
    let (_, controller) = off(Scenario::CustomerRawDespiteMask, Page::QueuePreview).await;
    assert_eq!(controller.model.privacy.status(), Status::Masked);
    let mut h = shown(controller);
    assert!(!exposed(&h));
    h.get_by_label_contains("Customer-number masking is on in Settings");
    h.state_mut()
        .dispatch(Intent::Navigate(Page::Settings), &at(1));
    h.run();
    h.get_by_label_contains("Customer-number masking is on in the API settings.");
    assert!(
        !h.get_by_role_and_label(Role::CheckBox, view::TOGGLE)
            .accesskit_node()
            .is_disabled()
    );
}

#[tokio::test]
async fn queue_and_daily_pages_stay_current_while_the_mode_is_off() {
    for page in [Page::QueuePreview, Page::DailyList] {
        let (api, mut controller) = off(Scenario::CustomerRaw, page).await;
        for seconds in [10, 20, 30] {
            check(&api, &mut controller, seconds).await;
            read(&api, &mut controller, seconds).await;
            assert!(!controller.model.stale);
        }
        // An API that no longer answers must not leave old numbers on screen.
        check(&api, &mut controller, 40).await;
        let poll = controller.advance(&at(40), true).unwrap();
        assert!(controller.advance(&at(50), true).is_none());
        assert!(controller.model.stale);
        check(&api, &mut controller, 50).await;
        let mut h = shown(controller);
        assert!(!exposed(&h));
        h.get_by_label_contains("These rows are no longer current.");
        answer(&api, h.state_mut(), poll, 51).await;
        h.run();
        assert!(exposed(&h));
        // With privacy mode on, the pages wait for the owner as before.
        h.state_mut().dispatch(Intent::Privacy(true), &at(52));
        assert!(h.state_mut().advance(&at(70), true).is_none());
    }
}

// --- Every other page with customer numbers --------------------------------------------------

/// A page whose numbers are on screen follows the mode: no reveal control of its own, and
/// hidden by a failed check, changed settings, masking in the API and the button in the header.
async fn follows(api: &Api, h: &mut Harness<'static, Controller>, manual: &str) {
    h.run();
    assert!(exposed(h), "{manual}: shown while the mode is off");
    assert!(
        h.query_by_label(manual).is_none(),
        "{manual}: no second switch"
    );
    let (ticket, _) = h.state_mut().privacy_take_check(&at(10)).unwrap();
    let failed = Some(Err(Problem::TimedOut));
    h.state_mut().privacy_reply(ticket, failed, &at(10));
    h.run();
    assert!(!exposed(h), "{manual}: hidden after a failed check");
    h.get_by_label_contains("could not be checked");
    check(api, h.state_mut(), 20).await;
    h.run();
    assert!(exposed(h), "{manual}: shown again");
    h.get_by_label(view::HIDE_NOW).click();
    h.run();
    assert!(!exposed(h), "{manual}: hidden at once");
    h.state_mut().dispatch(Intent::Privacy(false), &at(20));
    h.run();
    assert!(!exposed(h), "{manual}: a new check comes first");
    check(api, h.state_mut(), 20).await;
}

/// The same page after the settings changed, and after the API started to mask.
async fn follows_settings(api: &Api, h: &mut Harness<'static, Controller>) {
    let change = SettingsPatch {
        headless: Some(false),
        ..Default::default()
    };
    patch(api, change).await;
    check(api, h.state_mut(), 30).await;
    h.run();
    assert!(!exposed(h));
    h.get_by_label_contains("The settings changed after these numbers were read.");
    mask(api, true).await;
    check(api, h.state_mut(), 40).await;
    h.run();
    assert!(!exposed(h));
    h.get_by_label_contains("Customer-number masking is on in Settings");
}

async fn settle_review(api: &Api, controller: &mut Controller) {
    let (session, token, request) = controller.anomaly_take_request().unwrap();
    let reply = anomaly::transport::execute(api, token.as_str(), request).await;
    controller.anomaly_reply(session, Some(Box::new(reply)));
}

#[tokio::test]
async fn owner_review_follows_the_mode_in_its_list_and_its_dialog() {
    let (api, mut controller) = off(Scenario::CustomerRaw, Page::QueuePreview).await;
    controller.dispatch(Intent::Anomaly(anomaly::Action::Show), &at(0));
    settle_review(&api, &mut controller).await;
    let mut h = window(controller, WIDE);
    follows(&api, &mut h, "Show full NIK").await;
    h.run();
    let row = h.state().drafts.anomaly.page.as_ref().unwrap().rows[0].review_id;
    let review = Intent::Anomaly(anomaly::Action::Review(row));
    h.state_mut().dispatch(review, &at(21));
    h.run();
    h.get_by_label("Return this customer to the queue?");
    assert!(exposed(&h));
    follows_settings(&api, &mut h).await;
    let page = h.state().drafts.anomaly.page.as_ref().unwrap();
    assert!(page.rows.iter().all(|row| row.customer.nik.is_empty()));
}

#[tokio::test]
async fn db2_preview_follows_the_mode() {
    use db2_preview::fixture::{Scenario as Db2, serve, state};
    for (scenario, visible) in [(Db2::Unmasked, true), (Db2::RawDespiteMask, false)] {
        let (_, mut controller) = open(Scenario::CustomerRaw, Page::Settings).await;
        let api = Api::new(&serve(state(scenario)).await).unwrap();
        controller.dispatch(Intent::Privacy(false), &at(0));
        check(&api, &mut controller, 0).await;
        controller.dispatch(Intent::Navigate(Page::QueuePreview), &at(0));
        let (session, _) = controller.db2_probe_wanted().unwrap();
        controller.db2_probe_done(session, Some(true));
        controller.dispatch(Intent::Db2(db2_preview::Action::Show), &at(0));
        let (session, token, request) = controller.db2_take_request().unwrap();
        let reply = db2_preview::transport::execute(&api, token.as_str(), request).await;
        controller.db2_reply(session, Some(Box::new(reply)));
        let mut h = window(controller, WIDE);
        h.run();
        assert_eq!(exposed(&h), visible);
        if visible {
            follows(&api, &mut h, "Show full NIK").await;
        } else {
            h.get_by_label_contains("Customer-number masking is on in Settings");
        }
    }
}

#[tokio::test]
async fn customer_search_follows_the_mode() {
    let (api, mut controller) = off(Scenario::CustomerRaw, Page::CustomerSearch).await;
    controller.dispatch(Intent::Search(search::Action::Search), &at(0));
    read(&api, &mut controller, 0).await;
    let mut h = window(controller, (1400., 1800.));
    follows(&api, &mut h, "Reveal search customer numbers").await;
    // Results that the page itself calls old stay hidden.
    h.state_mut().model.search.stale = true;
    h.run();
    assert!(!exposed(&h));
    h.get_by_label_contains("These rows are no longer current.");
    h.state_mut().model.search.stale = false;
    follows_settings(&api, &mut h).await;
    let records = h.state().model.search.records.as_ref().unwrap();
    assert!(records.rows.iter().all(|row| row.customer.nik.is_empty()));
}

#[tokio::test]
async fn deduplication_follows_the_mode() {
    let scenario = Scenario::Deduplication(DedupeScenario::Reveal);
    let (api, mut controller) = off(scenario, Page::Deduplication).await;
    controller.dispatch(Intent::Dedupe(dedupe::Action::Load), &at(0));
    read(&api, &mut controller, 0).await;
    let mut h = window(controller, (1400., 1800.));
    follows(&api, &mut h, "Reveal customer numbers").await;
    // The page's own access check must be recent too.
    h.state_mut().model.dedupe.fresh = false;
    h.run();
    assert!(!exposed(&h));
    h.state_mut().model.dedupe.fresh = true;
    follows_settings(&api, &mut h).await;
    let preview = h.state().model.dedupe.preview.as_ref().unwrap();
    assert!(preview.rows.iter().all(|pair| pair.nik.is_empty()));
}

/// The first run of the fixture, with its summary group open.
async fn run_page(scenario: Scenario) -> (Api, Controller) {
    let (api, mut controller) = off(scenario, Page::Runs).await;
    controller.dispatch(Intent::Browse(Browse::Run(run_id(0))), &at(0));
    read(&api, &mut controller, 0).await;
    (api, controller)
}

#[tokio::test]
async fn the_run_summary_follows_the_mode_without_a_gap_during_each_refresh() {
    let (api, controller) = run_page(Scenario::CustomerRaw).await;
    let mut h = window(controller, (1400., 6000.));
    h.run();
    h.get_by_label("Summary customer lists").click();
    h.run();
    let group = summary::Action::Open("successful".into());
    h.state_mut().dispatch(Intent::Summary(group), &at(0));
    read(&api, h.state_mut(), 0).await;
    h.run();
    assert!(exposed(&h));
    let poll = h.state_mut().advance(&at(3), true).unwrap();
    h.run();
    assert!(
        exposed(&h),
        "a refresh on its way does not blink the numbers"
    );
    answer(&api, h.state_mut(), poll, 3).await;
    follows(&api, &mut h, "Reveal summary customer numbers").await;
    follows_settings(&api, &mut h).await;
}

fn report_numbers(controller: &Controller) -> usize {
    let Some(Data::Run(detail)) = &controller.model.read else {
        panic!("the run stays open")
    };
    let Some(ReportItems::Rows(rows)) = &detail.items else {
        panic!("the rows stay")
    };
    rows.iter().filter(|row| row.revealed.is_some()).count()
}

#[tokio::test]
async fn report_rows_come_with_their_numbers_and_keep_them_across_refreshes() {
    let (api, mut controller) = run_page(Scenario::CustomerRaw).await;
    controller.dispatch(Intent::Browse(Browse::LoadReport), &at(0));
    read(&api, &mut controller, 0).await;
    assert_eq!(report_numbers(&controller), 1);
    let mut h = window(controller, (1400., 6000.));
    h.run();
    h.get_by_label_contains("1 of 3 numbers on this page can be shown.");
    read(&api, h.state_mut(), 10).await;
    assert_eq!(report_numbers(h.state()), 1);
    h.run();
    assert!(exposed(&h));
    assert!(h.query_by_label("Show full NIK").is_none());
    h.get_by_label(view::HIDE_NOW).click();
    h.run();
    assert!(!exposed(&h));
    assert_eq!(report_numbers(h.state()), 0, "nothing stays in memory");
    h.get_by_label("Show full NIK");
}

#[tokio::test]
async fn report_rows_follow_the_settings_and_never_bypass_masking() {
    let (api, mut controller) = run_page(Scenario::CustomerRaw).await;
    controller.dispatch(Intent::Browse(Browse::LoadReport), &at(0));
    read(&api, &mut controller, 0).await;
    let mut h = window(controller, (1400., 6000.));
    h.run();
    check(&api, h.state_mut(), 20).await;
    follows_settings(&api, &mut h).await;
    assert_eq!(report_numbers(h.state()), 0);

    // This API sends full numbers in its report although it masks.
    let (api, mut controller) = run_page(Scenario::ReadOnly).await;
    controller.dispatch(Intent::Browse(Browse::LoadReport), &at(0));
    read(&api, &mut controller, 0).await;
    assert_eq!(report_numbers(&controller), 0);
    let h = shown(controller);
    assert!(!exposed(&h));
}

#[tokio::test]
async fn a_report_that_answers_after_the_mode_is_on_again_brings_no_number() {
    let (api, mut controller) = run_page(Scenario::CustomerRaw).await;
    controller.dispatch(Intent::Browse(Browse::LoadReport), &at(0));
    let late = controller.advance(&at(0), true).unwrap();
    controller.dispatch(Intent::Privacy(true), &at(1));
    answer(&api, &mut controller, late, 1).await;
    assert_eq!(report_numbers(&controller), 0);
}

/// The batch with item rows, in an API that masks or not. Its rows always carry full numbers.
async fn batch_page(masked: bool) -> (Api, Controller) {
    let (api, mut controller) = open(Scenario::ReadOnly, Page::Settings).await;
    if !masked {
        mask(&api, false).await;
    }
    controller.dispatch(Intent::Privacy(false), &at(0));
    check(&api, &mut controller, 0).await;
    controller.dispatch(Intent::Navigate(Page::Batches), &at(0));
    read(&api, &mut controller, 0).await;
    let Some(Data::Batches(rows)) = &controller.model.read else {
        panic!("the list must be loaded")
    };
    let id = rows[0].id;
    controller.dispatch(Intent::Browse(Browse::Batch(id)), &at(0));
    read(&api, &mut controller, 0).await;
    (api, controller)
}

#[tokio::test]
async fn batch_items_show_numbers_only_while_the_mode_is_off_and_the_api_allows_it() {
    let (api, controller) = batch_page(false).await;
    let mut h = window(controller, (1400., 6000.));
    follows(&api, &mut h, "Show full NIK").await;
    h.run();
    assert!(!exposed(&h), "hiding forgot the numbers of this batch");
    h.get_by_label_contains("These rows were read without full customer numbers.");
    read(&api, h.state_mut(), 20).await;
    h.run();
    assert!(exposed(&h));
    follows_settings(&api, &mut h).await;

    let (_, controller) = batch_page(true).await;
    let h = shown(controller);
    assert!(!exposed(&h));
    h.get_by_label_contains("Customer-number masking is on in Settings");
}

#[tokio::test]
async fn batch_items_ask_for_no_number_while_privacy_mode_is_on() {
    let (api, mut controller) = batch_page(false).await;
    controller.dispatch(Intent::Privacy(true), &at(10));
    read(&api, &mut controller, 10).await;
    let h = shown(controller);
    assert!(!exposed(&h));
    assert!(
        h.query_by_label_contains("customer numbers").is_none(),
        "the page looks as it did before the mode existed"
    );
}

#[tokio::test]
async fn the_paste_preview_follows_the_mode() {
    let (api, mut controller) = off(Scenario::CustomerRaw, Page::Batches).await;
    controller.dispatch(Intent::Browse(Browse::PasteSurface), &at(0));
    let text = format!("{},{}", number(1), number(2));
    controller.drafts.incoming_paste = Some(text.clone().into());
    controller.dispatch(Intent::AcceptPaste, &at(0));
    let mut h = shown(controller);
    h.get_by_label(&text);
    mask(&api, true).await;
    check(&api, h.state_mut(), 10).await;
    h.run();
    assert!(!exposed(&h));
    assert_eq!(h.state().model.paste.text.as_str(), text, "the draft stays");
}

fn number(index: usize) -> String {
    format!("{index:016}")
}

// --- Recovery -------------------------------------------------------------------------------

async fn requests(api: &Api) -> usize {
    let all: Vec<(String, String)> = api
        .get(fixture::TOKEN, &["__recovery_requests"], &[])
        .await
        .ok()
        .unwrap();
    all.iter()
        .filter(|(_, path)| path.ends_with("/customer-number"))
        .count()
}

/// Recovery with its first event open and read.
async fn event_page(scenario: Scenario) -> (Api, Controller) {
    let (api, mut controller) = off(scenario, Page::Recovery).await;
    open_event(&api, &mut controller, 0, 0).await;
    (api, controller)
}

async fn open_event(api: &Api, controller: &mut Controller, index: usize, seconds: u64) {
    let event = controller
        .model
        .recovery
        .inventory
        .as_ref()
        .unwrap()
        .operators[0]
        .events[index]
        .event_id;
    controller.dispatch(
        Intent::Recovery(recovery::Action::Open(event)),
        &at(seconds),
    );
    read(api, controller, seconds).await;
}

#[tokio::test]
async fn recovery_shows_the_number_of_each_opened_event_and_asks_for_it_once() {
    let (api, mut controller) = event_page(Scenario::CustomerRaw).await;
    read(&api, &mut controller, 0).await;
    assert_eq!(requests(&api).await, 1);
    let mut h = window(controller, (1250., 2300.));
    h.run();
    h.get_by_label(&format!("Customer number: {}", number(1)));
    assert!(h.query_by_label("Show number").is_none());
    // Typing, a refresh and the page's own poll keep it, without a new request.
    let typing = Intent::Recovery(recovery::Action::Receipt("2026".into()));
    h.state_mut().dispatch(typing, &at(1));
    h.state_mut()
        .dispatch(Intent::Recovery(recovery::Action::Refresh), &at(2));
    read(&api, h.state_mut(), 2).await;
    check(&api, h.state_mut(), 32).await;
    read(&api, h.state_mut(), 32).await;
    assert!(h.state_mut().advance(&at(33), true).is_none());
    h.run();
    assert!(exposed(&h), "longer than a manual reveal");
    assert_eq!(requests(&api).await, 1);
    // Another event has another number.
    open_event(&api, h.state_mut(), 1, 34).await;
    h.run();
    assert!(!exposed(&h));
    read(&api, h.state_mut(), 34).await;
    assert_eq!(requests(&api).await, 2);
    h.state_mut().dispatch(Intent::Privacy(true), &at(35));
    assert!(h.state().model.recovery.number.is_none());
    h.run();
    assert!(!exposed(&h));
    h.get_by_label("Show number");
}

#[tokio::test]
async fn typing_while_the_number_is_on_its_way_does_not_lose_it() {
    let (api, mut controller) = event_page(Scenario::CustomerRaw).await;
    let poll = controller.advance(&at(0), true).unwrap();
    let typing = Intent::Recovery(recovery::Action::Receipt("2026".into()));
    controller.dispatch(typing, &at(1));
    answer(&api, &mut controller, poll, 1).await;
    assert!(controller.model.recovery.number.is_some());
}

#[tokio::test]
async fn masking_in_the_api_keeps_recovery_a_reveal_for_each_event() {
    let (api, mut controller) = event_page(Scenario::Populated).await;
    assert_eq!(controller.model.privacy.status(), Status::Masked);
    assert!(controller.advance(&at(1), true).is_none(), "no request");
    assert_eq!(requests(&api).await, 0);
    let mut h = window(controller, (1250., 2300.));
    h.run();
    h.get_by_label("Show number").click();
    h.run();
    read(&api, h.state_mut(), 1).await;
    check(&api, h.state_mut(), 10).await;
    h.run();
    assert!(exposed(&h), "the next check does not end a manual reveal");
    h.get_by_label("Hide number");
    h.state_mut().advance(&at(11), true);
    h.run();
    assert!(!exposed(&h), "10 seconds, as before");
    open_event(&api, h.state_mut(), 1, 12).await;
    assert_eq!(
        requests(&api).await,
        1,
        "the next event needs its own reveal"
    );
}

#[tokio::test]
async fn an_unknown_policy_hides_a_recovery_number_and_leaves_the_manual_reveal() {
    let (api, mut controller) = event_page(Scenario::CustomerRaw).await;
    read(&api, &mut controller, 0).await;
    let (ticket, _) = controller.privacy_take_check(&at(10)).unwrap();
    controller.privacy_reply(ticket, None, &at(10));
    let mut h = window(controller, (1250., 2300.));
    h.run();
    assert!(!exposed(&h));
    h.get_by_label("Show number");
    check(&api, h.state_mut(), 20).await;
    h.run();
    assert!(exposed(&h));
    assert_eq!(requests(&api).await, 1, "no new request to the API");
    mask(&api, true).await;
    check(&api, h.state_mut(), 30).await;
    assert!(h.state().model.recovery.number.is_none());
}

#[tokio::test]
async fn a_refused_recovery_number_is_not_asked_for_again_by_itself() {
    let (api, mut controller) = event_page(Scenario::RecoveryNumberUnavailable).await;
    mask(&api, false).await;
    check(&api, &mut controller, 10).await;
    read(&api, &mut controller, 10).await;
    assert_eq!(requests(&api).await, 1);
    for seconds in [40, 70] {
        check(&api, &mut controller, seconds).await;
        read(&api, &mut controller, seconds).await;
    }
    assert_eq!(requests(&api).await, 1);
    let h = shown(controller);
    h.get_by_label("Customer number unavailable.");
    h.get_by_label("Show number");
}

#[tokio::test]
async fn a_window_that_cannot_be_watched_never_shows_a_number() {
    const WHY: &str = "cannot notice when its window is hidden";
    let (api, mut controller) = open(Scenario::CustomerRaw, Page::Settings).await;
    controller.model.privacy.window_unwatched();
    let mut h = shown(controller);
    h.get_by_label_contains(WHY);
    let switch = h.get_by_role_and_label(Role::CheckBox, view::TOGGLE);
    assert!(switch.accesskit_node().is_disabled());
    h.state_mut().dispatch(Intent::Privacy(false), &at(0));
    assert!(h.state_mut().privacy_take_check(&at(0)).is_none());

    // The page's own reveal, also when it was chosen before.
    h.state_mut().model.customers.reveal = true;
    h.state_mut()
        .dispatch(Intent::Navigate(Page::DailyList), &at(0));
    read(&api, h.state_mut(), 0).await;
    h.run();
    assert!(!exposed(&h));
    h.get_by_label_contains(WHY);
    assert!(h.query_by_label("Show full NIK").is_none());

    // The reveal of one event.
    h.state_mut()
        .dispatch(Intent::Navigate(Page::Recovery), &at(0));
    read(&api, h.state_mut(), 0).await;
    open_event(&api, h.state_mut(), 0, 0).await;
    h.run();
    h.get_by_label_contains(WHY);
    assert!(h.query_by_label("Show number").is_none());
    h.state_mut()
        .dispatch(Intent::Recovery(recovery::Action::ShowNumber), &at(1));
    assert!(h.state_mut().advance(&at(1), true).is_none());
    h.run();
    assert!(!exposed(&h));
    assert_eq!(requests(&api).await, 0, "no number was asked for");
}
