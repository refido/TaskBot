//! Tests for the read-only logging levels card (parity Q10a, package LG1).
//!
//! The read tests use their own one-route router to record the request; the
//! wiring tests use the shared fixture server.
use std::sync::{Arc, Mutex};

use axum::{Router, extract::Request, http::HeaderMap, routing::any};
use eframe::egui;
use egui_kittest::{
    Harness,
    kittest::{By, Queryable},
};
use serde_json::json;

use crate::{
    client::Api,
    controller::{Clock, Completion, Controller, Intent},
    diagnostics::{
        self, CHANGE_NOTE, FAILED_NOTE, INVALID_NOTE, Level, LoggingLevels, Origin, Reading,
        SOURCE_NOTE, State, TITLE, read, rows,
    },
    fixture::{self, Scenario},
    model::Page,
    shell,
    synthetic::TOKEN,
    transport,
};

use crate::fixture::diagnostics as fixture_diagnostics;
use fixture_diagnostics::{Kind, body};

fn levels(kind: Kind) -> LoggingLevels {
    serde_json::from_value(body(kind)).unwrap()
}

fn texts(kind: Kind) -> Vec<String> {
    rows(&levels(kind))
        .unwrap()
        .into_iter()
        .map(|row| row.text)
        .collect()
}

// --- Wording ---------------------------------------------------------------

#[test]
fn default_levels_are_named_as_defaults_and_fixed_ones_as_fixed() {
    assert_eq!(
        texts(Kind::Default),
        [
            "Run log level (console): INFO, default",
            "Run log level (files): DEBUG, default",
            "API server: INFO, fixed",
            "Launcher output: INFO, fixed",
        ]
    );
}

#[test]
fn configured_levels_say_they_are_set_in_the_configuration() {
    assert_eq!(
        texts(Kind::Configured),
        [
            "Run log level (console): WARNING, set in the configuration",
            "Run log level (files): DEBUG, set in the configuration",
            "API server: INFO, fixed",
            "Launcher output: INFO, fixed",
        ]
    );
}

#[test]
fn an_unrecognized_level_gives_the_fix_and_no_value() {
    let list = rows(&levels(Kind::Unrecognized)).unwrap();
    assert_eq!(
        list[0].text,
        format!("Run log level (console): {INVALID_NOTE}")
    );
    assert_eq!(list[0].state, State::Invalid);
    assert_eq!(list[1].state, State::Neutral);
    assert!(INVALID_NOTE.starts_with("Not a valid level. The next run will fail"));
}

#[test]
fn a_name_outside_the_list_is_never_shown_even_if_the_api_sent_it() {
    let mut loaded = levels(Kind::Default);
    for secret in ["C:\\Users\\someone\\secret", "tok-abcdef", "verbose", "10"] {
        loaded.run_logs.console = Level {
            level: Some(secret.into()),
            origin: Origin::Configured,
        };
        let shown = rows(&loaded).unwrap();
        assert!(!shown[0].text.contains(secret), "{secret}");
        assert_eq!(shown[0].state, State::Invalid);
    }
}

#[test]
fn an_unknown_source_is_not_described() {
    let mut loaded = levels(Kind::Default);
    loaded.source = "a_worker_run".into();
    assert!(rows(&loaded).is_none());
}

#[test]
fn an_unknown_origin_fails_the_read_instead_of_guessing() {
    let mut value = body(Kind::Default);
    value["api_server"]["origin"] = json!("edited");
    assert!(serde_json::from_value::<LoggingLevels>(value).is_err());
}

// --- Read ------------------------------------------------------------------

type Seen = Arc<Mutex<Vec<(String, String, bool)>>>;

async fn serve(kind: Kind) -> (Api, Seen) {
    let seen: Seen = Arc::default();
    let log = seen.clone();
    let router = Router::new().route(
        "/v1/diagnostics/logging",
        any(move |headers: HeaderMap, request: Request| {
            let log = log.clone();
            async move {
                let bearer = headers
                    .get("authorization")
                    .and_then(|value| value.to_str().ok())
                    == Some(&format!("Bearer {TOKEN}"));
                log.lock().unwrap().push((
                    request.method().to_string(),
                    request.uri().to_string(),
                    bearer,
                ));
                fixture_diagnostics::response(kind)
            }
        }),
    );
    let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
    let port = listener.local_addr().unwrap().port();
    tokio::spawn(async move {
        axum::serve(listener, router).await.unwrap();
    });
    (Api::new(&format!("http://localhost:{port}")).unwrap(), seen)
}

