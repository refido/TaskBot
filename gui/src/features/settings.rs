use eframe::egui::{self, Ui};

use crate::{
    action::blocked,
    controller::Intent,
    model::{Drafts, Model},
    page::{setting, time, waiting},
    read::{self, Data},
    theme::card,
};

pub(crate) fn show(ui: &mut Ui, model: &Model, drafts: &mut Drafts, intents: &mut Vec<Intent>) {
    card(ui, |ui| connection(ui, model, drafts, intents));
    card(ui, |ui| {
        crate::theme::bar(ui, |ui| {
            ui.label("Background illustrations");
            for level in crate::doodle::Backdrop::ALL {
                if crate::theme::option(ui, model.backdrop == level, level.label()).clicked() {
                    intents.push(Intent::Backdrop(level));
                }
            }
        });
        ui.weak("Saved on this PC. Only the drawings behind the pages change.");
    });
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
        crate::edit::view::action(
            ui,
            model.can_write(),
            "Edit settings",
            crate::controller::EditIntent::Open(crate::edit::Form::Settings),
            intents,
        );
        blocked(ui, model.write_block());
        show_settings(ui, settings);
        crate::edit::view::history_limit(ui, model, settings.history.len(), intents);
        crate::diagnostics::view::show(ui, &model.diagnostics);
        crate::maintenance::view::settings(ui, &model.maintenance, intents);
    } else {
        waiting(ui, model);
    }
}

pub(crate) fn connection(
    ui: &mut Ui,
    model: &Model,
    drafts: &mut Drafts,
    intents: &mut Vec<Intent>,
) {
    crate::theme::bar(ui, |ui| {
        let label = ui.label("API origin");
        ui.add(
            egui::TextEdit::singleline(&mut drafts.origin)
                .char_limit(100)
                .desired_width(230.0),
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

fn show_settings(ui: &mut Ui, settings: &read::Settings) {
    ui.columns(if ui.available_width() >= 920. { 2 } else { 1 }, |cols| {
        let last = cols.len() - 1;
        card(&mut cols[0], |ui| {
            crate::theme::strong(ui, format!("Settings version {}", settings.version));
            setting(ui, "Headless", enabled(settings.headless));
            setting(ui, "Customer-number masking", enabled(settings.mask_nik));
            setting(
                ui,
                "Pacing interval",
                format!("{} seconds", settings.pacing),
            );
            setting(ui, "Pacing jitter", format!("{} seconds", settings.jitter));
            setting(
                ui,
                "Concurrency",
                settings
                    .concurrency
                    .map_or_else(|| "No configured limit".into(), |count| count.to_string()),
            );
            if settings.concurrency.is_none() {
                ui.weak("The worker can claim up to 1,000 runs per group.");
            }
            setting(ui, "Shop URL", &settings.shop_url);
            setting(
                ui,
                "Database queue (read-only)",
                enabled(settings.database_queue),
            );
        });
        card(&mut cols[last], |ui| {
            crate::theme::strong(ui, "Settings history");
            if settings.history.is_empty() {
                ui.weak("No settings changes");
            }
            for change in &settings.history {
                ui.horizontal_wrapped(|ui| {
                    ui.monospace(format!("v{}", change.version));
                    ui.label(time(Some(change.at)));
                    ui.label(change.fields.join(", "));
                });
            }
        });
    });
}
