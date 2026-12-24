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

/// What stands in for a list before its first answer.
pub(crate) fn waiting(ui: &mut Ui, model: &Model) {
    if model.problem.is_some() {
        crate::theme::card(ui, |ui| {
            ui.weak("No data available");
        });
    } else {
        crate::skeleton::table(ui, "Loading…");
    }
}

/// `waiting` for a page that shows one record.
pub(crate) fn waiting_record(ui: &mut Ui, model: &Model) {
    if model.problem.is_some() {
        waiting(ui, model);
    } else {
        crate::skeleton::card(ui, "Loading…");
    }
}

/// The first and last characters of an ID that is too long for its column. The button still
/// has the whole ID as its name, and as its hint.
pub(crate) fn id_button(ui: &mut Ui, id: &str, whole: bool) -> egui::Response {
    let short = format!("{}…{}", &id[..2], &id[id.len() - 4..]);
    let button = ui.button(if whole { id } else { &short });
    let enabled = button.enabled();
    button.widget_info(|| egui::WidgetInfo::labeled(egui::WidgetType::Button, enabled, id));
    button.on_hover_text(id)
}

pub(crate) fn time(value: Option<chrono::DateTime<chrono::Utc>>) -> String {
    value.map_or_else(
        || "—".into(),
        |value| format!("{} WIB", wib(value).format("%d %b %Y %H:%M:%S")),
    )
}