#[tokio::test]
async fn the_read_is_one_authorized_get_without_a_query() {
    let (api, seen) = serve(Kind::Configured).await;
    let reading = read(&api, TOKEN).await;
    assert_eq!(reading, Reading::Loaded(levels(Kind::Configured)));
    assert_eq!(
        *seen.lock().unwrap(),
        [(
            "GET".to_string(),
            "/v1/diagnostics/logging".to_string(),
            true
        )]
    );
}

#[tokio::test]
async fn a_404_hides_the_card() {
    let (api, _) = serve(Kind::Hidden).await;
    assert_eq!(read(&api, TOKEN).await, Reading::Hidden);
}

#[tokio::test]
async fn another_failure_is_not_taken_for_a_hidden_card() {
    let (api, _) = serve(Kind::Broken).await;
    assert_eq!(read(&api, TOKEN).await, Reading::Failed);
    // Nothing listens on port 9, so the API is unreachable.
    let closed = Api::new("http://localhost:9").unwrap();
    assert_eq!(read(&closed, TOKEN).await, Reading::Failed);
}

#[tokio::test]
async fn the_probe_delivers_one_answer_and_names_its_session() {
    let (api, _) = serve(Kind::Configured).await;
    let probe = crate::diagnostics::Probe::start(
        api,
        Arc::new(zeroize::Zeroizing::new(TOKEN.to_owned())),
        7,
        || {},
    );
    assert_eq!(probe.session(), 7);
    let mut answer = None;
    for _ in 0..200 {
        answer = probe.poll();
        if answer.is_some() {
            break;
        }
        tokio::time::sleep(std::time::Duration::from_millis(25)).await;
    }
    assert_eq!(answer, Some(Reading::Loaded(levels(Kind::Configured))));
}

#[tokio::test]
async fn a_probe_against_a_closed_port_reports_a_failed_read() {
    let probe = crate::diagnostics::Probe::start(
        Api::new("http://localhost:9").unwrap(),
        Arc::new(zeroize::Zeroizing::new(TOKEN.to_owned())),
        1,
        || {},
    );
    let mut answer = None;
    for _ in 0..200 {
        answer = probe.poll();
        if answer.is_some() {
            break;
        }
        tokio::time::sleep(std::time::Duration::from_millis(25)).await;
    }
    assert_eq!(answer, Some(Reading::Failed));
}

// --- View ------------------------------------------------------------------

struct Screen {
    reading: Reading,
    drawn: bool,
}

fn harness(reading: Reading) -> Harness<'static, Screen> {
    Harness::builder()
        .with_size(egui::vec2(900., 600.))
        .build_ui_state(
            |ui, screen: &mut Screen| {
                screen.drawn = diagnostics::view::show(ui, &screen.reading);
            },
            Screen {
                reading,
                drawn: false,
            },
        )
}

fn absent(harness: &Harness<'static, Screen>, label: &str) {
    assert!(harness.query(By::new().label(label)).is_none(), "{label}");
}

#[test]
fn default_card_shows_the_levels_and_how_to_change_them() {
    let harness = harness(Reading::Loaded(levels(Kind::Default)));
    assert!(harness.state().drawn);
    harness.get_by_label(TITLE);
    harness.get_by_label(SOURCE_NOTE);
    harness.get_by_label("Run log level (console): INFO, default");
    harness.get_by_label("Run log level (files): DEBUG, default");
    harness.get_by_label("API server: INFO, fixed");
    harness.get_by_label(CHANGE_NOTE);
}

#[test]
fn configured_card_says_so() {
    let harness = harness(Reading::Loaded(levels(Kind::Configured)));
    harness.get_by_label("Run log level (console): WARNING, set in the configuration");
}

#[test]
fn unrecognized_card_shows_the_fix() {
    let harness = harness(Reading::Loaded(levels(Kind::Unrecognized)));
    harness.get_by_label(&format!("Run log level (console): {INVALID_NOTE}"));
    harness.get_by_label("Run log level (files): DEBUG, default");
}

#[test]
fn hidden_and_loading_draw_nothing() {
    for reading in [Reading::Hidden, Reading::Loading] {
        let harness = harness(reading);
        assert!(!harness.state().drawn);
        absent(&harness, TITLE);
        absent(&harness, CHANGE_NOTE);
    }
}

