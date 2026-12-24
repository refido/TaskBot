//! The card in Shop tools that starts a Rekap capture and says how the last one ended.

use eframe::egui::{self, Ui};

use super::{Action, Doing, Job, LONGEST, Screen, folder, reason, stopped};
use crate::{
    action::{blocked, primary},
    calendar,
    controller::Intent,
    page::time,
    read::{Data, Operator},
    session_export::{
        Access, Runs, State,
        view::{known, others, pick, progress},
    },
    status::{Tone, dot, sentence},
    theme::{bar, card, prose, title},
};

pub const OFF: &str = "Rekap capture is off. It needs the owner passphrase, and \
                       TASKBOT_API_REKAP_CAPTURE=1 for the API and the worker. Then restart the \
                       backend.";
pub const NOT_INSTALLED: &str =
    "Rekap capture needs migrations 011 and 012 and their grants on this database.";
pub const NO_FOLDER: &str =
    "The capture's folder could not be opened. You may have deleted it already.";
const GUIDE: &str = "guides/operator-api-guide.md";
const START: &str = "Start Rekap capture";

/// What the owner confirms.
pub fn effect(runs: Runs, search: bool) -> String {
    let mut text = String::from(
        "TaskBot signs in to the shop as this operator in a new browser. That signs out every \
         other session of the account, also a manual sale in your own browser.\n\
         After the sign-in it only reads. It opens the report pages of this day and sends no \
         request that could change something.\n\
         Only you start a capture (DEC-051). Review its files before you share them.",
    );
    if search {
        text += "\nIt searches the customer number that you entered and counts the rows that the \
                 shop shows. It does not open the customer. TaskBot sends the number to the worker \
                 once and never stores it.";
    }
    if runs.queued {
        text += "\nThis operator has a queued run. It starts after the capture and signs in again.";
    }
    if runs.others {
        text += "\nAnother operator is selling now. The capture starts after that, and it expires \
                 when it cannot start within five minutes.";
    }
    text
}

pub fn show(ui: &mut Ui, screen: &mut Screen, data: Option<&Data>, intents: &mut Vec<Intent>) {
    let operators = match data {
        Some(Data::Operators(rows)) => Some(rows.as_slice()),
        _ => None,
    };
    card(ui, |ui| content(ui, screen, operators, intents));
}

fn push(intents: &mut Vec<Intent>, action: Action) {
    intents.push(Intent::RekapCapture(action));
}

fn content(
    ui: &mut Ui,
    screen: &mut Screen,
    operators: Option<&[Operator]>,
    intents: &mut Vec<Intent>,
) {
    title(ui, "Rekap capture", 16.);
    prose(
        ui,
        "Read the shop's report pages of one operator and one day, and keep how they are built \
         as files on this PC, without customer data.",
    );
    match (screen.access, operators) {
        (Access::Unknown, _) => progress(ui, "Checking whether the backend can capture…"),
        (Access::Off, _) => ended(ui, OFF, intents),
        (Access::NotInstalled, _) => ended(ui, NOT_INSTALLED, intents),
        (Access::Ready, None) => progress(ui, "Reading the operators…"),
        (Access::Ready, Some(operators)) => start(ui, screen, operators, intents),
    }
    if let Some((tone, text)) = &screen.notice {
        sentence(ui, *tone, text);
    }
    if let Some(job) = &screen.job {
        ui.add_space(4.);
        outcome(ui, job, screen.local, intents);
    }
}

fn ended(ui: &mut Ui, text: &str, intents: &mut Vec<Intent>) {
    prose(ui, text);
    bar(ui, |ui| {
        if ui.button("Open the capture guide").clicked() {
            intents.push(Intent::OpenDoc(GUIDE));
        }
        if ui.button("Check capture again").clicked() {
            push(intents, Action::Refresh);
        }
    });
}

fn start(ui: &mut Ui, screen: &mut Screen, operators: &[Operator], intents: &mut Vec<Intent>) {
    if known(screen.operator.as_deref(), operators).is_none() {
        screen.operator = None;
    }
    let idle = !screen.busy() && !screen.open();
    bar(ui, |ui| {
        let chosen = screen.operator.as_deref();
        if let Some(picked) = pick(ui, "Operator to capture", chosen, operators, idle) {
            push(intents, Action::Choose(picked));
        }
        ui.add_enabled_ui(idle, |ui| ui.horizontal(|ui| day(ui, screen)));
    });
    others(ui, operators);
    ui.add_enabled_ui(idle, |ui| search(ui, screen));
    let missing = screen.missing().filter(|_| idle);
    blocked(ui, missing.as_deref());
    bar(ui, |ui| {
        let ready = idle && missing.is_none();
        if ui.add_enabled(ready, primary(START)).clicked() {
            push(intents, Action::Start);
        }
        if let Some(Doing::Looking(_)) = &screen.active {
            ui.spinner();
            ui.label("Checking the runs before the capture…");
        }
    });
}

