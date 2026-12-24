//! The rows of a form: the name in one column, its control right beside it, help below it.
use eframe::egui::{self, Ui};

const NAME: f32 = 190.;
const WIDEST: f32 = 640.;
/// The least room for a control beside its name.
const CONTROL: f32 = 170.;

/// Limits a form to a width at which names and controls stay together.
pub(crate) fn show(ui: &mut Ui, content: impl FnOnce(&mut Ui)) {
    ui.vertical(|ui| {
        ui.set_max_width(ui.available_width().min(WIDEST));
        ui.spacing_mut().item_spacing.y = 12.;
        content(ui);
    });
}

/// One row. `control` gets the name, so it can say what it is labelled by.
pub(crate) fn row<R>(
    ui: &mut Ui,
    name: &str,
    control: impl FnOnce(&mut Ui, &egui::Response) -> R,
) -> R {
    let narrow = ui.available_width() < NAME + CONTROL;
    let layout = if narrow {
        egui::Layout::top_down(egui::Align::LEFT)
    } else {
        egui::Layout::left_to_right(egui::Align::Center)
    };
    let size = egui::vec2(ui.available_width(), if narrow { 0. } else { 27. });
    ui.allocate_ui_with_layout(size, layout, |ui| {
        ui.spacing_mut().item_spacing.y = 4.;
        // A picker is as tall as a field, so both line up with their name.
        ui.spacing_mut().interact_size.y = 27.;
        let label = if narrow {
            ui.label(name)
        } else {
            let left = ui.cursor().left();
            let label = ui.label(name);
            ui.add_space((left + NAME - ui.cursor().left()).max(0.));
            label
        };
        control(ui, &label)
    })
    .inner
}
