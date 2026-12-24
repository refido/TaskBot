use chrono::{DateTime, Utc};
use eframe::egui::{self, Ui};
use uuid::Uuid;

use crate::table;
use crate::{
    controller::{BrowseIntent, Intent},
    facts::{self, Fact, fact},
    model::{Page, wib},
    privacy::{self, Privacy, Why},
    recovery::{Action, Decision, Detail, Event, EventState, JournalState, State},
    status::{Tone, sentence},
    theme::card,
};

pub fn show(ui: &mut Ui, state: &State, privacy: &Privacy, intents: &mut Vec<Intent>) {
    egui::ScrollArea::vertical()
        .id_salt("recovery")
        .show(ui, |ui| {
            crate::theme::page_title(ui, "Recovery review", |ui| {
                crate::glossary::help(ui, crate::glossary::Term::Recovery);
                if ui.button("Refresh recovery").clicked() {
                    intents.push(Intent::Recovery(Action::Refresh));
                }
            });
            crate::theme::hint(ui, "Review outstanding events against Rekap Penjualan. Interrupted runs are listed separately.");
            if let Some(message) = state.notice {
                crate::theme::prose(ui, message);
            }
            if let Some(focus) = &state.focus {
                crate::theme::bar(ui, |ui| {
                    ui.label(format!(
                        "Showing recovery for {}",
                        text(Some(&focus.operator_id))
                    ));
                    if ui.button("Show all recovery events").clicked() {
                        intents.push(Intent::Recovery(Action::ClearFocus));
                    }
                });
                if let Some(reference) = &focus.report_reference {
                    facts::list(ui, &[line("Report run", Some(reference)).code()]);
                }
            }
            let unread = state.inventory.is_none() && state.inventory_problem.is_none();
            if unread {
                crate::skeleton::card(ui, "Reading recovery evidence…");
            } else if state.loading.is_some() {
                ui.weak("Reading recovery evidence…");
            }
            if let Some(problem) = state.inventory_problem {
                let words = format!("Recovery read failed. {}", problem.label());
                sentence(ui, Tone::Failed, words);
                if state.inventory.is_some() {
                    ui.label("Showing the last recovery inventory.");
                }
            }
            crate::recovery::correction_view::show(ui, state, intents);
            if let Some(inventory) = &state.inventory {
                if inventory.directory_state != JournalState::Present {
                    sentence(ui, Tone::Warning, inventory.directory_state.label());
                }
                if !inventory.complete || inventory.has_outstanding.is_none() {
                    sentence(ui, Tone::Warning, "Recovery inventory is incomplete.");
                }
                match inventory.other_journal_count {
                    Some(count) if count > 0 => {
                        let words = format!("Warning: {count} unattributed recovery folders.");
                        sentence(ui, Tone::Warning, words);
                    }
                    None => sentence(
                        ui,
                        Tone::Warning,
                        "Unattributed recovery folder count unavailable.",
                    ),
                    _ => {}
                }
                if state.inventory_problem.is_none() && inventory.clear_of_events() {
                    sentence(ui, Tone::Good, "No outstanding journal events.");
                }
                if state.selection.is_some() {
                    card(ui, |ui| detail_card(ui, state, privacy, intents));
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
                            crate::theme::title(ui, text(Some(&operator.operator_id)), 16.);
                            let tone = match operator.journal_state {
                                JournalState::Empty => Tone::Good,
                                JournalState::Outstanding | JournalState::Busy => {
                                    Tone::Warning
                                }
                                state if state.needs_check() => Tone::Warning,
                                _ => Tone::Neutral,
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
                                    let name = format!(
                                        "Review event {} for {}",
                                        index + 1,
                                        text(Some(&operator.operator_id))
                                    );
                                    if ui.horizontal(|ui| ui.button(name).clicked()).inner {
                                        intents
                                            .push(Intent::Recovery(Action::Open(event.event_id)));
                                    }
                                });
                            }
                        });
                    }
                });
                card(ui, |ui| {
                    crate::theme::title(ui, "Interrupted runs", 16.);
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

fn line<'a>(label: &'a str, value: Option<&str>) -> Fact<'a> {
    fact(label, text(value)).whole(": ")
}

fn time(label: &str, instant: Option<DateTime<Utc>>) -> Fact<'_> {
    let value = instant.map(|instant| wib(instant).format("%Y-%m-%d %H:%M:%S WIB").to_string());
    line(label, value.as_deref())
}

