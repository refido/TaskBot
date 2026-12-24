use eframe::egui::{self, Ui};

use crate::{calendar, table};
use crate::{
    controller::Intent,
    customer::{Action, PAGE_SIZE, Row, Rows},
    model::{Drafts, Model, Page, Problem, wib},
    privacy::Gate,
    read::Data,
    table::Key,
};

pub fn show(ui: &mut Ui, model: &Model, drafts: &mut Drafts, intents: &mut Vec<Intent>) {
    let queue = model.page == Page::QueuePreview;
    let browse = &model.customers;
    let data = match &model.read {
        Some(Data::Customers(data)) => Some(data),
        _ => None,
    };
    let title = if queue {
        "Upcoming queue"
    } else {
        "Daily customer updates"
    };
    crate::theme::page_title(ui, title, |_| {});
    crate::theme::card(ui, |ui| {
        crate::theme::bar(ui, |ui| {
            let caption = crate::theme::strong(ui, "Active operator");
            egui::ComboBox::from_id_salt("active-customer-operator")
                .selected_text(browse.operator.as_deref().unwrap_or("Select operator"))
                .show_ui(ui, |ui| {
                    for row in data.into_iter().flat_map(|data| &data.operators) {
                        if ui
                            .selectable_label(
                                browse.operator.as_ref() == Some(&row.id),
                                format!("{} ({})", row.name, row.id),
                            )
                            .clicked()
                        {
                            intents.push(Intent::Customers(Action::Operator(row.id.clone())));
                        }
                    }
                })
                .response
                .labelled_by(caption.id);
            // The day and its buttons stay together on the next line in a narrow window.
            if !queue && ui.max_rect().width() < 900. {
                ui.end_row();
            }
            if queue {
                let mut first = browse.first_processing_day;
                if ui.checkbox(&mut first, "First processing day").changed() {
                    intents.push(Intent::Customers(Action::FirstDay(first)));
                }
            } else {
                let label = ui.label("WIB day");
                ui.add(
                    egui::TextEdit::singleline(&mut drafts.customer_day)
                        .hint_text("YYYY-MM-DD")
                        .desired_width(102.0)
                        .char_limit(10),
                )
                .labelled_by(label.id);
                let today = wib(chrono::Utc::now()).date_naive();
                if let Some(day) = calendar::pick(
                    ui,
                    "WIB day",
                    &drafts.customer_day,
                    today,
                    &calendar::Range::ANY,
                ) {
                    drafts.customer_day = day.to_string();
                    intents.push(Intent::Customers(Action::ApplyDay));
                }
                if ui.button("Apply day").clicked() {
                    intents.push(Intent::Customers(Action::ApplyDay));
                }
                for (label, next) in [("Previous day", false), ("Next day", true)] {
                    if ui.button(label).clicked() {
                        intents.push(Intent::Customers(Action::StepDay(next)));
                    }
                }
            }
            if ui.button("Refresh").clicked() {
                intents.push(Intent::Customers(Action::Refresh));
            }
        });
    });
    let Some(data) = data else {
        if model.problem.is_none() {
            crate::skeleton::table(ui, "Loading customer view…");
        }
        return;
    };
    if data.result.as_ref().err() == Some(&Problem::PreviewUnavailable) {
        crate::theme::card(ui, |ui| {
            if ui.button("Preview login setup").clicked() {
                intents.push(Intent::OpenDoc("guides/operator-api-guide.md"));
            }
            ui.weak("Operator API guide · Preview the queue and list daily updates");
        });
    }
    let Ok(Some(rows)) = &data.result else {
        if data.operators.is_empty() && model.problem.is_none() {
            ui.label("No active operators");
        }
        return;
    };
    crate::theme::card(ui, |ui| {
        let gate = model
            .privacy
            .gate(Some(data.settings_version), !model.stale);
        let mut reveal = browse.reveal && !model.stale;
        crate::theme::bar(ui, |ui| {
            if data.allows_reveal && gate == Gate::Manual {
                if ui
                    .add_enabled(
                        !model.stale,
                        egui::Checkbox::new(&mut reveal, "Show full NIK"),
                    )
                    .changed()
                {
                    intents.push(Intent::Customers(Action::Reveal(reveal)));
                }
                if model.stale {
                    ui.weak("Refresh to reveal NIKs from current data.");
                }
            }
            if let Some(eligible) = rows.eligible {
                ui.label(format!(
                    "{} shown of {} ({} eligible)",
                    rows.rows.len(),
                    rows.total,
                    eligible
                ));
                crate::theme::strong(ui, format!("Business day {} WIB", rows.day));
            } else {
                let shown = rows.rows.len();
                let first = if shown == 0 { 0 } else { browse.offset + 1 };
                let last = if shown == 0 { 0 } else { browse.offset + shown };
                ui.label(format!("Rows {first}–{last} of {}", rows.total));
                for (label, next, enabled) in [
                    ("Previous page", false, browse.offset > 0),
                    (
                        "Next page",
                        true,
                        browse.offset.saturating_add(PAGE_SIZE) < rows.total,
                    ),
                ] {
                    if ui.add_enabled(enabled, egui::Button::new(label)).clicked() {
                        intents.push(Intent::Customers(Action::Page(next)));
                    }
                }
            }
        });
        if gate != Gate::Manual || !model.stale {
            crate::privacy::view::line(ui, gate, data.numbers);
        }
        if rows.rows.is_empty() {
            ui.label("No customer rows");
        } else {
            table(
                ui,
                rows,
                queue,
                data.allows_reveal && gate.reveals(browse.reveal && !model.stale),
            );
        }
    });
}

