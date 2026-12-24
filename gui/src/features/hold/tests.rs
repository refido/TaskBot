//! Rekap hold surfaces: the selectable skip-reason label and the needing-action status.
//! Every value is synthetic.
use crate::{
    controller::{Clock, Controller, Intent},
    hold::label::{self as hold_label, HoldLabel},
    hold::status::{Hold, HoldStatus, OperatorHolds, Reading, reading, wants_reading},
    model::{Drafts, Model, Page},
    read::{self, Data},
    shell,
    storage::PreferenceFile,
    wire,
};
use chrono::Utc;
use egui_kittest::{Harness, kittest::Queryable};
use std::time::Duration;
use uuid::Uuid;

fn show(model: Model) -> Harness<'static, Model> {
    let mut drafts = Drafts {
        origin: "http://127.0.0.1:9100".into(),
        ..Default::default()
    };
    Harness::builder()
        .with_size(eframe::egui::vec2(1100.0, 760.0))
        .build_state(
            move |ctx, model| {
                let _ = shell::render(ctx, model, &mut drafts, None);
            },
            model,
        )
}

fn batch_model(label: HoldLabel) -> Model {
    let id = Uuid::from_u128(7);
    let mut model = Model {
        unlocked: true,
        page: Page::Batches,
        holds_enabled: true,
        hold_label: label,
        ..Default::default()
    };
    model.browse.batch = Some(id);
    model.read = Some(Data::Batch(read::BatchDetail {
        batch: read::Batch {
            id,
            operator: "operator_01".into(),
            status: "Open",
            total: 2,
            pending: 0,
            done: 0,
            in_run: 0,
            skipped: 2,
            reasons: vec![("Held for Rekap check", 1), ("Already queued", 1)],
        },
        items: vec![
            read::BatchItem {
                position: 1,
                customer: None,
                state: "Skipped",
                reason: Some("Held for Rekap check"),
            },
            read::BatchItem {
                position: 2,
                customer: None,
                state: "Skipped",
                reason: Some("Already queued"),
            },
        ],
        numbers: None,
    }));
    model
}

#[test]
fn default_label_names_the_hold_reason() {
    let harness = show(batch_model(HoldLabel::default()));
    assert!(harness.query_by_label("Held for Rekap check").is_some());
    assert!(harness.query_by_label("Held for Rekap check · 1").is_some());
    harness.get_by_label("Already queued");
}

#[test]
fn chosen_suggestion_and_own_text_replace_the_label_everywhere() {
    for text in ["Ditahan: menunggu cek Rekap", "Tunggu cek manual"] {
        let harness = show(batch_model(HoldLabel::parse(text).unwrap()));
        assert!(harness.query_by_label(text).is_some(), "{text}");
        assert!(harness.query_by_label(&format!("{text} · 1")).is_some());
        assert!(harness.query_by_label("Held for Rekap check").is_none());
        harness.get_by_label("Already queued");
    }
}

#[test]
fn the_reason_filter_shows_the_chosen_label_when_it_is_selected() {
    let text = "Tunggu cek manual";
    let mut model = batch_model(HoldLabel::parse(text).unwrap());
    model.browse.item_reason = "rekap_hold";
    model.holds_enabled = true;
    let harness = show(model);
    assert_eq!(
        harness.get_by_label("Skip reason").value().as_deref(),
        Some(text)
    );
}

#[test]
fn every_reason_filter_choice_uses_the_chosen_label() {
    let label = HoldLabel::parse("Tunggu cek manual").unwrap();
    let rows: Vec<_> = read::SKIP_REASONS
        .iter()
        .map(|(key, name)| (*key, label.apply(name)))
        .collect();
    assert!(rows.contains(&("rekap_hold", "Tunggu cek manual")));
    assert_eq!(rows.len(), read::SKIP_REASONS.len());
}

#[test]
fn the_hold_reason_is_listed_with_the_default_label() {
    assert_eq!(
        read::label(read::SKIP_REASONS, "rekap_hold"),
        hold_label::DEFAULT
    );
}

