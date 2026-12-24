//! Quiet shapes where rows and values will stand, shown only before the first answer. The
//! words beside them carry the meaning, so a screen reader hears one sentence and no shapes.
//! They do not move: an animation would repaint the window for as long as the API is silent.
use eframe::egui::{self, Sense, Ui, vec2};

use crate::theme;

const LINE: f32 = 12.;

/// A bar as wide as the text it stands for.
pub(crate) fn line(ui: &mut Ui, width: f32) {
    let size = vec2(width.min(ui.available_width()), LINE);
    let (rect, _) = ui.allocate_exact_size(size, Sense::hover());
    let color = theme::placeholder(ui.visuals().dark_mode);
    ui.painter().rect_filled(rect, 4., color);
}

/// Lines of different length, for a card with text and values.
pub(crate) fn lines(ui: &mut Ui, count: usize) {
    ui.scope(|ui| {
        ui.spacing_mut().item_spacing.y = 12.;
        for index in 0..count {
            let part = [0.45, 0.7, 0.58, 0.36][index % 4];
            line(ui, ui.available_width().min(480.) * part);
        }
    });
}

/// A card with the shape of a table. `text` says what is being read.
pub(crate) fn table(ui: &mut Ui, text: &str) {
    theme::card(ui, |ui| {
        ui.weak(text);
        let space = ui.available_width();
        let columns = (space / 180.).floor().clamp(2., 6.) as usize;
        let width = space / columns as f32;
        let dark = ui.visuals().dark_mode;
        let (head, _) = ui.allocate_exact_size(vec2(space, 33.), Sense::hover());
        ui.painter()
            .rect_filled(head, 3., ui.visuals().selection.bg_fill);
        for row in 0..5 {
            let (rect, _) = ui.allocate_exact_size(vec2(space, 27.), Sense::hover());
            for column in 0..columns {
                let part = [0.62, 0.44, 0.7, 0.52][(row + column * 3) % 4];
                let place = egui::pos2(
                    rect.left() + column as f32 * width + 6.,
                    rect.center().y - LINE / 2.,
                );
                let bar = egui::Rect::from_min_size(place, vec2(width * part, LINE));
                ui.painter().rect_filled(bar, 4., theme::placeholder(dark));
            }
        }
    });
}

/// A card for one record or a short list.
pub(crate) fn card(ui: &mut Ui, text: &str) {
    theme::card(ui, |ui| {
        ui.weak(text);
        ui.add_space(4.);
        lines(ui, 5);
    });
}

#[test]
fn a_skeleton_says_what_it_waits_for_and_adds_no_other_node() {
    use egui_kittest::{
        Harness,
        kittest::{By, Queryable},
    };
    for width in [320., 1900.] {
        let mut h = Harness::builder()
            .with_size(vec2(width, 600.))
            .build_ui(|ui| {
                theme::configure(ui.ctx());
                table(ui, "Loading…");
                card(ui, "Reading reports…");
            });
        h.run();
        // A label also has nodes for the runs of its text.
        let spoken = By::new().role(eframe::egui::accesskit::Role::Label);
        assert_eq!(h.query_all(spoken).count(), 2, "one for each skeleton");
        assert!(h.get_by_label("Loading…").rect().right() < width);
    }
}
