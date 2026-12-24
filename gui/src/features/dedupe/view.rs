use chrono::{DateTime, Utc};
use eframe::egui::{self, Ui};

use crate::table;
use crate::{
    controller::Intent,
    dedupe::{self, Action, Allocation, Area, Job, JobStatus, Pair, Review, State, Table},
    facts::{self, fact},
    model::{Model, wib},
    number_visibility,
    privacy::Gate,
    status::{Tone, sentence},
    theme::card,
};

pub fn show(ui: &mut Ui, model: &Model, intents: &mut Vec<Intent>) {
    let state = &model.dedupe;
    egui::ScrollArea::vertical()
        .id_salt("deduplication")
        .show(ui, |ui| {
            let idle = state.job.is_none() && state.recovery.is_none() && state.review.is_none();
            crate::theme::page_title(ui, "Deduplicate", |ui| {
                if idle {
                    action(ui, !state.busy, "Load fresh preview", Action::Load, intents);
                }
            });
            if let Some(issue) = state.issue {
                sentence(ui, Tone::Failed, issue.label());
            } else if state.busy && state.writing {
                ui.weak("Submitting the request…");
            } else if state.busy && idle && state.preview.is_none() {
                crate::skeleton::table(ui, "Checking with the API…");
            } else if state.busy {
                ui.weak("Checking with the API…");
            } else if !state.fresh
                && (state.preview.is_some() || state.review.is_some() || state.job.is_some())
            {
                let words = "Checks are stale. Refresh before making changes.";
                sentence(ui, Tone::Warning, words);
            }
            if let Some(job) = &state.job {
                card(ui, |ui| job_status(ui, state, job, intents));
                return;
            }
            if let Some(recovery) = &state.recovery {
                card(ui, |ui| {
                    crate::theme::title(ui, "Check the confirmation outcome", 16.);
                    facts::list(ui, &[fact("Plan", recovery.plan_id.to_string()).code()]);
                    crate::theme::prose(ui, "This checks the original confirmation with the same key. If it never reached the API and the plan is still valid, checking can queue that original job.");
                    let mut stopped = recovery.cli_stopped;
                    if ui.add_enabled(state.can_write(), egui::Checkbox::new(&mut stopped, "The CLI is still stopped")).changed() {
                        intents.push(Intent::Dedupe(Action::RecoveryCliStopped(stopped)));
                    }
                    crate::theme::bar(ui, |ui| {
                        if !state.fresh {
                            action(ui, !state.busy, "Check connection", Action::CheckAccess, intents);
                        }
                        action(ui, state.can_recover(), "Check what happened", Action::Recover, intents);
                    });
                });
                return;
            }
            if let Some(review) = &state.review {
                card(ui, |ui| confirmation(ui, state, review, intents));
                return;
            }
            if state.preview.is_none() && !state.busy && state.issue.is_none() {
                card(ui, |ui| {
                    crate::theme::title(ui, "No preview loaded", 16.);
                    crate::theme::prose(ui, "A preview shows the customers that are in both operator tables. Loading it changes nothing. Rows are deleted only after you select pairs, prepare a plan and confirm it.");
                });
            }
            if let Some(page) = &state.preview {
                card(ui, |ui| {
                    crate::theme::title(ui, "Allocation per area", 16.);
                    allocation(
                        ui,
                        page.allocation,
                        page.allocation.after(&state.selections),
                    );
                    if page.total == 0 {
                        ui.label("No duplicate pairs found.");
                        return;
                    }
                    let count = state.selections.len();
                    let approved = state
                        .selections
                        .values()
                        .filter(|item| item.approved)
                        .count();
                    crate::theme::bar(ui, |ui| {
                        let prepare = crate::action::primary("Prepare deletion plan");
                        if ui.add_enabled(state.can_prepare(), prepare).clicked() {
                            intents.push(Intent::Dedupe(Action::Prepare));
                        }
                        ui.label(format!(
                            "{count} selected of 100 · {approved} with operator approval"
                        ));
                    });
                });
                if page.total == 0 { return; }
                let gate = model.privacy.gate(page.reveal_version, state.fresh);
                card(ui, |ui| {
                    crate::theme::bar(ui, |ui| {
                        let first = if page.rows.is_empty() {
                            0
                        } else {
                            page.offset + 1
                        };
                        ui.label(format!(
                            "{first}–{} of {} pairs",
                            page.offset + page.rows.len(),
                            page.total
                        ));
                        action(
                            ui,
                            state.can_write() && page.offset > 0,
                            "Previous pairs",
                            Action::Page(false),
                            intents,
                        );
                        action(
                            ui,
                            state.can_write() && page.offset + page.rows.len() < page.total,
                            "Next pairs",
                            Action::Page(true),
                            intents,
                        );
                    });
                    if !page.rows.is_empty() && gate != Gate::Manual {
                        let rows = page.rows.iter().map(|pair| pair.nik.as_str());
                        let numbers = number_visibility::Page {
                            masked: false,
                            tally: number_visibility::Tally::of(rows),
                        };
                        crate::privacy::view::line(ui, gate, numbers);
                    } else if !page.rows.is_empty() {
                        let mut reveal = state.reveal_until.is_some() && state.fresh;
                        if ui
                            .add_enabled(
                                state.can_write() && page.reveal_version.is_some(),
                                egui::Checkbox::new(&mut reveal, "Reveal customer numbers"),
                            )
                            .changed()
                        {
                            intents.push(Intent::Dedupe(Action::Reveal(reveal)));
                        }
                        if page.reveal_version.is_none() {
                            ui.weak(
                                "The current preview does not allow customer numbers to be revealed.",
                            );
                        } else if !state.fresh {
                            ui.weak("Refresh the preview to reveal current customer numbers.");
                        }
                    }
                });
                // A pair compares two short columns, so a wide window shows two pairs in a row.
                let columns = if ui.available_width() >= 1300. { 2 } else { 1 };
                for (row, pairs) in page.rows.chunks(columns).enumerate() {
                    ui.columns(columns, |cols| {
                        for (index, (ui, pair)) in cols.iter_mut().zip(pairs).enumerate() {
                            let position = page.offset + row * columns + index + 1;
                            ui.push_id(&pair.pair_id, |ui| {
                                card(ui, |ui| {
                                    preview_pair(ui, state, gate, pair, position, intents)
                                })
                            });
                        }
                    });
                }
            }
        });
}

