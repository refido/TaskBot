use eframe::egui::Ui;

use crate::{
    action::blocked,
    controller::{BrowseIntent as Browse, Intent},
    facts::{self, fact},
    model::Model,
    page::{back, waiting, waiting_record},
    read::{self, Data},
    status::{Tone, dot},
    table::{self, Key},
    theme::card,
};

pub(crate) fn show(ui: &mut Ui, model: &Model, intents: &mut Vec<Intent>) {
    let open = model.browse.operator.is_some();
    crate::theme::page_title(ui, "Operator registry", |ui| {
        if open {
            back(ui, "Back to operators", intents);
        } else if matches!(model.read, Some(Data::Operators(_))) {
            crate::edit::view::action(
                ui,
                model.can_write(),
                "Create operator",
                crate::controller::EditIntent::Open(crate::edit::Form::CreateOperator),
                intents,
            );
        }
    });
    match &model.read {
        Some(Data::Operators(rows)) => {
            blocked(ui, model.write_block());
            operators(ui, rows, intents);
        }
        Some(Data::Operator(row)) => {
            operator(ui, model, row, intents);
            blocked(ui, model.write_block());
        }
        _ if open => waiting_record(ui, model),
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
                table::text("Operator ID", 122.).sortable(),
                table::text("Display name", 130.).sortable(),
                table::text("Status", 94.).sortable(),
                table::text("Legacy table", 114.).sortable(),
                table::text("Credentials", 116.).sortable(),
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

fn operator(ui: &mut Ui, model: &Model, row: &read::Operator, intents: &mut Vec<Intent>) {
    card(ui, |ui| {
        ui.horizontal_wrapped(|ui| {
            crate::theme::title(ui, &row.name, 16.);
            active(ui, row);
        });
        facts::list(
            ui,
            &[
                fact("Operator ID", &row.id).code(),
                fact("Legacy table", &row.table).code(),
                fact(
                    "Credentials",
                    if row.has_credentials {
                        "Configured"
                    } else {
                        "Not configured"
                    },
                )
                .tone(if row.has_credentials {
                    Tone::Good
                } else {
                    Tone::Warning
                }),
            ],
        );
        ui.separator();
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
    });
}

fn active(ui: &mut Ui, row: &read::Operator) {
    if row.active {
        dot(ui, Tone::Good, "Active");
    } else {
        dot(ui, Tone::Neutral, "Inactive");
    }
}