#[test]
fn settings_offer_the_label_and_a_chosen_label_is_dispatched() {
    let mut controller = Controller::default();
    controller.model.unlocked = true;
    controller.model.page = Page::Settings;
    controller.model.holds_enabled = true;
    controller.drafts.hold_label = "  Tunggu cek manual  ".into();
    let clock = Clock {
        elapsed: Duration::ZERO,
        utc: Utc::now(),
    };
    let mut harness = Harness::builder()
        .with_size(eframe::egui::vec2(1100.0, 760.0))
        .build_state(
            |ctx, controller: &mut Controller| {
                for intent in shell::render(ctx, &controller.model, &mut controller.drafts, None) {
                    if matches!(intent, Intent::HoldLabel(_)) {
                        controller.dispatch(intent, &clock);
                    }
                }
            },
            controller,
        );
    harness.get_by_label("Rekap hold label");
    harness.get_by_label("Suggested label");
    harness.get_by_label("Your own label");
    assert!(harness.state().model.hold_label.is_default());
    harness.get_by_label("Use own label").click();
    harness.run();
    assert_eq!(
        harness.state().model.hold_label.as_str(),
        "Tunggu cek manual"
    );
}

#[test]
fn an_invalid_own_label_is_refused_with_a_reason() {
    let mut controller = Controller::default();
    controller.model.unlocked = true;
    controller.model.page = Page::Settings;
    controller.model.holds_enabled = true;
    controller.drafts.hold_label = "<b>x</b>".into();
    let clock = Clock {
        elapsed: Duration::ZERO,
        utc: Utc::now(),
    };
    let mut harness = Harness::builder()
        .with_size(eframe::egui::vec2(1100.0, 760.0))
        .build_state(
            |ctx, controller: &mut Controller| {
                for intent in shell::render(ctx, &controller.model, &mut controller.drafts, None) {
                    controller.dispatch(intent, &clock);
                }
            },
            controller,
        );
    harness.run();
    harness.get_by_label("Use own label").click();
    harness.run();
    assert!(harness.state().model.hold_label.is_default());
    harness.get_by_label(hold_label::Problem::NotPlainText.label());
}