fn action(ui: &mut Ui, enabled: bool, label: &str, action: Action, intents: &mut Vec<Intent>) {
    if ui.add_enabled(enabled, egui::Button::new(label)).clicked() {
        intents.push(Intent::Dedupe(action));
    }
}

fn preview_pair(
    ui: &mut Ui,
    state: &State,
    gate: Gate,
    pair: &Pair,
    position: usize,
    intents: &mut Vec<Intent>,
) {
    let selection = state.selections.get(&pair.pair_id);
    let mut selected = selection.is_some();
    let mut approved = selection.is_some_and(|selection| selection.approved);
    ui.horizontal_wrapped(|ui| {
        let manual = state.reveal_until.is_some() && state.fresh;
        crate::theme::strong(ui, pair.number_label(gate.reveals(manual)));
        ui.label(pair.area.label());
        if let Some(remove) = pair.removable() {
            ui.label(format!(
                "Keep {} · delete {}",
                remove.other().label(),
                remove.label()
            ));
        } else {
            if let Some(keep) = pair.keep_table {
                ui.label(format!("Suggested keeper · {}", keep.label()));
            }
            ui.label(format!(
                "Held · {}",
                dedupe::reason(pair.held_reason.as_deref().unwrap_or_default())
            ));
        }
    });
    // Tables with one name would share their column widths and their widget IDs.
    table::show(
        ui,
        &format!("pair-comparison-{}", pair.pair_id),
        &[
            table::text("Field", 110.),
            table::text(Table::First.label(), 225.),
            table::text(Table::Second.label(), 225.),
        ],
        5,
        |ui, index, col| {
            let label = ["Updated", "Last sale", "Previous sale", "Quota", "Status"][index];
            if col == 0 {
                ui.weak(label);
                return;
            }
            let row = if col == 1 {
                &pair.operator_1
            } else {
                &pair.operator_2
            };
            let value = match index {
                0 => time(row.updated_at),
                1 => time(row.last_transaction_at),
                2 => time(row.previous_transaction_at),
                3 => numeric(row.quota),
                _ => format!(
                    "{} ({})",
                    row.status_description.as_deref().unwrap_or("—"),
                    numeric(row.status_code)
                ),
            };
            let r = ui.label(&value);
            r.widget_info(|| {
                egui::WidgetInfo::labeled(
                    egui::WidgetType::Label,
                    true,
                    format!("{label} · {value}"),
                )
            });
        },
    );
    if pair.removable().is_some() {
        let context = format!("pair {position}, {}", pair.area.label());
        ui.horizontal_wrapped(|ui| {
            let enabled =
                state.can_write() && (selected || state.selections.len() < dedupe::MAX_SELECTION);
            if ui
                .add_enabled(
                    enabled,
                    egui::Checkbox::new(&mut selected, format!("Select {context}")),
                )
                .changed()
            {
                intents.push(Intent::Dedupe(Action::Select(
                    pair.pair_id.clone(),
                    selected,
                )));
            }
            if ui
                .add_enabled(
                    state.can_write() && selection.is_some(),
                    egui::Checkbox::new(&mut approved, format!("Operator approved {context}")),
                )
                .changed()
            {
                intents.push(Intent::Dedupe(Action::Approve(
                    pair.pair_id.clone(),
                    approved,
                )));
            }
        });
    }
}

