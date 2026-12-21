//! The "Started outside the API" tab of Runs: a read-only list of counts and statuses.
use eframe::egui::{self, Ui};

use crate::table;
use crate::{
    controller::Intent,
    standalone_runs::{Action, DAYS, Detail, List, Row, STATUSES, State, label, time},
    status::{Tone, dot},
    theme::card,
};

/// The two tabs at the top of Runs, drawn only when the backend has the route.
pub fn tabs(ui: &mut Ui, state: &State, intents: &mut Vec<Intent>) {
    let standalone = state.active;
    if !state.tab_visible() {
        return;
    }
    ui.horizontal(|ui| {
        if crate::theme::option(ui, !standalone, "API runs").clicked() && standalone {
            intents.push(Intent::StandaloneRuns(Action::Hide));
        }
        if crate::theme::option(ui, standalone, "Started outside the API").clicked() && !standalone
        {
            intents.push(Intent::StandaloneRuns(Action::Show));
        }
    });
}

pub fn show(ui: &mut Ui, state: &State, intents: &mut Vec<Intent>) {
    egui::ScrollArea::vertical()
        .id_salt("standalone-runs")
        .show(ui, |ui| {
            card(ui, |ui| {
                ui.heading("Runs started with main.py");
                ui.label(
                    "Runs started with main.py from this checkout, newest first. Only counts and \
                     statuses are shown. TaskBot never deletes these report folders.",
                );
                ui.weak("Runs started from another checkout are not listed.");
            });
            controls(ui, state, intents);
            if state.loading || (state.list.is_none() && state.list_problem.is_none()) {
                ui.label("Reading report folders…");
            }
            if let Some(problem) = state.list_problem {
                dot(
                    ui,
                    Tone::Failed,
                    format!("The list could not be read. {}", problem.label()),
                );
                if state.list.is_some() {
                    ui.label("Showing the last list that was read.");
                }
            }
            if let Some(list) = &state.list {
                summary(ui, list);
                if state.selection.is_some() {
                    card(ui, |ui| detail(ui, state, intents));
                }
                rows(ui, state, list, intents);
                paging(ui, state, list, intents);
            }
        });
}

fn controls(ui: &mut Ui, state: &State, intents: &mut Vec<Intent>) {
    ui.horizontal_wrapped(|ui| {
        let mut days = state.days;
        egui::ComboBox::from_label("Window")
            .selected_text(window_text(state.days))
            .show_ui(ui, |ui| {
                for choice in DAYS {
                    ui.selectable_value(&mut days, *choice, window_text(*choice));
                }
            });
        if days != state.days {
            intents.push(Intent::StandaloneRuns(Action::Days(days)));
        }
        let mut status = state.status;
        egui::ComboBox::from_label("Status")
            .selected_text(crate::read::label(STATUSES, state.status))
            .show_ui(ui, |ui| {
                for (key, name) in STATUSES {
                    ui.selectable_value(&mut status, *key, *name);
                }
            });
        if status != state.status {
            intents.push(Intent::StandaloneRuns(Action::Status(status)));
        }
        if ui.button("Refresh").clicked() {
            intents.push(Intent::StandaloneRuns(Action::Refresh));
        }
    });
}

fn window_text(days: u32) -> String {
    if days == 1 {
        "Today".to_owned()
    } else {
        format!("Last {days} days")
    }
}

fn metric(ui: &mut Ui, name: &str, value: u64) {
    card(ui, |ui| {
        ui.weak(name);
        ui.heading(value.to_string());
    });
}

fn summary(ui: &mut Ui, list: &List) {
    ui.horizontal_wrapped(|ui| {
        metric(ui, "Run folders in the window", list.total);
        metric(ui, "Folders examined", list.folders_examined);
    });
    if list.truncated {
        dot(
            ui,
            Tone::Warning,
            "More than 1,000 run folders are in this window. Only the newest were examined; \
             choose a shorter window to see the rest.",
        );
    }
}

fn counts(row: &Row) -> String {
    match (row.completed, row.skipped, row.failed) {
        (Some(completed), Some(skipped), Some(failed)) => {
            format!("Completed {completed} · Skipped {skipped} · Failed {failed}")
        }
        _ => "Counts unavailable".to_owned(),
    }
}

