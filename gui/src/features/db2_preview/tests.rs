//! The DB2 preview screen against a synthetic loopback API. Every number is synthetic.

use chrono::Utc;
use eframe::egui;
use egui_kittest::{
    Harness,
    kittest::{By, Queryable},
};
use zeroize::Zeroizing;

use super::{
    Action, Area, Day, DayOrder, Draft, Entries, ListOrder, MAX_ENTRIES, OutsideDraft, PAGE_SIZE,
    Params, SWITCH_OFF, Screen, State, TIMED_OUT,
    fixture::{self, Scenario, Shared},
    parse_sales,
    transport::{self, Done, Task},
};
use crate::{client::Api, model::Problem, synthetic::TOKEN};

const RAW_FIRST: &str = "9999999900000000";
const SYNTHETIC: &str = "9999000000000001";

async fn setup(scenario: Scenario) -> (Api, Shared) {
    let state = fixture::state(scenario);
    let api = Api::new(&fixture::serve(state.clone()).await).unwrap();
    (api, state)
}

/// Dispatch an action and, when it makes a request, run and apply it.
async fn act(screen: &mut Screen, api: &Api, action: Action) {
    if let Some(request) = screen.dispatch(action) {
        let response = transport::execute(api, TOKEN, request).await;
        screen.complete(response);
    }
}

async fn started(scenario: Scenario) -> (Screen, Api, Shared) {
    let (api, state) = setup(scenario).await;
    let mut screen = Screen::default();
    let request = screen.start().unwrap();
    let response = transport::execute(&api, TOKEN, request).await;
    screen.complete(response);
    (screen, api, state)
}

fn outside_draft(screen: &mut Screen) {
    screen.draft.area = Area::Outside;
    screen.draft.outside = OutsideDraft {
        inside_sales: "20".into(),
        outside_sales: "3".into(),
        state: Some(State::Open),
    };
}

fn paste(text: &str) -> Action {
    Action::Paste(Zeroizing::new(text.to_owned()))
}

fn requests(state: &Shared) -> Vec<String> {
    state.requests.lock().unwrap().clone()
}

// --- Inputs ---------------------------------------------------------------------------------

#[test]
fn sales_inputs_are_whole_numbers_up_to_the_cap() {
    assert_eq!(parse_sales(" 100000 "), Some(100_000));
    assert_eq!(parse_sales("0"), Some(0));
    for bad in ["", "-1", "100001", "1.5", "1e3", "٣", "1234567"] {
        assert_eq!(parse_sales(bad), None, "{bad}");
    }
}

#[test]
fn outside_inputs_are_required_outside_and_ignored_inside() {
    let mut draft = Draft::default();
    draft.outside.inside_sales = "9".into();
    let inside = draft.params().unwrap();
    assert!(inside.outside.is_none());
    assert_eq!(inside.fields(), vec![("area", "inside".to_owned())]);
    draft.area = Area::Outside;
    let issues = draft.params().unwrap_err();
    assert!(issues.contains_key("outside_sales") && issues.contains_key("outside_state"));
    assert!(!issues.contains_key("inside_sales"));
}

#[test]
fn entries_accept_digits_and_count_without_exposing_values() {
    let entries = Entries::parse(&format!("{SYNTHETIC}, 42\n7")).unwrap();
    assert_eq!(entries.count(), 3);
    assert_eq!(entries.as_wire(), format!("{SYNTHETIC},42,7"));
    for bad in ["", " ,\n", "12,x4", "12.5", "١٢"] {
        assert!(Entries::parse(bad).is_err(), "{bad}");
    }
    let many = vec!["1"; MAX_ENTRIES + 1].join(",");
    assert!(Entries::parse(&many).is_err());
    assert!(Entries::parse(&vec!["1"; MAX_ENTRIES].join(",")).is_ok());
}

// --- Lists ----------------------------------------------------------------------------------

