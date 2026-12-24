//! Needs your decision: the owner's manual no-sale correction (manual correction plan,
//! section 4). Shown only when the API reports TASKBOT_REKAP_MANUAL_CORRECTION=1.

use chrono::{DateTime, Utc};
use eframe::egui::{self, RichText, Ui};

use crate::{
    controller::Intent,
    facts::{self, fact},
    model::{Problem, wib},
    recovery::{
        Action, Candidate, CorrectionAction, EVENT_GONE, Flow, Preview, State, Step, check_text,
        refusal_text, warning_text,
    },
    status::{Tone, dot, sentence},
    theme::card,
};

fn send(intents: &mut Vec<Intent>, action: CorrectionAction) {
    intents.push(Intent::Recovery(Action::Correction(action)));
}

fn when(instant: Option<DateTime<Utc>>) -> String {
    instant.map_or_else(
        || "Unavailable".to_owned(),
        |instant| wib(instant).format("%Y-%m-%d %H:%M:%S WIB").to_string(),
    )
}

fn words(code: Option<&str>) -> String {
    code.filter(|code| {
        !code.is_empty()
            && code.len() <= 64
            && code
                .bytes()
                .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'_' || b == b'/')
            && code.bytes().filter(u8::is_ascii_digit).count() < 16
    })
    .map_or_else(
        || "Unavailable".to_owned(),
        |code| code.replace(['_', '/'], " "),
    )
}

fn digits(candidate: &Candidate) -> &str {
    candidate
        .last_four_digits
        .as_deref()
        .filter(|value| value.len() == 4 && value.bytes().all(|b| b.is_ascii_digit()))
        .unwrap_or("????")
}

fn rekap(candidate: &Candidate) -> String {
    match candidate.rekap.source.as_str() {
        "settlement" | "shadow" => format!(
            "Rekap {}: {} ({})",
            candidate.rekap.source,
            words(candidate.rekap.verdict.as_deref()),
            words(candidate.rekap.reason.as_deref())
        ),
        _ => "Rekap not checked by TaskBot".to_owned(),
    }
}

pub fn show(ui: &mut Ui, state: &State, intents: &mut Vec<Intent>) {
    let Some(list) = &state.corrections else {
        return;
    };
    card(ui, |ui| {
        crate::theme::title(ui, "Needs your decision", 20.);
        crate::theme::hint(
            ui,
            "Sales TaskBot could not confirm. Check each one in Rekap Penjualan before you decide.",
        );
        crate::theme::bar(ui, |ui| {
            let mut operators: Vec<&str> = list
                .items
                .iter()
                .map(|item| item.operator_id.as_str())
                .collect();
            operators.sort_unstable();
            operators.dedup();
            if crate::theme::option(ui, state.filter_operator.is_none(), "All operators").clicked()
            {
                send(intents, CorrectionAction::FilterOperator(None));
            }
            for operator in operators {
                let selected = state.filter_operator.as_deref() == Some(operator);
                if crate::theme::option(ui, selected, operator).clicked() {
                    send(
                        intents,
                        CorrectionAction::FilterOperator(Some(operator.to_owned())),
                    );
                }
            }
            let mut overdue = state.overdue_only;
            if ui.checkbox(&mut overdue, "Overdue only").changed() {
                send(intents, CorrectionAction::OverdueOnly(overdue));
            }
        });
        let items = state.visible_corrections();
        if items.is_empty() {
            ui.label("Nothing needs your decision.");
        }
        let busy = state
            .correction
            .as_ref()
            .is_some_and(|flow| matches!(flow.step, Step::Sending | Step::Unsure | Step::Waiting));
        for item in items {
            ui.push_id(item.event_id, |ui| {
                ui.separator();
                ui.horizontal_wrapped(|ui| {
                    crate::theme::strong(ui, &item.operator_id);
                    if item.overdue {
                        dot(ui, Tone::Warning, "Older than 1 day");
                    }
                });
                facts::list(
                    ui,
                    &[
                        fact("Customer", format!("****{}", digits(item))),
                        fact("Attempt", when(item.attempt_started_at)),
                        fact("Rekap", rekap(item)),
                    ],
                );
                if let Some(job) = &item.pending_job {
                    ui.label(format!("Correction {}", words(Some(&job.state))));
                } else if item.state == "audit_hold" {
                    ui.weak("Audit hold: shown for information. No action here.");
                } else if ui
                    .add_enabled(
                        !busy,
                        egui::Button::new(format!(
                            "Review customer ****{} for operator {}",
                            digits(item),
                            item.operator_id
                        )),
                    )
                    .clicked()
                {
                    send(intents, CorrectionAction::Review(item.event_id));
                }
            });
        }
    });
    if let Some(flow) = &state.correction {
        card(ui, |ui| review(ui, flow, intents));
    }
}

