//! The "Started outside the API" tab of Runs: a read-only list of counts and statuses.
use eframe::egui::{self, Ui};

use crate::table;
use crate::{
    controller::Intent,
    facts::{self, fact},
    standalone_runs::{
        Action, DAYS, Detail, List, OperatorTotals, Row, STATUSES, State, label, time,
    },
    status::{Tone, dot, sentence},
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
    let unread = state.list.is_none() && state.list_problem.is_none();
    card(ui, |ui| {
        controls(ui, state, state.loading && !unread, intents);
        crate::theme::hint(
            ui,
            "Runs started with main.py from this checkout, newest first. Only counts and statuses \
             are shown. TaskBot never deletes these report folders. Runs started from another \
             checkout are not listed.",
        );
        if let Some(problem) = state.list_problem {
            let words = format!("The list could not be read. {}", problem.label());
            sentence(ui, Tone::Failed, words);
            if state.list.is_some() {
                ui.label("Showing the last list that was read.");
            }
        }
    });
    if unread {
        crate::skeleton::table(ui, "Reading report folders…");
    }
    if let Some(list) = &state.list {
        if state.selection.is_some() {
            card(ui, |ui| detail(ui, state, intents));
        }
        card(ui, |ui| {
            summary(ui, list);
            rows(ui, state, list, intents);
            paging(ui, state, list, intents);
        });
    }
}

fn controls(ui: &mut Ui, state: &State, reading: bool, intents: &mut Vec<Intent>) {
    crate::theme::bar(ui, |ui| {
        let caption = ui.label("Window");
        let mut days = state.days;
        egui::ComboBox::from_id_salt("standalone-window")
            .selected_text(window_text(state.days))
            .show_ui(ui, |ui| {
                for choice in DAYS {
                    ui.selectable_value(&mut days, *choice, window_text(*choice));
                }
            })
            .response
            .labelled_by(caption.id);
        if days != state.days {
            intents.push(Intent::StandaloneRuns(Action::Days(days)));
        }
        let caption = ui.label("Status");
        let mut status = state.status;
        egui::ComboBox::from_id_salt("standalone-status")
            .selected_text(crate::read::label(STATUSES, state.status))
            .show_ui(ui, |ui| {
                for (key, name) in STATUSES {
                    ui.selectable_value(&mut status, *key, *name);
                }
            })
            .response
            .labelled_by(caption.id);
        if status != state.status {
            intents.push(Intent::StandaloneRuns(Action::Status(status)));
        }
        if ui.button("Refresh").clicked() {
            intents.push(Intent::StandaloneRuns(Action::Refresh));
        }
        if reading {
            ui.weak("Reading report folders…");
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

fn summary(ui: &mut Ui, list: &List) {
    crate::theme::title(ui, "Runs started with main.py", 16.);
    facts::counts(
        ui,
        &[
            ("Run folders in the window", list.total.to_string()),
            ("Folders examined", list.folders_examined.to_string()),
        ],
    );
    if list.truncated {
        sentence(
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
    table::show(
        ui,
        "standalone-history",
        &[
            table::text("Action", 90.),
            table::text("Status", 184.),
            table::text("Results", 262.),
            table::text("Run folder", 190.),
            table::text("Started", 162.),
            table::text("Ended", 162.),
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
                    ui.label(counts(row));
                }
                3 => {
                    let r = ui.monospace(&row.report_run_id);
                    r.widget_info(|| {
                        egui::WidgetInfo::labeled(
                            egui::WidgetType::Label,
                            true,
                            format!("Run folder {}", row.report_run_id),
                        )
                    });
                }
                4 => {
                    ui.label(time(row.started_at.as_deref()));
                }
                5 => {
                    ui.label(if row.finished {
                        time(row.ended_at.as_deref())
                    } else {
                        "Not finished".to_owned()
                    });
                }
                _ => {
                    ui.monospace(row.operators.len().to_string());
                }
            }
        },
    );
}

fn paging(ui: &mut Ui, state: &State, list: &List, intents: &mut Vec<Intent>) {
    if list.total == 0 {
        return;
    }
    let first = state.offset + 1;
    let last = (state.offset + list.rows.len()).max(first.saturating_sub(1));
    crate::theme::bar(ui, |ui| {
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
    crate::theme::bar(ui, |ui| {
        crate::theme::title(ui, "Run totals", 16.);
        if let Some(detail) = &state.detail {
            dot(ui, detail.status.tone(), detail.status.label());
        }
        if ui.button("Close details").clicked() {
            intents.push(Intent::StandaloneRuns(Action::Back));
        }
    });
    if let Some(problem) = state.detail_problem {
        let words = format!("The run's details could not be read. {}", problem.label());
        sentence(ui, Tone::Failed, words);
    }
    if let Some(detail) = &state.detail {
        totals(ui, detail);
    } else if state.detail_problem.is_none() {
        ui.weak("Reading the run…");
        crate::skeleton::lines(ui, 4);
    }
}

fn totals(ui: &mut Ui, detail: &Detail) {
    if detail.status == crate::standalone_runs::RunState::Running {
        ui.weak(
            "Auto-refresh every 3 seconds while visible. Counts come from the operator reports.",
        );
    }
    let ended = if detail.finished {
        time(detail.ended_at.as_deref())
    } else {
        "Not finished".to_owned()
    };
    facts::list(
        ui,
        &[
            fact("Run folder", &detail.run_id).code(),
            fact("Started", time(detail.started_at.as_deref())),
            fact("Ended", ended),
        ],
    );
    facts::counts(
        ui,
        &[
            ("Completed", detail.completed.to_string()),
            ("Skipped", detail.skipped.to_string()),
            ("Failed", detail.failed.to_string()),
        ],
    );
    if !detail.operators.is_empty() {
        operators(ui, &detail.operators);
    }
    ui.weak("Report rows and customer numbers are not shown for these runs.");
}

/// One row for each operator. A run has a few operators, so the table shows them all.
fn operators(ui: &mut Ui, operators: &[OperatorTotals]) {
    let known = |value: Option<u64>| value.map_or_else(|| "—".to_owned(), |n| n.to_string());
    table::show_sized(
        ui,
        "standalone-operators",
        &[
            table::text("Operator", 160.),
            table::number("Completed", 90.),
            table::number("Skipped", 80.),
            table::number("Failed", 70.),
            table::number("Requested", 90.),
            table::number("Processed", 90.),
            table::number("Remaining", 90.),
        ],
        operators.len(),
        operators.len().min(8) as f32 * 35.,
        |ui, index, col| {
            let operator = &operators[index];
            if col == 0 {
                ui.label(label(&operator.operator_id));
                return;
            }
            // Without results a zero would say that nothing was sold.
            let found = operator.results_found;
            ui.monospace(match col {
                1 => known(found.then_some(operator.completed)),
                2 => known(found.then_some(operator.skipped)),
                3 => known(found.then_some(operator.failed)),
                4 => known(operator.requested),
                5 => known(operator.processed),
                _ => known(operator.remaining),
            });
        },
    );
    for operator in operators.iter().filter(|operator| !operator.results_found) {
        let words = format!(
            "No results were found for {}.",
            label(&operator.operator_id)
        );
        sentence(ui, Tone::Warning, words);
    }
}