#[tokio::test]
async fn start_reads_the_inside_area_with_the_page_size() {
    let (screen, _, state) = started(Scenario::Masked).await;
    let page = screen.page.as_ref().unwrap();
    assert_eq!(page.rows.len(), PAGE_SIZE);
    assert_eq!((page.eligible, page.review, page.total), (400, 30, 430));
    assert_eq!(screen.operator.as_deref(), Some("operator_01"));
    assert_eq!(
        requests(&state),
        ["GET /v1/operators/operator_01/db2-preview?area=inside&limit=200&offset=0"]
    );
    assert_eq!(page.gate, None);
}

#[tokio::test]
async fn outside_load_needs_inputs_and_sends_them() {
    let (mut screen, api, state) = started(Scenario::Masked).await;
    screen.draft.area = Area::Outside;
    act(&mut screen, &api, Action::Load).await;
    assert!(screen.issues.contains_key("inside_sales"));
    assert_eq!(requests(&state).len(), 1, "an invalid draft sends nothing");
    outside_draft(&mut screen);
    act(&mut screen, &api, Action::Load).await;
    let sent = requests(&state).pop().unwrap();
    for part in [
        "area=outside",
        "inside_sales=20",
        "outside_sales=3",
        "outside_state=open",
    ] {
        assert!(sent.contains(part), "{sent}");
    }
    let page = screen.page.as_ref().unwrap();
    assert_eq!(
        page.gate.as_deref(),
        Some("Next outside sale would exceed 50%")
    );
    assert_eq!(page.target_reached, Some(false));
}

#[tokio::test]
async fn paging_walks_the_list_in_page_steps_and_stops_at_the_end() {
    let (mut screen, api, state) = started(Scenario::Masked).await;
    act(&mut screen, &api, Action::Page(true)).await;
    act(&mut screen, &api, Action::Page(true)).await;
    assert_eq!(screen.offset, 400);
    assert_eq!(screen.page.as_ref().unwrap().rows.len(), 30);
    act(&mut screen, &api, Action::Page(true)).await;
    assert_eq!(screen.offset, 400, "no page past the end");
    act(&mut screen, &api, Action::Page(false)).await;
    assert_eq!(screen.offset, 200);
    let sent = requests(&state);
    assert!(sent[1].ends_with("limit=200&offset=200"));
    assert!(sent[2].ends_with("limit=200&offset=400"));
    assert_eq!(sent.len(), 4);
}

#[tokio::test]
async fn paging_uses_the_applied_inputs_not_edited_drafts() {
    let (mut screen, api, state) = started(Scenario::Masked).await;
    outside_draft(&mut screen);
    act(&mut screen, &api, Action::Page(true)).await;
    assert!(requests(&state)[1].contains("area=inside"));
}

#[tokio::test]
async fn a_list_that_moves_between_pages_shows_the_notice_until_reloaded() {
    let (mut screen, api, _) = started(Scenario::Moving).await;
    assert!(!screen.list_changed);
    act(&mut screen, &api, Action::Page(true)).await;
    assert!(screen.list_changed);
    assert_eq!(screen.page.as_ref().unwrap().total, 431);
    act(&mut screen, &api, Action::Load).await;
    assert!(!screen.list_changed, "a fresh load starts over");
}

#[tokio::test]
async fn a_steady_list_never_shows_the_notice() {
    let (mut screen, api, _) = started(Scenario::Masked).await;
    act(&mut screen, &api, Action::Page(true)).await;
    act(&mut screen, &api, Action::Page(false)).await;
    assert!(!screen.list_changed);
}

#[tokio::test]
async fn an_unavailable_preview_login_shows_its_problem_and_no_rows() {
    let (screen, _, _) = started(Scenario::PreviewUnavailable).await;
    assert_eq!(screen.problem, Some(Problem::PreviewUnavailable));
    assert!(screen.page.is_none());
}

#[tokio::test]
async fn a_wrong_token_is_rejected() {
    let (api, _) = setup(Scenario::Masked).await;
    let mut screen = Screen::default();
    let request = screen.start().unwrap();
    let response = transport::execute(&api, "wrong", request).await;
    screen.complete(response);
    assert_eq!(screen.problem, Some(Problem::Unauthorized));
}

