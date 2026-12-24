//! The dialog itself. The shell draws it above every page.

use eframe::egui::{self, Ui};

use super::{Action, Dialog, MAX_PASSPHRASE, Step};
use crate::{
    controller::Intent,
    status::sentence,
    theme::{bar, strong},
};

pub const OFF: &str = "Owner actions are off, so nothing was started. Create the owner \
                       passphrase first, then restart the backend.";
pub const NOT_INSTALLED: &str = "Owner actions need migration 012 and its grant on this database. \
                                 Nothing was started.";
pub const ARRIVED: &str = "The request arrived, so its job exists. Nothing was sent again.";
pub const NOT_ARRIVED: &str = "The request did not start anything, and it cannot start later.";
/// A number is sent once at most, and no other page or window may find it.
pub const FORGOTTEN: &str = "TaskBot has forgotten the customer number. Close this and enter it \
                             again for another try.";
const GUIDE: &str = "guides/operator-api-guide.md";
const WIDTH: f32 = 460.;
/// What stays free of the window: the frame of the modal and a rim around it.
const MARGIN: f32 = 72.;
/// The buttons stay below the part that scrolls in a small window.
const BUTTONS: f32 = 44.;

pub fn show(ui: &Ui, dialog: &mut Dialog, intents: &mut Vec<Intent>) {
    if !dialog.open() {
        return;
    }
    let mut chosen = None;
    let modal = crate::theme::modal(ui, "owner-action").show(ui.ctx(), |ui| {
        let window = ui.ctx().content_rect().size();
        ui.set_width(WIDTH.min(window.x - MARGIN));
        let entered = egui::ScrollArea::vertical()
            .max_height(window.y - MARGIN - BUTTONS)
            .show(ui, |ui| content(ui, dialog))
            .inner;
        ui.add_space(4.);
        chosen = buttons(ui, dialog, entered, intents);
    });
    // Escape and a click beside the dialog must not hide that an action may have started.
    let open = matches!(
        dialog.step,
        Step::Sending | Step::Unanswered | Step::Checking
    );
    if chosen.is_none() && modal.should_close() {
        if !open {
            chosen = Some(Action::Close);
        } else if dialog.step == Step::Unanswered {
            // egui takes the focus away on Escape. The check gets it back.
            dialog.focus = true;
        }
    }
    intents.extend(chosen.map(Intent::OwnerAction));
}

/// True when the owner pressed Enter in the passphrase.
fn content(ui: &mut Ui, dialog: &mut Dialog) -> bool {
    let Some(ask) = &dialog.ask else {
        return false;
    };
    ui.heading(ask.title);
    for consequence in ask.effect.lines() {
        ui.label(consequence);
    }
    egui::Grid::new("owner-action-target")
        .num_columns(2)
        .spacing([16., 6.])
        .show(ui, |ui| {
            let day = ask.day.map(|day| day.to_string());
            let operator = Some(ask.operator.clone());
            for (caption, value) in [("Operator", operator), ("Day", day)] {
                if let Some(value) = value {
                    strong(ui, caption);
                    ui.add(egui::Label::new(value).wrap());
                    ui.end_row();
                }
            }
        });
    ui.add_space(4.);
    if let Some((tone, text)) = &dialog.message {
        sentence(ui, *tone, text);
    }
    match dialog.step {
        Step::Typing => fields(ui, dialog),
        Step::Asking => progress(ui, "Preparing the confirmation…"),
        Step::Sending => progress(ui, "Sending the request…"),
        Step::Checking => progress(ui, "Checking…"),
        Step::Unanswered => {
            ui.label("Checking starts nothing.");
            false
        }
        Step::Stopped { .. } => {
            if dialog.locked {
                let minutes = dialog.left().as_secs().div_ceil(60);
                let unit = if minutes == 1 { "minute" } else { "minutes" };
                ui.label(format!("You can try again in {minutes} {unit}."));
            }
            if dialog.forgot() {
                ui.label(FORGOTTEN);
            }
            false
        }
        Step::Closed | Step::Found => false,
    }
}