fn review(ui: &mut Ui, flow: &Flow, intents: &mut Vec<Intent>) {
    crate::theme::title(ui, "Review changes", 20.);
    if flow.step == Step::Gone {
        crate::theme::warning_banner(ui, EVENT_GONE);
        if ui.button("Close").clicked() {
            send(intents, CorrectionAction::Close);
        }
        return;
    }
    if let Some(problem) = flow.problem
        && flow.step != Step::Unsure
    {
        let words = format!("Correction read failed. {}", problem.label());
        sentence(ui, Tone::Failed, words);
    }
    let Some(preview) = &flow.preview else {
        if flow.step == Step::Loading {
            ui.weak("Reading what a no-sale would change…");
            crate::skeleton::lines(ui, 4);
        }
        if ui.button("Cancel").clicked() {
            send(intents, CorrectionAction::Close);
        }
        return;
    };
    if flow.stale {
        crate::theme::warning_banner(
            ui,
            "The evidence changed since your review. Review it again.",
        );
    }
    if let Some(code) = &flow.refusal {
        crate::theme::warning_banner(ui, refusal_text(code));
    }
    panels(ui, preview);
    match flow.step {
        Step::Review | Step::Confirm => checks(ui, flow, preview, intents),
        Step::Sending => {
            ui.label("Sending the correction…");
        }
        Step::Unsure => {
            sentence(ui, Tone::Warning, "Not sure the request arrived.");
            match flow.problem {
                Some(Problem::NotFound) => {
                    ui.label("The API does not offer corrections now. TASKBOT_REKAP_MANUAL_CORRECTION may be off.");
                }
                Some(problem) => {
                    ui.label(problem.label());
                }
                None => {}
            }
            if ui.button("Check what happened").clicked() {
                send(intents, CorrectionAction::CheckWhatHappened);
            }
        }
        Step::Waiting => {
            let running = flow.job.as_ref().is_some_and(|job| job.status == "running");
            let words = if running {
                "Applying"
            } else {
                "Waiting for the worker"
            };
            dot(ui, Tone::Neutral, words);
        }
        Step::Done => done(ui, flow, preview, intents),
        Step::Loading | Step::Gone => {}
    }
    if flow.step == Step::Confirm {
        confirm(ui, preview, intents);
    }
}

fn panels(ui: &mut Ui, preview: &Preview) {
    let candidate = &preview.candidate;
    let run = format!(
        "{} · {}",
        candidate
            .run
            .report_run_reference
            .as_deref()
            .unwrap_or("Unavailable"),
        words(candidate.run.status.as_deref())
    );
    let batch = candidate.batch.as_ref().map_or_else(
        || "none".to_owned(),
        |batch| {
            let state = words(Some(&batch.state));
            format!("{state}, attempt {}", batch.attempts)
        },
    );
    let hold = candidate.hold.as_ref().map_or_else(
        || "none".to_owned(),
        |hold| {
            let known = if hold.acknowledged {
                ", acknowledged"
            } else {
                ""
            };
            format!("{}{known}", words(Some(&hold.outcome)))
        },
    );
    ui.columns(if ui.available_width() >= 1100. { 3 } else { 1 }, |cols| {
        let last = cols.len() - 1;
        facts::group(
            &mut cols[0],
            "What TaskBot knows",
            &[
                fact("Run", run),
                fact("Report row", words(Some(&candidate.report_row))),
                fact("Batch item", batch),
                fact("Rekap hold", hold),
            ],
        );
        facts::group(
            &mut cols[last.min(1)],
            "What Rekap showed",
            &[
                fact("Answer", rekap(candidate)),
                fact("Checked at", when(candidate.rekap.checked_at)),
            ],
        );
        let ui = &mut cols[last];
        facts::group(
            ui,
            "Check in Rekap Penjualan",
            &[
                fact("Operator", &candidate.operator_id),
                fact("Attempt started", when(candidate.attempt_started_at)),
                fact("Attempt finished", when(candidate.attempt_finished_at)),
            ],
        );
        ui.label("Search the full number with Show number on the event.");
    });
    if let Some(code) = &candidate.actions.no_sale.refusal {
        sentence(ui, Tone::Warning, refusal_text(code));
        if code == "too_recent" {
            ui.label(format!(
                "Earliest: {}",
                when(candidate.actions.no_sale.not_before)
            ));
        }
    }
}

