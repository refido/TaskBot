//! The Settings card, the state in the header and the one line a page shows in place of its
//! own reveal control.

use eframe::egui::{Checkbox, Ui};

use super::{Gate, Privacy, Status, Why};
use crate::{
    controller::Intent,
    number_visibility,
    status::{Tone, dot, sentence},
    theme::{card, hint, title},
};

pub(crate) const TOGGLE: &str = "Hide customer numbers on every page";
pub(crate) const HIDE_NOW: &str = "Hide numbers";
pub(crate) const OFF: &str = "Privacy mode off";

/// Tone and words for where the mode stands. The words carry the meaning.
fn standing(status: Status) -> (Tone, &'static str) {
    match status {
        Status::On => (
            Tone::Good,
            "On. Customer numbers stay hidden. A page can still show its own numbers when you ask \
             it to.",
        ),
        Status::Checking => (
            Tone::Neutral,
            "Off, but numbers stay hidden until the API says whether it masks them.",
        ),
        Status::Showing => (Tone::Warning, "Off. Pages show full customer numbers."),
        Status::Masked => (
            Tone::Warning,
            "Off, but numbers stay hidden: Customer-number masking is on in the API settings. \
             Recovery can still show one number at a time when you ask it to.",
        ),
        Status::Failed => (
            Tone::Failed,
            "Off, but numbers stay hidden: the API's masking setting could not be checked. \
             TaskBot tries again.",
        ),
        Status::Unwatched => (
            Tone::Failed,
            "On, and it cannot be turned off: TaskBot cannot notice when its window is hidden. No \
             page can show customer numbers. Restart TaskBot to try again.",
        ),
    }
}

/// The one place to turn the mode off.
pub(crate) fn settings(ui: &mut Ui, privacy: &Privacy, intents: &mut Vec<Intent>) {
    card(ui, |ui| {
        title(ui, "Privacy mode", 16.);
        let mut on = privacy.is_on();
        let toggle = Checkbox::new(&mut on, TOGGLE);
        if ui.add_enabled(privacy.allows_manual(), toggle).changed() {
            intents.push(Intent::Privacy(on));
        }
        let (tone, words) = standing(privacy.status());
        sentence(ui, tone, words);
        hint(
            ui,
            "Only for this window, and never saved. It turns on again when you lock TaskBot, \
             minimize or hide the window, or close TaskBot. It changes nothing in the API, its \
             Customer-number masking, the logs, the reports or the CLI.",
        );
    });
}

/// While numbers can be on screen, every page says so and offers the way back. The header
/// runs from right to left here, so the button comes first.
pub(crate) fn header(ui: &mut Ui, privacy: &Privacy, intents: &mut Vec<Intent>) {
    if privacy.is_on() {
        return;
    }
    if ui.button(HIDE_NOW).clicked() {
        intents.push(Intent::Privacy(true));
    }
    dot(ui, Tone::Warning, OFF);
}

/// Why a page has neither its numbers nor its own reveal control.
pub(crate) fn reason(why: Why) -> &'static str {
    match why {
        Why::Checking => {
            "Privacy mode is off. Numbers stay hidden until the API says whether it masks them."
        }
        Why::Failed => {
            "The API's masking setting could not be checked, so numbers stay hidden. TaskBot \
             tries again."
        }
        Why::Masked => {
            "Customer numbers stay hidden while Customer-number masking is on in Settings. Turn \
             it off there, then refresh this page."
        }
        Why::Outdated => {
            "The settings changed after these numbers were read. Load them again to show them."
        }
        Why::NotRead => "These rows were read without full customer numbers. Load them again.",
        Why::Stale => "These rows are no longer current. Refresh them to show customer numbers.",
        Why::Unwatched => {
            "Customer numbers stay hidden because TaskBot cannot notice when its window is hidden. \
             Restart TaskBot to try again."
        }
    }
}

/// The line that says why numbers on this page are shown or hidden. It is always one label,
/// so the widgets below keep their identity when the state changes.
pub(crate) fn line(ui: &mut Ui, gate: Gate, numbers: number_visibility::Page) {
    match gate {
        Gate::Manual => numbers.explain(ui),
        Gate::Shown => {
            let missing = numbers.explanation();
            ui.weak(missing.unwrap_or_else(|| {
                "Full customer numbers are shown because privacy mode is off.".into()
            }));
        }
        Gate::Hidden(why) => {
            ui.weak(reason(why));
        }
    }
}