// --- Masking and reveal ---------------------------------------------------------------------

#[tokio::test]
async fn masking_hides_numbers_and_offers_no_reveal() {
    let (mut screen, api, _) = started(Scenario::Masked).await;
    assert!(!screen.allows_reveal);
    act(&mut screen, &api, Action::Reveal(true)).await;
    assert!(!screen.reveal);
    let row = &screen.page.as_ref().unwrap().rows[0];
    assert_eq!(row.nik_label(screen.reveal), "••••••••••••••••");
}

#[tokio::test]
async fn raw_numbers_despite_the_mask_are_removed_before_the_model() {
    let (screen, _, _) = started(Scenario::RawDespiteMask).await;
    assert!(!screen.allows_reveal);
    let rows = &screen.page.as_ref().unwrap().rows;
    assert!(rows.iter().all(|row| row.nik.is_empty()));
}

#[tokio::test]
async fn reveal_works_only_when_settings_allow_it_and_resets_on_every_change() {
    let (mut screen, api, _) = started(Scenario::Unmasked).await;
    assert!(screen.allows_reveal);
    let row = &screen.page.as_ref().unwrap().rows[0];
    assert_eq!(row.nik_label(false), "••••••••••••••••");
    act(&mut screen, &api, Action::Reveal(true)).await;
    assert!(screen.reveal);
    assert_eq!(
        screen.page.as_ref().unwrap().rows[0].nik_label(true),
        RAW_FIRST
    );
    for action in [
        Action::Page(true),
        Action::Load,
        Action::Operator("operator_02".into()),
    ] {
        screen.reveal = true;
        act(&mut screen, &api, action).await;
        assert!(!screen.reveal);
    }
    screen.reveal = true;
    screen.lock();
    assert!(!screen.reveal && screen.page.is_none());
}

// --- Manual comparison ----------------------------------------------------------------------

#[tokio::test]
async fn the_list_is_sent_once_in_the_body_and_cleared() {
    let (mut screen, api, state) = started(Scenario::Masked).await;
    act(
        &mut screen,
        &api,
        paste(&format!("{SYNTHETIC}\n9999000000000002,9999000000000003")),
    )
    .await;
    assert_eq!(screen.manual.entries.count(), 3);
    act(&mut screen, &api, Action::Compare).await;
    assert!(screen.manual.entries.is_empty(), "cleared after sending");
    let result = screen.manual.result.as_ref().unwrap();
    assert_eq!((result.shared, result.manual_only), (2, 1));
    assert_eq!(result.relative_order, ListOrder::Matches);
    let sent = requests(&state);
    assert_eq!(
        sent.last().unwrap(),
        "POST /v1/operators/operator_01/db2-preview/manual-comparison"
    );
    assert!(
        sent.iter().all(|line| !line.contains(SYNTHETIC)),
        "never in a URL"
    );
    let body = state.bodies.lock().unwrap().pop().unwrap();
    assert_eq!(body["area"], "inside");
    assert_eq!(
        body["customer_numbers"],
        format!("{SYNTHETIC},9999000000000002,9999000000000003")
    );
}

#[tokio::test]
async fn nothing_is_sent_without_a_list_or_with_a_bad_one() {
    let (mut screen, api, state) = started(Scenario::Masked).await;
    act(&mut screen, &api, Action::Compare).await;
    act(&mut screen, &api, paste("12,ab")).await;
    assert!(screen.manual.issue.is_some() && screen.manual.entries.is_empty());
    act(&mut screen, &api, Action::Compare).await;
    assert_eq!(requests(&state).len(), 1);
}

#[tokio::test]
async fn an_outside_comparison_needs_its_inputs_first() {
    let (mut screen, api, state) = started(Scenario::Masked).await;
    screen.draft.area = Area::Outside;
    act(&mut screen, &api, paste("12")).await;
    act(&mut screen, &api, Action::Compare).await;
    assert!(screen.issues.contains_key("outside_state"));
    assert_eq!(requests(&state).len(), 1);
    assert_eq!(
        screen.manual.entries.count(),
        1,
        "the list stays until it is sent"
    );
}

