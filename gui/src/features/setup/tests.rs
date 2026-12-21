//! Tests for the first-run setup checklist (parity package P7, G14).
use std::sync::{Arc, Mutex};

use axum::{
    Json, Router,
    extract::{Request, State},
    http::HeaderMap,
    routing::any,
};
use chrono::Utc;
use eframe::egui;
use egui_kittest::{
    Harness,
    kittest::{By, Queryable},
};
use serde_json::{Value, json};
use zeroize::Zeroizing;

use crate::{
    client::Api,
    controller::{Intent, write_policy::BatchSubmission, write_policy::SettingsBaseline},
    fixture::{self, Scenario},
    model::Page,
    setup::{self, Checklist, Facts, Status, Step, checklist, shop_url_set},
    wire::{Credentials, OperatorCreate, SettingsPatch},
};

/// The address migration `004-taskbot-app.sql` inserts.
const PLACEHOLDER_SHOP: &str = "https://your-app.example";

fn now() -> chrono::DateTime<Utc> {
    "2026-12-05T01:11:02Z".parse().unwrap()
}

fn statuses(list: &Checklist) -> Vec<(Step, Status)> {
    list.items
        .iter()
        .map(|item| (item.step, item.status))
        .collect()
}

fn configured() -> Facts {
    Facts {
        shop_url_set: true,
        settings_version: 2,
        database_queue: false,
        active_operators: 2,
        inactive_operators: 0,
        active_without_credentials: 0,
        any_batch: true,
    }
}

// --- Pure checklist rules -------------------------------------------------

#[test]
fn placeholder_and_unusable_shop_addresses_do_not_count_as_set() {
    for raw in [
        "",
        "not a url",
        PLACEHOLDER_SHOP,
        "https://your-app.example/",
        "https://shop.example/path",
        "https://EXAMPLE",
        "https://user:secret@your-app.example",
        "ftp://shop.test",
        "file:///C:/shop",
    ] {
        assert!(
            !shop_url_set(raw),
            "{raw:?} must not count as a shop address"
        );
    }
    for raw in [
        "http://127.0.0.1:9100",
        "https://shop.test/",
        "https://example.org",
    ] {
        assert!(shop_url_set(raw), "{raw:?} is a real address");
    }
}

#[test]
fn empty_deployment_has_every_step_to_do_and_starts_with_settings() {
    let list = checklist(&Facts::default());
    assert_eq!(
        statuses(&list),
        vec![
            (Step::Settings, Status::Todo),
            (Step::Operators, Status::Todo),
            (Step::Credentials, Status::Todo),
            (Step::Batches, Status::Todo),
        ]
    );
    assert_eq!(list.done(), 0);
    assert!(!list.ready());
    assert_eq!(list.next(), Some(Step::Settings));
    assert_eq!(
        list.items[2].detail,
        "Add an operator first, then save its login."
    );
}

#[test]
fn an_operator_without_a_login_keeps_the_credentials_step_open() {
    let facts = Facts {
        active_operators: 1,
        active_without_credentials: 1,
        any_batch: false,
        ..configured()
    };
    let list = checklist(&facts);
    assert_eq!(
        statuses(&list),
        vec![
            (Step::Settings, Status::Done),
            (Step::Operators, Status::Done),
            (Step::Credentials, Status::Todo),
            (Step::Batches, Status::Todo),
        ]
    );
    assert_eq!(list.next(), Some(Step::Credentials));
    assert_eq!(
        list.items[2].detail,
        "1 of 1 active operators has no saved login."
    );
    assert!(!list.ready());
}

#[test]
fn credentials_step_counts_every_active_operator() {
    let facts = Facts {
        active_operators: 3,
        active_without_credentials: 2,
        ..configured()
    };
    let list = checklist(&facts);
    assert_eq!(list.items[2].status, Status::Todo);
    assert_eq!(
        list.items[2].detail,
        "2 of 3 active operators have no saved login."
    );
}

#[test]
fn inactive_operators_do_not_complete_the_operator_steps() {
    let facts = Facts {
        active_operators: 0,
        inactive_operators: 2,
        active_without_credentials: 0,
        ..configured()
    };
    let list = checklist(&facts);
    assert_eq!(list.items[1].status, Status::Todo);
    assert_eq!(
        list.items[1].detail,
        "2 operators exist but none is active. Activate one or add one."
    );
    assert_eq!(list.items[2].status, Status::Todo);
    assert_eq!(list.next(), Some(Step::Operators));
}

