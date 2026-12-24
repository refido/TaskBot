//! Names with their values. Each value stands right beside its name, names line up in one
//! column, and a wide card gets a second or third column instead of a long gap.
use eframe::egui::{self, RichText, Ui};

use crate::{
    status::{Tone, tone_color},
    theme,
};

/// Narrower than this, a name and its value no longer read as one line.
const COLUMN: f32 = 300.;
const WIDEST: f32 = 520.;
/// A single column has room for a path or a sentence: nothing stands to its right.
const ALONE: f32 = 760.;
const GAP: f32 = 32.;
/// Wider than this, the eye loses the row between the first and the last column.
const MOST: f32 = 960.;
const ROW: f32 = 6.;

pub(crate) struct Fact<'a> {
    name: &'a str,
    value: String,
    tone: Option<Tone>,
    code: bool,
    whole: Option<&'static str>,
}

pub(crate) fn fact(name: &str, value: impl Into<String>) -> Fact<'_> {
    Fact {
        name,
        value: value.into(),
        tone: None,
        code: false,
        whole: None,
    }
}

impl Fact<'_> {
    /// A state: its dot stands before the words.
    pub(crate) fn tone(self, tone: Tone) -> Self {
        Self {
            tone: Some(tone),
            ..self
        }
    }

    /// An ID, a path or an address.
    pub(crate) fn code(self) -> Self {
        Self { code: true, ..self }
    }

    /// A screen reader hears the name, `joint` and the value as one text. For evidence with
    /// many missing values, where "Unavailable" alone says nothing.
    pub(crate) fn whole(self, joint: &'static str) -> Self {
        Self {
            whole: Some(joint),
            ..self
        }
    }
}

/// The facts in reading order: down the first column, then down the next one.
pub(crate) fn show(ui: &mut Ui, facts: &[Fact]) {
    columns(ui, facts, 3);
}

/// One column, for a narrow panel or a few facts that belong together.
pub(crate) fn list(ui: &mut Ui, facts: &[Fact]) {
    columns(ui, facts, 1);
}

fn columns(ui: &mut Ui, facts: &[Fact], most: usize) {
    if facts.is_empty() {
        return;
    }
    let space = ui.available_width();
    let fits = ((space + GAP) / (COLUMN + GAP)).floor().max(1.) as usize;
    // Two facts beside each other help nobody: a column has three or more.
    let count = fits.min(most).min(facts.len().div_ceil(3)).max(1);
    let widest = if count == 1 { ALONE } else { WIDEST };
    let width = ((space - GAP * (count - 1) as f32) / count as f32).min(widest);
    ui.horizontal_top(|ui| {
        ui.spacing_mut().item_spacing.x = GAP;
        for part in facts.chunks(facts.len().div_ceil(count)) {
            ui.vertical(|ui| {
                ui.set_width(width);
                ui.spacing_mut().item_spacing = egui::vec2(12., ROW);
                let names = name_width(ui, part).min(width * 0.5);
                for fact in part {
                    row(ui, fact, names);
                }
            });
        }
    });
}

fn name_width(ui: &Ui, facts: &[Fact]) -> f32 {
    let font = egui::TextStyle::Body.resolve(ui.style());
    facts
        .iter()
        .map(|fact| {
            ui.painter()
                .layout_no_wrap(fact.name.into(), font.clone(), egui::Color32::PLACEHOLDER)
                .size()
                .x
        })
        .fold(0., f32::max)
        .ceil()
}

