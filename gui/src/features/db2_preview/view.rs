//! The DB2 preview screen. Numbers stay masked on screen until the owner reveals them, and
//! only when the Settings mask is off.

use chrono::{DateTime, Utc};
use eframe::egui::{self, Ui};

use super::{
    Action, Area, Day, DayOrder, DayResult, ListOrder, ManualResult, OutsideDraft, PAGE_SIZE,
    ReasonCount, SWITCH_OFF, Screen, State,
};
use crate::table;
use crate::{
    customer::Row,
    model::{Problem, wib},
    status::{Tone, dot},
    theme::card,
};

/// The two tabs above Queue preview, drawn only when the backend has the route. When its
/// switch is off, one line names it; before the answer nothing is drawn.
pub fn tabs(ui: &mut Ui, screen: &Screen, intents: &mut Vec<Action>) {
    match screen.available {
        Some(true) => {
            ui.horizontal(|ui| {
                if crate::theme::option(ui, !screen.active, "Queue list").clicked() && screen.active
                {
                    intents.push(Action::Hide);
                }
                if crate::theme::option(ui, screen.active, "DB2 preview").clicked()
                    && !screen.active
                {
                    intents.push(Action::Show);
                }
                crate::glossary::help(ui, crate::glossary::Term::Db2);
            });
        }
        Some(false) => {
            egui::Frame::new()
                .fill(ui.visuals().selection.bg_fill)
                .inner_margin(egui::Margin::symmetric(12, 6))
                .corner_radius(5)
                .show(ui, |ui| {
                    ui.set_min_width(ui.available_width());
                    ui.label(SWITCH_OFF);
                });
        }
        None => {}
    }
}

pub fn show(ui: &mut Ui, screen: &mut Screen, now: DateTime<Utc>, intents: &mut Vec<Action>) {
    ui.heading("DB2 customer selection preview");
    if screen.available == Some(false) {
        ui.label(SWITCH_OFF);
        return;
    }
    ui.weak("Read-only. Shows the order the database queue would use; nothing is changed.");
    controls(ui, screen, intents);
    if let Some(problem) = screen.problem {
        ui.colored_label(ui.visuals().error_fg_color, problem.label());
        if problem == Problem::PreviewUnavailable {
            ui.weak("Check the preview login setup in the operator API guide.");
        }
    }
    if let Some(notice) = screen.notice {
        ui.colored_label(ui.visuals().warn_fg_color, notice);
    }
    list(ui, screen, intents);
    manual(ui, screen, intents);
    day(ui, screen, now, intents);
}

fn issue(ui: &mut Ui, issues: &super::Issues, key: &str) {
    if let Some(text) = issues.get(key) {
        ui.colored_label(ui.visuals().error_fg_color, *text);
    }
}

fn outside_fields(ui: &mut Ui, draft: &mut OutsideDraft, issues: &super::Issues) -> bool {
    let mut edited = false;
    ui.horizontal_wrapped(|ui| {
        for (label, text) in [
            ("Confirmed inside sales this month", &mut draft.inside_sales),
            (
                "Confirmed outside sales this month",
                &mut draft.outside_sales,
            ),
        ] {
            let name = ui.label(label);
            edited |= ui
                .add(
                    egui::TextEdit::singleline(text)
                        .desired_width(70.0)
                        .char_limit(6),
                )
                .labelled_by(name.id)
                .changed();
        }
        for (state, label) in [
            (State::Open, "Outside open"),
            (State::Closed, "Outside closed"),
        ] {
            if ui.radio(draft.state == Some(state), label).clicked() {
                draft.state = Some(state);
                edited = true;
            }
        }
    });
    for key in ["inside_sales", "outside_sales", "outside_state"] {
        issue(ui, issues, key);
    }
    edited
}

