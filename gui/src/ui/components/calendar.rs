//! A small month picker beside a typed WIB date. Typing stays possible; the picker only
//! offers days inside the allowed range, so it cannot produce a reversed one.
use chrono::{Datelike, Days, Months, NaiveDate};
use eframe::egui::{self, RichText, Ui, vec2};

pub struct Range {
    pub from: Option<NaiveDate>,
    pub to: Option<NaiveDate>,
    /// Why the days outside cannot be picked.
    pub grey: &'static str,
}

impl Range {
    pub const ANY: Self = Self {
        from: None,
        to: None,
        grey: "Greyed days would reverse the date range.",
    };

    fn contains(&self, day: NaiveDate) -> bool {
        self.from.is_none_or(|from| day >= from) && self.to.is_none_or(|to| day <= to)
    }
}

fn first_of_month(day: NaiveDate) -> NaiveDate {
    day.with_day(1).expect("every month has a first day")
}

/// The Monday on or before the first of the month.
fn grid_start(month: NaiveDate) -> NaiveDate {
    month - Days::new(u64::from(month.weekday().num_days_from_monday()))
}

/// Draws the button and its popup. Returns the day the owner picked.
pub fn pick(
    ui: &mut Ui,
    field: &str,
    text: &str,
    today: NaiveDate,
    range: &Range,
) -> Option<NaiveDate> {
    let current = text.trim().parse::<NaiveDate>().ok();
    let button = ui.button("Calendar");
    button.widget_info(|| {
        egui::WidgetInfo::labeled(
            egui::WidgetType::Button,
            true,
            format!("Open calendar for {field}"),
        )
    });
    let month_id = button.id.with("month");
    if button.clicked() {
        // Open on the typed day, else on the nearest month that has a day to offer.
        let start = current.unwrap_or(today);
        let start = range.from.map_or(start, |from| start.max(from));
        let start = range.to.map_or(start, |to| start.min(to));
        ui.data_mut(|data| data.insert_temp(month_id, first_of_month(start)));
    }
    let mut picked = None;
    egui::Popup::menu(&button)
        .close_behavior(egui::PopupCloseBehavior::CloseOnClickOutside)
        .show(|ui| {
            // The menu style drops button edges, which makes the steps look like text.
            ui.reset_style();
            let mut month = ui
                .data(|data| data.get_temp::<NaiveDate>(month_id))
                .unwrap_or_else(|| first_of_month(current.unwrap_or(today)));
            ui.horizontal(|ui| {
                for (label, next) in [("Previous month", false), ("Next month", true)] {
                    let target = if next {
                        month.checked_add_months(Months::new(1))
                    } else {
                        month.checked_sub_months(Months::new(1))
                    };
                    let target = target.filter(|day| (1..=9999).contains(&day.year()));
                    if ui
                        .add_enabled(target.is_some(), egui::Button::new(label))
                        .clicked()
                        && let Some(target) = target
                    {
                        month = target;
                    }
                }
            });
            ui.data_mut(|data| data.insert_temp(month_id, month));
            crate::theme::strong(ui, format!("{} · WIB", month.format("%B %Y")));
            egui::Grid::new(month_id)
                .num_columns(7)
                .spacing(vec2(4., 4.))
                .show(ui, |ui| {
                    for name in ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"] {
                        ui.add_sized(
                            [34., 18.],
                            egui::Label::new(egui::RichText::new(name).weak()),
                        );
                    }
                    ui.end_row();
                    let start = grid_start(month);
                    for week in 0..6 {
                        if (start + Days::new(week * 7)) >= month + Months::new(1) {
                            break;
                        }
                        for weekday in 0..7 {
                            let day = start + Days::new(week * 7 + weekday);
                            if day.month() != month.month() {
                                ui.label("");
                                continue;
                            }
                            let allowed = range.contains(day);
                            let number = RichText::new(day.day().to_string());
                            let number = if day == today {
                                number.strong().underline()
                            } else {
                                number
                            };
                            let cell = ui.add_enabled(
                                allowed,
                                egui::Button::new(number)
                                    .selected(current == Some(day))
                                    .min_size(vec2(34., 28.)),
                            );
                            cell.widget_info(|| {
                                egui::WidgetInfo::selected(
                                    egui::WidgetType::Button,
                                    allowed,
                                    current == Some(day),
                                    day.format("%d %B %Y").to_string(),
                                )
                            });
                            if cell.clicked() {
                                picked = Some(day);
                            }
                        }
                        ui.end_row();
                    }
                });
            let usable = range.contains(today);
            if ui.add_enabled(usable, egui::Button::new("Today")).clicked() {
                picked = Some(today);
            }
            if !range.contains(first_of_month(month))
                || !range.contains(first_of_month(month) + Months::new(1) - Days::new(1))
            {
                ui.weak(range.grey);
            }
            if picked.is_some() {
                ui.close();
            }
        });
    picked
}

#[cfg(test)]
mod tests {
    use super::*;
    use egui_kittest::{
        Harness,
        kittest::{NodeT, Queryable},
    };

    fn day(text: &str) -> NaiveDate {
        text.parse().unwrap()
    }

    #[test]
    fn month_grid_starts_on_monday_and_covers_leap_february() {
        assert_eq!(grid_start(day("2026-12-01")), day("2026-11-30"));
        assert_eq!(grid_start(day("2027-02-01")), day("2027-02-01"));
        assert_eq!(grid_start(day("2028-02-01")), day("2028-01-31"));
    }

    #[test]
    fn picker_offers_no_day_that_reverses_the_range() {
        let range = Range {
            from: Some(day("2026-12-10")),
            ..Range::ANY
        };
        let mut h = Harness::new_ui_state(
            move |ui, text: &mut String| {
                if let Some(day) = pick(ui, "Updated to", text, day("2026-12-14"), &range) {
                    *text = day.to_string();
                }
            },
            String::new(),
        );
        h.get_by_label("Open calendar for Updated to").click();
        h.run();
        assert!(
            h.get_by_label("09 December 2026")
                .accesskit_node()
                .is_disabled()
        );
        h.get_by_label("10 December 2026").click();
        h.run();
        assert_eq!(h.state(), "2026-12-10");
        assert!(h.query_by_label("10 December 2026").is_none());
    }
}
