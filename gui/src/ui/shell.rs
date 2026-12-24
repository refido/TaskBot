use eframe::egui::{self, Ui};

use crate::{
    controller::Intent,
    model::{Drafts, Model, Page, Problem, Theme, wib},
};

const SPACE: f32 = 8.0;
use crate::dashboard::dashboard;
use crate::{
    action::primary,
    status::{Tone, dot, sentence},
    theme::card,
};

/// The views of Queue preview: the queue, the customers held back for the owner, and DB2.
fn queue_tabs(ui: &mut Ui, drafts: &Drafts, intents: &mut Vec<Intent>) {
    let (review, db2) = (drafts.anomaly.active, drafts.db2.active);
    let mut actions = Vec::new();
    ui.horizontal_wrapped(|ui| {
        if crate::theme::option(ui, !review && !db2, "Queue list").clicked() {
            if review {
                intents.push(Intent::Anomaly(crate::anomaly::Action::Hide));
            } else if db2 {
                intents.push(Intent::Db2(crate::db2_preview::Action::Hide));
            }
        }
        if crate::theme::option(ui, review, "Owner review").clicked() && !review {
            intents.push(Intent::Anomaly(crate::anomaly::Action::Show));
        }
        crate::db2_preview::view::tab(ui, &drafts.db2, &mut actions);
    });
    crate::db2_preview::view::switch_note(ui, &drafts.db2);
    intents.extend(actions.into_iter().map(Intent::Db2));
}

