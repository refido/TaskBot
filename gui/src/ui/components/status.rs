use eframe::egui::{self, Color32, Ui};

#[derive(Clone, Copy)]
pub(crate) enum Tone {
    Good,
    Warning,
    Failed,
    Neutral,
}

pub(crate) fn tone_color(ui: &Ui, tone: Tone) -> Color32 {
    let dark = ui.visuals().dark_mode;
    match tone {
        Tone::Good => crate::theme::good(dark),
        Tone::Warning => crate::theme::warning(dark),
        Tone::Failed => crate::theme::failed(dark),
        Tone::Neutral => ui.visuals().weak_text_color(),
    }
}

/// The dot stands left of its words, also in a layout that runs from right to left.
pub(crate) fn dot(ui: &mut Ui, tone: Tone, label: impl Into<egui::WidgetText>) {
    let color = tone_color(ui, tone);
    let marker = |ui: &mut Ui| {
        let (rect, _) = ui.allocate_exact_size(egui::vec2(8.0, 14.0), egui::Sense::hover());
        ui.painter().circle_filled(rect.center(), 3.5, color);
    };
    ui.horizontal(|ui| {
        if ui.layout().prefer_right_to_left() {
            ui.label(label);
            marker(ui);
        } else {
            marker(ui);
            ui.label(label);
        }
    });
}

/// Like `dot`, for a sentence: a long one wraps beside its dot.
pub(crate) fn sentence(ui: &mut Ui, tone: Tone, text: impl Into<egui::WidgetText>) {
    let color = tone_color(ui, tone);
    ui.horizontal_top(|ui| {
        let height = ui.text_style_height(&egui::TextStyle::Body);
        let (rect, _) = ui.allocate_exact_size(egui::vec2(8., height), egui::Sense::hover());
        ui.painter().circle_filled(rect.center(), 3.5, color);
        ui.vertical(|ui| ui.label(text));
    });
}
