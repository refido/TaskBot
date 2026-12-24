use chrono::{DateTime, Utc};
use eframe::egui::{self, Ui};
use uuid::Uuid;

use crate::table;
use crate::{
    controller::{BrowseIntent, Intent},
    model::{Page, wib},
    recovery::{Action, Decision, Detail, Event, EventState, JournalState, State},
    theme::card,
};

pub fn show(ui: &mut Ui, state: &State, intents: &mut Vec<Intent>) {
    egui::ScrollArea::vertical()
        .id_salt("recovery")
        .show(ui, |ui| {
            ui.horizontal_wrapped(|ui| {
                ui.heading("Recovery review");
                crate::glossary::help(ui, crate::glossary::Term::Recovery);
            });
            ui.weak("Review outstanding events against Rekap Penjualan. Interrupted runs are listed separately.");
            if ui.button("Refresh recovery").clicked() {
                intents.push(Intent::Recovery(Action::Refresh));
            }
            if let Some(message) = state.notice {
                ui.label(message);
            }
            if let Some(focus) = &state.focus {
                ui.label(format!(
                    "Showing recovery for {}",
                    text(Some(&focus.operator_id))
                ));
                if let Some(reference) = &focus.report_reference {
                    line(ui, "Report run", Some(reference));
                }
                if ui.button("Show all recovery events").clicked() {
                    intents.push(Intent::Recovery(Action::ClearFocus));
                }
            }
            if state.loading.is_some()
                || (state.inventory.is_none() && state.inventory_problem.is_none())
            {
                ui.label("Reading recovery evidence…");
            }
            if let Some(problem) = state.inventory_problem {
                ui.label(format!("Recovery read failed. {}", problem.label()));
                if state.inventory.is_some() {
                    ui.label("Showing the last recovery inventory.");
                }
            }
            crate::recovery::correction_view::show(ui, state, intents);
            if let Some(inventory) = &state.inventory {
                if inventory.directory_state != JournalState::Present {
                    ui.label(inventory.directory_state.label());
                }
                if !inventory.complete || inventory.has_outstanding.is_none() {
                    ui.label("Recovery inventory is incomplete.");
                }
                match inventory.other_journal_count {
                    Some(count) if count > 0 => {
                        ui.label(format!("Warning: {count} unattributed recovery folders."));
                    }
                    None => {
                        ui.label("Unattributed recovery folder count unavailable.");
                    }
                    _ => {}
                }
                if state.inventory_problem.is_none() && inventory.clear_of_events() {
                    ui.label("No outstanding journal events.");
                }
                if state.selection.is_some() {
                    card(ui, |ui| detail_card(ui, state, intents));
                }
                let mut visible = 0;
                ui.columns(if ui.available_width() >= 1100. { 2 } else { 1 }, |cols| {
                    for operator in &inventory.operators {
                        if state
                            .focus
                            .as_ref()
                            .is_some_and(|focus| focus.operator_id != operator.operator_id)
                        {
                            continue;
                        }
                        let col = visible % cols.len();
                        visible += 1;
                        card(&mut cols[col], |ui| {
                            crate::theme::strong(ui, text(Some(&operator.operator_id)));
                            let tone = match operator.journal_state {
                                JournalState::Empty => crate::status::Tone::Good,
                                JournalState::Outstanding | JournalState::Busy => {
                                    crate::status::Tone::Warning
                                }
                                _ => crate::status::Tone::Neutral,
                            };
                            crate::status::dot(ui, tone, operator.journal_state.label());
                            if operator.journal_state.needs_check() {
                                ui.label("TaskBot writes nothing to this journal, and this operator's next run may wait. Keep the file: it can hold the only record of a sale. The steps are in the API guide under \"A journal that TaskBot cannot verify\".");
                            }
                            let events = operator.events.iter().filter(|event| {
                                state
                                    .focus
                                    .as_ref()
                                    .and_then(|focus| focus.report_reference.as_ref())
                                    .is_none_or(|reference| {
                                        event.run_reference.as_ref() == Some(reference)
                                    })
                            });
                            if state.focus.is_some()
                                && state.inventory_problem.is_none()
                                && matches!(
                                    operator.journal_state,
                                    JournalState::Empty | JournalState::Outstanding
                                )
                                && events.clone().next().is_none()
                            {
                                ui.label("No outstanding events match this run.");
                            }
                            for (index, event) in events.enumerate() {
                                ui.push_id(event.event_id, |ui| {
                                    ui.separator();
                                    event_summary(ui, event);
                                    if ui.horizontal(|ui|ui
                                        .button(format!(
                                            "Review event {} for {}",
                                            index + 1,
                                            text(Some(&operator.operator_id))
                                        ))
                                        .clicked()).inner
                                    {
                                        intents
                                            .push(Intent::Recovery(Action::Open(event.event_id)));
                                    }
                                });
                            }
                        });
                    }
                });
                card(ui, |ui| {
                    ui.heading("Interrupted runs");
                    interrupted(ui, inventory, state.inventory_problem.is_none(), intents);
                });
            }
        });
}

