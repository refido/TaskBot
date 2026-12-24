use crate::{
    controller::Intent,
    model::{Model, Page},
    theme,
};
use eframe::egui::{self, Ui, vec2};

const SEPARATOR: f32 = 8.;
/// The groups of the labelled sidebar: the space above a group name, and the name.
const GROUPS: f32 = 3.;
const GROUP_SPACE: f32 = 6.;
const GROUP_NAME: f32 = 18.;

fn compact(ctx: &egui::Context) -> bool {
    ctx.data(|d| d.get_temp(egui::Id::new("compact-navigation")))
        .unwrap_or_else(|| ctx.content_rect().width() < 800.)
}

pub fn toggle(ui: &mut Ui) {
    let rail = compact(ui.ctx());
    let label = if rail {
        "Expand navigation"
    } else {
        "Collapse navigation"
    };
    let r = ui.add(egui::Button::new("").frame(false).min_size(vec2(32., 32.)));
    r.widget_info(|| egui::WidgetInfo::labeled(egui::WidgetType::Button, true, label));
    for y in [-5., 0., 5.] {
        let c = r.rect.center() + vec2(0., y);
        ui.painter().line_segment(
            [c - vec2(9., 0.), c + vec2(9., 0.)],
            (2., ui.style().interact(&r).text_color()),
        );
    }
    if r.on_hover_text(label).clicked() {
        ui.ctx()
            .data_mut(|d| d.insert_temp(egui::Id::new("compact-navigation"), !rail));
    }
}

pub fn show(ctx: &egui::Context, model: &Model, intents: &mut Vec<Intent>) {
    let compact = compact(ctx);
    let panel = egui::SidePanel::left(if compact { "rail" } else { "nav" }).resizable(!compact);
    let panel = if compact {
        panel.exact_width(56.)
    } else {
        panel.default_width(208.).width_range(200.0..=300.0)
    };
    panel
        .frame(
            egui::Frame::new()
                .fill(theme::sidebar(ctx.style().visuals.dark_mode))
                .inner_margin(8),
        )
        .show(ctx, |ui| {
            // The rail shows every page at the smallest window height. A scroll bar would lie on
            // top of the icons there. The sidebar makes room for the backend panel the same way.
            let (gap, groups, lowest) = if compact {
                (2., 2. * SEPARATOR, 26.)
            } else {
                let gap = ui.spacing().item_spacing.y;
                (gap, GROUPS * (GROUP_SPACE + GROUP_NAME + gap), 28.)
            };
            ui.spacing_mut().item_spacing.y = gap;
            let space = ui.available_height() - groups;
            let row = (space / Page::ALL.len() as f32 - gap)
                .floor()
                .clamp(lowest, 36.);
            egui::ScrollArea::vertical().show(ui, |ui| {
                for page in Page::ALL {
                    let group = match page {
                        Page::Dashboard => Some("Operations"),
                        Page::QueuePreview => Some("Customer data"),
                        Page::Settings => Some("Administration"),
                        _ => None,
                    };
                    match group {
                        Some(_) if compact && page != Page::Dashboard => {
                            ui.add(egui::Separator::default().spacing(SEPARATOR - 2.));
                        }
                        Some(group) if !compact => {
                            ui.add_space(GROUP_SPACE);
                            ui.horizontal(|ui| {
                                ui.add_space(6.);
                                ui.label(egui::RichText::new(group).size(12.5).weak());
                            });
                        }
                        _ => {}
                    }
                    let selected = model.unlocked && model.page == page;
                    let enabled = model.unlocked && !model.dedupe.writing;
                    let r = ui.add_enabled(
                        enabled,
                        egui::Button::new("")
                            .selected(selected)
                            .stroke(egui::Stroke::NONE)
                            .frame(selected)
                            .min_size(vec2(ui.available_width(), row)),
                    );
                    r.widget_info(|| {
                        egui::WidgetInfo::labeled(egui::WidgetType::Button, enabled, page.label())
                    });
                    let center = r.rect.left_center() + vec2(20., 0.);
                    icon(ui, center, page);
                    if selected {
                        ui.painter().vline(
                            r.rect.left() + 2.,
                            r.rect.y_range().shrink(7.),
                            (3., theme::accent(ui.visuals().dark_mode)),
                        );
                    }
                    if !compact {
                        let color = if enabled {
                            ui.style().interact(&r).text_color()
                        } else {
                            ui.visuals().weak_text_color()
                        };
                        ui.painter().text(
                            center + vec2(22., 0.),
                            egui::Align2::LEFT_CENTER,
                            page.label(),
                            egui::TextStyle::Button.resolve(ui.style()),
                            color,
                        );
                    }
                    if r.clicked() {
                        intents.push(Intent::Navigate(page));
                    }
                    if r.has_focus() {
                        ui.painter().rect_stroke(
                            r.rect,
                            6.,
                            (1.5, theme::accent(ui.visuals().dark_mode)),
                            egui::StrokeKind::Inside,
                        );
                    }
                    if compact {
                        r.on_hover_text(page.label());
                    }
                }
            });
        });
}

