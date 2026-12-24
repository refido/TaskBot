use eframe::egui::{self, RichText, Ui};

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

/// The one action a view is about. Draw it with `ui.add` or `ui.add_enabled`.
pub(crate) fn primary(label: &str) -> Primary<'_> {
    Primary { label }
}

pub(crate) struct Primary<'a> {
    label: &'a str,
}

impl egui::Widget for Primary<'_> {
    fn ui(self, ui: &mut Ui) -> egui::Response {
        let dark = ui.visuals().dark_mode;
        let colors = theme::primary(dark);
        let resting = ui.visuals().widgets.clone();
        let widgets = &mut ui.visuals_mut().widgets;
        for (state, fill) in [
            (&mut widgets.inactive, colors.rest),
            (&mut widgets.hovered, colors.hover),
            (&mut widgets.active, colors.pressed),
        ] {
            state.weak_bg_fill = fill;
            state.bg_stroke = egui::Stroke::new(1.0_f32, colors.edge);
        }
        // Below other widgets egui would put a short label at the left edge of the button.
        let label = RichText::new(self.label).color(colors.label);
        let centered = (egui::Atom::grow(), label, egui::Atom::grow());
        let response = ui.add(egui::Button::new(centered).min_size(egui::vec2(96., 32.)));
        ui.visuals_mut().widgets = resting;
        // egui draws focus like a press. A ring with a gap tells them apart on every fill.
        if response.has_focus() {
            ui.painter().rect_stroke(
                response.rect.expand(3.),
                9.,
                egui::Stroke::new(2.0_f32, theme::accent(dark)),
                egui::StrokeKind::Outside,
            );
        }
        response
    }
}

#[test]
fn the_keyboard_focus_of_a_primary_button_is_a_ring_around_it() {
    use egui_kittest::{Harness, kittest::Queryable};
    for (theme, dark) in [(egui::Theme::Light, false), (egui::Theme::Dark, true)] {
        let mut h = Harness::builder().build_ui(move |ui| {
            theme::configure(ui.ctx());
            ui.ctx().set_theme(theme);
            ui.add_space(20.);
            ui.add(primary("Start"));
        });
        h.run();
        let button = h.get_by_label("Start").rect();
        let ring = |h: &Harness<'_>| {
            h.output().shapes.iter().any(|clipped| {
                matches!(&clipped.shape, egui::Shape::Rect(shape)
                    if shape.rect.contains_rect(button.expand(2.))
                        && shape.stroke.width >= 2.
                        && shape.stroke.color == theme::accent(dark))
            })
        };
        assert!(!ring(&h));
        h.get_by_label("Start").focus();
        h.run();
        assert!(ring(&h), "dark {dark}");
    }
}
