//! The page Shop tools: one card that starts an export, and one with what is still stored.

use eframe::egui::{self, Ui};

use super::{Access, Action, Doing, Export, Job, Runs, Screen, State, folder, reason};
use crate::{
    action::primary,
    controller::Intent,
    facts::{self, fact},
    page::time,
    read::{Data, Operator},
    status::{Tone, dot, sentence},
    theme::{bar, card, prose, strong, title},
};

pub const OFF: &str = "Session export is off. It needs the owner passphrase, and \
                       TASKBOT_API_SESSION_EXPORT=1 for the API and the worker. Then restart the \
                       backend.";
pub const NOT_INSTALLED: &str =
    "Session export needs migrations 011 and 012 and their grants on this database.";
pub const NO_FOLDER: &str = "The folder could not be opened. The export may be deleted already.";
const GUIDE: &str = "guides/operator-api-guide.md";

/// What the owner confirms.
pub fn effect(runs: Runs) -> String {
    let mut text = String::from(
        "TaskBot signs in to the shop as this operator in a new browser. That signs out every \
         other session of the account, also a manual sale in your own browser.\n\
         The cookies and the storage of the new session go to a private folder on this PC. \
         Whoever has these files can use the account. While it runs, TaskBot deletes them after \
         24 hours, or when a newer export of the operator replaces them.",
    );
    if runs.queued {
        text += "\nThis operator has a queued run. It starts after the export and signs in again.";
    }
    if runs.others {
        text += "\nAnother operator is selling now. The export starts after that, and it expires \
                 when it cannot start within five minutes.";
    }
    text
}

pub fn show(ui: &mut Ui, screen: &Screen, data: Option<&Data>, intents: &mut Vec<Intent>) {
    let operators = match data {
        Some(Data::Operators(rows)) => Some(rows.as_slice()),
        _ => None,
    };
    card(ui, |ui| export(ui, screen, operators, intents));
    if screen.access == Access::Ready {
        card(ui, |ui| stored(ui, screen, intents));
    }
}

fn push(intents: &mut Vec<Intent>, action: Action) {
    intents.push(Intent::SessionExport(action));
}

pub fn progress(ui: &mut Ui, text: &str) {
    ui.horizontal(|ui| {
        ui.spinner();
        ui.label(text);
    });
}

fn export(ui: &mut Ui, screen: &Screen, operators: Option<&[Operator]>, intents: &mut Vec<Intent>) {
    title(ui, "Session export", 16.);
    prose(
        ui,
        "Sign in to the shop as one operator, and keep the cookies and the storage of that \
         session as files on this PC.",
    );
    match screen.access {
        Access::Unknown => progress(ui, "Checking whether the backend can do this…"),
        Access::Off => ended(ui, OFF, intents),
        Access::NotInstalled => ended(ui, NOT_INSTALLED, intents),
        Access::Ready => start(ui, screen, operators, intents),
    }
    if let Some((tone, text)) = &screen.notice {
        sentence(ui, *tone, text);
    }
    if let Some(job) = &screen.job {
        ui.add_space(4.);
        outcome(ui, job);
    }
}

fn ended(ui: &mut Ui, text: &str, intents: &mut Vec<Intent>) {
    prose(ui, text);
    bar(ui, |ui| {
        if ui.button("Open the guide").clicked() {
            intents.push(Intent::OpenDoc(GUIDE));
        }
        if ui.button("Check again").clicked() {
            push(intents, Action::Refresh);
        }
    });
}

fn start(ui: &mut Ui, screen: &Screen, operators: Option<&[Operator]>, intents: &mut Vec<Intent>) {
    let Some(operators) = operators else {
        progress(ui, "Reading the operators…");
        return;
    };
    let chosen = known(screen.operator.as_deref(), operators);
    let idle = !screen.busy() && !screen.open();
    bar(ui, |ui| {
        if let Some(picked) = pick(ui, "Operator", chosen, operators, idle) {
            push(intents, Action::Choose(picked));
        }
    });
    others(ui, operators);
    bar(ui, |ui| {
        let ready = idle && chosen.is_some();
        if ui.add_enabled(ready, primary("Export session")).clicked() {
            push(intents, Action::Export);
        }
        if let Some(Doing::Looking(_)) = &screen.active {
            ui.spinner();
            ui.label("Checking the runs…");
        }
    });
}

/// Whether TaskBot can sign in to the shop as this operator.
fn usable(row: &&Operator) -> bool {
    row.active && row.has_credentials
}

/// The chosen operator, while it is still one that can sign in.
pub fn known<'a>(chosen: Option<&'a str>, operators: &[Operator]) -> Option<&'a str> {
    chosen.filter(|id| operators.iter().filter(usable).any(|row| row.id == *id))
}

/// The list of the operators that can sign in. Returns the one that the owner picked.
pub fn pick(
    ui: &mut Ui,
    caption: &str,
    chosen: Option<&str>,
    operators: &[Operator],
    idle: bool,
) -> Option<String> {
    let mut picked = None;
    let label = ui.label(caption);
    ui.add_enabled_ui(idle, |ui| {
        egui::ComboBox::from_id_salt(caption)
            .width(180.)
            .truncate()
            .selected_text(chosen.unwrap_or("Choose an operator"))
            .show_ui(ui, |ui| {
                for row in operators.iter().filter(usable) {
                    let name = format!("{} · {}", row.id, row.name);
                    if ui
                        .selectable_label(chosen == Some(row.id.as_str()), name)
                        .clicked()
                    {
                        picked = Some(row.id.clone());
                    }
                }
            })
            .response
            .labelled_by(label.id);
    });
    picked
}

