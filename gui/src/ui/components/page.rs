//! Pieces of the pages that show one list or one record: Operators, Batches, Runs, Settings.
use eframe::egui::{self, Ui};

use crate::{
    controller::{BrowseIntent as Browse, Intent},
    model::{Model, wib},
    read,
};

pub(crate) fn back(ui: &mut Ui, label: &str, intents: &mut Vec<Intent>) {
    if ui.button(label).clicked() {
        intents.push(Intent::Browse(Browse::Back));
    }
}

pub(crate) fn filter(
    ui: &mut Ui,
    title: &str,
    choices: &[(&'static str, &str)],
    selected: &str,
    intent: impl Fn(&'static str) -> Browse,
    intents: &mut Vec<Intent>,
) {
    let caption = ui.label(title);
    egui::ComboBox::from_id_salt(title)
        .selected_text(read::label(choices, selected))
        .show_ui(ui, |ui| {
            for (value, label) in choices {
                if ui.selectable_label(*value == selected, *label).clicked() {
                    intents.push(Intent::Browse(intent(value)));
                }
            }
        })
        .response
        .labelled_by(caption.id);
}

pub(crate) fn waiting(ui: &mut Ui, model: &Model) {
    ui.weak(if model.problem.is_some() {
        "No data available"
    } else {
        "Loading…"
    });
}

pub(crate) fn setting(ui: &mut Ui, label: &str, value: impl Into<egui::WidgetText>) {
    ui.horizontal(|ui| {
        ui.label(label);
        ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
            ui.label(value);
        });
    });
    ui.separator();
}

pub(crate) fn time(value: Option<chrono::DateTime<chrono::Utc>>) -> String {
    value.map_or_else(
        || "—".into(),
        |value| format!("{} WIB", wib(value).format("%d %b %Y %H:%M:%S")),
    )
}
