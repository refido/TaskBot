//! Header and body share column geometry and horizontal scrolling.
//! Use the regular egui widgets so keyboard and AccessKit actions survive clipping.
use eframe::egui::{self, Align, Id, Layout, Rect, Sense, Ui, vec2};

const ROW: f32 = 33.;
const GAP: f32 = 2.;
const GRIP: f32 = 8.;
const NARROWEST: f32 = 44.;
const ARROW: f32 = 9.;

#[derive(Clone, Copy)]
enum Side {
    Left,
    Center,
    Right,
}

/// A column names its own alignment, so renaming or translating a title never moves it.
#[derive(Clone, Copy)]
pub struct Column<'a> {
    title: &'a str,
    width: f32,
    side: Side,
    sortable: bool,
}

pub const fn text(title: &str, width: f32) -> Column<'_> {
    Column {
        title,
        width,
        side: Side::Left,
        sortable: false,
    }
}

pub const fn center(title: &str, width: f32) -> Column<'_> {
    Column {
        side: Side::Center,
        ..text(title, width)
    }
}

pub const fn number(title: &str, width: f32) -> Column<'_> {
    Column {
        side: Side::Right,
        ..text(title, width)
    }
}

impl Column<'_> {
    pub const fn sortable(self) -> Self {
        Self {
            sortable: true,
            ..self
        }
    }

    pub fn wider(self, by: f32) -> Self {
        Self {
            width: self.width + by,
            ..self
        }
    }

    fn layout(&self) -> Layout {
        match self.side {
            Side::Right => Layout::right_to_left(Align::Center),
            Side::Center => Layout::centered_and_justified(egui::Direction::LeftToRight),
            Side::Left => Layout::left_to_right(Align::Center),
        }
    }
}

/// What a cell sorts by. Missing values stay last in both directions.
#[derive(Clone, Debug, PartialEq, Eq, PartialOrd, Ord)]
pub enum Key {
    Number(i64),
    Text(String),
    Missing,
}

impl Key {
    pub fn text(value: Option<&str>) -> Self {
        value
            .filter(|value| !value.is_empty())
            .map_or(Self::Missing, |value| Self::Text(value.to_lowercase()))
    }

    pub fn number(value: Option<i64>) -> Self {
        value.map_or(Self::Missing, Self::Number)
    }

    pub fn time(value: Option<chrono::DateTime<chrono::Utc>>) -> Self {
        Self::number(value.map(|time| time.timestamp_millis()))
    }
}

#[derive(Clone, Copy, PartialEq, Eq)]
struct Sort {
    column: usize,
    descending: bool,
}

/// Row indices in display order. Equal keys keep the order the API returned.
fn order(len: usize, sort: Option<Sort>, key: impl Fn(usize, usize) -> Key) -> Vec<usize> {
    let mut rows: Vec<usize> = (0..len).collect();
    if let Some(Sort { column, descending }) = sort {
        let keys: Vec<Key> = rows.iter().map(|row| key(*row, column)).collect();
        rows.sort_by(|a, b| {
            let (a, b) = (&keys[*a], &keys[*b]);
            let missing = (*a == Key::Missing).cmp(&(*b == Key::Missing));
            missing.then_with(|| if descending { b.cmp(a) } else { a.cmp(b) })
        });
    }
    rows
}

/// The height left on a page that does not scroll, above the table's own controls.
pub fn remaining(ui: &Ui, reserved: f32) -> f32 {
    (ui.available_height() - reserved).max(64.)
}

/// On a page that scrolls, a long table takes most of the visible page wherever it starts, so
/// one scroll of the page brings many rows into view. `reserved` is what belongs beside it.
fn page_height(ui: &Ui, reserved: f32) -> f32 {
    let visible = ui.clip_rect().height();
    remaining(ui, reserved)
        .max(visible - reserved - 130.)
        .max(165.)
}

pub fn show(
    ui: &mut Ui,
    id: &str,
    columns: &[Column],
    len: usize,
    cell: impl FnMut(&mut Ui, usize, usize),
) {
    let height = page_height(ui, 84.);
    show_sized(ui, id, columns, len, height, cell);
}