#[tokio::test]
async fn changing_operator_or_locking_clears_the_pasted_list_and_result() {
    let (mut screen, api, _) = started(Scenario::Masked).await;
    act(&mut screen, &api, paste("12")).await;
    act(&mut screen, &api, Action::Operator("operator_02".into())).await;
    assert!(screen.manual.entries.is_empty() && screen.manual.result.is_none());
    act(&mut screen, &api, paste("12")).await;
    screen.leave();
    assert!(screen.manual.entries.is_empty() && screen.page.is_none());
}

// --- Day comparison -------------------------------------------------------------------------

#[tokio::test]
async fn a_day_comparison_opens_closes_and_shows_counts() {
    let (mut screen, api, state) = started(Scenario::Masked).await;
    act(&mut screen, &api, Action::OpenDay).await;
    let Day::Open { opened, area } = screen.day().clone() else {
        panic!("not open")
    };
    assert_eq!((opened.eligible_count, area), (400, Area::Inside));
    act(&mut screen, &api, Action::OpenDay).await;
    assert_eq!(requests(&state).len(), 2, "a second open sends nothing");
    act(&mut screen, &api, Action::CloseDay).await;
    let Day::Closed(result) = screen.day().clone() else {
        panic!("not closed")
    };
    assert_eq!((result.eligible_before, result.eligible_after), (400, 396));
    assert_eq!((result.added, result.removed), (1, 5));
    assert_eq!(result.relative_order, DayOrder::Changed);
    let sent = requests(&state);
    assert_eq!(
        sent[1],
        "POST /v1/operators/operator_01/db2-preview/day-comparisons"
    );
    assert_eq!(
        sent[2],
        format!(
            "POST /v1/db2-preview/day-comparisons/{}/close",
            fixture::COMPARISON
        )
    );
    act(&mut screen, &api, Action::RestartDay).await;
    assert!(matches!(screen.day(), Day::Idle));
}

#[tokio::test]
async fn closing_an_outside_comparison_needs_the_closing_inputs() {
    let (mut screen, api, state) = started(Scenario::Masked).await;
    outside_draft(&mut screen);
    act(&mut screen, &api, Action::OpenDay).await;
    assert!(matches!(
        screen.day(),
        Day::Open {
            area: Area::Outside,
            ..
        }
    ));
    act(&mut screen, &api, Action::CloseDay).await;
    assert!(screen.closing_issues.contains_key("outside_state"));
    assert_eq!(requests(&state).len(), 2);
    screen.closing = OutsideDraft {
        inside_sales: "25".into(),
        outside_sales: "4".into(),
        state: Some(State::Closed),
    };
    act(&mut screen, &api, Action::CloseDay).await;
    let body = state.bodies.lock().unwrap().pop().unwrap();
    assert_eq!(body["inside_sales"], 25);
    assert_eq!(body["outside_state"], "closed");
}

#[tokio::test]
async fn discard_sends_delete_and_frees_the_operator() {
    let (mut screen, api, state) = started(Scenario::Masked).await;
    act(&mut screen, &api, Action::OpenDay).await;
    act(&mut screen, &api, Action::DiscardDay).await;
    assert!(matches!(screen.day(), Day::Idle));
    assert_eq!(
        requests(&state).last().unwrap(),
        &format!(
            "DELETE /v1/db2-preview/day-comparisons/{}",
            fixture::COMPARISON
        )
    );
}

#[tokio::test]
async fn a_day_change_or_a_restart_ends_the_comparison_with_a_start_again_state() {
    for (scenario, text) in [
        (Scenario::DayChanged, "WIB date changed"),
        (Scenario::Restarted, "Start again"),
    ] {
        let (mut screen, api, _) = started(scenario).await;
        act(&mut screen, &api, Action::OpenDay).await;
        act(&mut screen, &api, Action::CloseDay).await;
        let Day::Gone(shown) = screen.day() else {
            panic!("expected the start-again state")
        };
        assert!(shown.contains(text), "{shown}");
        act(&mut screen, &api, Action::RestartDay).await;
        assert!(matches!(screen.day(), Day::Idle));
    }
}

