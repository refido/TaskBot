//! The owner review tab on Queue preview. A return needs a review of one row and a
//! confirmation. Numbers stay masked until the owner reveals them.

use eframe::egui::{self, Ui};

use super::{Action, Entry, PAGE_SIZE, Page, Recording, Screen, counts_again_from, month};
use crate::{
    model::{Problem, wib},
    status::{Tone, tone_color},
    table,
    theme::{bar, card, strong},
};

pub fn show(ui: &mut Ui, screen: &Screen, intents: &mut Vec<Action>) {
    ui.heading("Customers waiting for your review");
    ui.weak(
        "These customers reached Max kuota in three or more months in a row, without a \
         confirmed sale. The database queue skips them until you return them.",
    );
    card(ui, |ui| {
        bar(ui, |ui| {
            let caption = strong(ui, "Active operator");
            ui.add_enabled_ui(!screen.sending, |ui| {
                egui::ComboBox::from_id_salt("review-operator")
                    .selected_text(screen.operator.as_deref().unwrap_or("Select operator"))
                    .show_ui(ui, |ui| {
                        for row in &screen.operators {
                            let selected = screen.operator.as_ref() == Some(&row.id);
                            if ui
                                .selectable_label(selected, format!("{} ({})", row.name, row.id))
                                .clicked()
                            {
                                intents.push(Action::Operator(row.id.clone()));
                            }
                        }
                    })
                    .response
                    .labelled_by(caption.id);
            });
            if ui
                .add_enabled(!screen.busy, egui::Button::new("Refresh"))
                .clicked()
            {
                intents.push(Action::Refresh);
            }
        });
        if let Some(page) = &screen.page {
            recording(ui, page, intents);
        }
    });
    if let Some(notice) = &screen.notice {
        message(ui, notice.tone, notice.text.as_str());
    }
    if screen.no_route {
        message(
            ui,
            Tone::Warning,
            "This backend has no owner review yet. Update TaskBot on this PC and restart the backend.",
        );
    }
    if let Some(problem) = screen.problem {
        message(ui, Tone::Failed, problem.label());
        if problem == Problem::PreviewUnavailable {
            guide(ui, intents);
        }
    }
    if screen.busy {
        ui.horizontal(|ui| {
            ui.spinner();
            ui.label(if screen.sending {
                "Returning the customer…"
            } else {
                "Loading the review list…"
            });
        });
    }
    if let Some(page) = &screen.page
        && matches!(page.recording, Recording::Collecting | Recording::Stopped)
        && page.total > 0
    {
        ui.label("These customers wait because of months recorded for the other operator.");
    }
    match &screen.page {
        Some(page) if page.total > 0 => list(ui, screen, page, intents),
        Some(page) if page.recording == Recording::Active => {
            ui.label("No customer of this operator is waiting.");
        }
        Some(_) => {}
        None => {
            let unanswered = screen.busy || screen.no_route || screen.problem.is_some();
            if screen.operators.is_empty() && !unanswered {
                ui.label("No active operators");
            }
        }
    }
    if let (Some(entry), Some(page)) = (screen.reviewed(), &screen.page) {
        confirm(ui, screen, entry, page, intents);
    }
}

/// Like `status::dot`, for a sentence: a long one wraps beside its dot.
fn message(ui: &mut Ui, tone: Tone, text: impl Into<String>) {
    let color = tone_color(ui, tone);
    ui.horizontal_top(|ui| {
        let height = ui.text_style_height(&egui::TextStyle::Body);
        let (rect, _) = ui.allocate_exact_size(egui::vec2(8., height), egui::Sense::hover());
        ui.painter().circle_filled(rect.center(), 3.5, color);
        ui.vertical(|ui| ui.label(text.into()));
    });
}

fn guide(ui: &mut Ui, intents: &mut Vec<Action>) {
    if ui.button("Setup guide").clicked() {
        intents.push(Action::Guide);
    }
}

/// Say whether the rule works, so that an empty list is never read as "nobody waits".
fn recording(ui: &mut Ui, page: &Page, intents: &mut Vec<Action>) {
    let since = page.since.map_or_else(String::new, |since| {
        wib(since).format("%-d %b %Y").to_string()
    });
    match page.recording {
        Recording::Active => message(ui, Tone::Good, format!("Recording since {since}.")),
        Recording::Collecting => message(
            ui,
            Tone::Neutral,
            format!(
                "Recording since {since}. This operator has three complete months on {} at the \
                 earliest.",
                page.first_review_day.map_or_else(
                    || "a later day".into(),
                    |day| day.format("%-d %b %Y").to_string()
                )
            ),
        ),
        Recording::Stopped => message(
            ui,
            Tone::Warning,
            "The monthly recording of this operator is stopped.",
        ),
        Recording::NotInstalled => {
            message(
                ui,
                Tone::Neutral,
                "The monthly history is not installed on this database, so the rule holds \
                 nobody back.",
            );
            guide(ui, intents);
        }
        Recording::Unreadable => {
            message(
                ui,
                Tone::Warning,
                "The preview login cannot read the monthly history, so this list stays empty. \
                 Once three complete months exist, there is no database queue without it.",
            );
            guide(ui, intents);
        }
    }
}