fn numeric(value: Option<i64>) -> String {
    value.map_or_else(|| "—".into(), |value| value.to_string())
}

fn time(value: Option<DateTime<Utc>>) -> String {
    value.map_or_else(
        || "—".into(),
        |value| wib(value).format("%d %b %Y %H:%M:%S WIB").to_string(),
    )
}

fn allocation(ui: &mut Ui, before: Allocation, after: Option<Allocation>) {
    let rows = [
        (Area::Inside, before.inside, after.map(|v| v.inside)),
        (Area::Outside, before.outside, after.map(|v| v.outside)),
    ];
    let dark = ui.visuals().dark_mode;
    let left = crate::theme::accent(dark);
    let right = crate::theme::second_series(dark);
    ui.horizontal_wrapped(|ui| {
        for (color, name) in [(left, "OPERATOR_1"), (right, "OPERATOR_2")] {
            ui.colored_label(color, "●");
            ui.label(name);
        }
    });
    table::show(
        ui,
        "dedupe-allocation",
        &[
            table::text("Area", 134.),
            table::text("Before (OPERATOR_1 / 2)", 212.),
            table::text("After (OPERATOR_1 / 2)", 212.),
        ],
        rows.len(),
        |ui, i, col| {
            let (area, counts, planned) = &rows[i];
            match col {
                0 => {
                    ui.label(area.label());
                }
                _ => {
                    let Some(values) = (if col == 1 { Some(*counts) } else { *planned }) else {
                        ui.label("Unavailable");
                        return;
                    };
                    let rect = ui.max_rect();
                    ui.label(shares(values));
                    if values != [0, 0] {
                        let fraction = values[0] as f64 / (values[0] as f64 + values[1] as f64);
                        let bar = egui::Rect::from_min_max(
                            rect.left_bottom() - egui::vec2(0., 6.),
                            rect.right_bottom() - egui::vec2(0., 1.),
                        );
                        let split = bar.left() + bar.width() * fraction as f32;
                        for (a, b, color) in
                            [(bar.left(), split, left), (split, bar.right(), right)]
                        {
                            if b > a {
                                ui.painter().rect_filled(
                                    egui::Rect::from_x_y_ranges(a..=b, bar.y_range()),
                                    0.,
                                    color,
                                );
                            }
                        }
                    }
                }
            }
        },
    );
}

fn shares([first, second]: [u64; 2]) -> String {
    let total = first as f64 + second as f64;
    if total == 0.0 {
        "0 / 0".into()
    } else {
        format!(
            "{first} ({:.1}%) / {second} ({:.1}%)",
            100.0 * first as f64 / total,
            100.0 * second as f64 / total
        )
    }
}