fn buttons(
    ui: &mut Ui,
    dialog: &mut Dialog,
    entered: bool,
    intents: &mut Vec<Intent>,
) -> Option<Action> {
    let start = dialog.ask.as_ref()?.start;
    let mut chosen = None;
    bar(ui, |ui| {
        let (safe, main) = match dialog.step {
            Step::Closed | Step::Asking | Step::Typing | Step::Sending => {
                ("Cancel", Some((start, Action::Confirm)))
            }
            Step::Unanswered | Step::Checking => {
                ("Close", Some(("Check what happened", Action::Check)))
            }
            Step::Stopped { .. } if dialog.repeats() => {
                ("Close", Some(("Try again", Action::Again)))
            }
            Step::Found | Step::Stopped { .. } => ("Close", None),
        };
        let idle = dialog.step != Step::Sending;
        let keep = ui.add_enabled(idle, egui::Button::new(safe).min_size(egui::vec2(96., 32.)));
        // A field takes the focus itself. Everywhere else it goes to the safe choice. After a
        // lost answer that is the check: Enter must not close the only warning.
        let focus = std::mem::take(&mut dialog.focus) || dialog.step == Step::Asking;
        if focus && dialog.step != Step::Unanswered {
            keep.request_focus();
        }
        if keep.clicked() {
            chosen = Some(Action::Close);
        }
        if let Some((label, action)) = main {
            let ready = match dialog.step {
                Step::Typing => dialog.missing().is_none(),
                Step::Unanswered => true,
                Step::Stopped { .. } => !dialog.locked,
                _ => false,
            };
            let button = ui.add_enabled(ready, crate::action::primary(label));
            if focus && dialog.step == Step::Unanswered {
                button.request_focus();
            }
            if ready && (button.clicked() || entered) {
                chosen = Some(action);
            }
        }
        if dialog.step == (Step::Stopped { again: false }) && ui.button("Open the guide").clicked()
        {
            intents.push(Intent::OpenDoc(GUIDE));
        }
    });
    chosen
}

fn progress(ui: &mut Ui, text: &str) -> bool {
    ui.horizontal(|ui| {
        ui.spinner();
        ui.label(text);
    });
    false
}

/// True when the owner pressed Enter in the passphrase.
fn fields(ui: &mut Ui, dialog: &mut Dialog) -> bool {
    if let Some(challenge) = &dialog.challenge {
        let label = ui.label("Type this text to confirm:");
        ui.add(
            egui::Label::new(egui::RichText::new(&challenge.confirmation_text).monospace())
                .selectable(false)
                .wrap(),
        );
        let field = egui::TextEdit::singleline(&mut dialog.typed)
            .id_salt("owner-action-text")
            .char_limit(200)
            .desired_width(f32::INFINITY);
        let field = ui.add(field).labelled_by(label.id);
        if std::mem::take(&mut dialog.focus) {
            field.request_focus();
        }
        ui.add_space(4.);
    }
    let label = ui.label("Owner passphrase");
    let id = egui::Id::new("owner-action-passphrase");
    let mut edit = egui::TextEdit::singleline(&mut *dialog.passphrase)
        .id(id)
        .password(true)
        .char_limit(MAX_PASSPHRASE)
        .desired_width(f32::INFINITY)
        .show(ui);
    let field = edit.response.labelled_by(label.id);
    // The dialog holds the only copy between frames.
    edit.state.clear_undoer();
    edit.state.store(ui.ctx(), id);
    if let Some(missing) = dialog.missing() {
        ui.weak(missing);
    }
    let left = dialog.left().as_secs();
    ui.weak(format!(
        "This confirmation ends in {}:{:02}.",
        left / 60,
        left % 60
    ));
    field.lost_focus() && ui.input(|input| input.key_pressed(egui::Key::Enter))
}