#[tokio::test]
async fn an_already_open_comparison_is_explained_and_not_adopted() {
    let (mut screen, api, _) = started(Scenario::AlreadyOpen).await;
    act(&mut screen, &api, Action::OpenDay).await;
    assert!(matches!(screen.day(), Day::Idle));
    assert!(
        screen
            .notice
            .unwrap()
            .contains("already has an open comparison")
    );
}

#[tokio::test]
async fn each_operator_keeps_its_own_comparison_and_lock_forgets_them() {
    let (mut screen, api, _) = started(Scenario::Masked).await;
    act(&mut screen, &api, Action::OpenDay).await;
    act(&mut screen, &api, Action::Operator("operator_02".into())).await;
    assert!(matches!(screen.day(), Day::Idle));
    act(&mut screen, &api, Action::Operator("operator_01".into())).await;
    assert!(matches!(screen.day(), Day::Open { .. }));
    screen.lock();
    assert!(screen.days.is_empty());
}

#[tokio::test]
async fn a_response_that_arrives_after_lock_or_navigation_is_ignored() {
    let (api, _) = setup(Scenario::Masked).await;
    let mut screen = Screen::default();
    let request = screen.start().unwrap();
    let late = transport::execute(&api, TOKEN, request).await;
    screen.leave();
    screen.complete(late);
    assert!(screen.page.is_none() && !screen.busy);
    let request = screen.start().unwrap();
    let late = transport::execute(&api, TOKEN, request).await;
    screen.lock();
    screen.complete(late);
    assert!(screen.page.is_none() && screen.operators.is_empty());
}

#[tokio::test]
async fn only_one_request_is_in_flight_at_a_time() {
    let (api, _) = setup(Scenario::Masked).await;
    let mut screen = Screen::default();
    assert!(screen.start().is_some());
    assert!(screen.dispatch(Action::Load).is_none());
    let _ = api;
}

#[test]
fn params_fields_are_what_the_api_documents() {
    let params = Params {
        area: Area::Outside,
        first_processing_day: true,
        outside: Some(super::Outside {
            inside: 1,
            outside: 2,
            state: State::Closed,
        }),
    };
    let names: Vec<_> = params.fields().into_iter().map(|(name, _)| name).collect();
    assert_eq!(
        names,
        [
            "area",
            "first_processing_day",
            "inside_sales",
            "outside_sales",
            "outside_state"
        ]
    );
}

// --- View -----------------------------------------------------------------------------------

fn harness(screen: Screen) -> Harness<'static, Screen> {
    Harness::builder()
        .with_size(egui::vec2(1500.0, 1200.0))
        .build_state(
            |ctx, screen: &mut Screen| {
                egui::CentralPanel::default().show(ctx, |ui| {
                    let mut intents = Vec::new();
                    super::view::show(ui, screen, &Default::default(), Utc::now(), &mut intents);
                    for action in intents {
                        screen.dispatch(action);
                    }
                });
            },
            screen,
        )
}

#[tokio::test]
async fn the_view_shows_counts_gate_and_masked_numbers_only() {
    let (mut screen, api, _) = started(Scenario::RawDespiteMask).await;
    outside_draft(&mut screen);
    act(&mut screen, &api, Action::Load).await;
    let mut harness = harness(screen);
    harness.run();
    harness.get_by_label("Load preview");
    harness.get_by_label("Previous page");
    harness.get_by_label("Next page");
    harness.get_by_label_contains("Outside gate: Next outside sale would exceed 50%");
    assert!(harness.query_by_label("Show full NIK").is_none());
    assert!(harness.query_by_label_contains(RAW_FIRST).is_none());
    harness.get_by_label_contains("Rows 1–200 of 430");
    assert!(
        harness
            .query_all_by_label_contains("••••••••••••••••")
            .next()
            .is_some()
    );
}