fn interrupted(
    ui: &mut Ui,
    inventory: &crate::recovery::Inventory,
    fresh: bool,
    intents: &mut Vec<Intent>,
) {
    if inventory.interrupted_runs.is_empty() && fresh {
        if inventory.complete && inventory.has_outstanding.is_some() {
            ui.label("No interrupted runs reported.");
        } else {
            ui.weak("Refresh after the inventory check completes to confirm interrupted runs.");
        }
    }
    if !inventory.interrupted_runs.is_empty() {
        ui.weak(format!(
            "Interrupted runs shown · {}. Check the outcome before starting new work.",
            inventory.interrupted_runs.len()
        ));
        table::show(
            ui,
            "recovery-interrupted",
            &[
                table::text("Operator", 123.),
                table::text("Reason", 235.),
                table::text("Run ID", 309.),
                table::text("Action", 115.),
            ],
            inventory.interrupted_runs.len(),
            |ui, i, col| {
                let run = &inventory.interrupted_runs[i];
                match col {
                    0 => {
                        ui.monospace(text(Some(&run.operator_id)));
                    }
                    1 => {
                        let reason = text(run.reason.as_deref());
                        ui.label(reason.replace('_', " ")).on_hover_text(reason);
                    }
                    2 => {
                        ui.monospace(run.run_id.to_string());
                    }
                    _ => {
                        let r = ui.button("Open run");
                        r.widget_info(|| {
                            egui::WidgetInfo::labeled(
                                egui::WidgetType::Button,
                                true,
                                format!("Open interrupted run {}", run.run_id),
                            )
                        });
                        if r.clicked() {
                            intents.extend([
                                Intent::Navigate(Page::Runs),
                                Intent::Browse(BrowseIntent::Run(run.run_id)),
                            ]);
                        }
                    }
                }
            },
        );
    }
}

fn text(value: Option<&str>) -> &str {
    value
        .filter(|value| {
            !value.is_empty()
                && !value
                    .split(|ch: char| !ch.is_ascii_digit())
                    .any(|part| part.len() >= 16)
        })
        .unwrap_or("Unavailable")
}

fn line(ui: &mut Ui, label: &str, value: Option<&str>) {
    ui.label(format!("{label}: {}", text(value)));
}

fn time(ui: &mut Ui, label: &str, instant: Option<DateTime<Utc>>) {
    let value = instant.map(|instant| wib(instant).format("%Y-%m-%d %H:%M:%S WIB").to_string());
    line(ui, label, value.as_deref());
}

fn event_summary(ui: &mut Ui, event: &Event) {
    crate::theme::strong(ui, event.state.label());
    if let Some(reason) = event.hold_text() {
        ui.label(reason);
    }
    ui.columns(if ui.available_width() >= 600. { 2 } else { 1 }, |cols| {
        let last = cols.len() - 1;
        let ui = &mut cols[0];
        time(ui, "Attempt started", event.attempt_started_at);
        time(ui, "Attempt finished", event.attempt_finished_at);
        line(ui, "Run", event.run_reference.as_deref());
        let ui = &mut cols[last];
        line(
            ui,
            "Last four digits",
            event.last_four_digits.as_deref().filter(|value| {
                value.len() == 4 && value.bytes().all(|byte| byte.is_ascii_digit())
            }),
        );
        line(ui, "Customer name", event.name.value().map(String::as_str));
        line(
            ui,
            "Customer type",
            event.customer_type.value().map(String::as_str),
        );
    });
}

