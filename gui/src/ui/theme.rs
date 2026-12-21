use eframe::egui::{self, Color32, Ui};
const SPACE: f32 = 8.;
pub fn accent(dark: bool) -> Color32 {
    if dark {
        Color32::from_rgb(127, 175, 192)
    } else {
        Color32::from_rgb(59, 100, 116)
    }
}
pub fn border(dark: bool) -> Color32 {
    if dark {
        Color32::from_rgb(46, 59, 72)
    } else {
        Color32::from_rgb(227, 229, 232)
    }
}
pub fn sidebar(dark: bool) -> Color32 {
    if dark {
        Color32::from_rgb(23, 33, 43)
    } else {
        Color32::from_rgb(250, 250, 251)
    }
}
const RADIUS: u8 = 8;

pub fn configure(context: &egui::Context) {
    let mut title_face = egui::FontFamily::Proportional;
    // Use the local Windows UI faces without redistributing system fonts.
    #[cfg(windows)]
    if let Some(root) = std::env::var_os("SystemRoot") {
        let dir = std::path::PathBuf::from(root).join("Fonts");
        let mut fonts = egui::FontDefinitions::default();
        let body = egui::FontFamily::Proportional;
        for (file, name) in [
            ("segoeui.ttf", "Segoe UI"),
            ("seguisb.ttf", "Segoe UI Semibold"),
        ] {
            if let Ok(bytes) = std::fs::read(dir.join(file)) {
                fonts
                    .font_data
                    .insert(name.into(), egui::FontData::from_owned(bytes).into());
                if file == "seguisb.ttf" {
                    title_face = egui::FontFamily::Name(name.into());
                    fonts
                        .families
                        .insert(title_face.clone(), fonts.families[&body].clone());
                }
                fonts
                    .families
                    .get_mut(&title_face)
                    .unwrap()
                    .insert(0, name.into());
            }
        }
        context.set_fonts(fonts);
    }
    for theme in [egui::Theme::Light, egui::Theme::Dark] {
        let dark = theme == egui::Theme::Dark;
        let mut style = (*context.style_of(theme)).clone();
        let ink = if dark {
            Color32::from_rgb(232, 237, 241)
        } else {
            Color32::from_rgb(28, 35, 41)
        };
        let accent = accent(dark);
        style.visuals.hyperlink_color = accent;
        style.visuals.weak_text_color = Some(if dark {
            Color32::from_rgb(192, 206, 217)
        } else {
            Color32::from_rgb(62, 79, 93)
        });
        style.visuals.selection.stroke = egui::Stroke::new(1.5_f32, accent);
        style.spacing.button_padding = egui::vec2(10., 5.);
        style.text_styles.insert(
            egui::TextStyle::Heading,
            egui::FontId::new(23., title_face.clone()),
        );
        for role in [egui::TextStyle::Body, egui::TextStyle::Button] {
            style
                .text_styles
                .insert(role, egui::FontId::proportional(14.));
        }
        style
            .text_styles
            .insert(egui::TextStyle::Small, egui::FontId::proportional(12.));
        style.spacing.button_padding.y = 4.;
        style.visuals.disabled_alpha = 0.65;
        for state in [
            &mut style.visuals.widgets.noninteractive,
            &mut style.visuals.widgets.inactive,
            &mut style.visuals.widgets.hovered,
            &mut style.visuals.widgets.active,
        ] {
            state.fg_stroke.color = ink;
            state.bg_stroke = egui::Stroke::new(1.0_f32, border(dark));
        }
        // Fields and checkboxes need a visible edge; resting cards keep the quiet one.
        style.visuals.widgets.inactive.bg_stroke.color = if dark {
            Color32::from_rgb(92, 110, 126)
        } else {
            Color32::from_rgb(158, 168, 177)
        };
        let field = if dark {
            Color32::from_rgb(19, 27, 36)
        } else {
            Color32::WHITE
        };
        style.visuals.extreme_bg_color = field;
        style.visuals.widgets.inactive.bg_fill = field;
        // A bar with its own space. A floating one covers the last column and the card edge.
        style.spacing.scroll = egui::style::ScrollStyle {
            // A bar with its own space that never covers content. Only a "floating" bar can
            // have a handle softer than text, and the solid style's handle is barely visible.
            bar_width: 9.,
            floating_width: 9.,
            floating_allocated_width: 14.,
            foreground_color: true,
            dormant_handle_opacity: 0.45,
            active_handle_opacity: 0.6,
            interact_handle_opacity: 0.85,
            dormant_background_opacity: 0.5,
            active_background_opacity: 0.7,
            interact_background_opacity: 0.9,
            ..egui::style::ScrollStyle::floating()
        };
        style.spacing.icon_width = 18.;
        style.spacing.icon_width_inner = 11.;
        style.visuals.widgets.inactive.weak_bg_fill = if dark {
            Color32::from_rgb(42, 57, 72)
        } else {
            Color32::from_rgb(238, 242, 245)
        };
        style.visuals.widgets.hovered.bg_stroke = egui::Stroke::new(1.5_f32, accent);
        style.spacing.item_spacing = egui::vec2(SPACE, SPACE);
        style.visuals.panel_fill = if dark {
            Color32::from_rgb(19, 27, 36)
        } else {
            Color32::from_rgb(243, 244, 246)
        };
        style.visuals.window_fill = if dark {
            Color32::from_rgb(31, 43, 55)
        } else {
            Color32::WHITE
        };
        style.visuals.selection.bg_fill = if dark {
            Color32::from_rgb(36, 57, 74)
        } else {
            Color32::from_rgb(227, 236, 239)
        };
        style.visuals.widgets.hovered.corner_radius = egui::CornerRadius::same(6);
        style.visuals.widgets.inactive.corner_radius = egui::CornerRadius::same(6);
        style.visuals.widgets.active.corner_radius = egui::CornerRadius::same(6);
        // egui draws a focused control as active: an accent ring on a light tint, with the
        // label still in ink. `strong` text uses the same ink, so it never looks like a link.
        style.visuals.widgets.active.bg_stroke = egui::Stroke::new(2.0_f32, accent);
        style.visuals.widgets.active.weak_bg_fill = style.visuals.selection.bg_fill;
        style.visuals.widgets.active.bg_fill = style.visuals.selection.bg_fill;
        style.visuals.widgets.open.weak_bg_fill = style.visuals.selection.bg_fill;
        style.visuals.widgets.open.fg_stroke.color = ink;
        style.visuals.widgets.open.corner_radius = egui::CornerRadius::same(6);
        context.set_style_of(theme, style);
    }
}