#[tokio::test]
async fn the_view_offers_reveal_only_with_full_numbers_and_hides_them_by_default() {
    let (screen, _, _) = started(Scenario::Unmasked).await;
    let mut harness = harness(screen);
    harness.run();
    harness.get_by_label("Show full NIK");
    assert!(harness.query_by_label_contains(RAW_FIRST).is_none());
}

#[tokio::test]
async fn the_view_labels_the_list_changed_notice_and_the_comparison_panels() {
    let (mut screen, api, _) = started(Scenario::Moving).await;
    act(&mut screen, &api, Action::Page(true)).await;
    let mut harness = harness(screen);
    harness.run();
    harness.get_by_label_contains("The list changed between pages");
    harness.get_by_label("Compare with my list").click();
    harness.run();
    harness.get_by_label("Compare today").click();
    harness.run();
    harness.get_by_label("Paste my list");
    harness.get_by_label("Open today's comparison");
    assert!(
        harness
            .query(By::new().label("Send for comparison"))
            .is_some()
    );
}

#[tokio::test]
async fn reveal_is_off_while_the_next_page_loads() {
    let (mut screen, api, _) = started(Scenario::Unmasked).await;
    act(&mut screen, &api, Action::Reveal(true)).await;
    assert!(screen.reveal);
    let request = screen.dispatch(Action::Page(true)).unwrap();
    assert!(
        !screen.reveal && screen.page.is_none(),
        "cleared before the reply"
    );
    let _ = request;
}

// --- Review RP9 -----------------------------------------------------------------------------

#[tokio::test]
async fn a_reorder_with_the_same_counts_shows_the_notice() {
    let (mut screen, api, _) = started(Scenario::Reordered).await;
    act(&mut screen, &api, Action::Page(true)).await;
    let page = screen.page.as_ref().unwrap();
    assert_eq!((page.eligible, page.total), (400, 430), "counts are equal");
    assert!(screen.list_changed, "only the order token differs");
}

#[tokio::test]
async fn a_reply_for_another_offset_is_refused() {
    let (screen, _, _) = started(Scenario::WrongOffset).await;
    assert!(screen.page.is_none());
    assert_eq!(screen.problem, Some(Problem::Response));
}

// --- The API switch -------------------------------------------------------------------------

#[tokio::test]
async fn with_the_switch_off_the_screen_names_it_and_stops_asking() {
    let (mut screen, api, state) = started(Scenario::SwitchOff).await;
    assert_eq!(screen.available, Some(false));
    assert!(screen.page.is_none() && screen.problem.is_none() && !screen.busy);
    assert_eq!(requests(&state).len(), 1);
    assert!(screen.start().is_none());
    for action in [
        Action::Load,
        Action::Show,
        Action::Operator("operator_02".into()),
        Action::OpenDay,
        Action::Page(true),
    ] {
        act(&mut screen, &api, action).await;
    }
    screen.leave();
    assert!(
        screen.start().is_none(),
        "leaving does not forget the answer"
    );
    assert_eq!(requests(&state).len(), 1, "no further request");
    let mut harness = harness(screen);
    harness.run();
    harness.get_by_label(SWITCH_OFF);
    assert!(SWITCH_OFF.contains("TASKBOT_API_DB2_PREVIEW"));
    assert!(harness.query_by_label("Load preview").is_none());
    harness.state_mut().lock();
    assert!(
        harness.state_mut().start().is_some(),
        "a new unlock asks again"
    );
}

#[tokio::test]
async fn the_route_check_runs_once_and_decides_the_tab() {
    for (scenario, on) in [(Scenario::Masked, true), (Scenario::SwitchOff, false)] {
        let (api, state) = setup(scenario).await;
        let mut screen = Screen::default();
        assert!(screen.probe_wanted());
        assert!(!screen.probe_wanted(), "one check per unlock");
        let mut view = tabs_harness(Screen::default());
        view.run();
        assert!(view.query_by_label("DB2 preview").is_none());
        assert!(
            view.query_by_label(SWITCH_OFF).is_none(),
            "nothing before the answer"
        );
        let answer = transport::probe(&api, TOKEN).await;
        assert_eq!(answer, Some(on));
        screen.probe_done(answer);
        screen.leave();
        assert!(!screen.probe_wanted());
        assert_eq!(
            requests(&state),
            ["GET /v1/operators/probe/db2-preview?limit=0"]
        );
        let mut view = tabs_harness(screen);
        view.run();
        assert_eq!(view.query_by_label("DB2 preview").is_some(), on);
        assert_eq!(view.query_by_label(SWITCH_OFF).is_some(), !on);
    }
}

