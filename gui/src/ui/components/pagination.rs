use eframe::egui::{self, Ui};

use crate::{
    controller::{BrowseIntent as Browse, Intent},
    read,
};

pub(crate) fn show(ui: &mut Ui, offset: usize, count: usize, intents: &mut Vec<Intent>) {
    ui.horizontal(|ui| {
        if ui
            .add_enabled(offset > 0, egui::Button::new("Previous page"))
            .clicked()
        {
            intents.push(Intent::Browse(Browse::Page(false)));
        }
        ui.label(format!("Page {}", offset / read::PAGE_SIZE + 1));
        if ui
            .add_enabled(count == read::PAGE_SIZE, egui::Button::new("Next page"))
            .clicked()
        {
            intents.push(Intent::Browse(Browse::Page(true)));
        }
    });
}