/// The space of the card below its last control.
const EDGE: f32 = 18.;

const COLUMNS: &[table::Column] = &[
    table::center("Position", 68.0),
    table::text("NIK", 155.0),
    table::text("Name", 160.0).sortable(),
    table::text("Last process time (WIB)", 180.0).sortable(),
    table::text("Status description", 184.0).sortable(),
    table::center("Status code", 104.0).sortable(),
    table::text("Reason", 185.0),
    table::text("Last transaction (WIB)", 166.0).sortable(),
    table::number("Quota", 62.0).sortable(),
];

fn table(ui: &mut Ui, rows: &Rows, queue: bool, reveal: bool) {
    let columns = || {
        COLUMNS
            .iter()
            .enumerate()
            .filter(|(index, _)| queue || !matches!(index, 0 | 6))
    };
    let headers = columns()
        .map(|(_, column)| column.wider(14.))
        .collect::<Vec<_>>();
    let index = |col: usize| match col {
        _ if queue => col,
        0..5 => col + 1,
        _ => col + 2,
    };
    let cell = |ui: &mut Ui, i: usize, col: usize| {
        row_cell(ui, &rows.rows[i], index(col), reveal);
    };
    if queue {
        // The order is the queue itself, so this table offers no other one.
        let height = table::remaining(ui, 40. + EDGE);
        table::show_sized(
            ui,
            "queue-customers",
            &headers,
            rows.rows.len(),
            height,
            cell,
        );
    } else {
        let key = |i: usize, col: usize| sort_key(&rows.rows[i], index(col));
        table::show_sorted(
            ui,
            "daily-customers",
            &headers,
            rows.rows.len(),
            Some(table::remaining(ui, 102. + EDGE)),
            key,
            cell,
        );
    }
}

fn sort_key(row: &Row, column: usize) -> Key {
    match column {
        2 => Key::text(row.name.as_ref().map(|name| name.as_str())),
        3 => Key::time(row.updated_at),
        4 => Key::text(row.status_description.as_deref()),
        5 => Key::number(row.status_code),
        7 => Key::time(row.last_transaction_at),
        8 => Key::number(row.quota),
        _ => Key::Missing,
    }
}

fn row_cell(ui: &mut Ui, row: &Row, column: usize, reveal: bool) {
    let instant =
        |time: Option<_>| time.map(|time| wib(time).format("%d %b %Y %H:%M:%S").to_string());
    let formatted;
    let text = match column {
        0 => {
            formatted = row.position.map(|value| value.to_string());
            formatted.as_deref().unwrap_or("Held")
        }
        1 => row.nik_label(reveal),
        2 => row.name.as_ref().map_or("—", |name| name.as_str()),
        3 => {
            formatted = instant(row.updated_at);
            formatted.as_deref().unwrap_or("—")
        }
        4 => row.status_description.as_deref().unwrap_or("—"),
        5 => {
            formatted = row.status_code.map(|value| value.to_string());
            formatted.as_deref().unwrap_or("—")
        }
        6 => row.reason.as_deref().unwrap_or("—"),
        7 => {
            formatted = instant(row.last_transaction_at);
            formatted.as_deref().unwrap_or("—")
        }
        8 => {
            formatted = row.quota.map(|value| value.to_string());
            formatted.as_deref().unwrap_or("—")
        }
        _ => unreachable!(),
    };
    if matches!(column, 0 | 1 | 5 | 8) {
        ui.monospace(text);
    } else {
        ui.label(text);
    }
}