#[test]
fn a_failed_read_shows_a_short_note_and_no_levels() {
    let harness = harness(Reading::Failed);
    assert!(harness.state().drawn);
    harness.get_by_label(TITLE);
    harness.get_by_label(FAILED_NOTE);
    absent(&harness, SOURCE_NOTE);
}

#[test]
fn the_card_has_no_control_and_shows_no_path() {
    let harness = harness(Reading::Loaded(levels(Kind::Configured)));
    for label in ["Save", "Edit", "Apply", "Change", "Open"] {
        absent(&harness, label);
    }
    for text in texts(Kind::Configured) {
        assert!(!text.contains('\\') && !text.contains('/'), "{text}");
    }
}

// --- Shell wiring ------------------------------------------------------------

fn clock() -> Clock {
    Clock {
        elapsed: std::time::Duration::ZERO,
        utc: "2026-12-06T01:00:00Z".parse().unwrap(),
    }
}

fn unlocked() -> Controller {
    let mut controller = Controller::default();
    controller.drafts.token.push_str(TOKEN);
    controller.dispatch(Intent::Unlock, &clock());
    controller
}

#[test]
fn the_probe_is_wanted_once_per_unlock_and_only_on_settings() {
    let mut controller = Controller::default();
    controller.model.page = Page::Settings;
    assert!(controller.diagnostics_probe_wanted().is_none());

    let mut controller = unlocked();
    assert!(controller.diagnostics_probe_wanted().is_none());
    controller.dispatch(Intent::Navigate(Page::Settings), &clock());
    assert!(controller.diagnostics_probe_wanted().is_some());
    assert!(controller.diagnostics_probe_wanted().is_none());
    controller.dispatch(Intent::Navigate(Page::Runs), &clock());
    controller.dispatch(Intent::Navigate(Page::Settings), &clock());
    assert!(controller.diagnostics_probe_wanted().is_none());
}

#[test]
fn an_answer_survives_navigation_but_not_a_lock() {
    let mut controller = unlocked();
    controller.dispatch(Intent::Navigate(Page::Settings), &clock());
    let (asked, _) = controller.diagnostics_probe_wanted().unwrap();
    // Every navigation raises the controller session.
    controller.dispatch(Intent::Navigate(Page::Runs), &clock());
    assert_ne!(controller.session(), asked);
    controller.diagnostics_probe_done(asked, Reading::Hidden);
    assert_eq!(controller.model.diagnostics, Reading::Hidden);

    controller.dispatch(Intent::Lock, &clock());
    assert_eq!(controller.model.diagnostics, Reading::Loading);
    controller.diagnostics_probe_done(asked, Reading::Failed);
    assert_eq!(controller.model.diagnostics, Reading::Loading);

    controller.drafts.token.push_str(TOKEN);
    controller.dispatch(Intent::Unlock, &clock());
    controller.dispatch(Intent::Navigate(Page::Settings), &clock());
    let (again, _) = controller.diagnostics_probe_wanted().unwrap();
    controller.diagnostics_probe_done(asked, Reading::Failed);
    assert_eq!(controller.model.diagnostics, Reading::Loading);
    controller.diagnostics_probe_done(again, Reading::Failed);
    assert_eq!(controller.model.diagnostics, Reading::Failed);
}

#[tokio::test]
async fn settings_shows_the_card_from_the_fixture_route() {
    for (kind, shown) in [(Kind::Configured, true), (Kind::Hidden, false)] {
        let url = fixture::serve_test(Scenario::Diagnostics(kind), clock().utc).await;
        let api = Api::new(&url).unwrap();
        let mut controller = unlocked();
        controller.dispatch(Intent::Navigate(Page::Settings), &clock());
        let poll = controller.advance(&clock(), true).unwrap();
        let result = transport::request(&api, &poll).await;
        controller.complete(
            Completion {
                session: poll.session,
                generation: poll.generation,
                day: poll.day,
                result,
            },
            &clock(),
        );
        let (session, token) = controller.diagnostics_probe_wanted().unwrap();
        controller.diagnostics_probe_done(session, read(&api, token.as_str()).await);

        let harness = Harness::builder()
            .with_size(egui::vec2(1250., 2300.))
            .build_state(
                |ctx, controller: &mut Controller| {
                    shell::render(ctx, &controller.model, &mut controller.drafts, None);
                },
                controller,
            );
        harness.get_by_label("Edit settings");
        assert_eq!(harness.query_by_label(TITLE).is_some(), shown, "{kind:?}");
    }
}