fn controls(ui: &mut Ui, screen: &mut Screen, intents: &mut Vec<Action>) {
    card(ui, |ui| {
        crate::theme::bar(ui, |ui| {
            let caption = crate::theme::strong(ui, "Active operator");
            egui::ComboBox::from_id_salt("db2-operator")
                .selected_text(screen.operator.as_deref().unwrap_or("Select operator"))
                .show_ui(ui, |ui| {
                    for row in &screen.operators {
                        if ui
                            .selectable_label(
                                screen.operator.as_ref() == Some(&row.id),
                                format!("{} ({})", row.name, row.id),
                            )
                            .clicked()
                        {
                            intents.push(Action::Operator(row.id.clone()));
                        }
                    }
                })
                .response
                .labelled_by(caption.id);
            for (area, label) in Area::CHOICES {
                if ui.radio(screen.draft.area == area, label).clicked() {
                    screen.draft.area = area;
                    intents.push(Action::Edited);
                }
            }
            if ui
                .checkbox(&mut screen.draft.first_day, "First processing day")
                .changed()
            {
                intents.push(Action::Edited);
            }
        });
        if screen.draft.area == Area::Outside
            && outside_fields(ui, &mut screen.draft.outside, &screen.issues)
        {
            intents.push(Action::Edited);
        }
        if ui.add(crate::action::primary("Load preview")).clicked() {
            intents.push(Action::Load);
        }
    });
}

