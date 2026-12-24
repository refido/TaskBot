//! The two places of database maintenance: a card in Settings and a part of the run report.

use eframe::egui::{self, Ui};
use uuid::Uuid;

use super::{Access, Action, Counts, Job, Kind, Review, Screen, Status, Target, reason};
use crate::{
    controller::Intent,
    facts::{self, fact},
    page::time,
    status::{Tone, dot, sentence},
    theme::{bar, card, title},
};

pub const OFF: &str = "Database maintenance is off. Set TASKBOT_API_DB_MAINTENANCE=1 for the API \
                       and the worker, then restart the backend.";
pub const NOT_INSTALLED: &str =
    "Database maintenance needs migration 011 and its grants on this database.";
const GUIDE: &str = "guides/operator-api-guide.md";

pub fn settings(ui: &mut Ui, screen: &Screen, intents: &mut Vec<Intent>) {
    let missing = match screen.access {
        Access::Unknown => return,
        Access::Off => Some(OFF),
        Access::NotInstalled => Some(NOT_INSTALLED),
        Access::Ready => None,
    };
    card(ui, |ui| {
        title(ui, "Administration", 16.);
        if let Some(text) = missing {
            let open = screen.open() == Some(Target::Tables);
            if !open || !notice(screen, Target::Tables) {
                ui.label(text);
            }
            if open {
                part(
                    ui,
                    screen,
                    Target::Tables,
                    "Initialize tables",
                    |_, _| {},
                    intents,
                );
            }
            guide(ui, intents);
            return;
        }
        ui.label(
            "Create the operator tables that are missing in the database TaskBot uses now. \
             Existing tables are not changed.",
        );
        part(
            ui,
            screen,
            Target::Tables,
            "Initialize tables",
            |_, _| {},
            intents,
        );
    });
}

/// `before` draws the other actions of the report in the same row. The re-sync is drawn only
/// when the backend offers it, so other installations see nothing new here.
pub fn report(
    ui: &mut Ui,
    screen: &Screen,
    run: Uuid,
    before: impl FnOnce(&mut Ui, &mut Vec<Intent>),
    intents: &mut Vec<Intent>,
) {
    let target = Target::Report(run);
    if screen.access == Access::Ready || notice(screen, target) || screen.open() == Some(target) {
        part(ui, screen, target, "Re-sync report", before, intents);
    } else {
        before(ui, intents);
    }
}

fn notice(screen: &Screen, target: Target) -> bool {
    screen.notice.as_ref().is_some_and(|n| n.target == target)
}

fn part(
    ui: &mut Ui,
    screen: &Screen,
    target: Target,
    label: &'static str,
    before: impl FnOnce(&mut Ui, &mut Vec<Intent>),
    intents: &mut Vec<Intent>,
) {
    let open = screen.open();
    bar(ui, |ui| {
        before(ui, intents);
        let ready = screen.access == Access::Ready && open.is_none() && !screen.busy();
        if ui.add_enabled(ready, egui::Button::new(label)).clicked() {
            intents.push(Intent::Maintenance(Action::Review(target)));
        }
        if let Some(text) = waiting(screen, target) {
            ui.spinner();
            ui.label(text);
        }
    });
    if let Some(other) = open.filter(|other| *other != target) {
        ui.weak(match other {
            Target::Tables => {
                "Wait for the table initialization in Settings, or cancel it there.".into()
            }
            Target::Report(run) => format!("Wait for the report of run {run}, or cancel it there."),
        });
    }
    if let Some(notice) = screen.notice.as_ref().filter(|n| n.target == target) {
        sentence(ui, notice.tone, &notice.text);
    }
    if screen.sent.is_some_and(|(sent, _)| sent == target) && !screen.busy() {
        action(ui, "Check what happened", Action::Check, intents);
    }
    if let Some(job) = &screen.job
        && job.target() == Some(target)
    {
        ui.add_space(4.);
        outcome(ui, screen, job, intents);
    }
    if let Some(review) = &screen.review
        && review.target() == target
    {
        confirm(ui, review, label, intents);
    }
}

fn waiting(screen: &Screen, here: Target) -> Option<&'static str> {
    match screen.active? {
        Kind::Describe(run) if here == Target::Report(run) => Some("Reading the run…"),
        Kind::Submit { target, .. } if here == target => Some("Sending the request…"),
        Kind::Cancel(_) if screen.open() == Some(here) => Some("Cancelling the request…"),
        _ => None,
    }
}

fn action(ui: &mut Ui, label: &str, action: Action, intents: &mut Vec<Intent>) {
    if ui.button(label).clicked() {
        intents.push(Intent::Maintenance(action));
    }
}

fn guide(ui: &mut Ui, intents: &mut Vec<Intent>) {
    if ui.button("Open the guide").clicked() {
        intents.push(Intent::OpenDoc(GUIDE));
    }
}