// Local 16-point paths keep icons consistent across Windows font versions.
fn icon(ui: &Ui, c: egui::Pos2, page: Page) {
    let p = ui.painter();
    let stroke = egui::Stroke::new(1.5_f32, theme::accent(ui.visuals().dark_mode));
    let at = |x: f32, y: f32| c + vec2(x, y);
    let line = |x, y, a, b| {
        p.line_segment([at(x, y), at(a, b)], stroke);
    };
    let rect = |x, y, w, h| {
        p.rect_stroke(
            egui::Rect::from_min_size(at(x, y), vec2(w, h)),
            1.,
            stroke,
            egui::StrokeKind::Middle,
        );
    };
    let circle = |x, y, r| {
        p.circle_stroke(at(x, y), r, stroke);
    };
    match page {
        Page::Dashboard => {
            for x in [-7., 1.] {
                for y in [-7., 1.] {
                    rect(x, y, 6., 6.);
                }
            }
        }
        Page::Operators => {
            circle(0., -4., 3.);
            line(-6., 6., -4., 2.);
            line(-4., 2., 4., 2.);
            line(4., 2., 6., 6.);
        }
        Page::Batches => {
            rect(-7., -6., 14., 12.);
            line(-7., -2., 7., -2.);
            line(-2., 2., 2., 2.);
        }
        Page::Runs => {
            line(-5., -7., 6., 0.);
            line(6., 0., -5., 7.);
            line(-5., 7., -5., -7.);
        }
        Page::QueuePreview => {
            for y in [-5., 0., 5.] {
                line(-7., y, -5., y);
                line(-2., y, 7., y);
            }
        }
        Page::DailyList => {
            rect(-7., -5., 14., 12.);
            line(-7., -1., 7., -1.);
            for x in [-4., 4.] {
                line(x, -7., x, -3.);
            }
        }
        Page::CustomerSearch => {
            circle(-2., -2., 5.);
            line(2., 2., 7., 7.);
        }
        Page::Recovery => {
            circle(0., 0., 7.);
            line(0., -4., 0., 0.);
            line(0., 0., 4., 2.);
        }
        Page::Deduplication => {
            rect(-7., -7., 9., 9.);
            rect(-2., -2., 9., 9.);
        }
        Page::Settings => {
            for (x, y) in [(-3., -5.), (3., 0.), (-1., 5.)] {
                line(-7., y, x - 2., y);
                circle(x, y, 2.);
                line(x + 2., y, 7., y);
            }
        }
        Page::ShopTools => {
            circle(-3., 3., 3.5);
            line(-0.5, 0.5, 7., -7.);
            line(3., -3., 6., 0.);
            line(6., -6., 8., -4.);
        }
        Page::Help => {
            circle(0., 0., 7.);
            line(0., -4., 0., -3.);
            line(0., -1., 0., 4.);
        }
        Page::Setup => {
            line(-7., 0., -2., 5.);
            line(-2., 5., 7., -5.);
        }
    }
}