#[test]
fn placeholder_shop_address_keeps_settings_open() {
    let facts = Facts {
        shop_url_set: false,
        ..configured()
    };
    let list = checklist(&facts);
    assert_eq!(list.items[0].status, Status::Todo);
    assert_eq!(list.next(), Some(Step::Settings));
    assert!(!list.ready());
}

#[test]
fn complete_deployment_is_ready() {
    let list = checklist(&configured());
    assert!(list.items.iter().all(|item| item.status == Status::Done));
    assert_eq!(list.done(), 4);
    assert!(list.ready());
    assert_eq!(list.next(), None);
    assert_eq!(
        list.items[0].detail,
        "Shop address is set (settings version 2)."
    );
}

#[test]
fn batch_is_optional_when_the_database_queue_selects_customers() {
    let facts = Facts {
        database_queue: true,
        any_batch: false,
        ..configured()
    };
    let list = checklist(&facts);
    assert_eq!(list.items[3].status, Status::Optional);
    assert!(list.ready());
    assert_eq!(list.next(), None);
    assert_eq!(list.done(), 3);
    let without_queue = checklist(&Facts {
        database_queue: false,
        ..facts
    });
    assert_eq!(without_queue.items[3].status, Status::Todo);
    assert!(!without_queue.ready());
}

#[test]
fn each_step_opens_an_existing_screen() {
    assert!(Step::Settings.page() == Page::Settings);
    assert!(Step::Operators.page() == Page::Operators);
    assert!(Step::Credentials.page() == Page::Operators);
    assert!(Step::Batches.page() == Page::Batches);
}

// --- Transport over the fixture API ----------------------------------------

async fn fixture_api(scenario: Scenario) -> Api {
    Api::new(&fixture::serve_test(scenario, now()).await).unwrap()
}

#[tokio::test]
async fn empty_fixture_reads_as_a_fresh_deployment() {
    let api = fixture_api(Scenario::Empty).await;
    let facts = setup::transport::read(&api, fixture::TOKEN).await.unwrap();
    assert_eq!(
        facts,
        Facts {
            shop_url_set: true,
            settings_version: facts.settings_version,
            database_queue: false,
            active_operators: 0,
            inactive_operators: 0,
            active_without_credentials: 0,
            any_batch: false,
        }
    );
    // Put the migration placeholder back, as on a new database.
    let (_, etag) = api.settings(fixture::TOKEN).await.ok().unwrap();
    let patch = SettingsPatch {
        url_application: Some(PLACEHOLDER_SHOP.into()),
        ..Default::default()
    };
    api.patch_settings(fixture::TOKEN, &SettingsBaseline::capture(etag), &patch)
        .await
        .ok()
        .unwrap();
    let facts = setup::transport::read(&api, fixture::TOKEN).await.unwrap();
    let list = checklist(&facts);
    assert!(list.items.iter().all(|item| item.status == Status::Todo));
}

#[tokio::test]
async fn fixture_walks_from_partly_configured_to_complete() {
    let api = fixture_api(Scenario::Empty).await;
    let operator = OperatorCreate {
        operator_id: "setup_op".into(),
        display_name: "Setup Operator".into(),
        legacy_table: Some("OPERATOR_1".into()),
        active: Some(true),
        email: None,
        pin: None,
    };
    api.create_operator(fixture::TOKEN, &operator)
        .await
        .ok()
        .unwrap();
    let partly = checklist(&setup::transport::read(&api, fixture::TOKEN).await.unwrap());
    assert_eq!(
        statuses(&partly),
        vec![
            (Step::Settings, Status::Done),
            (Step::Operators, Status::Done),
            (Step::Credentials, Status::Todo),
            (Step::Batches, Status::Todo),
        ]
    );

    let login = Credentials {
        email: "setup@fixture.invalid".into(),
        pin: "000000".into(),
    };
    api.put_credentials(fixture::TOKEN, "setup_op", &login)
        .await
        .ok()
        .unwrap();
    let with_login = checklist(&setup::transport::read(&api, fixture::TOKEN).await.unwrap());
    assert_eq!(with_login.items[2].status, Status::Done);
    assert_eq!(with_login.next(), Some(Step::Batches));

    let batch = BatchSubmission::confirm("setup_op".into(), Zeroizing::new(format!("{:016}", 1)));
    api.create_batch(fixture::TOKEN, &batch).await.ok().unwrap();
    let complete = checklist(&setup::transport::read(&api, fixture::TOKEN).await.unwrap());
    assert!(complete.ready());
    assert_eq!(complete.done(), 4);
}