pub fn render(
    context: &egui::Context,
    model: &Model,
    drafts: &mut Drafts,
    origin_error: Option<&str>,
) -> Vec<Intent> {
    context.set_theme(match model.theme {
        Theme::System => egui::ThemePreference::System,
        Theme::Light => egui::ThemePreference::Light,
        Theme::Dark => egui::ThemePreference::Dark,
    });
    let mut intents = Vec::new();
    egui::TopBottomPanel::top("header")
        .frame(
            egui::Frame::new()
                .fill(context.style().visuals.window_fill)
                .inner_margin(egui::Margin::symmetric(18, 9)),
        )
        .show(context, |ui| {
            ui.horizontal(|ui| {
                crate::navigation::toggle(ui);
                crate::brand::show(ui);
                crate::theme::title(ui, "TaskBot", 23.);
                ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
                    ui.spacing_mut().interact_size.y = 27.;
                    if ui
                        .add_enabled(model.unlocked, egui::Button::new("Lock"))
                        .clicked()
                    {
                        intents.push(Intent::Lock);
                    }
                    egui::ComboBox::from_label("Theme")
                        .selected_text(model.theme.label())
                        .show_ui(ui, |ui| {
                            for theme in Theme::ALL {
                                if ui
                                    .selectable_label(model.theme == theme, theme.label())
                                    .clicked()
                                {
                                    intents.push(Intent::Theme(theme));
                                }
                            }
                        });
                    crate::privacy::view::header(ui, &model.privacy, &mut intents);
                });
            });
        });
    crate::navigation::show(context, model, &mut intents);
    egui::CentralPanel::default()
        .frame(
            egui::Frame::new()
                .fill(context.style().visuals.panel_fill)
                .inner_margin(if context.content_rect().width() < 1000. {
                    12
                } else {
                    20
                }),
        )
        .show(context, |ui| {
            if !model.unlocked {
                ui.add_space((ui.available_height() - 360.).max(0.) / 3.);
                egui::ScrollArea::vertical().show(ui, |ui| {
                    centered(ui, 500.0, |ui| {
                        unlock(ui, model, drafts, origin_error, &mut intents)
                    })
                });
                return;
            }
            crate::doodle::paint(ui, model.page, model.backdrop);
            page_status(ui, model);
            match model.page {
                Page::QueuePreview => {
                    queue_tabs(ui, drafts, &mut intents);
                    if drafts.anomaly.active {
                        let mut actions = Vec::new();
                        egui::ScrollArea::vertical()
                            .id_salt("owner-review")
                            .show(ui, |ui| {
                                crate::anomaly::view::show(
                                    ui,
                                    &drafts.anomaly,
                                    &model.privacy,
                                    &mut actions,
                                );
                            });
                        intents.extend(actions.into_iter().map(Intent::Anomaly));
                    } else if drafts.db2.active {
                        let mut actions = Vec::new();
                        egui::ScrollArea::vertical()
                            .id_salt("db2-preview")
                            .show(ui, |ui| {
                                crate::db2_preview::view::show(
                                    ui,
                                    &mut drafts.db2,
                                    &model.privacy,
                                    chrono::Utc::now(),
                                    &mut actions,
                                );
                            });
                        intents.extend(actions.into_iter().map(Intent::Db2));
                    } else {
                        crate::customer::view::show(ui, model, drafts, &mut intents);
                    }
                }
                Page::DailyList => crate::customer::view::show(ui, model, drafts, &mut intents),
                Page::CustomerSearch => crate::search::view::show(ui, model, drafts, &mut intents),
                Page::Recovery => {
                    crate::recovery::view::show(ui, &model.recovery, &model.privacy, &mut intents);
                }
                Page::Deduplication => crate::dedupe::view::show(ui, model, &mut intents),
                Page::Setup => {
                    let facts = match &model.read {
                        Some(crate::read::Data::Setup(facts)) => Some(facts),
                        _ => None,
                    };
                    crate::setup::view::show(ui, facts, model.problem.is_some(), &mut intents);
                }
                Page::Dashboard => {
                    egui::ScrollArea::vertical()
                        .id_salt("dashboard")
                        .show(ui, |ui| dashboard(ui, model, &mut intents));
                }
                Page::Batches if model.browse.paste_open => {
                    egui::ScrollArea::vertical()
                        .id_salt("paste-intake")
                        .show(ui, |ui| {
                            if ui
                                .add_enabled(
                                    !model.editor.busy,
                                    egui::Button::new("Back to batches"),
                                )
                                .clicked()
                            {
                                intents.push(Intent::Browse(crate::controller::BrowseIntent::Back));
                            }
                            centered(ui, 620.0, |ui| {
                                ui.add_enabled_ui(
                                    !model.editor.busy && !model.editor.batch_ambiguous,
                                    |ui| {
                                        crate::batches::paste(
                                            ui,
                                            &model.paste,
                                            model.privacy.allows(),
                                            model.batch_limit,
                                            drafts,
                                            &mut intents,
                                        );
                                    },
                                );
                                crate::edit::view::intake(ui, model, &mut intents);
                            });
                        });
                }
                _ => {
                    egui::ScrollArea::vertical()
                        .id_salt(model.page.label())
                        .show(ui, |ui| {
                            browse(ui, model, drafts, &mut intents);
                        });
                }
            }
            crate::owner_action::view::show(ui, &mut drafts.owner_action, &mut intents);
        });
    intents
}

/// The pages that read one list or one record, and the forms that take their place.
fn browse(ui: &mut Ui, model: &Model, drafts: &mut Drafts, intents: &mut Vec<Intent>) {
    if crate::edit::view::show(ui, model, drafts, intents) {
        return;
    }
    match model.page {
        Page::Settings => crate::settings::show(ui, model, drafts, intents),
        Page::Operators => crate::operators::show(ui, model, intents),
        Page::ShopTools => {
            crate::theme::page_title(ui, "Shop tools", |_| {});
            let data = model.read.as_ref();
            crate::session_export::view::show(ui, &model.session_export, data, intents);
            crate::rekap_capture::view::show(ui, &mut drafts.rekap_capture, data, intents);
        }
        Page::Batches => crate::batches::show(ui, model, &mut drafts.batch_picks, intents),
        Page::Runs => crate::runs::view::show(ui, model, drafts, intents),
        Page::Help => crate::help::show(ui, model, intents),
        Page::Dashboard
        | Page::QueuePreview
        | Page::DailyList
        | Page::CustomerSearch
        | Page::Recovery
        | Page::Deduplication
        | Page::Setup => {
            unreachable!()
        }
    }
}