fn confirmation(ui: &mut Ui, state: &State, review: &Review, intents: &mut Vec<Intent>) {
    let plan = &review.plan;
    let expired = review.seconds_left == 0;
    crate::theme::title(ui, "Review the deletion plan", 16.);
    facts::list(ui, &[fact("Plan", plan.plan_id.to_string()).code()]);
    ui.label(format!(
        "Delete the older row in each of {} approved pairs. Keep the newer rows.",
        plan.selected_count
    ));
    let deleted = |slot: usize| {
        plan.allocation_before.inside[slot].saturating_sub(plan.allocation_after.inside[slot])
            + plan.allocation_before.outside[slot]
                .saturating_sub(plan.allocation_after.outside[slot])
    };
    crate::theme::strong(ui, "Rows to delete");
    facts::counts(
        ui,
        &[
            ("OPERATOR_1", deleted(0).to_string()),
            ("OPERATOR_2", deleted(1).to_string()),
        ],
    );
    allocation(ui, plan.allocation_before, Some(plan.allocation_after));
    crate::theme::prose(
        ui,
        "The owner can restore deleted rows from the archive. Keep the CLI stopped until the job finishes.",
    );
    if expired {
        let words = crate::theme::strong_text(ui, "Plan expired. Load a fresh preview.");
        sentence(ui, Tone::Warning, words);
    } else {
        crate::theme::strong(
            ui,
            format!(
                "Plan expires in {}:{:02} · {}",
                review.seconds_left / 60,
                review.seconds_left % 60,
                time(Some(plan.expires_at))
            ),
        );
    }
    let enabled = state.can_write() && !expired;
    for (label, mut checked, build) in [
        (
            "I confirm these deletions",
            review.exact_deletions,
            Action::ExactDeletions as fn(bool) -> Action,
        ),
        (
            "The CLI is stopped and will stay stopped",
            review.cli_stopped,
            Action::CliStopped,
        ),
    ] {
        if ui
            .add_enabled(enabled, egui::Checkbox::new(&mut checked, label))
            .changed()
        {
            intents.push(Intent::Dedupe(build(checked)));
        }
    }
    crate::theme::bar(ui, |ui| {
        action(
            ui,
            state.can_confirm(),
            "Confirm and queue deletion",
            Action::Confirm,
            intents,
        );
        action(ui, !state.busy, "Load fresh preview", Action::Load, intents);
        if !state.fresh && !expired {
            action(
                ui,
                !state.busy,
                "Check connection",
                Action::CheckAccess,
                intents,
            );
        }
    });
}

fn job_status(ui: &mut Ui, state: &State, job: &Job, intents: &mut Vec<Intent>) {
    let queued = job.status == JobStatus::Queued;
    let (tone, words) = match job.status {
        JobStatus::Queued => (Tone::Neutral, "Queued"),
        JobStatus::Succeeded => (Tone::Good, "Succeeded"),
        JobStatus::Refused => (Tone::Failed, "Refused"),
        JobStatus::Cancelled => (Tone::Neutral, "Cancelled"),
    };
    crate::theme::title(ui, "Deletion job", 16.);
    crate::status::dot(ui, tone, words);
    facts::list(ui, &[fact("Job", job.job_id.to_string()).code()]);
    if queued {
        ui.label("Keep the CLI stopped while the worker processes this job.");
        if job.admission_wait_polls != 0 {
            ui.label(format!(
                "Maintenance access deferred {} times.",
                job.admission_wait_polls
            ));
        }
    }
    if let Some(result) = &job.result {
        if let Some(deleted) = &result.deleted {
            crate::theme::strong(ui, "Rows deleted");
            facts::counts(
                ui,
                &[
                    ("OPERATOR_1", deleted.first.to_string()),
                    ("OPERATOR_2", deleted.second.to_string()),
                ],
            );
        }
        if let Some(code) = &result.code {
            ui.label(dedupe::reason(code));
        }
        if let Some(count) = result.outstanding_folders {
            ui.label(format!("Recovery folders with outstanding events: {count}"));
        }
        if let Some(before) = result.allocation_before {
            allocation(ui, before, result.allocation_after);
        }
    }
    if let Some(count) = job.reappeared.filter(|count| *count != 0) {
        let words =
            format!("{count} selected pairs appear in both tables again. Review a fresh preview.");
        sentence(ui, Tone::Warning, words);
    }
    crate::theme::bar(ui, |ui| {
        action(
            ui,
            !state.busy,
            "Refresh job status",
            Action::JobStatus,
            intents,
        );
        if queued {
            action(
                ui,
                state.can_cancel(),
                "Cancel queued job",
                Action::Cancel,
                intents,
            );
        } else {
            action(ui, !state.busy, "Load fresh preview", Action::Load, intents);
        }
    });
}