fn list(ui: &mut Ui, screen: &Screen, page: &Page, intents: &mut Vec<Action>) {
    bar(ui, |ui| {
        if screen.allows_reveal {
            let mut reveal = screen.reveal;
            if ui.checkbox(&mut reveal, "Show full NIK").changed() {
                intents.push(Action::Reveal(reveal));
            }
        }
        ui.label(format!(
            "Rows {}–{} of {}, longest wait first",
            page.offset + 1,
            page.offset + page.rows.len(),
            page.total
        ));
        if page.total <= PAGE_SIZE {
            return;
        }
        for (label, next, enabled) in [
            ("Previous page", false, page.offset > 0),
            ("Next page", true, page.offset + PAGE_SIZE < page.total),
        ] {
            if ui
                .add_enabled(enabled && !screen.busy, egui::Button::new(label))
                .clicked()
            {
                intents.push(Action::Page(next));
            }
        }
    });
    screen.numbers.explain(ui);
    table::show(
        ui,
        "review-customers",
        COLUMNS,
        page.rows.len(),
        |ui, i, column| cell(ui, screen, i, &page.rows[i], column, intents),
    );
}

// The decision comes first: in a narrow window the other columns scroll out of view.
const COLUMNS: &[table::Column] = &[
    table::center("Decision", 92.0),
    table::text("NIK", 155.0),
    table::text("Name", 160.0),
    table::text("Months at Max kuota", 190.0),
    table::text("Last transaction (WIB)", 166.0),
    table::text("Status description", 184.0),
    table::text("Last process time (WIB)", 166.0),
];

fn cell(
    ui: &mut Ui,
    screen: &Screen,
    index: usize,
    entry: &Entry,
    column: usize,
    intents: &mut Vec<Action>,
) {
    let row = &entry.customer;
    match column {
        0 => {
            let button = ui.add_enabled(!screen.busy, egui::Button::new("Review"));
            button.widget_info(|| {
                let label = format!("Review row {}", index + 1);
                egui::WidgetInfo::labeled(egui::WidgetType::Button, !screen.busy, label)
            });
            if button.clicked() {
                intents.push(Action::Review(entry.review_id));
            }
        }
        1 => {
            ui.monospace(row.nik_label(screen.reveal && screen.allows_reveal));
        }
        2 => {
            ui.label(row.name.as_ref().map_or("—", |name| name.as_str()));
        }
        3 => {
            ui.label(months(entry));
        }
        4 => {
            ui.label(time(row.last_transaction_at));
        }
        5 => {
            ui.label(row.status_description.as_deref().unwrap_or("—"));
        }
        _ => {
            ui.label(time(row.updated_at));
        }
    }
}

fn months(entry: &Entry) -> String {
    format!(
        "{} – {} ({})",
        month(entry.first_month),
        month(entry.last_month),
        entry.month_count
    )
}

fn time(value: Option<chrono::DateTime<chrono::Utc>>) -> String {
    value.map_or_else(
        || "—".into(),
        |time| wib(time).format("%d %b %Y %H:%M:%S").to_string(),
    )
}

fn confirm(ui: &Ui, screen: &Screen, entry: &Entry, page: &Page, intents: &mut Vec<Action>) {
    let row = &entry.customer;
    let mut action = None;
    let modal = crate::theme::modal(ui, "return_customer").show(ui.ctx(), |ui| {
        ui.set_max_width(480.);
        ui.heading("Return this customer to the queue?");
        egui::Grid::new("return-facts")
            .num_columns(2)
            .spacing([16., 6.])
            .show(ui, |ui| {
                let name = row.name.as_ref().map_or("—", |name| name.as_str());
                strong(ui, "NIK");
                ui.monospace(row.nik_label(screen.reveal && screen.allows_reveal));
                ui.end_row();
                for (caption, value) in [
                    ("Name", name.to_owned()),
                    (
                        "Operator",
                        screen.operator.clone().unwrap_or_else(|| "—".into()),
                    ),
                    ("Months at Max kuota", months(entry)),
                    (
                        "Last transaction (WIB)",
                        row.last_transaction_at
                            .map_or_else(|| "None recorded".into(), |at| time(Some(at))),
                    ),
                ] {
                    strong(ui, caption);
                    ui.label(value);
                    ui.end_row();
                }
            });
        ui.add_space(4.);
        ui.label(format!(
            "The database queue can offer this customer again from the next run. The \
             three-month count starts again on {}. This cannot be undone in TaskBot.",
            counts_again_from(page.day).format("%-d %b %Y")
        ));
        ui.add_space(4.);
        ui.horizontal_wrapped(|ui| {
            let keep = ui.add(egui::Button::new("Keep waiting").min_size(egui::vec2(96., 32.)));
            if just_opened(ui, entry) {
                keep.request_focus();
            }
            if keep.clicked() {
                action = Some(Action::Cancel);
            }
            if ui.add(crate::action::primary("Return to queue")).clicked() {
                action = Some(Action::Confirm);
            }
        });
    });
    if action.is_none() && modal.should_close() {
        action = Some(Action::Cancel);
    }
    intents.extend(action);
}

/// True in the first pass of one review, to put the focus on the safe choice.
fn just_opened(ui: &Ui, entry: &Entry) -> bool {
    let id = egui::Id::new(("return-customer-pass", entry.review_id));
    let pass = ui.ctx().cumulative_pass_nr();
    let previous = ui.data_mut(|data| {
        let previous = data.get_temp::<u64>(id);
        data.insert_temp(id, pass);
        previous
    });
    previous.is_none_or(|previous| previous + 1 < pass)
}