fn rows(ui: &mut Ui, state: &State, list: &List, intents: &mut Vec<Intent>) {
    if list.rows.is_empty() && state.list_problem.is_none() {
        ui.label("No runs started outside the API in this window.");
    }
    if list.rows.is_empty() {
        return;
    }
    card(ui, |ui| {
        table::show(
            ui,
            "standalone-history",
            &[
                table::text("Action", 90.),
                table::text("Status", 166.),
                table::text("Run folder", 256.),
                table::text("Started", 162.),
                table::text("Ended", 162.),
                table::text("Results", 290.),
                table::text("Operators", 90.),
            ],
            list.rows.len(),
            |ui, index, col| {
                let row = &list.rows[index];
                match col {
                    0 => {
                        let r = ui.button("Details");
                        r.widget_info(|| {
                            egui::WidgetInfo::labeled(
                                egui::WidgetType::Button,
                                true,
                                format!("Details for {}", row.report_run_id),
                            )
                        });
                        if r.clicked() {
                            intents.push(Intent::StandaloneRuns(Action::Open(
                                row.report_run_id.clone(),
                            )));
                        }
                    }
                    1 => dot(ui, row.status.tone(), row.status.label()),
                    2 => {
                        let r = ui.monospace(&row.report_run_id);
                        r.widget_info(|| {
                            egui::WidgetInfo::labeled(
                                egui::WidgetType::Label,
                                true,
                                format!("Run folder {}", row.report_run_id),
                            )
                        });
                    }
                    3 => {
                        ui.label(time(row.started_at.as_deref()));
                    }
                    4 => {
                        ui.label(if row.finished {
                            time(row.ended_at.as_deref())
                        } else {
                            "Not finished".to_owned()
                        });
                    }
                    5 => {
                        ui.label(counts(row));
                    }
                    _ => {
                        ui.monospace(row.operators.len().to_string());
                    }
                }
            },
        );
    });
}

fn paging(ui: &mut Ui, state: &State, list: &List, intents: &mut Vec<Intent>) {
    if list.total == 0 {
        return;
    }
    let first = state.offset + 1;
    let last = (state.offset + list.rows.len()).max(first.saturating_sub(1));
    ui.horizontal(|ui| {
        if ui
            .add_enabled(state.offset > 0, egui::Button::new("Previous page"))
            .clicked()
        {
            intents.push(Intent::StandaloneRuns(Action::Previous));
        }
        ui.label(format!("{first}–{last} of {}", list.total));
        if ui
            .add_enabled(state.has_next(), egui::Button::new("Next page"))
            .clicked()
        {
            intents.push(Intent::StandaloneRuns(Action::Next));
        }
    });
}

fn detail(ui: &mut Ui, state: &State, intents: &mut Vec<Intent>) {
    ui.heading("Run totals");
    if ui.button("Close details").clicked() {
        intents.push(Intent::StandaloneRuns(Action::Back));
    }
    if let Some(problem) = state.detail_problem {
        dot(
            ui,
            Tone::Failed,
            format!("The run's details could not be read. {}", problem.label()),
        );
    }
    if let Some(detail) = &state.detail {
        totals(ui, detail);
    } else if state.detail_problem.is_none() {
        ui.label("Reading the run…");
    }
}

fn totals(ui: &mut Ui, detail: &Detail) {
    dot(ui, detail.status.tone(), detail.status.label());
    if detail.status == crate::standalone_runs::RunState::Running {
        ui.weak(
            "Auto-refresh every 3 seconds while visible. Counts come from the operator reports.",
        );
    }
    ui.label(format!("Run folder {}", detail.run_id));
    ui.label(format!("Started {}", time(detail.started_at.as_deref())));
    ui.label(if detail.finished {
        format!("Ended {}", time(detail.ended_at.as_deref()))
    } else {
        "Not finished".to_owned()
    });
    ui.label(format!(
        "Completed {} · Skipped {} · Failed {}",
        detail.completed, detail.skipped, detail.failed
    ));
    for operator in &detail.operators {
        ui.separator();
        ui.label(label(&operator.operator_id));
        if !operator.results_found {
            ui.label("No results were found for this operator.");
            continue;
        }
        ui.label(format!(
            "Completed {} · Skipped {} · Failed {}",
            operator.completed, operator.skipped, operator.failed
        ));
        if let (Some(processed), Some(requested)) = (operator.processed, operator.requested)
            && requested > 0
        {
            ui.add(
                egui::ProgressBar::new(processed as f32 / requested as f32)
                    .desired_height(6.)
                    .fill(crate::theme::accent(ui.visuals().dark_mode)),
            )
            .on_hover_text("Processed share");
        }
        let part = |name: &str, value: Option<u64>| {
            value.map_or_else(|| format!("{name} unknown"), |n| format!("{name} {n}"))
        };
        ui.weak(format!(
            "{} · {} · {}",
            part("Requested", operator.requested),
            part("Processed", operator.processed),
            part("Remaining", operator.remaining)
        ));
    }
    ui.separator();
    ui.weak("Report rows and customer numbers are not shown for these runs.");
}