fn row(ui: &mut Ui, fact: &Fact, names: f32) {
    ui.horizontal_top(|ui| {
        let name = ui
            .vertical(|ui| {
                ui.set_width(names);
                if fact.whole.is_some() {
                    let color = ui.visuals().weak_text_color();
                    let name = egui::WidgetText::from(fact.name).into_galley(
                        ui,
                        Some(egui::TextWrapMode::Wrap),
                        names,
                        egui::TextStyle::Body,
                    );
                    let (rect, response) =
                        ui.allocate_exact_size(name.size(), egui::Sense::hover());
                    ui.painter().galley(rect.left_top(), name, color);
                    response
                } else {
                    ui.add(egui::Label::new(RichText::new(fact.name).weak()).wrap())
                }
            })
            .inner;
        ui.vertical(|ui| {
            let mut text = RichText::new(&fact.value);
            if fact.code {
                text = text.monospace();
                // The smaller face stands on the line of its name.
                let line = |style| ui.text_style_height(&style);
                let less = line(egui::TextStyle::Body) - line(egui::TextStyle::Monospace);
                ui.add_space(less.max(0.));
            }
            let label = egui::Label::new(text).wrap();
            let value = if let Some(tone) = fact.tone {
                ui.horizontal_top(|ui| {
                    ui.spacing_mut().item_spacing.x = 8.;
                    let height = ui.text_style_height(&egui::TextStyle::Body);
                    let (rect, _) =
                        ui.allocate_exact_size(egui::vec2(8., height), egui::Sense::hover());
                    ui.painter()
                        .circle_filled(rect.center(), 3.5, tone_color(ui, tone));
                    ui.vertical(|ui| ui.add(label)).inner
                })
                .inner
            } else {
                ui.add(label)
            };
            if let Some(joint) = fact.whole {
                let words = format!("{}{joint}{}", fact.name, fact.value);
                value.widget_info(|| {
                    egui::WidgetInfo::labeled(egui::WidgetType::Label, true, words.clone())
                });
            } else {
                value.labelled_by(name.id);
            }
        });
    });
}

/// The heading of one group of facts inside a card.
pub(crate) fn group(ui: &mut Ui, title: &str, facts: &[Fact]) {
    ui.add_space(8.);
    theme::strong(ui, title);
    show(ui, facts);
}

/// What a change does: one row for each field, with the value before and after it.
pub(crate) fn changes(ui: &mut Ui, id: &str, heads: [&str; 3], rows: &[[String; 3]]) {
    // The names of the fields are short. The values share the rest.
    let space = ui.available_width().min(MOST);
    let width = ((space - 170. - 2. * 24.) / 2.).max(80.);
    egui::Grid::new(id)
        .num_columns(3)
        .striped(true)
        .min_col_width(80.)
        .max_col_width(width)
        .spacing([24., 6.])
        .show(ui, |ui| {
            for head in heads {
                theme::strong(ui, head);
            }
            ui.end_row();
            for row in rows {
                for cell in row {
                    ui.add(egui::Label::new(cell).wrap());
                }
                ui.end_row();
            }
        });
}

/// Figures that belong together, each under its name. They wrap in a narrow window. A screen
/// reader hears each one as "name value", so the name never loses its number.
pub(crate) fn counts(ui: &mut Ui, counts: &[(&str, String)]) {
    let color = ui.visuals().text_color();
    let weak = ui.visuals().weak_text_color();
    let body = egui::TextStyle::Body.resolve(ui.style());
    let figure = egui::FontId::new(18., egui::TextStyle::Heading.resolve(ui.style()).family);
    let cells: Vec<_> = counts
        .iter()
        .map(|(name, value)| {
            let painter = ui.painter();
            (
                painter.layout_no_wrap((*name).into(), body.clone(), weak),
                painter.layout_no_wrap(value.clone(), figure.clone(), color),
                format!("{name} {value}"),
            )
        })
        .collect();
    let widest = cells
        .iter()
        .map(|(name, value, _)| name.size().x.max(value.size().x))
        .fold(88., f32::max)
        .ceil();
    let fits = (((ui.available_width() + GAP) / (widest + GAP)).floor() as usize).max(1);
    ui.scope(|ui| {
        ui.spacing_mut().item_spacing = egui::vec2(GAP, 12.);
        for part in cells.chunks(fits) {
            ui.horizontal_top(|ui| {
                for (name, value, words) in part {
                    let height = name.size().y + 2. + value.size().y;
                    let (rect, response) =
                        ui.allocate_exact_size(egui::vec2(widest, height), egui::Sense::hover());
                    response.widget_info(|| {
                        egui::WidgetInfo::labeled(egui::WidgetType::Label, true, words)
                    });
                    let below = rect.left_top() + egui::vec2(0., name.size().y + 2.);
                    ui.painter().galley(rect.left_top(), name.clone(), weak);
                    ui.painter().galley(below, value.clone(), color);
                }
            });
        }
    });
}

