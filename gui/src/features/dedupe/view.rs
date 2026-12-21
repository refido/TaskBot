use chrono::{DateTime, Utc};
use eframe::egui::{self, Ui};

use crate::table;
use crate::{
    controller::Intent,
    dedupe::{self, Action, Allocation, Area, Job, JobStatus, Pair, Review, State, Table},
    model::{Model, wib},
    theme::card,
};

pub fn show(ui: &mut Ui, model: &Model, intents: &mut Vec<Intent>) {
    let state = &model.dedupe;
    egui::ScrollArea::vertical()
        .id_salt("deduplication")
        .show(ui, |ui| {
            ui.heading("Deduplicate");
            if let Some(issue) = state.issue {
                ui.label(issue.label());
            } else if state.busy {
                ui.label(if state.writing {
                    "Submitting the request…"
                } else {
                    "Checking with the API…"
                });
            } else if !state.fresh
                && (state.preview.is_some() || state.review.is_some() || state.job.is_some())
            {
                ui.label("Checks are stale. Refresh before making changes.");
            }
            if let Some(job) = &state.job {
                card(ui, |ui| job_status(ui, state, job, intents));
                return;
            }
            if let Some(recovery) = &state.recovery {
                card(ui, |ui| {
                    ui.heading("Check the confirmation outcome");
                    ui.add(egui::Label::new(format!("Plan {}", recovery.plan_id)).selectable(true));
                    ui.label("This checks the original confirmation with the same key. If it never reached the API and the plan is still valid, checking can queue that original job.");
                    let mut stopped = recovery.cli_stopped;
                    if ui.add_enabled(state.can_write(), egui::Checkbox::new(&mut stopped, "The CLI is still stopped")).changed() {
                        intents.push(Intent::Dedupe(Action::RecoveryCliStopped(stopped)));
                    }
                    if !state.fresh {
                        action(ui, !state.busy, "Check connection", Action::CheckAccess, intents);
                    }
                    action(ui, state.can_recover(), "Check what happened", Action::Recover, intents);
                });
                return;
            }
            if let Some(review) = &state.review {
                card(ui, |ui| confirmation(ui, state, review, intents));
                return;
            }
            action(ui, !state.busy, "Load fresh preview", Action::Load, intents);
            if let Some(page) = &state.preview {
                card(ui, |ui| {
                    ui.heading("Allocation per area");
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
                    ui.label(format!(
                        "{count} selected of 100 · {approved} with operator approval"
                    ));
                    action(
                        ui,
                        state.can_prepare(),
                        "Prepare deletion plan",
                        Action::Prepare,
                        intents,
                    );
                });
                if page.total == 0 { return; }
                ui.horizontal_wrapped(|ui| {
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
                if !page.rows.is_empty() {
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
                for (index, pair) in page.rows.iter().enumerate() {
                    ui.push_id(&pair.pair_id, |ui| {
                        card(ui, |ui| preview_pair(ui, state, pair, page.offset + index + 1, intents))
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
    pair: &Pair,
    position: usize,
    intents: &mut Vec<Intent>,
) {
    let selection = state.selections.get(&pair.pair_id);
    let mut selected = selection.is_some();
    let mut approved = selection.is_some_and(|selection| selection.approved);
    ui.horizontal_wrapped(|ui| {
        crate::theme::strong(
            ui,
            pair.number_label(state.reveal_until.is_some() && state.fresh),
        );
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
    table::show(
        ui,
        "pair-comparison",
        &[
            table::text("Field", 115.),
            table::text(Table::First.label(), 235.),
            table::text(Table::Second.label(), 235.),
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
    let right = if dark {
        egui::Color32::from_rgb(238, 176, 87)
    } else {
        egui::Color32::from_rgb(190, 111, 31)
    };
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
            table::text("Area", 150.),
            table::text("Before (OPERATOR_1 / 2)", 240.),
            table::text("After (OPERATOR_1 / 2)", 240.),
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
    ui.heading("Review the deletion plan");
    ui.add(egui::Label::new(format!("Plan {}", plan.plan_id)).selectable(true));
    ui.label(format!(
        "Delete the older row in each of {} approved pairs. Keep the newer rows.",
        plan.selected_count
    ));
    let deleted = |slot: usize| {
        plan.allocation_before.inside[slot].saturating_sub(plan.allocation_after.inside[slot])
            + plan.allocation_before.outside[slot]
                .saturating_sub(plan.allocation_after.outside[slot])
    };
    ui.label(format!(
        "Rows to delete · OPERATOR_1: {} · OPERATOR_2: {}",
        deleted(0),
        deleted(1)
    ));
    allocation(ui, plan.allocation_before, Some(plan.allocation_after));
    ui.label("The owner can restore deleted rows from the archive. Keep the CLI stopped until the job finishes.");
    if expired {
        crate::theme::strong(ui, "Plan expired. Load a fresh preview.");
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
    ui.horizontal_wrapped(|ui| {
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
    ui.heading(match job.status {
        JobStatus::Queued => "Queued",
        JobStatus::Succeeded => "Succeeded",
        JobStatus::Refused => "Refused",
        JobStatus::Cancelled => "Cancelled",
    });
    ui.label(format!("Job {}", job.job_id));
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
            ui.label(format!(
                "Deleted · OPERATOR_1: {} · OPERATOR_2: {}",
                deleted.first, deleted.second
            ));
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
        ui.label(format!(
            "{count} selected pairs appear in both tables again. Review a fresh preview."
        ));
    }
    ui.horizontal_wrapped(|ui| {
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
