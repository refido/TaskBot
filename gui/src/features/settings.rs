use eframe::egui::{self, Ui};

use crate::{
    action::blocked,
    controller::Intent,
    edit::waits::{seconds, when_slow},
    facts::{self, fact},
    model::{Drafts, Model},
    page::{time, waiting_record},
    read::{self, Data},
    table,
    theme::card,
};

pub(crate) fn show(ui: &mut Ui, model: &Model, drafts: &mut Drafts, intents: &mut Vec<Intent>) {
    let read = matches!(model.read, Some(Data::Settings(_)));
    crate::theme::page_title(ui, "API settings", |ui| {
        if read {
            crate::edit::view::action(
                ui,
                model.can_write(),
                "Edit settings",
                crate::controller::EditIntent::Open(crate::edit::Form::Settings),
                intents,
            );
        }
    });
    if read {
        blocked(ui, model.write_block());
    }
    card(ui, |ui| {
        crate::theme::title(ui, "This PC", 16.);
        connection(ui, model, drafts, intents);
        crate::form::row(ui, "Background illustrations", |ui, _| {
            for level in crate::doodle::Backdrop::ALL {
                if crate::theme::option(ui, model.backdrop == level, level.label()).clicked() {
                    intents.push(Intent::Backdrop(level));
                }
            }
        });
        ui.weak("Saved on this PC. Only the drawings behind the pages change.");
    });
    crate::privacy::view::settings(ui, &model.privacy, intents);
    if model.holds_enabled {
        card(ui, |ui| {
            let mut chosen = None;
            crate::hold::label::show(
                ui,
                &model.hold_label,
                &mut drafts.hold_label,
                &mut drafts.hold_label_problem,
                &mut chosen,
            );
            if let Some(label) = chosen {
                intents.push(Intent::HoldLabel(label));
            }
        });
    }
    if let Some(Data::Settings(settings)) = &model.read {
        show_settings(ui, model, settings, intents);
        crate::diagnostics::view::show(ui, &model.diagnostics);
        crate::maintenance::view::settings(ui, &model.maintenance, intents);
    } else {
        waiting_record(ui, model);
    }
}

pub(crate) fn connection(
    ui: &mut Ui,
    model: &Model,
    drafts: &mut Drafts,
    intents: &mut Vec<Intent>,
) {
    crate::form::row(ui, "API origin", |ui, label| {
        // The button keeps its place in a narrow window; the field gives way.
        let width = (ui.available_width() - 100.).clamp(120., 300.);
        ui.add(
            egui::TextEdit::singleline(&mut drafts.origin)
                .char_limit(100)
                .desired_width(width),
        )
        .labelled_by(label.id);
        if ui
            .add_enabled(
                drafts.origin != model.origin,
                egui::Button::new("Use origin"),
            )
            .clicked()
        {
            intents.push(Intent::ApplyOrigin);
        }
    });
}

fn enabled(value: bool) -> &'static str {
    if value { "Enabled" } else { "Disabled" }
}

fn show_settings(ui: &mut Ui, model: &Model, settings: &read::Settings, intents: &mut Vec<Intent>) {
    ui.columns(if ui.available_width() >= 920. { 2 } else { 1 }, |cols| {
        let last = cols.len() - 1;
        card(&mut cols[0], |ui| {
            crate::theme::title(ui, format!("Settings version {}", settings.version), 16.);
            let seconds = |value: f64| format!("{value} seconds");
            facts::list(
                ui,
                &[
                    fact("Shop URL", &settings.shop_url).code(),
                    fact("Headless", enabled(settings.headless)),
                    fact("Customer-number masking", enabled(settings.mask_nik)),
                    fact("Pacing interval", seconds(settings.pacing)),
                    fact("Pacing jitter", seconds(settings.jitter)),
                    fact(
                        "Concurrency",
                        settings.concurrency.map_or_else(
                            || "No configured limit".into(),
                            |count| count.to_string(),
                        ),
                    ),
                    fact(
                        "Database queue (read-only)",
                        enabled(settings.database_queue),
                    ),
                ],
            );
            if settings.concurrency.is_none() {
                ui.weak("The worker can claim up to 1,000 runs per group.");
            }
            waits(ui, &settings.waits);
        });
        card(&mut cols[last], |ui| {
            crate::theme::title(ui, "Settings history", 16.);
            if settings.history.is_empty() {
                ui.weak("No settings changes");
            }
            history(ui, &settings.history);
            crate::edit::view::history_limit(ui, model, settings.history.len(), intents);
        });
    });
}

fn waits(ui: &mut Ui, waits: &read::Waits) {
    if *waits == read::Waits::Unknown {
        return;
    }
    ui.add_space(8.);
    crate::theme::strong(ui, "Wait times");
    let read::Waits::Known(waits) = waits else {
        ui.weak(
            "Runs use the defaults. To change them, apply the database migration \
             013-wait-times.sql first.",
        );
        return;
    };
    let facts: Vec<_> = waits
        .iter()
        .map(|wait| {
            let default = if wait.seconds == wait.default {
                " (default)"
            } else {
                ""
            };
            fact(
                wait.time.label(),
                format!(
                    "{}{default}. Suggested when slow: {}",
                    seconds(wait.seconds),
                    when_slow(wait)
                ),
            )
        })
        .collect();
    facts::list(ui, &facts);
}

/// The newest change first, as the API returns them.
fn history(ui: &mut Ui, changes: &[read::History]) {
    // The names of the changed fields get what the two short columns leave.
    let fields = (ui.available_width() - 80. - 176. - 16.).max(190.);
    let columns = [
        table::text("Version", 80.),
        table::text("Changed (WIB)", 176.),
        table::text("Fields", fields),
    ];
    let height = changes.len().min(8) as f32 * 35.;
    table::show_sized(
        ui,
        "settings-history",
        &columns,
        changes.len(),
        height,
        |ui, index, col| {
            let change = &changes[index];
            match col {
                0 => {
                    ui.monospace(format!("v{}", change.version));
                }
                1 => {
                    ui.label(time(Some(change.at)));
                }
                _ => {
                    ui.label(change.fields.join(", "));
                }
            }
        },
    );
}
