use eframe::egui::{self, Color32, Ui};

#[derive(Clone, Copy)]
pub(crate) enum Tone {
    Good,
    Warning,
    Failed,
    Neutral,
}

pub(crate) fn tone_color(ui: &Ui, tone: Tone) -> Color32 {
    match (ui.visuals().dark_mode, tone) {
        (false, Tone::Good) => Color32::from_rgb(18, 117, 70),
        (true, Tone::Good) => Color32::from_rgb(99, 204, 154),
        (false, Tone::Warning) => Color32::from_rgb(154, 92, 0),
        (true, Tone::Warning) => Color32::from_rgb(255, 189, 92),
        (false, Tone::Failed) => Color32::from_rgb(184, 54, 63),
        (true, Tone::Failed) => Color32::from_rgb(255, 135, 140),
        (_, Tone::Neutral) => ui.visuals().weak_text_color(),
    }
}

pub(crate) fn dot(ui: &mut Ui, tone: Tone, label: impl Into<egui::WidgetText>) {
    let color = tone_color(ui, tone);
    ui.horizontal(|ui| {
        let (rect, _) = ui.allocate_exact_size(egui::vec2(8.0, 14.0), egui::Sense::hover());
        ui.painter().circle_filled(rect.center(), 3.5, color);
        ui.label(label);
    });
}

/// Like `dot`, for a sentence: a long one wraps beside its dot.
pub(crate) fn sentence(ui: &mut Ui, tone: Tone, text: &str) {
    let color = tone_color(ui, tone);
    ui.horizontal_top(|ui| {
        let height = ui.text_style_height(&egui::TextStyle::Body);
        let (rect, _) = ui.allocate_exact_size(egui::vec2(8., height), egui::Sense::hover());
        ui.painter().circle_filled(rect.center(), 3.5, color);
        ui.vertical(|ui| ui.label(text));
    });
}