// Pages with content below the table reserve space for their own controls.
pub fn show_sized(
    ui: &mut Ui,
    id: &str,
    columns: &[Column],
    len: usize,
    height: f32,
    cell: impl FnMut(&mut Ui, usize, usize),
) {
    let rows: Vec<usize> = (0..len).collect();
    draw(ui, id, columns, &rows, height, None, cell);
}

/// A table whose loaded rows the owner can reorder. It never asks the API for another order,
/// so the control under the table says that it covers this page only.
pub fn show_sorted(
    ui: &mut Ui,
    id: &str,
    columns: &[Column],
    len: usize,
    height: Option<f32>,
    key: impl Fn(usize, usize) -> Key,
    cell: impl FnMut(&mut Ui, usize, usize),
) {
    // Kept by title: a page may put its columns in another order in a small window.
    let sort_id = Id::new((id, "sort"));
    let before = ui
        .data(|data| data.get_temp::<Option<(String, bool)>>(sort_id))
        .flatten()
        .and_then(|(title, descending)| {
            let column = columns
                .iter()
                .position(|column| column.sortable && column.title == title)?;
            Some(Sort { column, descending })
        });
    let mut sort = before;
    let height = height.unwrap_or_else(|| page_height(ui, 122.));
    let rows = order(len, sort, key);
    draw(ui, id, columns, &rows, height, Some(&mut sort), cell);
    if len > 1 {
        crate::theme::bar(ui, |ui| {
            let label = ui.label("Sort this page");
            egui::ComboBox::from_id_salt((id, "sort-picker"))
                .selected_text(sort.map_or("Original order", |sort| columns[sort.column].title))
                .show_ui(ui, |ui| {
                    ui.selectable_value(&mut sort, None, "Original order");
                    for (column, details) in columns.iter().enumerate() {
                        let selected = sort.is_some_and(|sort| sort.column == column);
                        if details.sortable
                            && ui.selectable_label(selected, details.title).clicked()
                        {
                            sort = Some(Sort {
                                column,
                                descending: false,
                            });
                        }
                    }
                })
                .response
                .labelled_by(label.id);
            if let Some(sort) = &mut sort {
                let direction = if sort.descending {
                    "Descending"
                } else {
                    "Ascending"
                };
                if ui.button(direction).clicked() {
                    sort.descending = !sort.descending;
                }
                ui.weak("Only the rows on this page are sorted.");
            }
        });
    }
    if sort != before {
        let kept = sort.map(|sort| (columns[sort.column].title.to_owned(), sort.descending));
        ui.data_mut(|data| data.insert_temp(sort_id, kept));
        ui.ctx().request_repaint();
    }
}