fn centered(ui: &mut Ui, width: f32, content: impl FnOnce(&mut Ui)) {
    let offset = ((ui.available_width() - width) * 0.5).max(0.0);
    ui.horizontal_top(|ui| {
        if offset > SPACE {
            ui.add_space(offset - SPACE);
        }
        ui.vertical(|ui| {
            ui.set_width(ui.available_width().min(width));
            card(ui, content);
        });
    });
}

fn unlock(
    ui: &mut Ui,
    model: &Model,
    drafts: &mut Drafts,
    origin_error: Option<&str>,
    intents: &mut Vec<Intent>,
) {
    crate::theme::title(ui, "Unlock TaskBot", 20.);
    crate::settings::connection(ui, model, drafts, intents);
    let id = ui.id().with("token");
    let field = crate::form::row(ui, "API bearer token", |ui, label| {
        let mut edit = egui::TextEdit::singleline(&mut *drafts.token)
            .id(id)
            .password(true)
            .desired_width(f32::INFINITY)
            .show(ui);
        // The session draft is the only copy we retain between frames.
        edit.state.clear_undoer();
        edit.state.store(ui.ctx(), id);
        edit.response.labelled_by(label.id)
    });

    if let Some(error) = origin_error.or_else(|| model.problem.map(Problem::label)) {
        sentence(ui, Tone::Failed, error);
    }
    ui.add_enabled(
        model.vault_enabled,
        egui::Checkbox::new(&mut drafts.remember, "Remember on this PC"),
    );
    if let Some(notice) = model.editor.notice {
        ui.label(notice);
    }
    if let Some(notice) = model.local_notice {
        ui.label(notice);
    }
    let enabled = origin_error.is_none() && !drafts.token.trim().is_empty();
    let saved = model.vault_enabled && origin_error.is_none();
    let mut clicked = false;
    crate::theme::bar(ui, |ui| {
        clicked = ui.add_enabled(enabled, primary("Unlock")).clicked();
        for (label, intent) in [
            ("Use saved token", Intent::UseSaved),
            ("Forget token", Intent::ForgetToken),
        ] {
            if ui.add_enabled(saved, egui::Button::new(label)).clicked() {
                intents.push(intent);
            }
        }
    });
    let entered = field.lost_focus() && ui.input(|i| i.key_pressed(egui::Key::Enter));
    if enabled && (clicked || entered) {
        intents.push(Intent::Unlock);
    }
}

fn page_status(ui: &mut Ui, model: &Model) {
    if model.page != Page::Dashboard
        && let Some(problem) = model.problem
    {
        sentence(ui, Tone::Failed, problem.label());
    }
    if let Some(notice) = model.editor.notice {
        ui.label(notice);
    }
    for (time, seconds) in &model.editor.replaced {
        let name = time.label();
        sentence(
            ui,
            Tone::Warning,
            format!("{name}: that value is not allowed, so the default of {seconds} s was saved."),
        );
    }
    if let Some(notice) = model.local_notice {
        ui.label(notice);
    }
    if let Some(checked) = model.checked_at {
        ui.horizontal_wrapped(|ui| {
            ui.weak(format!(
                "Last checked {} WIB",
                wib(checked).format("%d %b %H:%M:%S")
            ));
            if let Some(last) = model.last_success.filter(|_| model.stale) {
                dot(
                    ui,
                    Tone::Warning,
                    format!(
                        "Stale · last successful check {} WIB",
                        wib(last).format("%d %b %H:%M:%S")
                    ),
                );
            }
        });
    } else {
        ui.weak("Last checked: not yet");
    }
}

#[cfg(test)]
mod tests {
    use chrono::Utc;
    use egui_kittest::{
        Harness,
        kittest::{By, Queryable},
    };
    use std::{sync::Arc, time::Duration};
    use zeroize::Zeroizing;

    use super::*;
    use crate::{
        batches::metric,
        client::Api,
        controller::{Clock, Completion, Controller, Poll},
        fixture::{self, Scenario},
        model::{MAX_BODY_BYTES, RunStatus},
        transport,
    };

