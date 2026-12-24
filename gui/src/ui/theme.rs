use eframe::egui::{self, Color32, Ui};
const SPACE: f32 = 8.;

/// One colour for both themes. Every colour of the GUI is named here or in `brand.rs`, so a
/// contrast test can read it and a palette change stays in one place.
const fn pick(dark: bool, light: (u8, u8, u8), night: (u8, u8, u8)) -> Color32 {
    let (r, g, b) = if dark { night } else { light };
    Color32::from_rgb(r, g, b)
}

pub fn accent(dark: bool) -> Color32 {
    pick(dark, (59, 100, 116), (127, 175, 192))
}
pub fn border(dark: bool) -> Color32 {
    pick(dark, (227, 229, 232), (46, 59, 72))
}
pub fn sidebar(dark: bool) -> Color32 {
    pick(dark, (250, 250, 251), (23, 33, 43))
}
fn ink(dark: bool) -> Color32 {
    pick(dark, (28, 35, 41), (232, 237, 241))
}
fn weak_ink(dark: bool) -> Color32 {
    pick(dark, (62, 79, 93), (192, 206, 217))
}
/// What pages lie on.
fn pane(dark: bool) -> Color32 {
    pick(dark, (243, 244, 246), (19, 27, 36))
}
/// Cards, dialogs and the header.
fn surface(dark: bool) -> Color32 {
    pick(dark, (255, 255, 255), (31, 43, 55))
}
fn field(dark: bool) -> Color32 {
    pick(dark, (255, 255, 255), (19, 27, 36))
}
/// The edge of fields, checkboxes and buttons: at least 3:1 on a card and on the page.
fn control_edge(dark: bool) -> Color32 {
    pick(dark, (124, 138, 150), (104, 124, 143))
}
fn control_fill(dark: bool) -> Color32 {
    pick(dark, (238, 242, 245), (42, 57, 72))
}
fn tint(dark: bool) -> Color32 {
    pick(dark, (227, 236, 239), (36, 57, 74))
}
fn banner(dark: bool) -> Color32 {
    pick(dark, (255, 244, 206), (67, 53, 25))
}
pub(crate) fn good(dark: bool) -> Color32 {
    pick(dark, (18, 117, 70), (99, 204, 154))
}
pub(crate) fn warning(dark: bool) -> Color32 {
    pick(dark, (154, 92, 0), (255, 189, 92))
}
pub(crate) fn failed(dark: bool) -> Color32 {
    pick(dark, (184, 54, 63), (255, 135, 140))
}
/// The second operator in a chart; the first one has the accent.
pub(crate) fn second_series(dark: bool) -> Color32 {
    pick(dark, (190, 111, 31), (238, 176, 87))
}
/// Where text and values will stand once they are loaded.
pub(crate) fn placeholder(dark: bool) -> Color32 {
    pick(dark, (227, 231, 235), (46, 60, 74))
}

/// The one filled button of a view: at rest, under the pointer and pressed. The fill is the
/// same in both themes; in the dark one its edge, not its fill, stands out from the card.
#[derive(Clone, Copy)]
pub(crate) struct Primary {
    pub rest: Color32,
    pub hover: Color32,
    pub pressed: Color32,
    pub edge: Color32,
    pub label: Color32,
}

pub(crate) fn primary(dark: bool) -> Primary {
    Primary {
        rest: accent(false),
        hover: pick(dark, (51, 87, 102), (70, 116, 134)),
        pressed: pick(dark, (43, 74, 87), (43, 74, 87)),
        edge: accent(dark),
        label: Color32::WHITE,
    }
}

const RADIUS: u8 = 8;
/// About 75 characters of body text.
const MEASURE: f32 = 620.;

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
        let ink = ink(dark);
        let accent = accent(dark);
        style.visuals.hyperlink_color = accent;
        style.visuals.weak_text_color = Some(weak_ink(dark));
        style.visuals.error_fg_color = failed(dark);
        style.visuals.warn_fg_color = warning(dark);
        style.visuals.selection.stroke = egui::Stroke::new(1.5_f32, accent);
        style.spacing.button_padding = egui::vec2(10., 5.);
        style.text_styles.insert(
            egui::TextStyle::Heading,
            egui::FontId::new(20., title_face.clone()),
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
        style.visuals.widgets.inactive.bg_stroke.color = control_edge(dark);
        style.visuals.extreme_bg_color = field(dark);
        style.visuals.widgets.inactive.bg_fill = field(dark);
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
        style.visuals.widgets.inactive.weak_bg_fill = control_fill(dark);
        style.visuals.widgets.hovered.bg_stroke = egui::Stroke::new(1.5_f32, accent);
        style.spacing.item_spacing = egui::vec2(SPACE, SPACE);
        style.visuals.panel_fill = pane(dark);
        style.visuals.window_fill = surface(dark);
        style.visuals.selection.bg_fill = tint(dark);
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
    egui::Frame::new()
        .fill(banner(ui.visuals().dark_mode))
        .corner_radius(6)
        .inner_margin(egui::Margin::symmetric(12, 8))
        .show(ui, |ui| {
            ui.set_min_width(ui.available_width());
            strong(ui, text);
        });
}