/// Why an operator may be missing in the list.
pub fn others(ui: &mut Ui, operators: &[Operator]) {
    if !operators.iter().all(|row| usable(&row)) {
        ui.weak("Operators that are inactive or have no stored credentials are not in this list.");
    }
}

fn outcome(ui: &mut Ui, job: &Job) {
    let (tone, title) = match job.state {
        State::Queued => (Tone::Neutral, "Export queued"),
        State::Running => (Tone::Neutral, "Export running"),
        State::Succeeded => (Tone::Good, "Export finished"),
        State::Failed => (Tone::Failed, "Export failed"),
        State::Refused => (Tone::Warning, "Export refused"),
        State::Expired => (Tone::Warning, "Export expired"),
        State::Interrupted => (Tone::Warning, "Export interrupted"),
    };
    dot(ui, tone, format!("{title} · {}", job.operator_id));
    match job.state {
        State::Queued => {
            ui.label(format!(
                "The worker starts it between two runs. If it cannot start before {}, it expires.",
                time(Some(job.expires_at))
            ));
        }
        State::Running => {
            ui.label("The worker signs in to the shop. This can take some minutes.");
        }
        State::Succeeded => {
            ui.label("The files are in the list below.");
        }
        State::Failed | State::Refused | State::Expired | State::Interrupted => {
            ui.label(reason(job.result_code.as_deref().unwrap_or_default()));
            ui.label(match job.state {
                State::Refused | State::Expired => "TaskBot did not sign in, and stored no files.",
                // The browser may have come as far as the sign-in.
                _ => {
                    "TaskBot keeps no files of it, and does not try again by itself. It may have signed \
                     in before it ended, which signs out every other session of the account."
                }
            });
        }
    }
}

fn stored(ui: &mut Ui, screen: &Screen, intents: &mut Vec<Intent>) {
    title(ui, "Exports on this PC", 16.);
    if let Some((tone, text)) = &screen.listed {
        sentence(ui, *tone, text);
    }
    match &screen.exports {
        // The sentence above says why.
        None if screen.listed.is_some() => {}
        None => {
            ui.weak("Reading the exports…");
            crate::skeleton::lines(ui, 4);
        }
        Some(exports) if exports.is_empty() => {
            ui.weak("No session export is stored. One export per operator is kept, for 24 hours.");
        }
        Some(exports) => {
            for (index, export) in exports.iter().enumerate() {
                if index > 0 {
                    ui.separator();
                }
                ui.push_id(&export.export_name, |ui| row(ui, screen, export, intents));
            }
        }
    }
}

fn counted(count: u64, one: &str, many: &str) -> String {
    format!("{count} {}", if count == 1 { one } else { many })
}

fn row(ui: &mut Ui, screen: &Screen, export: &Export, intents: &mut Vec<Intent>) {
    let counts = &export.counts;
    strong(ui, &export.operator_id);
    prose(
        ui,
        format!(
            "Made {}. TaskBot deletes it after {}.",
            time(Some(export.created_at)),
            time(Some(export.expires_at))
        ),
    );
    let kept = format!(
        "{} with {}, {} from {}, and {}.",
        counted(export.files.len() as u64, "file", "files"),
        counted(counts.cookie_count, "cookie", "cookies"),
        counted(
            counts.local_storage_items + counts.session_storage_items,
            "storage item",
            "storage items"
        ),
        counted(counts.storage_origins, "site", "sites"),
        counted(counts.xhr_count, "recorded request", "recorded requests"),
    );
    prose(ui, kept);
    let name = &export.export_name;
    if let Some((operator, made)) = folder::parts(name) {
        let place = format!(r"{}\{operator}\{made}", folder::SHOWN);
        facts::list(ui, &[fact("Folder", place).code()]);
    }
    if screen.discard.as_ref() == Some(name) {
        ui.label("Delete these files now? A new export needs another sign-in.");
        bar(ui, |ui| {
            let keep = ui.button("Keep them");
            if just_asked(ui, name) {
                keep.request_focus();
            }
            if keep.clicked() {
                push(intents, Action::Discard(None));
            }
            if ui.button("Delete files").clicked() {
                push(intents, Action::Delete);
            }
        });
        return;
    }
    bar(ui, |ui| {
        if screen.local {
            let open = ui.add_enabled(!screen.busy(), egui::Button::new("Open folder"));
            if open.clicked() {
                push(intents, Action::OpenFolder(name.clone()));
            }
        }
        let delete = ui.add_enabled(!screen.busy(), egui::Button::new("Delete now"));
        if delete.clicked() {
            push(intents, Action::Discard(Some(name.clone())));
        }
        if screen.active == Some(Doing::Deleting(name.clone())) {
            ui.spinner();
            ui.label("Deleting…");
        }
    });
}

/// True in the first pass of a question, to put the focus on the safe choice.
fn just_asked(ui: &Ui, name: &str) -> bool {
    let id = egui::Id::new(("session-export-pass", name));
    let pass = ui.ctx().cumulative_pass_nr();
    let previous = ui.data_mut(|data| {
        let previous = data.get_temp::<u64>(id);
        data.insert_temp(id, pass);
        previous
    });
    previous.is_none_or(|previous| previous + 1 < pass)
}