fn draw(
    ui: &mut Ui,
    id: &str,
    columns: &[Column],
    rows: &[usize],
    height: f32,
    mut sort: Option<&mut Option<Sort>>,
    mut cell: impl FnMut(&mut Ui, usize, usize),
) {
    // The page says in words that nothing is there. Titles above nothing add no meaning.
    if rows.is_empty() {
        return;
    }
    // Dragged widths belong to the columns that are shown, in this order.
    let titles: Vec<_> = columns.iter().map(|column| column.title).collect();
    let widths_id = Id::new((id, "widths", titles));
    let mut added = ui
        .data(|data| data.get_temp::<Vec<f32>>(widths_id))
        .unwrap_or_else(|| vec![0.; columns.len()]);
    let natural = columns.iter().map(|column| column.width).sum::<f32>();
    // The vertical bar takes its space beside the rows, not on top of the last column.
    let gutter = if rows.len() as f32 * (ROW + GAP) > height {
        ui.spacing().scroll.allocated_width()
    } else {
        0.
    };
    // One point less, or rounding alone brings in a horizontal bar for a table that fits.
    let extra = (ui.available_width() - gutter - natural - 1.).max(0.) / columns.len() as f32;
    // egui moves a bar that is out of sight to the bottom of the page. That helps while some
    // rows show, but the bar of a table further down would lie across other content.
    let bar = if ui.cursor().top() + 2. * ROW > ui.clip_rect().bottom() {
        egui::scroll_area::ScrollBarVisibility::AlwaysHidden
    } else {
        egui::scroll_area::ScrollBarVisibility::VisibleWhenNeeded
    };
    let widths: Vec<f32> = columns
        .iter()
        .zip(&added)
        .map(|(column, added)| (column.width + extra + added).max(NARROWEST))
        .collect();
    let width = widths.iter().sum::<f32>();
    // Dragging the scroll surface inserts an unnamed focus stop before the first cell.
    let source = egui::scroll_area::ScrollSource {
        drag: false,
        ..Default::default()
    };
    egui::ScrollArea::horizontal()
        .scroll_source(source)
        .scroll_bar_visibility(bar)
        .id_salt((id, "x"))
        .show(ui, |ui| {
            ui.set_min_width(width + gutter);
            let mut resized = false;
            let mut row = |ui: &mut Ui, index: Option<(usize, usize)>| {
                let (rect, response) = ui.allocate_exact_size(vec2(width, ROW), Sense::hover());
                let color = if index.is_none() || response.contains_pointer() {
                    ui.visuals().selection.bg_fill
                } else if index.is_some_and(|(place, _)| place % 2 == 1) {
                    crate::theme::sidebar(ui.visuals().dark_mode)
                } else {
                    ui.visuals().window_fill
                };
                ui.painter().rect_filled(rect, 3., color);
                let mut x = rect.left();
                for (j, (column, size)) in columns.iter().zip(&widths).enumerate() {
                    let box_rect = Rect::from_min_size(
                        egui::pos2(x + 6., rect.top()),
                        vec2(size - 12., rect.height()),
                    );
                    // The row owns cursor advancement. Empty action cells must not
                    // move the parent cursor back up into the previous row.
                    let mut child = ui.new_child(
                        egui::UiBuilder::new()
                            .id_salt((id, index.map(|(_, data)| data), j))
                            .max_rect(box_rect)
                            .layout(column.layout()),
                    );
                    let cell_ui = &mut child;
                    cell_ui.shrink_clip_rect(box_rect);
                    cell_ui.style_mut().wrap_mode = Some(egui::TextWrapMode::Truncate);
                    if let Some((_, data)) = index {
                        cell(cell_ui, data, j);
                    } else {
                        if let Some(sort) = &mut sort
                            && column.sortable
                        {
                            header_sort(cell_ui, box_rect, column, j, sort);
                        } else {
                            title(cell_ui, column.title);
                        }
                        let edge = x + size;
                        let grip = Rect::from_min_max(
                            egui::pos2(edge - GRIP / 2., rect.top()),
                            egui::pos2(edge + GRIP / 2., rect.bottom()),
                        );
                        // Without FOCUSABLE, so the keyboard still goes straight to the cells.
                        let drag =
                            ui.interact(grip, Id::new((id, "grip", j)), Sense::DRAG | Sense::CLICK);
                        if drag.hovered() || drag.dragged() {
                            ui.ctx().set_cursor_icon(egui::CursorIcon::ResizeHorizontal);
                            ui.painter().vline(
                                edge,
                                rect.y_range().shrink(5.),
                                (2., crate::theme::accent(ui.visuals().dark_mode)),
                            );
                        }
                        if drag.double_clicked() {
                            added[j] = 0.;
                            resized = true;
                        } else if drag.dragged() {
                            let wanted = (size + drag.drag_delta().x).max(NARROWEST);
                            added[j] = wanted - column.width - extra;
                            resized = true;
                        }
                    }
                    x += size;
                }
            };
            ui.spacing_mut().item_spacing.y = GAP;
            row(ui, None);
            // As wide as the rows. A separator fills the page and rounding then adds a bar.
            let (line, _) = ui.allocate_exact_size(vec2(width, 6.), Sense::hover());
            let stroke = ui.visuals().widgets.noninteractive.bg_stroke;
            ui.painter().hline(line.x_range(), line.center().y, stroke);
            egui::ScrollArea::vertical()
                .scroll_source(source)
                .id_salt((id, "y"))
                .max_height(height)
                // Inside a scrolling page egui would otherwise shrink this to two rows.
                .min_scrolled_height(height)
                .show_rows(ui, ROW, rows.len(), |ui, range| {
                    for place in range {
                        row(ui, Some((place, rows[place])));
                    }
                });
            if resized {
                ui.data_mut(|data| data.insert_temp(widths_id, added));
            }
        });
}