fn checks(ui: &mut Ui, flow: &Flow, preview: &Preview, intents: &mut Vec<Intent>) {
    // Warnings come first, in bold.
    for warning in &preview.warnings {
        let words = RichText::new(warning_text(warning)).strong();
        sentence(ui, Tone::Warning, words);
    }
    crate::theme::strong(ui, "Will change");
    let rows: Vec<_> = preview
        .changes
        .iter()
        .map(|change| {
            let after = words(Some(&change.after));
            [
                words(Some(&change.target)),
                words(Some(&change.before)),
                match change.detail.as_deref() {
                    Some(detail) => format!("{after} ({})", words(Some(detail))),
                    None => after,
                },
            ]
        })
        .collect();
    facts::changes(ui, "correction-changes", ["What", "Now", "After"], &rows);
    crate::theme::strong(ui, "Will not change");
    ui.label(
        preview
            .unchanged
            .iter()
            .map(|item| words(Some(item)))
            .collect::<Vec<_>>()
            .join(", "),
    );
    crate::theme::strong(ui, "What you checked in Rekap Penjualan");
    let editable = flow.step == Step::Review;
    for check in &preview.required_checks {
        let mut ticked = flow.ticked.contains(check);
        if ui
            .add_enabled(
                editable,
                egui::Checkbox::new(&mut ticked, check_text(check)),
            )
            .changed()
        {
            send(intents, CorrectionAction::Tick(check.clone(), ticked));
        }
    }
    crate::theme::bar(ui, |ui| {
        if ui
            .add_enabled(flow.can_continue(), crate::action::primary("Continue"))
            .clicked()
        {
            send(intents, CorrectionAction::Continue);
        }
        if ui
            .add_enabled(editable, egui::Button::new("Cancel"))
            .clicked()
        {
            send(intents, CorrectionAction::Close);
        }
    });
}

fn confirm(ui: &mut Ui, preview: &Preview, intents: &mut Vec<Intent>) {
    let candidate = &preview.candidate;
    let modal = crate::theme::modal(ui.style(), "record_no_sale").show(ui.ctx(), |ui| {
        ui.set_max_width(520.);
        crate::theme::title(ui, "Confirm no sale", 20.);
        ui.label(format!(
            "Record no sale for customer ****{} (operator {}, attempt at {})? TaskBot will \
             correct the report and batch and remove the open event. This cannot be undone \
             from TaskBot.",
            digits(candidate),
            candidate.operator_id,
            when(candidate.attempt_started_at)
        ));
        ui.horizontal_wrapped(|ui| {
            let back = ui.add(egui::Button::new("Go back").min_size(egui::vec2(96., 32.)));
            if just_opened(ui) {
                back.request_focus();
            }
            if back.clicked() {
                send(intents, CorrectionAction::GoBack);
            }
            if ui.add(crate::action::primary("Record no sale")).clicked() {
                send(intents, CorrectionAction::Record);
            }
        });
    });
    if modal.should_close() {
        send(intents, CorrectionAction::GoBack);
    }
}

fn done(ui: &mut Ui, flow: &Flow, preview: &Preview, intents: &mut Vec<Intent>) {
    let Some(job) = &flow.job else { return };
    if job.status == "succeeded" {
        sentence(
            ui,
            Tone::Good,
            if job
                .changes
                .iter()
                .any(|c| c == "report_corrected" || c == "report_already_corrected")
            {
                "No sale recorded. Report and batch corrected."
            } else {
                "No sale recorded. The report had no row to correct."
            },
        );
        let operator = &preview.candidate.operator_id;
        match preview
            .changes
            .iter()
            .find(|c| c.target == "operator_block")
        {
            Some(change) if change.after == "still_blocked" => {
                ui.label(format!(
                    "Operator {operator} still has {} open events.",
                    change.detail.as_deref().unwrap_or("other")
                ));
            }
            _ => {
                ui.label(format!("Operator {operator} can run again."));
            }
        }
    } else {
        let words = format!(
            "{}: {}",
            words(Some(&job.status)),
            refusal_text(job.result_code.as_deref().unwrap_or(""))
        );
        sentence(ui, Tone::Failed, words);
    }
    if ui.button("Close").clicked() {
        send(intents, CorrectionAction::Close);
    }
}

fn just_opened(ui: &Ui) -> bool {
    let id = egui::Id::new("record-no-sale-pass");
    let pass = ui.ctx().cumulative_pass_nr();
    let previous = ui.data_mut(|data| {
        let previous = data.get_temp::<u64>(id);
        data.insert_temp(id, pass);
        previous
    });
    previous.is_none_or(|previous| previous + 1 < pass)
}