/// A full-width notice that must not be missed. The text carries the meaning; colour only helps.
pub(crate) fn warning_banner(ui: &mut Ui, text: &str) {
    let fill = if ui.visuals().dark_mode {
        Color32::from_rgb(67, 53, 25)
    } else {
        Color32::from_rgb(255, 244, 206)
    };
    egui::Frame::new()
        .fill(fill)
        .corner_radius(6)
        .inner_margin(egui::Margin::symmetric(12, 8))
        .show(ui, |ui| {
            ui.set_min_width(ui.available_width());
            strong(ui, text);
        });
}

/// Text in the semibold title face. Emphasis comes from weight, never from colour alone.
pub(crate) fn title(ui: &mut Ui, text: impl Into<String>, size: f32) -> egui::Response {
    let family = egui::TextStyle::Heading.resolve(ui.style()).family;
    ui.label(
        egui::RichText::new(text)
            .font(egui::FontId::new(size, family))
            .strong(),
    )
}

pub(crate) fn strong(ui: &mut Ui, text: impl Into<String>) -> egui::Response {
    title(ui, text, 14.)
}

/// One choice of a few, drawn on the page itself. Every choice has the edge of a button, so the
/// ones not chosen do not look like plain text.
pub(crate) fn option(ui: &mut Ui, selected: bool, text: &str) -> egui::Response {
    let mut label = egui::RichText::new(text);
    if selected {
        label = label.strong();
    }
    let mut button = egui::Button::selectable(selected, label).frame_when_inactive(true);
    if selected {
        button = button.stroke(ui.visuals().selection.stroke);
    }
    ui.add(button)
}

/// Like `option`, for a draft value.
pub(crate) fn option_value<T: PartialEq>(
    ui: &mut Ui,
    value: &mut T,
    choice: T,
    text: &str,
) -> egui::Response {
    let mut response = option(ui, *value == choice, text);
    if response.clicked() && *value != choice {
        *value = choice;
        response.mark_changed();
    }
    response
}

/// A row of labels and controls. Labels line up with the controls from the first one on.
pub(crate) fn bar<R>(ui: &mut Ui, content: impl FnOnce(&mut Ui) -> R) -> R {
    let resting = ui.spacing().interact_size.y;
    ui.spacing_mut().interact_size.y = 27.;
    let inner = ui.horizontal_wrapped(content).inner;
    ui.spacing_mut().interact_size.y = resting;
    inner
}

/// Space around the content of a modal.
pub(crate) fn modal(ui: &Ui, id: &str) -> egui::Modal {
    egui::Modal::new(egui::Id::new(id.to_owned()))
        .frame(egui::Frame::popup(ui.style()).inner_margin(20))
}

pub(crate) fn card(ui: &mut Ui, content: impl FnOnce(&mut Ui)) {
    egui::Frame::new()
        .fill(ui.visuals().window_fill)
        .stroke(egui::Stroke::new(1.0_f32, border(ui.visuals().dark_mode)))
        .corner_radius(RADIUS)
        .inner_margin(16)
        .show(ui, |ui| {
            ui.set_min_width(ui.available_width());
            // Columns justify their content, which stretches the spaces in wrapped text.
            ui.with_layout(egui::Layout::top_down(egui::Align::LEFT), content);
        });
}