#[tokio::test]
async fn populated_fixture_ignores_the_inactive_operator_without_a_login() {
    let api = fixture_api(Scenario::Populated).await;
    let facts = setup::transport::read(&api, fixture::TOKEN).await.unwrap();
    assert_eq!(facts.active_operators, 7);
    assert_eq!(facts.inactive_operators, 1);
    assert_eq!(facts.active_without_credentials, 0);
    assert!(facts.any_batch);
    assert!(checklist(&facts).ready());
    // The facts keep counts only, never the shop address.
    assert!(!format!("{facts:?}").contains("127.0.0.1"));
}

#[tokio::test]
async fn database_outage_is_reported_as_a_problem() {
    let api = fixture_api(Scenario::DbDown).await;
    assert!(setup::transport::read(&api, fixture::TOKEN).await.is_err());
}

type Seen = Arc<Mutex<Vec<(String, String, bool)>>>;

async fn recorder(
    State(seen): State<Seen>,
    headers: HeaderMap,
    request: Request,
) -> ([(&'static str, &'static str); 1], Json<Value>) {
    let bearer = headers
        .get("authorization")
        .and_then(|value| value.to_str().ok())
        == Some(&format!("Bearer {}", fixture::TOKEN));
    let path = request.uri().path().to_owned();
    seen.lock().unwrap().push((
        request.method().to_string(),
        request.uri().to_string(),
        bearer,
    ));
    let stamp = "2026-12-05T01:11:02Z";
    let body = match path.as_str() {
        "/v1/settings" => json!({
            "url_application": "https://shop.test",
            "headless": true,
            "mask_nik": true,
            "max_concurrent_accounts": null,
            "customer_update_min_interval_seconds": 1.0,
            "customer_update_jitter_seconds": 0.25,
            "max_batch_size": 50000,
            "batch_retention_days": 90,
            "max_attempts": 3,
            "database_queue_enabled": false,
            "version": 3,
            "updated_at": stamp,
        }),
        "/v1/operators" => json!([{
            "operator_id": "op_a",
            "display_name": "A",
            "legacy_table": "OPERATOR_1",
            "active": true,
            "has_credentials": false,
            "credentials_updated_at": null,
            "created_at": stamp,
            "updated_at": stamp,
        }]),
        _ => json!([]),
    };
    ([("etag", "\"3\"")], Json(body))
}

#[tokio::test]
async fn reads_only_the_three_existing_routes_with_the_bearer_token() {
    let seen: Seen = Arc::default();
    let app = Router::new()
        .fallback(any(recorder))
        .with_state(Arc::clone(&seen));
    let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
    let port = listener.local_addr().unwrap().port();
    tokio::spawn(async move { axum::serve(listener, app).await.unwrap() });
    let api = Api::new(&format!("http://127.0.0.1:{port}")).unwrap();

    let facts = setup::transport::read(&api, fixture::TOKEN).await.unwrap();
    let mut seen = seen.lock().unwrap().clone();
    seen.sort();
    assert_eq!(
        seen,
        vec![
            ("GET".into(), "/v1/batches?limit=1".into(), true),
            ("GET".into(), "/v1/operators".into(), true),
            ("GET".into(), "/v1/settings".into(), true),
        ]
    );
    assert_eq!(facts.active_without_credentials, 1);
    assert_eq!(facts.settings_version, 3);
}

// --- View -----------------------------------------------------------------

struct Screen {
    facts: Option<Facts>,
    failed: bool,
    opened: Vec<Page>,
}

fn harness(facts: Option<Facts>) -> Harness<'static, Screen> {
    harness_after(facts, false)
}