fn event_facts(event: &Event) -> Vec<Fact<'static>> {
    let digits = event
        .last_four_digits
        .as_deref()
        .filter(|value| value.len() == 4 && value.bytes().all(|byte| byte.is_ascii_digit()));
    vec![
        time("Attempt started", event.attempt_started_at),
        time("Attempt finished", event.attempt_finished_at),
        line("Run", event.run_reference.as_deref()),
        line("Last four digits", digits),
        line("Customer name", event.name.value().map(String::as_str)),
        line(
            "Customer type",
            event.customer_type.value().map(String::as_str),
        ),
    ]
}

fn event_summary(ui: &mut Ui, event: &Event) {
    crate::theme::strong(ui, event.state.label());
    if let Some(reason) = event.hold_text() {
        crate::theme::prose(ui, reason);
    }
    facts::show(ui, &event_facts(event));
}

fn detail_card(ui: &mut Ui, state: &State, privacy: &Privacy, intents: &mut Vec<Intent>) {
    crate::theme::bar(ui, |ui| {
        crate::theme::title(ui, "Event evidence", 20.);
        if ui.button("Close event").clicked() {
            intents.push(Intent::Recovery(Action::Back));
        }
        if ui.button("Recovery guide").clicked() {
            intents.push(Intent::OpenDoc("guides/gui-user-guide.md"));
        }
    });
    ui.label("Only Rekap Penjualan for the correct operator settles what happened in the shop.");
    if let Some(problem) = state.detail_problem {
        let words = format!("Event evidence unavailable. {}", problem.label());
        sentence(ui, Tone::Failed, words);
    }
    if let Some(detail) = &state.detail {
        evidence(ui, detail, intents);
    } else if state.detail_problem.is_none() {
        crate::skeleton::lines(ui, 5);
    }
    crate::theme::bar(ui, |ui| {
        let number = state.number.as_ref();
        if let Some(number) = number.filter(|_| privacy.allows() || state.reveal_until.is_some()) {
            ui.label(format!("Customer number: {}", number.as_str()));
            if state.reveal_until.is_some() && ui.button("Hide number").clicked() {
                intents.push(Intent::Recovery(Action::HideNumber));
            }
        } else if !privacy.allows_manual() {
            ui.weak(privacy::view::reason(Why::Unwatched));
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
    });
    ui.separator();
    crate::theme::title(ui, "Decision", 16.);
    recovery_controls(ui, state, intents);
}

fn recovery_controls(ui: &mut Ui, state: &State, intents: &mut Vec<Intent>) {
    let enabled = state.detail.as_ref().is_some_and(|d| d.actions_enabled);
    let wait = if !enabled {
        Some(
            "Actions require event details and TASKBOT_API_RECOVERY_ACTIONS=1 on the API and worker.",
        )
    } else if state.detail.as_ref().is_some_and(|d| {
        d.operator_has_active_run.value() == Some(&true) && !d.event.finishes_itself()
    }) {
        Some(
            "This operator is selling now. Decide after its run. The other operators can keep selling.",
        )
    } else if !state.can_decide() {
        Some("Wait for recovery to finish, then refresh.")
    } else {
        None
    };
    if let Some(wait) = wait {
        crate::theme::prose(ui, wait);
    }
    if let Some(decision) = state.review {
        match decision {
            Decision::Sale(at) => {
                crate::theme::strong(ui, format!("Record a verified sale at {}?", wib(at)));
                crate::theme::prose(
                    ui,
                    "A queued run of this operator starts by itself after its last open sale.",
                );
            }
            Decision::NoSale => {
                let again = "Record no sale? A queued run of this operator can then start at once and sell to this customer again.";
                crate::theme::prose(ui, again);
                sentence(
                    ui,
                    Tone::Warning,
                    "Continue only if Rekap Penjualan shows no sale for this attempt.",
                );
            }
            Decision::Drain(_) => {
                crate::theme::prose(
                    ui,
                    "Deliver all recorded outcomes for this operator? Open attempts will stay open.",
                );
            }
        }
        crate::theme::bar(ui, |ui| {
            let confirm = egui::Button::new("Confirm decision");
            if ui.add_enabled(state.allows(decision), confirm).clicked() {
                intents.push(Intent::Recovery(Action::Confirm));
            }
            if ui.button("Cancel decision").clicked() {
                intents.push(Intent::Recovery(Action::Cancel));
            }
        });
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
        crate::theme::prose(
            ui,
            "Check this operator's Rekap Penjualan. For a sale enter receipt time in WIB (YYYY-MM-DD HH:MM:SS).",
        );
        crate::form::show(ui, |ui| {
            crate::form::row(ui, "Receipt time (WIB)", |ui, label| {
                let field = egui::TextEdit::singleline(&mut receipt)
                    .char_limit(19)
                    .hint_text("YYYY-MM-DD HH:MM:SS")
                    .desired_width(190.);
                if ui.add(field).labelled_by(label.id).changed() {
                    intents.push(Intent::Recovery(Action::Receipt(receipt.clone())));
                }
            });
        });
    }
    let sale = DateTime::parse_from_str(&format!("{receipt} +0700"), "%Y-%m-%d %H:%M:%S %z")
        .ok()
        .map(|v| Decision::Sale(v.to_utc()));
    if state.can_decide() && !receipt.is_empty() && !sale.is_some_and(|d| state.allows(d)) {
        sentence(
            ui,
            Tone::Warning,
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
        sentence(
            ui,
            Tone::Warning,
            "The report shows a completed sale. Check the receipt before recording it.",
        );
    }
    crate::theme::bar(ui, |ui| {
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
    let mut event = vec![line("Operator", Some(&detail.operator_id))];
    event.extend(event_facts(&detail.event));
    facts::group(ui, detail.event.state.label(), &event);
    if let Some(reason) = detail.event.hold_text() {
        crate::theme::prose(ui, reason);
    }
    if detail.event.attempt_started_at.is_none() {
        sentence(
            ui,
            Tone::Warning,
            "No valid start time. Leave this event open and review it with the owner. Never record no sale.",
        );
    }
    run_evidence(ui, detail, intents);
    let mut customer = Vec::new();
    if let Some(row) = detail.customer_row.value() {
        customer.extend([
            line("Current customer row", Some("Available")),
            line("Current name", row.name.as_deref()),
            line("Current type", row.customer_type.as_deref()),
            line("Current status", row.status_description.as_deref()),
            line(
                "Current status code",
                row.status_code.map(|code| code.to_string()).as_deref(),
            ),
            line(
                "Current quota",
                row.quota.map(|quota| quota.to_string()).as_deref(),
            ),
            time("Customer updated", row.updated_at),
            time("Customer last sale", row.last_transaction_at),
        ]);
    } else {
        customer.push(line("Current customer row", None));
    }
    facts::group(ui, "Customer now", &customer);
    let mut receipt = Vec::new();
    if let Some(window) = detail.receipt_window.value() {
        let edges = if window.inclusive {
            "Inclusive, to the second"
        } else {
            "Endpoints excluded, to the second"
        };
        receipt.extend([
            line("Receipt window", Some(edges)),
            time("Earliest receipt time", Some(window.earliest)),
            time("Latest receipt time", Some(window.latest)),
        ]);
    } else {
        receipt.push(line("Receipt window", None));
    }
    receipt.push(line(
        "Delivery receipt",
        (detail.delivery_receipt.policy == "checked_when_worker_acts")
            .then_some("Unavailable here. Checked when the worker acts."),
    ));
    facts::group(ui, "Receipt", &receipt);
}

fn run_evidence(ui: &mut Ui, detail: &Detail, intents: &mut Vec<Intent>) {
    let mut rows = Vec::new();
    if let Some(attempt) = detail.attempt_window.value() {
        rows.extend([
            line("Attempt window", Some("Available")),
            time("Window start", attempt.started_at),
            time("Window finish", attempt.finished_at),
        ]);
    } else {
        rows.push(line("Attempt window", None));
    }
    let run = detail.run.value();
    if let Some(run) = run {
        rows.extend([
            line("Run evidence", Some(&run.reference)),
            line("Run status", run.status.value().map(String::as_str)),
        ]);
    } else {
        rows.push(line("Run evidence", None));
    }
    if let Some(report) = detail.report_row.value() {
        rows.extend([
            line("Matched report row", Some("Available")),
            line("Report status", Some(&report.status)),
            time("Report started", Some(report.started_at)),
            time("Report finished", Some(report.finished_at)),
        ]);
    } else {
        rows.push(line("Matched report row", None));
    }
    rows.push(line(
        "Operator has an active run",
        detail
            .operator_has_active_run
            .value()
            .map(|active| if *active { "Yes" } else { "No" }),
    ));
    facts::group(ui, "Run and report", &rows);
    if let Some(id) = run
        .and_then(|run| run.link.as_deref())
        .and_then(|link| link.strip_prefix("/v1/runs/"))
        .and_then(|id| Uuid::parse_str(id).ok())
    {
        run_button(ui, "evidence", id, intents);
    }
}

fn run_button(ui: &mut Ui, context: &str, id: Uuid, intents: &mut Vec<Intent>) {
    if ui.button(format!("Open {context} run {id}")).clicked() {
        intents.extend([
            Intent::Navigate(Page::Runs),
            Intent::Browse(BrowseIntent::Run(id)),
        ]);
    }
}
