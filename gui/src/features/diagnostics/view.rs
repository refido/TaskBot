//! The read-only **Diagnostics** card for Settings (LG1).
//!
//! Shown only when the API returned the levels. A 404 (switch off) hides it and
//! leaves Settings as it was. The card has no control: levels change in the
//! configuration on this PC.

use eframe::egui::Ui;

use crate::{
    diagnostics::{CHANGE_NOTE, FAILED_NOTE, Reading, SOURCE_NOTE, State, TITLE, rows},
    status::{Tone, dot, sentence},
    theme::card,
};

/// Returns whether the card was drawn, so the caller can skip spacing when hidden.
pub fn show(ui: &mut Ui, reading: &Reading) -> bool {
    match reading {
        Reading::Loading | Reading::Hidden => false,
        Reading::Failed => {
            card(ui, |ui| {
                crate::theme::title(ui, TITLE, 16.);
                dot(ui, Tone::Neutral, FAILED_NOTE);
            });
            true
        }
        Reading::Loaded(levels) => {
            card(ui, |ui| {
                crate::theme::title(ui, TITLE, 16.);
                let Some(rows) = rows(levels) else {
                    dot(ui, Tone::Neutral, FAILED_NOTE);
                    return;
                };
                crate::theme::hint(ui, SOURCE_NOTE);
                for row in rows {
                    let tone = match row.state {
                        State::Neutral => Tone::Neutral,
                        State::Configured => Tone::Good,
                        State::Invalid => Tone::Failed,
                    };
                    sentence(ui, tone, row.text);
                }
                crate::theme::hint(ui, CHANGE_NOTE);
            });
            true
        }
    }
}