fn day(ui: &mut Ui, screen: &mut Screen) {
    let Some((first, last)) = screen.days() else {
        return;
    };
    let caption = ui.label("WIB day");
    ui.add(
        egui::TextEdit::singleline(&mut screen.day)
            .hint_text("YYYY-MM-DD")
            .desired_width(102.)
            .char_limit(10),
    )
    .labelled_by(caption.id);
    let range = calendar::Range {
        from: Some(first),
        to: Some(last),
        grey: "A capture takes a day of the last 31 days.",
    };
    if let Some(day) = calendar::pick(ui, "WIB day", &screen.day, last, &range) {
        screen.day = day.to_string();
    }
}

fn search(ui: &mut Ui, screen: &mut Screen) {
    let asks = ui.checkbox(&mut screen.searches, "Search one customer number");
    if asks.changed() && !screen.searches {
        zeroize::Zeroize::zeroize(&mut *screen.number);
    }
    if !screen.searches {
        return;
    }
    bar(ui, |ui| {
        let caption = ui.label("Customer number");
        let id = egui::Id::new("rekap-capture-number");
        let mut edit = egui::TextEdit::singleline(&mut *screen.number)
            .id(id)
            .password(true)
            .char_limit(LONGEST)
            .desired_width(180.)
            .show(ui);
        edit.response.labelled_by(caption.id);
        // The screen holds the only copy between frames.
        edit.state.clear_undoer();
        edit.state.store(ui.ctx(), id);
    });
    ui.weak("TaskBot sends the number to the worker once, and never shows or stores it.");
}

fn outcome(ui: &mut Ui, job: &Job, local: bool, intents: &mut Vec<Intent>) {
    let whole = job.counts.as_ref().is_some_and(|counts| !counts.incomplete);
    let (tone, title) = match job.state {
        State::Queued => (Tone::Neutral, "Capture queued"),
        State::Running => (Tone::Neutral, "Capture running"),
        State::Succeeded if whole => (Tone::Good, "Capture finished"),
        State::Succeeded => (Tone::Warning, "Capture incomplete"),
        State::Failed => (Tone::Failed, "Capture failed"),
        State::Refused => (Tone::Warning, "Capture refused"),
        State::Expired => (Tone::Warning, "Capture expired"),
        State::Interrupted => (Tone::Warning, "Capture interrupted"),
    };
    let search = if job.search { " · with a search" } else { "" };
    dot(
        ui,
        tone,
        format!("{title} · {} · {}{search}", job.operator_id, job.day),
    );
    match job.state {
        State::Queued => {
            ui.label(format!(
                "The worker starts the capture between two runs. If it cannot start before {}, it \
                 expires.",
                time(Some(job.expires_at))
            ));
        }
        State::Running => {
            ui.label(
                "The worker signs in to the shop and opens the report pages. This can take some \
                 minutes.",
            );
        }
        State::Succeeded => stored(ui, job, local, intents),
        State::Failed | State::Refused | State::Expired | State::Interrupted => {
            ui.label(reason(job.result_code.as_deref().unwrap_or_default()));
            if let Some(hits) = job.leak_hits.as_ref().filter(|hits| !hits.is_empty()) {
                let found: Vec<_> = hits
                    .iter()
                    .map(|(check, count)| format!("{} {count}", check.replace('_', " ")))
                    .collect();
                ui.label(format!("Found: {}.", found.join(", ")));
            }
            ui.label(match job.state {
                State::Refused | State::Expired => {
                    "TaskBot did not sign in, and stored no capture."
                }
                // The browser may have come as far as the sign-in.
                _ => {
                    "TaskBot keeps no files of the capture, and does not try again by itself. It may \
                     have signed in before it ended, which signs out every other session of the \
                     account."
                }
            });
        }
    }
}

fn counted(count: u64, one: &str, many: &str) -> String {
    format!("{count} {}", if count == 1 { one } else { many })
}

/// The files are there, also of a capture that stopped early.
fn stored(ui: &mut Ui, job: &Job, local: bool, intents: &mut Vec<Intent>) {
    if let Some(counts) = &job.counts {
        if counts.incomplete {
            let why = stopped(&counts.stopped_reason);
            ui.label(format!(
                "It stopped early: {why}. The files show how far it came."
            ));
        }
        ui.label(format!(
            "{} and {} recorded. {} that could change something did not leave the browser.",
            counted(counts.pages, "page", "pages"),
            counted(counts.requests, "request", "requests"),
            counted(counts.blocked_non_get, "request", "requests"),
        ));
        if job.search {
            ui.label(match counts.search_rows {
                Some(rows) => format!("The search showed {}.", counted(rows, "row", "rows")),
                None => "The search gave no clear answer.".into(),
            });
        }
    }
    let Some(name) = &job.capture_name else {
        return;
    };
    let place = format!(r"{}\{name}", folder::SHOWN);
    ui.add(egui::Label::new(egui::RichText::new(place).monospace()).wrap());
    ui.label("Review both files before you share them. They stay until you delete them.");
    if local {
        bar(ui, |ui| {
            if ui.button("Open capture folder").clicked() {
                push(intents, Action::OpenFolder(name.clone()));
            }
        });
    }
}