fn detail_card(ui: &mut Ui, state: &State, intents: &mut Vec<Intent>) {
    ui.heading("Event evidence");
    if ui.button("Close event").clicked() {
        intents.push(Intent::Recovery(Action::Back));
    }
    ui.label("Only Rekap Penjualan for the correct operator settles what happened in the shop.");
    if let Some(problem) = state.detail_problem {
        ui.label(format!("Event evidence unavailable. {}", problem.label()));
    }
    if let Some(detail) = &state.detail {
        evidence(ui, detail, intents);
    }
    if let Some(number) = &state.number {
        ui.label(format!("Customer number: {}", number.as_str()));
        if ui.button("Hide number").clicked() {
            intents.push(Intent::Recovery(Action::HideNumber));
        }
    } else if (state.detail.is_some() || state.inventory_problem.is_some())
        && ui
            .add_enabled(state.loading.is_none(), egui::Button::new("Show number"))
            .clicked()
    {
        intents.push(Intent::Recovery(Action::ShowNumber));
    }
    if let Some(notice) = state.number_notice {
        ui.label(notice);
    }
    ui.separator();
    recovery_controls(ui, state, intents);
    if ui.button("Recovery guide").clicked() {
        intents.push(Intent::OpenDoc("guides/gui-user-guide.md"));
    }
}

fn recovery_controls(ui: &mut Ui, state: &State, intents: &mut Vec<Intent>) {
    let enabled = state.detail.as_ref().is_some_and(|d| d.actions_enabled);
    if !enabled {
        ui.label("Actions require event details and TASKBOT_API_RECOVERY_ACTIONS=1 on the API and worker.");
    } else if state.detail.as_ref().is_some_and(|d| {
        d.operator_has_active_run.value() == Some(&true) && !d.event.finishes_itself()
    }) {
        ui.label("This operator is selling now. Decide after its run. The other operators can keep selling.");
    } else if !state.can_decide() {
        ui.label("Wait for recovery to finish, then refresh.");
    }
    if let Some(decision) = state.review {
        match decision {
            Decision::Sale(at) => {
                ui.label(format!("Record a verified sale at {}?", wib(at)));
                ui.label(
                    "A queued run of this operator starts by itself after its last open sale.",
                );
            }
            Decision::NoSale => {
                ui.label("Record no sale? A queued run of this operator can then start at once and sell to this customer again.");
                ui.label("Continue only if Rekap Penjualan shows no sale for this attempt.");
            }
            Decision::Drain(_) => {
                ui.label("Deliver all recorded outcomes for this operator? Open attempts will stay open.");
            }
        }
        if ui
            .add_enabled(
                state.allows(decision),
                egui::Button::new("Confirm decision"),
            )
            .clicked()
        {
            intents.push(Intent::Recovery(Action::Confirm));
        }
        if ui.button("Cancel decision").clicked() {
            intents.push(Intent::Recovery(Action::Cancel));
        }
        return;
    }
    let drain = match state.detail.as_ref().map(|d| d.event.state) {
        Some(EventState::Confirmed) => Decision::Drain("confirmed"),
        _ => Decision::Drain("pending_delivery"),
    };
    let mut receipt = state.receipt.clone();
    if enabled
        && matches!(
            state.detail.as_ref().map(|d| d.event.state),
            Some(EventState::NeedsReceiptCheck)
        )
    {
        ui.label("Check this operator's Rekap Penjualan. For a sale enter receipt time in WIB (YYYY-MM-DD HH:MM:SS).");
        if ui
            .add(egui::TextEdit::singleline(&mut receipt).char_limit(19))
            .changed()
        {
            intents.push(Intent::Recovery(Action::Receipt(receipt.clone())));
        }
    }
    let sale = DateTime::parse_from_str(&format!("{receipt} +0700"), "%Y-%m-%d %H:%M:%S %z")
        .ok()
        .map(|v| Decision::Sale(v.to_utc()));
    if state.can_decide() && !receipt.is_empty() && !sale.is_some_and(|d| state.allows(d)) {
        ui.label(
            "Check the WIB date, seconds and receipt window. Refresh to update the latest time.",
        );
    }
    if enabled
        && state.detail.as_ref().is_some_and(|d| {
            d.report_row
                .value()
                .is_some_and(|row| row.status == "completed")
        })
    {
        ui.label("The report shows a completed sale. Check the receipt before recording it.");
    }
    ui.horizontal_wrapped(|ui| {
        for (label, decision) in [
            ("Record verified sale", sale),
            ("Record no sale", Some(Decision::NoSale)),
            ("Deliver recorded outcomes", Some(drain)),
        ] {
            if ui
                .add_enabled(
                    decision.is_some_and(|d| state.allows(d)),
                    egui::Button::new(label),
                )
                .clicked()
                && let Some(d) = decision
            {
                intents.push(Intent::Recovery(Action::Review(d)));
            }
        }
        if ui
            .add_enabled(
                enabled && state.pending.is_none(),
                egui::Button::new("Leave open"),
            )
            .clicked()
        {
            intents.push(Intent::Recovery(Action::Back));
        }
    });
}