/// Text in the semibold title face. Emphasis comes from weight, never from colour alone.
pub(crate) fn title(ui: &mut Ui, text: impl Into<String>, size: f32) -> egui::Response {
    let text = title_text(ui, text, size);
    ui.label(text)
}

fn title_text(ui: &Ui, text: impl Into<String>, size: f32) -> egui::RichText {
    let family = egui::TextStyle::Heading.resolve(ui.style()).family;
    egui::RichText::new(text)
        .font(egui::FontId::new(size, family))
        .strong()
}

/// The text of `strong`, for a widget that draws it beside something else.
pub(crate) fn strong_text(ui: &Ui, text: impl Into<String>) -> egui::RichText {
    title_text(ui, text, 14.)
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

/// The name of a page, with what the owner can do there beside it. The actions keep their
/// reading order and wrap below the name in a narrow window.
pub(crate) fn page_title(ui: &mut Ui, text: &str, actions: impl FnOnce(&mut Ui)) {
    bar(ui, |ui| {
        title(ui, text, 26.);
        ui.add_space(SPACE);
        actions(ui);
    });
    ui.add_space(SPACE / 2.);
}

/// Text that explains something. On a wide screen it stays as narrow as a readable line.
pub(crate) fn prose(ui: &mut Ui, text: impl Into<egui::RichText>) -> egui::Response {
    ui.vertical(|ui| {
        ui.set_max_width(ui.available_width().min(MEASURE));
        ui.label(text.into())
    })
    .inner
}

/// `prose` for help and context that is less important than the values around it.
pub(crate) fn hint(ui: &mut Ui, text: &str) -> egui::Response {
    prose(ui, egui::RichText::new(text).weak())
}

/// A row of labels and controls. Labels line up with the controls from the first one on.
pub(crate) fn bar<R>(ui: &mut Ui, content: impl FnOnce(&mut Ui) -> R) -> R {
    let resting = ui.spacing().interact_size.y;
    ui.spacing_mut().interact_size.y = 27.;
    let inner = ui.horizontal_wrapped(content).inner;
    ui.spacing_mut().interact_size.y = resting;
    inner
}

/// How much of something is done. The words beside it say the same.
pub(crate) fn meter(ui: &mut Ui, fraction: f32) {
    let dark = ui.visuals().dark_mode;
    let size = egui::vec2(ui.available_width(), 8.);
    let (track, _) = ui.allocate_exact_size(size, egui::Sense::hover());
    ui.painter().rect_filled(track, 4., border(dark));
    let mut fill = track;
    fill.set_width(track.width() * fraction.clamp(0., 1.));
    ui.painter().rect_filled(fill, 4., accent(dark));
}

/// Space around the content of a modal.
pub(crate) fn modal(style: &egui::Style, id: &str) -> egui::Modal {
    egui::Modal::new(egui::Id::new(id.to_owned())).frame(egui::Frame::popup(style).inner_margin(20))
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

#[cfg(test)]
mod tests {
    use super::*;

    /// The contrast of WCAG 2, from 1 to 21.
    fn contrast(a: Color32, b: Color32) -> f32 {
        let light = |color: Color32| {
            let part = |value: u8| {
                let value = f32::from(value) / 255.;
                if value <= 0.04045 {
                    value / 12.92
                } else {
                    ((value + 0.055) / 1.055).powf(2.4)
                }
            };
            0.2126 * part(color.r()) + 0.7152 * part(color.g()) + 0.0722 * part(color.b())
        };
        let (a, b) = (light(a) + 0.05, light(b) + 0.05);
        a.max(b) / a.min(b)
    }

    type Token = (&'static str, fn(bool) -> Color32);

    fn at_least(wanted: f32, front: &[Token], back: &[Token]) {
        for dark in [false, true] {
            for (name, color) in front {
                for (on, ground) in back {
                    let ratio = contrast(color(dark), ground(dark));
                    assert!(ratio >= wanted, "{name} on {on}, dark {dark}: {ratio:.2}");
                }
            }
        }
    }

    #[test]
    fn text_is_readable_on_its_grounds_in_both_themes() {
        let page: [Token; 3] = [("page", pane), ("card", surface), ("striped row", sidebar)];
        let words: [Token; 6] = [
            ("ink", ink),
            ("weak ink", weak_ink),
            ("link", accent),
            ("good", good),
            ("warning", warning),
            ("failed", failed),
        ];
        at_least(4.5, &words, &page);
        let controls: [Token; 2] = [("button", control_fill), ("selected row", tint)];
        at_least(4.5, &words[..2], &controls);
        at_least(4.5, &words[..1], &[("banner", banner)]);
    }

    /// `tint` is also the ground of a row under the pointer. Pages draw a status there as a dot
    /// beside words in ink. As coloured words, the light warning would have only 4.48.
    #[test]
    fn status_dots_are_visible_on_every_ground_in_both_themes() {
        let dots: [Token; 4] = [
            ("good", good),
            ("warning", warning),
            ("failed", failed),
            ("neutral", weak_ink),
        ];
        let grounds: [Token; 4] = [
            ("page", pane),
            ("card", surface),
            ("striped row", sidebar),
            ("row under the pointer", tint),
        ];
        at_least(3., &dots, &grounds);
    }

    #[test]
    fn edges_and_focus_are_visible_in_both_themes() {
        let grounds: [Token; 2] = [("page", pane), ("card", surface)];
        let edges: [Token; 2] = [("field edge", control_edge), ("focus", accent)];
        at_least(3., &edges, &grounds);
        at_least(
            3.,
            &edges[1..],
            &[("button", control_fill), ("pressed", tint)],
        );
        at_least(3., &[("primary edge", |dark| primary(dark).edge)], &grounds);
    }

    #[test]
    fn the_primary_button_looks_different_in_each_state_and_keeps_its_label_readable() {
        for dark in [false, true] {
            let colors = primary(dark);
            let fills = [colors.rest, colors.hover, colors.pressed];
            for (place, fill) in fills.iter().enumerate() {
                assert!(contrast(colors.label, *fill) >= 4.5, "{fill:?}");
                for other in &fills[place + 1..] {
                    assert!(contrast(*fill, *other) >= 1.15, "{fill:?} {other:?}");
                }
            }
        }
    }

    /// The colours that egui really draws with come from the tokens above.
    #[test]
    fn the_style_uses_the_tokens() {
        let context = egui::Context::default();
        configure(&context);
        for theme in [egui::Theme::Light, egui::Theme::Dark] {
            let dark = theme == egui::Theme::Dark;
            let visuals = &context.style_of(theme).visuals;
            assert_eq!(visuals.window_fill, surface(dark));
            assert_eq!(visuals.panel_fill, pane(dark));
            assert_eq!(visuals.error_fg_color, failed(dark));
            assert_eq!(visuals.warn_fg_color, warning(dark));
            assert_eq!(visuals.weak_text_color(), weak_ink(dark));
            let resting = visuals.widgets.inactive.bg_stroke;
            assert_eq!(resting.color, control_edge(dark));
            assert_eq!(visuals.widgets.active.bg_stroke.color, accent(dark));
        }
    }

    /// A colour in a page would escape the tests above and a change of the palette.
    #[test]
    fn colours_are_named_only_in_the_theme_and_the_brand() {
        fn walk(folder: &std::path::Path, found: &mut Vec<String>) {
            for entry in std::fs::read_dir(folder).unwrap() {
                let path = entry.unwrap().path();
                if path.is_dir() {
                    walk(&path, found);
                    continue;
                }
                if path.ends_with("ui/theme.rs") || path.ends_with("ui/brand.rs") {
                    continue;
                }
                for (line, text) in std::fs::read_to_string(&path).unwrap().lines().enumerate() {
                    let named = text.split("Color32::").skip(1).any(|rest| {
                        rest.starts_with("from_")
                            || (rest.starts_with(|c: char| c.is_ascii_uppercase())
                                && !rest.starts_with("PLACEHOLDER")
                                && !rest.starts_with("TRANSPARENT"))
                    });
                    if named || text.contains("hex_color!") {
                        found.push(format!("{}:{}", path.display(), line + 1));
                    }
                }
            }
        }
        let mut found = Vec::new();
        let source = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("src");
        walk(&source, &mut found);
        assert_eq!(found, Vec::<String>::new());
    }
}