/// `failed` is what the shell passes as `model.problem.is_some()`.
fn harness_after(facts: Option<Facts>, failed: bool) -> Harness<'static, Screen> {
    Harness::builder()
        .with_size(egui::vec2(900., 1200.))
        .build_ui_state(
            |ui, screen: &mut Screen| {
                let mut intents = Vec::new();
                setup::view::show(ui, screen.facts.as_ref(), screen.failed, &mut intents);
                for intent in intents {
                    if let Intent::Navigate(page) = intent {
                        screen.opened.push(page);
                    }
                }
            },
            Screen {
                facts,
                failed,
                opened: Vec::new(),
            },
        )
}

#[test]
fn view_waits_for_the_first_read() {
    let harness = harness(None);
    harness.get_by_label("Reading setup status…");
    assert!(harness.query(By::new().label("Open Settings")).is_none());
}

#[test]
fn view_reports_a_failed_first_read_instead_of_waiting() {
    let harness = harness_after(None, true);
    harness.get_by_label("No data available");
    assert!(
        harness
            .query(By::new().label("Reading setup status…"))
            .is_none()
    );
    assert!(harness.query(By::new().label("Open Settings")).is_none());
}

#[test]
fn view_keeps_the_last_checklist_after_a_later_failure() {
    // Like the other read pages: the shell marks it stale, no step changes.
    let harness = harness_after(Some(configured()), true);
    harness.get_by_label("4 of 4 steps done.");
    assert!(
        harness
            .query(By::new().label("No data available"))
            .is_none()
    );
}

#[test]
fn view_lists_every_step_and_opens_its_existing_screen() {
    let mut harness = harness(Some(Facts::default()));
    harness.get_by_label("0 of 4 steps done.");
    harness.get_by_label("Next: Set the shop address and run settings");
    for (button, page) in [
        ("Open Settings", Page::Settings),
        ("Open Operators", Page::Operators),
        ("Set operator logins", Page::Operators),
        ("Open Batches", Page::Batches),
    ] {
        harness.state_mut().opened.clear();
        harness.get_by_label(button).click();
        harness.run();
        assert!(
            harness.state().opened == vec![page],
            "{button} opened the wrong screen"
        );
    }
    harness.get_by_label_contains("scripts/import_env_settings.py");
}

#[test]
fn view_shows_partial_progress_and_completion() {
    let partly = Facts {
        active_operators: 1,
        active_without_credentials: 1,
        any_batch: false,
        ..configured()
    };
    let harness_partly = harness(Some(partly));
    harness_partly.get_by_label("2 of 4 steps done.");
    harness_partly.get_by_label("Next: Save each active operator's login");
    harness_partly.get_by_label("1 of 1 active operators has no saved login.");

    let mut done = harness(Some(configured()));
    done.get_by_label("4 of 4 steps done.");
    done.get_by_label("Setup is complete. Start runs from the Runs screen.");
    done.get_by_label("Open Runs").click();
    done.run();
    assert!(done.state().opened == vec![Page::Runs]);
}

#[tokio::test]
async fn registered_setup_page_polls_existing_routes_and_navigates() {
    use crate::controller::{Clock, Completion, Controller};
    use std::time::Duration;
    let clock = Clock {
        elapsed: Duration::ZERO,
        utc: now(),
    };
    let api = fixture_api(Scenario::Empty).await;
    let mut controller = Controller::default();
    controller.drafts.token.push_str(fixture::TOKEN);
    controller.dispatch(Intent::Unlock, &clock);
    controller.dispatch(Intent::Navigate(Page::Setup), &clock);
    let poll = controller.advance(&clock, true).unwrap();
    assert!(poll.query == crate::read::Query::Setup);
    let result = crate::transport::request(&api, &poll).await;
    controller.complete(
        Completion {
            session: poll.session,
            generation: poll.generation,
            day: poll.day,
            result,
        },
        &clock,
    );
    let Some(crate::read::Data::Setup(facts)) = &controller.model.read else {
        panic!("the Setup page did not store its facts");
    };
    assert_eq!(facts.active_operators, 0);
    let mut harness = Harness::builder()
        .with_size(egui::vec2(1250., 1600.))
        .build_state(
            move |ctx, controller: &mut Controller| {
                for intent in
                    crate::shell::render(ctx, &controller.model, &mut controller.drafts, None)
                {
                    controller.dispatch(intent, &clock);
                }
            },
            controller,
        );
    harness.get_by_label("1 of 4 steps done.");
    harness.get_by_label("Open Operators").click();
    harness.run();
    assert!(harness.state().model.page == Page::Operators);
}