fn outcome(ui: &mut Ui, screen: &Screen, job: &Job, intents: &mut Vec<Intent>) {
    let (tone, title) = match job.status {
        Status::Queued => (Tone::Neutral, "Request queued"),
        Status::Running => (Tone::Neutral, "Request running"),
        Status::Succeeded => (Tone::Good, "Request finished"),
        Status::Failed => (Tone::Failed, "Request failed. Nothing was changed."),
        Status::Refused => (Tone::Warning, "Request refused. Nothing was changed."),
        Status::Expired => (Tone::Warning, "Request expired. Nothing was changed."),
        Status::Interrupted => (Tone::Warning, "Request interrupted. Nothing was changed."),
        Status::Cancelled => (Tone::Neutral, "Request cancelled. Nothing was changed."),
    };
    dot(ui, tone, title);
    match job.status {
        Status::Queued => {
            ui.label(format!(
                "The worker does it before the next run. Without a worker it ends on {}.",
                time(Some(job.expires_at))
            ));
            if job.waits > 0 {
                ui.weak(format!(
                    "Something else was busy. Tries so far: {}.",
                    job.waits
                ));
            }
        }
        Status::Succeeded => {
            if let Some(counts) = &job.report {
                report_counts(ui, job, counts);
            }
            if let Some(tables) = &job.tables {
                if tables.created == 0 {
                    ui.label("Both operator tables were already there. Nothing was changed.");
                } else {
                    ui.label(format!(
                        "Tables created: {}. Already there: {}.",
                        tables.created, tables.existing
                    ));
                    ui.label(
                        "A new table still needs the login rights of migration 004. Until then \
                         the API cannot read it.",
                    );
                    guide(ui, intents);
                }
            }
        }
        Status::Running | Status::Cancelled => {}
        _ => {
            ui.label(reason(job.result_code.as_deref().unwrap_or_default()));
        }
    }
    if job.open() {
        ui.horizontal_wrapped(|ui| {
            ui.add_enabled_ui(!screen.busy(), |ui| {
                action(ui, "Refresh status", Action::Refresh, intents);
                if job.status == Status::Queued {
                    action(ui, "Cancel request", Action::Cancel, intents);
                }
            });
        });
    }
}

fn report_counts(ui: &mut Ui, job: &Job, counts: &Counts) {
    let table = job
        .operator_table
        .as_deref()
        .unwrap_or("the operator table");
    ui.label(format!(
        "{} report rows compared with {table}.",
        counts.rows
    ));
    facts::list(
        ui,
        &[
            fact("Sales added", counts.sales_added.to_string()),
            fact("Statuses updated", counts.updated.to_string()),
            fact("Already known", counts.unchanged.to_string()),
            fact("Held back", counts.held.to_string()),
        ],
    );
    if counts.held > 0 {
        ui.label(
            "Held rows were not changed: the database may know them in another form, or somebody \
             removed the customer on purpose. Check a missing sale in Rekap Penjualan first.",
        );
    }
}

fn confirm(ui: &Ui, review: &Review, label: &'static str, intents: &mut Vec<Intent>) {
    let mut chosen = None;
    let modal = crate::theme::modal(ui.style(), "maintenance").show(ui.ctx(), |ui| {
        ui.set_max_width(500.);
        match review {
            Review::Tables => {
                title(ui, "Create the missing operator tables?", 20.);
                ui.label(
                    "TaskBot creates OPERATOR_1 and OPERATOR_2 in the database it uses now, as \
                     far as they are missing. Existing tables keep all their rows and quotas. No \
                     database is created.",
                );
            }
            Review::Report(from) => {
                title(ui, "Synchronize this report again?", 20.);
                facts::list(
                    ui,
                    &[
                        fact("Run", from.run.to_string()).code(),
                        fact("Report", &from.report).code(),
                        fact("Operator", &from.operator),
                        fact("Operator table", &from.table),
                    ],
                );
                ui.add_space(4.);
                ui.label(
                    "TaskBot compares every report row with this table. It stores a status that \
                     is missing, and adds a sale to the quota only when the database has no \
                     trace of it. A row in doubt is held back and stays as it is.",
                );
                ui.label("The report needs complete customer numbers.");
            }
        }
        ui.add_space(4.);
        ui.horizontal_wrapped(|ui| {
            let keep = ui.add(egui::Button::new("Keep as is").min_size(egui::vec2(96., 32.)));
            if just_opened(ui) {
                keep.request_focus();
            }
            if keep.clicked() {
                chosen = Some(Action::Close);
            }
            if ui.add(crate::action::primary(label)).clicked() {
                chosen = Some(Action::Confirm);
            }
        });
    });
    if chosen.is_none() && modal.should_close() {
        chosen = Some(Action::Close);
    }
    intents.extend(chosen.map(Intent::Maintenance));
}

/// True in the first pass of a review, to put the focus on the safe choice.
fn just_opened(ui: &Ui) -> bool {
    let id = egui::Id::new("maintenance-pass");
    let pass = ui.ctx().cumulative_pass_nr();
    let previous = ui.data_mut(|data| {
        let previous = data.get_temp::<u64>(id);
        data.insert_temp(id, pass);
        previous
    });
    previous.is_none_or(|previous| previous + 1 < pass)
}