#[test]
fn the_label_is_stored_beside_the_preferences_and_only_when_chosen() {
    let folder = std::env::temp_dir().join(format!("taskbot-hold-label-{}", Uuid::new_v4()));
    let file = PreferenceFile::at(folder.join("preferences.json"));
    assert!(file.load_hold_label().is_default());
    file.save_hold_label(&HoldLabel::default()).unwrap();
    assert!(!folder.join("hold-label.json").exists());
    let own = HoldLabel::parse("Tunggu cek manual").unwrap();
    file.save_hold_label(&own).unwrap();
    assert_eq!(file.load_hold_label(), own);
    assert!(!folder.join("preferences.json").exists());
    std::fs::write(folder.join("hold-label.json"), br#"{"hold_label": "<x>"}"#).unwrap();
    assert!(file.load_hold_label().is_default());
    std::fs::write(folder.join("hold-label.json"), b"not json").unwrap();
    assert!(file.load_hold_label().is_default());
    file.save_hold_label(&HoldLabel::default()).unwrap();
    assert!(!folder.join("hold-label.json").exists());
    std::fs::remove_dir_all(folder).unwrap();
}

fn status(overdue: bool) -> HoldStatus {
    HoldStatus {
        operators: vec![OperatorHolds {
            operator: "operator_01".into(),
            open: 2,
            overdue: u64::from(overdue),
            oldest_seconds: Some(97_000),
            holds: vec![Hold {
                run_id: Uuid::from_u128(5),
                held_at: Utc::now(),
                customer: "999900****0001".into(),
                overdue,
            }],
        }],
    }
}

#[test]
fn dashboard_and_runs_show_needing_action_holds() {
    for page in [Page::Dashboard, Page::Runs] {
        let model = Model {
            unlocked: true,
            page,
            holds: Some(status(true)),
            ..Default::default()
        };
        let harness = show(model);
        harness.get_by_label("Rekap holds");
        harness.get_by_label("Needs action: 1 hold from an earlier day");
        harness.get_by_label("999900****0001");
        harness.get_by_label(&Uuid::from_u128(5).to_string());
    }
}

#[test]
fn no_status_without_holds_and_a_calm_one_when_none_is_overdue() {
    for holds in [None, Some(HoldStatus { operators: vec![] })] {
        let harness = show(Model {
            unlocked: true,
            page: Page::Dashboard,
            holds,
            ..Default::default()
        });
        assert!(harness.query_by_label("Rekap holds").is_none());
    }
    let harness = show(Model {
        unlocked: true,
        page: Page::Dashboard,
        holds: Some(status(false)),
        ..Default::default()
    });
    harness.get_by_label("Rekap holds");
    assert!(harness.query_by_label_contains("Needs action").is_none());
    harness.get_by_label("2 open, none from an earlier day");
}

#[test]
fn the_wire_decodes_the_api_view() {
    let json = r#"{"enabled": true, "checked_at": "2026-12-06T20:00:00+07:00",
        "operators": [{"operator_id": "operator_01", "open_count": 1, "overdue_count": 1,
          "oldest_age_seconds": 100000,
          "holds": [{"run_id": "00000000-0000-0000-0000-000000000001",
            "held_at": "2026-12-05T10:00:00+07:00", "customer_number": "999900****0001",
            "age_seconds": 100000, "overdue": true}]}]}"#;
    let value: wire::RekapHolds = serde_json::from_str(json).unwrap();
    let status = crate::hold::status::from_wire(value).unwrap();
    assert_eq!((status.open(), status.overdue()), (1, 1));
    let off = r#"{"enabled": false, "checked_at": "2026-12-06T20:00:00+07:00", "operators": []}"#;
    assert!(crate::hold::status::from_wire(serde_json::from_str(off).unwrap()).is_none());
}

fn controller_at(session_bumps: u64) -> Controller {
    let clock = Clock {
        elapsed: Duration::ZERO,
        utc: Utc::now(),
    };
    let mut controller = Controller::default();
    controller.model.unlocked = true;
    for _ in 0..session_bumps {
        controller.dispatch(Intent::Lock, &clock);
    }
    controller
}

#[test]
fn a_reply_from_an_earlier_session_is_dropped() {
    let mut controller = controller_at(2);
    let current = controller.session();
    assert!(current >= 2);
    controller.set_holds(current - 1, Reading::On(status(true)));
    assert!(controller.model.holds.is_none() && !controller.model.holds_enabled);
    controller.set_holds(current, Reading::On(status(true)));
    assert!(controller.model.holds.is_some() && controller.model.holds_enabled);
    // A stale "off" does not switch a live session off either.
    controller.set_holds(current - 1, Reading::Off);
    assert!(controller.model.holds.is_some() && controller.model.holds_enabled);
    controller.set_holds(current, Reading::Off);
    assert!(controller.model.holds.is_none() && !controller.model.holds_enabled);
}

#[test]
fn lock_clears_the_holds_and_the_switch_state() {
    let clock = Clock {
        elapsed: Duration::ZERO,
        utc: Utc::now(),
    };
    let mut controller = controller_at(0);
    controller.set_holds(controller.session(), Reading::On(status(true)));
    assert!(controller.model.holds.is_some() && controller.model.holds_enabled);
    controller.dispatch(Intent::Lock, &clock);
    assert!(controller.model.holds.is_none());
    assert!(!controller.model.holds_enabled);
}