fn evidence(ui: &mut Ui, detail: &Detail, intents: &mut Vec<Intent>) {
    line(ui, "Operator", Some(&detail.operator_id));
    event_summary(ui, &detail.event);
    if detail.event.attempt_started_at.is_none() {
        ui.label("No valid start time. Leave this event open and review it with the owner. Never record no sale.");
    }
    if let Some(attempt) = detail.attempt_window.value() {
        line(ui, "Attempt window", Some("Available"));
        time(ui, "Window start", attempt.started_at);
        time(ui, "Window finish", attempt.finished_at);
    } else {
        line(ui, "Attempt window", None);
    }
    if let Some(run) = detail.run.value() {
        line(ui, "Run evidence", Some(&run.reference));
        line(ui, "Run status", run.status.value().map(String::as_str));
        if let Some(id) = run
            .link
            .as_deref()
            .and_then(|link| link.strip_prefix("/v1/runs/"))
            .and_then(|id| Uuid::parse_str(id).ok())
        {
            run_button(ui, "evidence", id, intents);
        }
    } else {
        line(ui, "Run evidence", None);
    }
    if let Some(report) = detail.report_row.value() {
        line(ui, "Matched report row", Some("Available"));
        line(ui, "Report status", Some(&report.status));
        time(ui, "Report started", Some(report.started_at));
        time(ui, "Report finished", Some(report.finished_at));
    } else {
        line(ui, "Matched report row", None);
    }
    if let Some(customer) = detail.customer_row.value() {
        line(ui, "Current customer row", Some("Available"));
        line(ui, "Current name", customer.name.as_deref());
        line(ui, "Current type", customer.customer_type.as_deref());
        line(ui, "Current status", customer.status_description.as_deref());
        line(
            ui,
            "Current status code",
            customer.status_code.map(|code| code.to_string()).as_deref(),
        );
        line(
            ui,
            "Current quota",
            customer.quota.map(|quota| quota.to_string()).as_deref(),
        );
        time(ui, "Customer updated", customer.updated_at);
        time(ui, "Customer last sale", customer.last_transaction_at);
    } else {
        line(ui, "Current customer row", None);
    }
    line(
        ui,
        "Operator has an active run",
        detail
            .operator_has_active_run
            .value()
            .map(|active| if *active { "Yes" } else { "No" }),
    );
    if let Some(window) = detail.receipt_window.value() {
        line(
            ui,
            "Receipt window",
            Some(if window.inclusive {
                "Inclusive, to the second"
            } else {
                "Endpoints excluded, to the second"
            }),
        );
        time(ui, "Earliest receipt time", Some(window.earliest));
        time(ui, "Latest receipt time", Some(window.latest));
    } else {
        line(ui, "Receipt window", None);
    }
    line(
        ui,
        "Delivery receipt",
        (detail.delivery_receipt.policy == "checked_when_worker_acts")
            .then_some("Unavailable here. Checked when the worker acts."),
    );
}

fn run_button(ui: &mut Ui, context: &str, id: Uuid, intents: &mut Vec<Intent>) {
    if ui.button(format!("Open {context} run {id}")).clicked() {
        intents.extend([
            Intent::Navigate(Page::Runs),
            Intent::Browse(BrowseIntent::Run(id)),
        ]);
    }
}
