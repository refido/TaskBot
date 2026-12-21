use eframe::egui::Ui;

use crate::{
    action::blocked,
    controller::{BrowseIntent as Browse, Intent},
    model::Model,
    page::{back, setting, waiting},
    read::{self, Data},
    status::{Tone, dot},
    table::{self, Key},
    theme::card,
};

pub(crate) fn show(ui: &mut Ui, model: &Model, intents: &mut Vec<Intent>) {
    match &model.read {
        Some(Data::Operators(rows)) => {
            crate::edit::view::action(
                ui,
                model.can_write(),
                "Create operator",
                crate::controller::EditIntent::Open(crate::edit::Form::CreateOperator),
                intents,
            );
            blocked(ui, model.write_block());
            operators(ui, rows, intents);
        }
        Some(Data::Operator(row)) => {
            operator(ui, row, intents);
            ui.horizontal_wrapped(|ui| {
                use crate::{controller::EditIntent, edit::Form};
                for (label, form) in [
                    ("Edit operator", Form::EditOperator),
                    ("Set credentials", Form::Credentials),
                    ("Delete operator", Form::DeleteOperator),
                ] {
                    crate::edit::view::action(
                        ui,
                        model.can_write(),
                        label,
                        EditIntent::Open(form),
                        intents,
                    );
                }
            });
            blocked(ui, model.write_block());
        }
        _ => waiting(ui, model),
    }
}

fn operators(ui: &mut Ui, rows: &[read::Operator], intents: &mut Vec<Intent>) {
    card(ui, |ui| {
        if rows.is_empty() {
            ui.weak("No operators");
        }
        table::show_sorted(
            ui,
            "operator-list",
            &[
                table::text("Operator ID", 135.).sortable(),
                table::text("Display name", 150.).sortable(),
                table::text("Status", 105.).sortable(),
                table::text("Legacy table", 126.).sortable(),
                table::text("Credentials", 130.).sortable(),
            ],
            rows.len(),
            None,
            |index, col| {
                let row = &rows[index];
                match col {
                    0 => Key::text(Some(&row.id)),
                    1 => Key::text(Some(&row.name)),
                    2 => Key::text(Some(if row.active { "Active" } else { "Inactive" })),
                    3 => Key::text(Some(&row.table)),
                    _ => Key::number(Some(i64::from(!row.has_credentials))),
                }
            },
            |ui, index, col| {
                let row = &rows[index];
                match col {
                    0 => {
                        if ui.button(&row.id).clicked() {
                            intents.push(Intent::Browse(Browse::Operator(row.id.clone())));
                        }
                    }
                    1 => {
                        ui.label(&row.name);
                    }
                    2 => active(ui, row),
                    3 => {
                        ui.monospace(&row.table);
                    }
                    _ => {
                        ui.label(if row.has_credentials {
                            "Configured"
                        } else {
                            "Not configured"
                        });
                    }
                }
            },
        );
    });
}

fn operator(ui: &mut Ui, row: &read::Operator, intents: &mut Vec<Intent>) {
    back(ui, "Back to operators", intents);
    card(ui, |ui| {
        crate::theme::strong(ui, &row.name);
        ui.monospace(&row.id);
        active(ui, row);
        setting(ui, "Legacy table", &row.table);
        setting(
            ui,
            "Credentials",
            if row.has_credentials {
                "Configured"
            } else {
                "Not configured"
            },
        );
    });
}

fn active(ui: &mut Ui, row: &read::Operator) {
    if row.active {
        dot(ui, Tone::Good, "Active");
    } else {
        dot(ui, Tone::Neutral, "Inactive");
    }
}