#[tokio::test]
async fn a_failed_route_check_shows_neither_tab_nor_message() {
    let (api, _) = setup(Scenario::Masked).await;
    let mut screen = Screen::default();
    assert!(screen.probe_wanted());
    let answer = transport::probe(&api, "wrong").await;
    assert_eq!(answer, None);
    screen.probe_done(answer);
    assert_eq!(screen.available, None);
    assert!(screen.dispatch(Action::Show).is_none() && !screen.active);
}

#[tokio::test]
async fn the_tab_loads_the_preview_and_leaving_it_forgets_the_rows() {
    let (api, state) = setup(Scenario::Masked).await;
    let mut screen = Screen::default();
    act(&mut screen, &api, Action::Show).await;
    assert!(requests(&state).is_empty(), "not before the route is known");
    screen.probe_done(Some(true));
    act(&mut screen, &api, Action::Show).await;
    assert!(screen.active && screen.page.is_some());
    act(&mut screen, &api, Action::Show).await;
    assert_eq!(requests(&state).len(), 1, "showing it again reads nothing");
    act(&mut screen, &api, Action::Hide).await;
    assert!(!screen.active && screen.page.is_none());
    assert_eq!(screen.available, Some(true));
    screen.lock();
    assert!(!screen.active && screen.available.is_none());
}

#[tokio::test]
async fn a_cancelled_read_says_it_timed_out() {
    let (screen, _, _) = started(Scenario::TimedOut).await;
    assert_eq!(screen.notice, Some(TIMED_OUT));
    assert!(screen.problem.is_none() && screen.page.is_none() && !screen.busy);
    assert!(!TIMED_OUT.contains("login"));
}

async fn wait(task: &Task) -> Option<Done> {
    for _ in 0..500 {
        if let Some(done) = task.poll() {
            return done;
        }
        // Yield so the loopback server on this runtime can answer.
        tokio::time::sleep(std::time::Duration::from_millis(10)).await;
    }
    panic!("the task never answered")
}

#[tokio::test]
async fn the_background_task_carries_the_check_and_a_request() {
    let state = fixture::state(Scenario::Masked);
    let origin = fixture::serve(state).await;
    let api = || Api::new(&origin).unwrap();
    let token = std::sync::Arc::new(Zeroizing::new(TOKEN.to_owned()));
    let check = Task::probe(api(), token.clone(), 7, || {});
    assert_eq!(check.session(), 7);
    assert!(matches!(wait(&check).await, Some(Done::Probe(Some(true)))));
    let mut screen = Screen::default();
    let request = screen.start().unwrap();
    let task = Task::run(api(), token, request, 8, || {});
    let Some(Done::Reply(reply)) = wait(&task).await else {
        panic!("no reply")
    };
    screen.complete(*reply);
    assert!(screen.page.is_some());
}

#[test]
fn a_task_that_dies_frees_the_screen() {
    let mut screen = Screen::default();
    assert!(screen.start().is_some());
    screen.abandon();
    assert!(!screen.busy);
    assert_eq!(screen.problem, Some(Problem::Response));
}

fn tabs_harness(screen: Screen) -> Harness<'static, Screen> {
    Harness::builder()
        .with_size(egui::vec2(900.0, 200.0))
        .build_state(
            |ctx, screen: &mut Screen| {
                egui::CentralPanel::default().show(ctx, |ui| {
                    let mut intents = Vec::new();
                    super::view::tab(ui, screen, &mut intents);
                    super::view::switch_note(ui, screen);
                    for action in intents {
                        screen.dispatch(action);
                    }
                });
            },
            screen,
        )
}
