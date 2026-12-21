use eframe::egui::{self, Color32, RichText, Ui};

use crate::theme;

/// Why the buttons beside this line are disabled. Nothing is drawn when they are not.
pub(crate) fn blocked(ui: &mut Ui, reason: Option<&str>) {
    if let Some(reason) = reason {
        ui.weak(reason);
    } else {
        // Widgets below keep their identity, and so the keyboard focus, when the line appears.
        ui.skip_ahead_auto_ids(1);
    }
}

pub(crate) fn primary(label: &'static str) -> egui::Button<'static> {
    egui::Button::new(RichText::new(label).color(Color32::WHITE))
        .fill(theme::accent(false))
        .min_size(egui::vec2(96.0, 32.0))
}