fn list(ui: &mut Ui, screen: &Screen, intents: &mut Vec<Action>) {
    let Some(page) = &screen.page else {
        if screen.problem.is_none() {
            ui.label(if screen.busy {
                "Loading the preview…"
            } else {
                "No preview loaded"
            });
        }
        return;
    };
    card(ui, |ui| {
        let metrics = [
            ("Eligible", page.eligible.to_string()),
            ("For review", page.review.to_string()),
            ("All rows", page.total.to_string()),
            ("Business day (WIB)", page.day.to_string()),
        ];
        let columns = if ui.available_width() >= 630. {
            4
        } else if ui.available_width() >= 310. {
            2
        } else {
            1
        };
        for group in metrics.chunks(columns) {
            ui.columns(columns, |cols| {
                for (column, (label, value)) in cols.iter_mut().zip(group) {
                    column.label(*label);
                    column.strong(egui::RichText::new(value).size(18.));
                }
            });
        }
        ui.separator();
        if page.first_processing_day {
            ui.label("First processing day priority is applied.");
        }
        if page.area == Area::Outside {
            match &page.gate {
                Some(gate) => dot(ui, Tone::Warning, format!("Outside gate: {gate}")),
                None => dot(ui, Tone::Good, "Outside gate: open"),
            }
            if page.target_reached == Some(true) {
                egui::Frame::new()
                    .fill(egui::Color32::from_rgb(255, 244, 206))
                    .inner_margin(8)
                    .show(ui, |ui| {
                        ui.colored_label(
                        egui::Color32::from_rgb(28, 35, 41),
                        "Warning: current or projected outside sales reach the 30% monthly target.",
                    );
                    });
            }
        }
        if screen.list_changed {
            dot(
                ui,
                Tone::Warning,
                "The list changed between pages. Counts and order are from the latest read; load the preview again to start over.",
            );
        }
        screen.numbers.explain(ui);
        if screen.allows_reveal {
            let mut reveal = screen.reveal;
            if ui
                .add_enabled(
                    !screen.busy,
                    egui::Checkbox::new(&mut reveal, "Show full NIK"),
                )
                .changed()
            {
                intents.push(Action::Reveal(reveal));
            }
        }
        let first = if page.rows.is_empty() {
            0
        } else {
            page.offset + 1
        };
        let last = page.offset + page.rows.len();
        ui.horizontal_wrapped(|ui| {
            ui.label(format!("Rows {first}–{last} of {}", page.total));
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
    });
    if page.rows.is_empty() {
        ui.label("No customer rows");
    } else {
        table(ui, &page.rows, screen.reveal && screen.allows_reveal);
    }
}

const COLUMNS: &[table::Column] = &[
    table::center("Position", 68.0),
    table::text("NIK", 155.0),
    table::text("Name", 160.0),
    table::text("Last process time (WIB)", 166.0),
    table::text("Status description", 184.0),
    table::center("Status code", 88.0),
    table::text("Reason", 220.0),
    table::number("Quota", 48.0),
];

fn table(ui: &mut Ui, rows: &[Row], reveal: bool) {
    // The comparison panels follow, so this table leaves them in reach.
    let height = (ui.clip_rect().height() * 0.45).max(165.);
    table::show_sized(ui, "db2-rows", COLUMNS, rows.len(), height, |ui, i, col| {
        let row = &rows[i];
        match col {
            0 => {
                ui.monospace(
                    row.position
                        .map_or_else(|| "Held".to_owned(), |value| value.to_string()),
                );
            }
            1 => {
                ui.monospace(row.nik_label(reveal));
            }
            2 => {
                ui.label(row.name.as_ref().map_or("—", |name| name.as_str()));
            }
            3 => {
                ui.label(row.updated_at.map_or("—".into(), |time| {
                    wib(time).format("%d %b %Y %H:%M:%S").to_string()
                }));
            }
            4 => {
                ui.label(row.status_description.as_deref().unwrap_or("—"));
            }
            5 => {
                ui.monospace(row.status_code.map_or("—".into(), |code| code.to_string()));
            }
            6 => {
                ui.label(row.reason.as_deref().unwrap_or("—"));
            }
            _ => {
                ui.monospace(row.quota.map_or("—".into(), |quota| quota.to_string()));
            }
        }
    });
}

fn reasons(ui: &mut Ui, title: &str, reasons: &[ReasonCount]) {
    if !reasons.is_empty() {
        ui.label(title);
        for item in reasons {
            ui.label(format!("  {}: {}", item.reason, item.count));
        }
    }
}

fn manual(ui: &mut Ui, screen: &Screen, intents: &mut Vec<Action>) {
    ui.add_space(8.0);
    egui::CollapsingHeader::new("Compare with my list").show(ui, |ui| {
        ui.weak(
            "Paste your list of customer numbers. It is sent once, never stored, and only counts come back.",
        );
        ui.horizontal_wrapped(|ui| {
            let paste = ui.button("Paste my list");
            if paste.clicked() {
                paste.request_focus();
                ui.ctx().send_viewport_cmd(egui::ViewportCommand::RequestPaste);
            }
            if paste.has_focus()
                && let Some(text) = take_paste(ui)
            {
                intents.push(Action::Paste(zeroize::Zeroizing::new(text)));
            }
            let count = screen.manual.entries.count();
            if ui
                .add_enabled(count > 0 && !screen.busy && screen.operator.is_some(), egui::Button::new("Send for comparison"))
                .clicked()
            {
                intents.push(Action::Compare);
            }
            if ui
                .add_enabled(count > 0, egui::Button::new("Clear my list"))
                .clicked()
            {
                intents.push(Action::ClearManual);
            }
            ui.label(if count == 0 {
                "No list pasted".to_owned()
            } else {
                format!("{count} numbers pasted (hidden)")
            });
        });
        if let Some(text) = screen.manual.issue {
            ui.colored_label(ui.visuals().error_fg_color, text);
        }
        if let Some(result) = &screen.manual.result {
            manual_result(ui, result);
        }
    });
}

fn manual_result(ui: &mut Ui, result: &ManualResult) {
    ui.label(format!(
        "{} WIB · {} area",
        result.business_day,
        result.area.wire()
    ));
    ui.label(format!(
        "Manual entries: {} · duplicates: {}",
        result.manual_entries, result.duplicate_entries
    ));
    ui.label(format!(
        "Eligible preview: {} · compared prefix: {}",
        result.eligible_preview, result.compared_prefix
    ));
    ui.label(format!(
        "Shared: {} · manual only: {} · preview only: {}",
        result.shared, result.manual_only, result.preview_only
    ));
    reasons(ui, "Manual-only reasons", &result.manual_only_reasons);
    ui.label(match result.relative_order {
        ListOrder::Matches => format!(
            "Relative order matches for {} shared customers.",
            result.shared
        ),
        ListOrder::Differs => format!(
            "Relative order differs for {} shared customers.",
            result.shared
        ),
    });
    if result.exact_match {
        dot(ui, Tone::Good, "Exact list match.");
    } else {
        dot(
            ui,
            Tone::Warning,
            "List differences require operator review.",
        );
    }
}

fn take_paste(ui: &Ui) -> Option<String> {
    ui.input_mut(|input| {
        let index = input
            .events
            .iter()
            .rposition(|event| matches!(event, egui::Event::Paste(_)))?;
        let egui::Event::Paste(text) = input.events.remove(index) else {
            unreachable!()
        };
        Some(text)
    })
}

fn day(ui: &mut Ui, screen: &mut Screen, now: DateTime<Utc>, intents: &mut Vec<Action>) {
    ui.add_space(8.0);
    egui::CollapsingHeader::new("Compare today").show(ui, |ui| {
        ui.weak(
            "The API keeps only keyed fingerprints of today's opening list in its memory. It ends at the end of the WIB day, after 12 hours or when the API restarts.",
        );
        match screen.day().clone() {
            Day::Idle => {
                if ui
                    .add_enabled(!screen.busy && screen.operator.is_some(), egui::Button::new("Open today's comparison"))
                    .clicked()
                {
                    intents.push(Action::OpenDay);
                }
            }
            Day::Open { opened, area } => {
                dot(
                    ui,
                    Tone::Good,
                    format!(
                        "Opening list saved: {} eligible on {} WIB. Open until {}.",
                        opened.eligible_count,
                        opened.business_day,
                        wib(opened.expires_at).format("%d %b %H:%M")
                    ),
                );
                if opened.expires_at <= now {
                    ui.colored_label(ui.visuals().warn_fg_color, "This comparison has expired.");
                }
                ui.label("Run the operator's final database sync, then close the comparison.");
                if area == Area::Outside {
                    ui.label("Closing outside inputs");
                    if outside_fields(ui, &mut screen.closing, &screen.closing_issues) {
                        intents.push(Action::Edited);
                    }
                }
                ui.horizontal_wrapped(|ui| {
                    if ui
                        .add_enabled(!screen.busy, egui::Button::new("Close comparison"))
                        .clicked()
                    {
                        intents.push(Action::CloseDay);
                    }
                    if ui
                        .add_enabled(!screen.busy, egui::Button::new("Discard comparison"))
                        .clicked()
                    {
                        intents.push(Action::DiscardDay);
                    }
                });
            }
            Day::Closed(result) => {
                day_result(ui, &result);
                if ui.button("Start another comparison").clicked() {
                    intents.push(Action::RestartDay);
                }
            }
            Day::Gone(text) => {
                dot(ui, Tone::Warning, text);
                if ui.button("Start again").clicked() {
                    intents.push(Action::RestartDay);
                }
            }
        }
    });
}

fn day_result(ui: &mut Ui, result: &DayResult) {
    ui.label(format!(
        "Eligible before and after: {} → {}",
        result.eligible_before, result.eligible_after
    ));
    ui.label(format!(
        "Added: {} · removed: {}",
        result.added, result.removed
    ));
    reasons(ui, "Removal reasons", &result.removal_reasons);
    ui.label(format!(
        "Retained with a changed eligibility reason: {}",
        result.reason_changed
    ));
    ui.label(match result.relative_order {
        DayOrder::Unchanged => format!(
            "Relative order unchanged among {} retained with the same reason.",
            result.retained_same_reason
        ),
        DayOrder::Changed => format!(
            "Relative order changed among {} retained with the same reason.",
            result.retained_same_reason
        ),
    });
}