    fn harness(model: Model) -> Harness<'static, Model> {
        let mut drafts = Drafts::default();
        Harness::builder()
            .with_size(egui::vec2(1100.0, 760.0))
            .build_state(
                move |ctx, model| {
                    for intent in render(ctx, model, &mut drafts, None) {
                        if let Intent::Navigate(page) = intent {
                            model.page = page;
                        }
                    }
                },
                model,
            )
    }

    #[test]
    fn locked_shell_has_named_controls() {
        let harness = harness(Model::default());
        harness.get_by_label("API bearer token");
        harness.get_by_label("Unlock");
        harness.get_by_label("Lock");
        harness.get_by_label("Theme");
        harness.get_by_label("Dashboard");
        harness.get_by_label("Remember on this PC");
        harness.get_by_label("Use saved token");
        harness.get_by_label("Forget token");
    }

    #[test]
    fn maximum_paste_renders_only_the_bounded_preview() {
        let mut controller = Controller::default();
        controller.model.unlocked = true;
        controller.model.page = Page::Batches;
        controller.model.browse.paste_open = true;
        let clock = Clock {
            elapsed: Duration::ZERO,
            utc: Utc::now(),
        };
        let mut harness = Harness::builder()
            .with_size(egui::vec2(1100.0, 760.0))
            .build_state(
                |ctx, controller: &mut Controller| {
                    for intent in render(ctx, &controller.model, &mut controller.drafts, None) {
                        controller.dispatch(intent, &clock);
                    }
                },
                controller,
            );
        let payload = crate::synthetic::maximum_paste();
        let preview: String = payload[..120]
            .chars()
            .map(|character| {
                if character.is_ascii_digit() {
                    '•'
                } else {
                    character
                }
            })
            .collect();
        harness.event(egui::Event::Paste(payload.clone()));
        harness.run();
        harness.get_by_label(&preview);
        harness.get_by_label("50000 / 50000");
        harness.get_by_label("900000 / 900000");
        assert!(harness.query(By::new().label("Above limit")).is_none());
        assert!(harness.query(By::new().label(&payload[..120])).is_none());
        assert_eq!(harness.state().model.paste.text.as_str(), payload);
    }

    #[test]
    fn exact_json_byte_cap_is_allowed() {
        let mut harness = Harness::new_ui(|ui| {
            metric(ui, "JSON body bytes", MAX_BODY_BYTES, MAX_BODY_BYTES);
        });
        harness.run();
        harness.get_by_label("1048576 / 1048576");
        assert!(harness.query(By::new().label("Above limit")).is_none());
    }

    #[test]
    fn navigation_toggle_keeps_accessible_page_buttons() {
        let mut h = harness(Model {
            unlocked: true,
            ..Default::default()
        });
        h.get_by_label("Collapse navigation").click();
        h.run();
        h.get_by_label("Expand navigation");
        h.get_by_label("Runs").click();
        h.run();
        assert!(h.state().page == Page::Runs);
        h.get_by_label("Expand navigation").click();
        h.run();
        h.get_by_label("Collapse navigation");
    }

    #[test]
    fn keyboard_tabs_through_nav_in_display_order() {
        let mut harness = harness(Model {
            unlocked: true,
            ..Default::default()
        });
        harness
            .get(
                By::new()
                    .label("Dashboard")
                    .role(egui::accesskit::Role::Button),
            )
            .focus();
        harness.run();
        assert!(
            harness
                .get(
                    By::new()
                        .label("Dashboard")
                        .role(egui::accesskit::Role::Button)
                )
                .is_focused()
        );
        for name in [
            "Operators",
            "Batches",
            "Runs",
            "Queue preview",
            "Daily list",
            "Customer search",
            "Recovery",
            "Deduplicate",
            "Settings",
            "Shop tools",
            "Help",
        ] {
            harness.key_press(egui::Key::Tab);
            harness.run();
            assert!(harness.get_by_label(name).is_focused(), "expected {name}");
        }
    }

    async fn fixture_model(scenario: Scenario) -> Model {
        let now = Utc::now();
        let address = fixture::serve_test(scenario, now).await;
        let api = Api::new(&address).unwrap();
        let mut controller = Controller::default();
        controller.drafts.token = Zeroizing::new(fixture::TOKEN.into());
        let clock = Clock {
            elapsed: Duration::ZERO,
            utc: now,
        };
        controller.dispatch(Intent::Unlock, &clock);
        let poll = controller.advance(&clock, true).unwrap();
        let poll = Poll {
            summary: Default::default(),
            token: Arc::clone(&poll.token),
            ..poll
        };
        let result = transport::dashboard(&api, &poll).await;
        controller.complete(
            Completion {
                generation: poll.generation,
                session: poll.session,
                day: poll.day,
                result: result.map(crate::controller::Payload::Dashboard),
            },
            &clock,
        );
        controller.model
    }

    #[tokio::test]
    async fn watch_opens_active_run_without_submitting_work() {
        let model = fixture_model(Scenario::Populated).await;
        let row = model
            .snapshot
            .as_ref()
            .unwrap()
            .operators
            .iter()
            .find(|row| {
                row.latest
                    .as_ref()
                    .is_some_and(|run| matches!(run.status, RunStatus::Running))
            })
            .unwrap();
        let button = format!("Watch {}", row.id);
        let expected = row.latest.as_ref().unwrap().id;
        let mut controller = Controller::default();
        controller.model = model;
        let clock = Clock {
            elapsed: Duration::ZERO,
            utc: Utc::now(),
        };
        let mut h = Harness::builder()
            .with_size(egui::vec2(1100., 760.))
            .build_state(
                move |ctx, c: &mut Controller| {
                    for intent in render(ctx, &c.model, &mut c.drafts, None) {
                        c.dispatch(intent, &clock);
                    }
                },
                controller,
            );
        h.get_by_label(&button).click();
        h.run();
        assert!(h.state().model.page == Page::Runs);
        assert_eq!(h.state().model.browse.run, Some(expected));
        assert!(h.state().model.run_queue.review.is_none());
    }

    #[tokio::test]
    async fn dashboard_keeps_finished_history_distinct_from_active_work() {
        let model = fixture_model(Scenario::Populated).await;
        let snapshot = model.snapshot.as_ref().unwrap();
        let recent = &snapshot.recent;
        assert_eq!(recent.len(), 4);
        assert!(recent.iter().all(|r| r.ended_at.is_some()));
        assert!(
            recent
                .windows(2)
                .all(|pair| pair[0].ended_at >= pair[1].ended_at)
        );
        assert_eq!(
            snapshot.totals.hourly.iter().sum::<usize>(),
            snapshot.totals.finished
        );
        let mut drafts = Drafts::default();
        for width in [720., 1100., 1706.] {
            let h = Harness::builder()
                .with_size(egui::vec2(width, 1008.))
                .build(|ctx| {
                    render(ctx, &model, &mut drafts, None);
                });
            h.get_by_label("Run endings by hour · WIB");
            h.get_by_label(if width < 800. {
                "Expand navigation"
            } else {
                "Collapse navigation"
            });
        }
    }

    #[tokio::test]
    async fn renders_populated_and_database_down_dashboard() {
        let populated = harness(fixture_model(Scenario::Populated).await);
        populated.get_by_label("API healthy");
        populated.get_by_label("Database healthy");
        populated.get_by_label("Worker supervisor running, processing");
        populated.get_by_label("1 running · 1 queued");
        assert!(populated.query_by_label("Worker status unknown").is_none());
        populated.get_by_label("Today's run evidence");
        populated.get_by_label("Copy evidence");
        populated.get_by_label_contains("operator_02: 1 runs · completed unavailable");
        populated.get_by_label("API runs ended today");
        populated.get_by_label("32 completed    8 skipped    2 failed");
        populated.get_by_label("Fixture Operator 01");
        populated.get_by_label("Open batches");

        let down = harness(fixture_model(Scenario::DbDown).await);
        down.get_by_label("API reachable");
        down.get_by_label("Database unavailable");
        down.get_by_label("Worker status unknown");

        // An older backend without the worker and evidence routes.
        let old = harness(fixture_model(Scenario::Empty).await);
        old.get_by_label("Worker status unknown");
        old.get_by_label("Run evidence unavailable. An older backend may not provide it.");
    }
}