fn title_font(ui: &Ui) -> egui::FontId {
    egui::FontId::new(13., egui::TextStyle::Heading.resolve(ui.style()).family)
}

fn title(ui: &mut Ui, text: &str) -> Rect {
    ui.add(
        egui::Label::new(
            egui::RichText::new(text)
                .font(title_font(ui))
                .color(ui.visuals().text_color()),
        )
        .sense(Sense::hover()),
    )
    .rect
}

/// Clicking a header steps through ascending, descending and the original order. Keyboard
/// users have the same choice in the control under the table.
fn header_sort(ui: &mut Ui, rect: Rect, details: &Column, column: usize, sort: &mut Option<Sort>) {
    let response = ui
        .interact(rect, ui.id().with("sort"), Sense::CLICK)
        .on_hover_cursor(egui::CursorIcon::PointingHand);
    let current = sort.filter(|sort| sort.column == column);
    if response.clicked() {
        *sort = match current {
            None => Some(Sort {
                column,
                descending: false,
            }),
            Some(sort) if !sort.descending => Some(Sort {
                column,
                descending: true,
            }),
            Some(_) => None,
        };
    }
    {
        // The title keeps the place it has over its cells; the arrow follows it.
        let mut space = rect;
        match details.side {
            Side::Right => space.min.x += ARROW + 4.,
            Side::Left => space.max.x -= ARROW + 4.,
            Side::Center => space = space.shrink2(vec2(ARROW + 4., 0.)),
        }
        let words = title(
            &mut ui.new_child(
                egui::UiBuilder::new()
                    .max_rect(space)
                    .layout(details.layout()),
            ),
            details.title,
        );
        let x = match details.side {
            Side::Right => words.left() - 4. - ARROW / 2.,
            Side::Left => words.right() + 4. + ARROW / 2.,
            // A centered title fills its cell, so its own width is measured.
            Side::Center => {
                let width = ui
                    .painter()
                    .layout_no_wrap(
                        details.title.into(),
                        title_font(ui),
                        egui::Color32::PLACEHOLDER,
                    )
                    .size()
                    .x
                    .min(space.width());
                space.center().x + width / 2. + 4. + ARROW / 2.
            }
        };
        let space = Rect::from_center_size(egui::pos2(x, rect.center().y), vec2(ARROW, ARROW));
        let down = current.is_some_and(|sort| sort.descending);
        let (tip, base) = if down {
            (space.bottom(), space.top() + 2.)
        } else {
            (space.top(), space.bottom() - 2.)
        };
        // Faint at rest, so a title that sorts differs from one that does not.
        let color = if current.is_some() {
            crate::theme::accent(ui.visuals().dark_mode)
        } else if response.hovered() {
            ui.visuals().weak_text_color()
        } else {
            ui.visuals().weak_text_color().gamma_multiply(0.45)
        };
        ui.painter().add(egui::Shape::convex_polygon(
            vec![
                egui::pos2(space.center().x, tip),
                egui::pos2(space.right(), base),
                egui::pos2(space.left(), base),
            ],
            color,
            egui::Stroke::NONE,
        ));
    }
}

#[test]
fn empty_action_cells_do_not_collapse_the_row() {
    let ctx = egui::Context::default();
    let _ = ctx.run(Default::default(), |ctx| {
        egui::CentralPanel::default().show(ctx, |ui| {
            let mut buttons = Vec::new();
            show(
                ui,
                "row-height",
                &[text("Run", 140.), text("Action", 90.)],
                4,
                |ui, i, col| {
                    if col == 0 {
                        buttons.push(ui.button(format!("Run {i}")).rect);
                    } else if i == 2 {
                        ui.label("Queued");
                    }
                },
            );
            assert_eq!(buttons.len(), 4);
            assert!(
                buttons
                    .windows(2)
                    .all(|pair| pair[1].top() >= pair[0].bottom())
            );
        });
    });
}