#[cfg(test)]
mod tests {
    use egui_kittest::{Harness, kittest::Queryable};

    use super::*;

    fn at(width: f32, names: &'static [&'static str]) -> Harness<'static> {
        let mut h = Harness::builder()
            .with_size(egui::vec2(width, 600.))
            .build_ui(move |ui| {
                theme::configure(ui.ctx());
                let facts: Vec<_> = names
                    .iter()
                    .map(|name| fact(name, format!("Value of {name}")))
                    .collect();
                show(ui, &facts);
            });
        h.run();
        h
    }

    const SIX: &[&str] = &["Started", "Finished", "Run", "Digits", "Name", "Type"];

    #[test]
    fn a_value_stays_beside_its_name_at_every_width() {
        for width in [320., 640., 1100., 1900., 2560.] {
            let h = at(width, SIX);
            for name in SIX {
                let label = h.get_by_label(name).rect();
                let value = h.get_by_label(&format!("Value of {name}")).rect();
                assert!(value.left() > label.right(), "{name} at {width}");
                assert!(
                    value.left() - label.left() < COLUMN / 2.,
                    "{name} at {width}"
                );
                assert!((value.top() - label.top()).abs() < 2., "{name} at {width}");
                assert!(value.right() <= width, "{name} at {width}: {value:?}");
            }
        }
    }

    #[test]
    fn a_wide_card_uses_columns_and_a_narrow_one_stacks() {
        let narrow = at(320., SIX);
        let wide = at(1100., SIX);
        let left = |h: &Harness<'_>, name| h.get_by_label(name).rect().left();
        assert_eq!(left(&narrow, "Started"), left(&narrow, "Type"));
        assert!(left(&wide, "Type") > left(&wide, "Started") + COLUMN);
    }

    #[test]
    fn counts_wrap_and_read_as_one_name_with_its_number() {
        for width in [320., 1900.] {
            let mut h = Harness::builder()
                .with_size(egui::vec2(width, 600.))
                .build_ui(|ui| {
                    theme::configure(ui.ctx());
                    let all = [
                        "Requested",
                        "Processed",
                        "Customers skipped (shop rules)",
                        "Left",
                    ];
                    counts(ui, &all.map(|name| (name, "12345".to_owned())));
                });
            h.run();
            let first = h.get_by_label("Requested 12345").rect();
            let last = h.get_by_label("Left 12345").rect();
            assert!(last.right() <= width, "{last:?}");
            assert_eq!(last.top() > first.bottom(), width < 400.);
        }
    }

    #[test]
    fn a_long_value_wraps_inside_its_column() {
        let mut h = Harness::builder()
            .with_size(egui::vec2(360., 600.))
            .build_ui(|ui| {
                theme::configure(ui.ctx());
                let long = "word ".repeat(40);
                show(
                    ui,
                    &[
                        fact("Reason", long.trim()).tone(Tone::Warning),
                        fact("Folder", "x".repeat(120)).code(),
                        fact("Next", "after"),
                    ],
                );
            });
        h.run();
        let long = h.get_by_label_contains("word word").rect();
        let folder = h.get_by_label(&"x".repeat(120)).rect();
        assert!(long.right() <= 360. && long.height() > 40., "{long:?}");
        assert!(folder.right() <= 360. && folder.top() > long.bottom());
        assert!(h.get_by_label("after").rect().top() > folder.bottom());
    }
}