#[test]
fn the_gui_asks_once_per_session_and_never_after_off() {
    let dashboard = read::Query::Dashboard;
    let settings = read::Query::Settings;
    let runs = read::Query::Runs {
        status: "",
        operator: String::new(),
        offset: 0,
    };
    // Unknown: ask, on any page, so Settings knows too.
    for query in [&dashboard, &settings, &runs] {
        assert!(wants_reading(None, 3, query));
    }
    // Off for this session: never again, on any page.
    for query in [&dashboard, &settings, &runs] {
        assert!(!wants_reading(Some((3, false)), 3, query));
    }
    // On: with the Dashboard and Runs polls only.
    assert!(wants_reading(Some((3, true)), 3, &dashboard));
    assert!(wants_reading(Some((3, true)), 3, &runs));
    assert!(!wants_reading(Some((3, true)), 3, &settings));
    // A new session starts unknown, whatever the last one said.
    assert!(wants_reading(Some((3, false)), 4, &dashboard));
    assert!(wants_reading(Some((3, true)), 4, &settings));
}

#[test]
fn the_route_answer_decides_and_a_transient_failure_learns_nothing() {
    use crate::client::Error;
    let wire = |enabled| wire::RekapHolds {
        enabled,
        checked_at: Utc::now(),
        operators: vec![],
    };
    assert!(matches!(reading(Ok(wire(true))), Some(Reading::On(_))));
    assert!(matches!(reading(Ok(wire(false))), Some(Reading::Off)));
    let missing = Error::Http {
        status: reqwest::StatusCode::NOT_FOUND,
        body: wire::ErrorBody {
            code: "not_found".into(),
            message: String::new(),
            items: vec![],
            retry_after: None,
        },
    };
    assert!(matches!(reading(Err(missing)), Some(Reading::Off)));
    let failing = Error::Http {
        status: reqwest::StatusCode::INTERNAL_SERVER_ERROR,
        body: wire::ErrorBody {
            code: "x".into(),
            message: String::new(),
            items: vec![],
            retry_after: None,
        },
    };
    for error in [
        Error::Unreachable,
        Error::TimedOut,
        Error::Protocol,
        failing,
    ] {
        assert!(reading(Err(error)).is_none());
    }
}

#[test]
fn with_settlement_off_the_gui_shows_nothing_new() {
    // Settings: no label card.
    let settings = show(Model {
        unlocked: true,
        page: Page::Settings,
        ..Default::default()
    });
    assert!(settings.query_by_label("Rekap hold label").is_none());
    // Dashboard and Runs: no card, even if a status were somehow present.
    for page in [Page::Dashboard, Page::Runs] {
        let harness = show(Model {
            unlocked: true,
            page,
            ..Default::default()
        });
        assert!(harness.query_by_label("Rekap holds").is_none());
    }
    // Batch detail: the reason filter does not list the hold reason.
    let on = {
        let mut harness = show(batch_model(HoldLabel::default()));
        harness.get_by_label("Skip reason").click();
        harness.run();
        harness.query_all_by_label("Held for Rekap check").count()
    };
    let off = {
        let mut model = batch_model(HoldLabel::default());
        model.holds_enabled = false;
        let mut harness = show(model);
        harness.get_by_label("Skip reason").click();
        harness.run();
        harness.query_all_by_label("Held for Rekap check").count()
    };
    assert_eq!(on, off + 1);
}

#[tokio::test]
async fn the_holds_read_is_cancelled_by_a_session_change() {
    let api = crate::client::Api::new(
        &crate::fixture::serve_test(crate::fixture::Scenario::ReadOnly, Utc::now()).await,
    )
    .unwrap();
    let token = crate::fixture::TOKEN;
    let (sender, mut receiver) = tokio::sync::watch::channel(1_u64);
    // The fixture has no such route, so an undisturbed read learns "off".
    assert!(matches!(
        crate::transport::read_holds(&api, token, &mut receiver).await,
        Some(Reading::Off)
    ));
    // A session change before the read ends it without an answer.
    sender.send(2).unwrap();
    assert!(
        crate::transport::read_holds(&api, token, &mut receiver)
            .await
            .is_none()
    );
}