#[test]
fn sorting_keeps_missing_values_last_and_equal_rows_in_api_order() {
    let values = [Some(5), None, Some(2), Some(5)];
    let key = |row: usize, _: usize| Key::number(values[row]);
    let sort = |descending| {
        Some(Sort {
            column: 0,
            descending,
        })
    };
    assert_eq!(order(4, None, key), [0, 1, 2, 3]);
    assert_eq!(order(4, sort(false), key), [2, 0, 3, 1]);
    assert_eq!(order(4, sort(true), key), [0, 3, 2, 1]);
}

#[test]
fn page_sort_reaches_the_right_row_from_the_keyboard_control() {
    use egui_kittest::{Harness, kittest::Queryable};
    let names = ["Cici", "Ani", "Budi"];
    let mut h = Harness::new_ui_state(
        |ui, opened: &mut Option<usize>| {
            show_sorted(
                ui,
                "sorted",
                &[text("Name", 120.).sortable()],
                names.len(),
                Some(200.),
                |row, _| Key::text(Some(names[row])),
                |ui, row, _| {
                    if ui.button(names[row]).clicked() {
                        *opened = Some(row);
                    }
                },
            );
        },
        None,
    );
    h.get_by_label("Sort this page").click();
    h.run();
    h.get_by_role_and_label(egui::accesskit::Role::Button, "Name")
        .click();
    h.run();
    let top = |h: &Harness<'_, Option<usize>>, name| h.get_by_label(name).rect().top();
    assert!(top(&h, "Ani") < top(&h, "Budi") && top(&h, "Budi") < top(&h, "Cici"));
    h.get_by_label("Only the rows on this page are sorted.");
    h.get_by_label("Ani").click();
    h.run();
    assert_eq!(*h.state(), Some(1));
}

#[test]
fn a_sort_follows_its_column_when_the_window_changes_their_order() {
    use egui_kittest::{Harness, kittest::Queryable};
    // In run, done.
    let rows = [("One", [1, 3]), ("Two", [2, 1]), ("Three", [3, 2])];
    let mut h = Harness::new_ui_state(
        |ui, order: &mut [usize; 2]| {
            let columns = [
                number("In run", 90.).sortable(),
                number("Done", 90.).sortable(),
            ];
            show_sorted(
                ui,
                "ordered",
                &order.map(|column| columns[column]),
                rows.len(),
                Some(200.),
                |row, col| Key::number(Some(rows[row].1[order[col]])),
                |ui, row, col| {
                    if col == 0 {
                        ui.label(rows[row].0);
                    }
                },
            );
        },
        [0, 1],
    );
    h.get_by_label("Sort this page").click();
    h.run();
    h.get_by_role_and_label(egui::accesskit::Role::Button, "Done")
        .click();
    h.run();
    for order in [[0, 1], [1, 0]] {
        *h.state_mut() = order;
        h.run();
        let top = |name| h.get_by_label(name).rect().top();
        assert!(
            top("Two") < top("Three") && top("Three") < top("One"),
            "{order:?}"
        );
    }
}

#[test]
fn a_long_table_low_on_a_scrolling_page_shows_many_rows_beside_its_bar() {
    use egui_kittest::{Harness, kittest::Queryable};
    let mut h = Harness::builder()
        .with_size(vec2(900., 800.))
        .build_ui(|ui| {
            crate::theme::configure(ui.ctx());
            egui::ScrollArea::vertical().show(ui, |ui| {
                ui.add_space(700.);
                let columns = [text("Name", 120.), number("Quota", 70.)];
                show(ui, "low", &columns, 100, |ui, row, col| {
                    ui.label(if col == 0 {
                        format!("Row {row}")
                    } else {
                        format!("Quota {row}")
                    });
                });
            });
        });
    h.run();
    h.get_by_label("Row 0").scroll_to_me();
    h.run();
    // Two rows before this was fixed.
    assert!(h.query_all_by_label_contains("Row ").count() >= 12);
    let cell = h.get_by_label("Quota 0").rect();
    assert!(cell.right() < 900. - 2. * 14., "{cell:?}");
}
