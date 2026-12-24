use eframe::egui::{self, RichText, Ui};

use crate::{
    controller::Intent,
    model::{DayTotals, Model, OperatorRow, Page, Problem, RunStatus, Snapshot, wib},
    status::{Tone, dot, tone_color},
    table, theme,
    theme::card,
};

fn metric(ui: &mut Ui, label: &str, value: impl ToString) {
    ui.horizontal(|ui| {
        ui.weak(label);
        ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
            theme::strong(ui, value.to_string());
        });
    });
}

fn activity(ui: &mut Ui, day: &DayTotals) {
    metric(ui, "Finished runs", day.finished);
    let peak = day.hourly.iter().copied().max().unwrap_or(0);
    if peak == 0 {
        ui.weak("No recorded endings today");
        return;
    }
    let hour = day
        .hourly
        .iter()
        .position(|n| *n == peak)
        .unwrap_or_default();
    theme::strong(
        ui,
        format!("Peak {hour:02}:00–{:02}:00 · {peak} finished", hour + 1),
    );
    let (area, r) =
        ui.allocate_exact_size(egui::vec2(ui.available_width(), 54.), egui::Sense::hover());
    let step = area.width() / 24.;
    for (i, count) in day.hourly.iter().enumerate() {
        let left = area.left() + step * i as f32;
        let rect = egui::Rect::from_min_max(
            egui::pos2(
                left,
                area.bottom() - area.height() * (*count as f32 / peak as f32),
            ),
            egui::pos2(left + step * 0.78, area.bottom()),
        );
        ui.painter().hline(
            rect.x_range(),
            area.bottom(),
            (2., theme::border(ui.visuals().dark_mode)),
        );
        if *count > 0 {
            ui.painter()
                .rect_filled(rect, 1., theme::accent(ui.visuals().dark_mode));
        }
    }
    if let Some(p) = r.hover_pos() {
        let i = (((p.x - area.left()) / step) as usize).min(23);
        r.on_hover_text(format!("{i:02}:00 WIB · {} finished", day.hourly[i]));
    }
    ui.columns(4, |cols| {
        for (i, col) in cols.iter_mut().enumerate() {
            col.weak(format!("{:02}:00", i * 6));
        }
    });
}

fn meter(ui: &mut Ui, pending: u128, total: u128) {
    if total == 0 || pending > total {
        ui.weak("Progress unavailable");
        return;
    }
    let fraction = (total - pending) as f64 / total as f64;
    let (track, _) =
        ui.allocate_exact_size(egui::vec2(ui.available_width(), 8.), egui::Sense::hover());
    ui.painter()
        .rect_filled(track, 4., theme::border(ui.visuals().dark_mode));
    let mut fill = track;
    fill.set_width(track.width() * fraction as f32);
    ui.painter()
        .rect_filled(fill, 4., theme::accent(ui.visuals().dark_mode));
    ui.weak(format!("{:.1}% processed", fraction * 100.));
}

fn health(ui: &mut Ui, model: &Model) {
    match model.problem {
        Some(Problem::Unreachable) => {
            dot(ui, Tone::Failed, "API unreachable");
            dot(ui, Tone::Neutral, "Database status unknown");
        }
        Some(Problem::DatabaseUnavailable) => {
            dot(ui, Tone::Good, "API reachable");
            dot(ui, Tone::Failed, "Database unavailable");
        }
        Some(problem) => {
            dot(ui, Tone::Failed, problem.label());
            dot(ui, Tone::Neutral, "Database status unknown");
        }
        None if model.snapshot.is_some() => {
            dot(ui, Tone::Good, "API healthy");
            dot(ui, Tone::Good, "Database healthy");
        }
        None => {
            dot(ui, Tone::Neutral, "Checking API");
            dot(ui, Tone::Neutral, "Checking database");
        }
    }
    worker(ui, model.snapshot.as_ref().and_then(|s| s.worker));
}

/// The worker supervisor's database lock (P0). A held lock shows a live process; it is
/// not called healthy. Without a reading (an older backend) the status stays unknown.
fn worker(ui: &mut Ui, reading: Option<crate::model::WorkerReading>) {
    let Some(reading) = reading else {
        dot(ui, Tone::Warning, "Worker status unknown");
        ui.weak("Check recent run activity.");
        return;
    };
    let (tone, label) = worker_label(reading);
    dot(ui, tone, label);
    ui.weak(format!(
        "{} running · {} queued",
        reading.running_runs, reading.queued_runs
    ));
}

pub(crate) fn worker_label(reading: crate::model::WorkerReading) -> (Tone, &'static str) {
    match (reading.lock_held, reading.running_runs, reading.queued_runs) {
        (true, 0, 0) => (Tone::Good, "Worker supervisor running, idle"),
        (true, 0, _) => (Tone::Good, "Worker supervisor running, runs waiting"),
        (true, _, _) => (Tone::Good, "Worker supervisor running, processing"),
        (false, 0, 0) => (Tone::Neutral, "Worker supervisor not running"),
        (false, 0, _) => (
            Tone::Warning,
            "Worker supervisor not running; queued runs wait for it",
        ),
        (false, _, _) => (
            Tone::Failed,
            "Worker supervisor not running; runs marked running go to review when it starts",
        ),
    }
}

fn overview(ui: &mut Ui, model: &Model) {
    let columns = match ui.available_width() {
        w if w >= 1170. => 4,
        w if w >= 560. => 2,
        _ => 1,
    };
    for start in (0..4).step_by(columns) {
        ui.columns(columns, |cols| {
            for (i, col) in cols.iter_mut().enumerate() {
                let index = start + i;
                card(col, |ui| {
                    if columns > 1 {
                        ui.set_min_height(168.);
                    }
                    theme::title(
                        ui,
                        [
                            "Service health",
                            "API runs ended today",
                            "Run endings by hour · WIB",
                            "Batch workload",
                        ][index],
                        16.,
                    );
                    if index == 0 {
                        health(ui, model);
                        return;
                    }
                    let Some(s) = &model.snapshot else {
                        ui.weak("Waiting for dashboard data.");
                        return;
                    };
                    let day = &s.totals;
                    match index {
                        1 => {
                            ui.weak(day.date.format("%d %b %Y · WIB").to_string());
                            if day.with_totals > 0 {
                                let counts =
                                    [day.counts.completed, day.counts.skipped, day.counts.failed];
                                let total = counts.iter().map(|n| *n as u128).sum::<u128>();
                                ui.horizontal(|ui| {
                                    theme::title(ui, total.to_string(), 25.);
                                    ui.weak("reported outcomes");
                                });
                                if total > 0 {
                                    let (bar, _) = ui.allocate_exact_size(
                                        egui::vec2(ui.available_width(), 9.),
                                        egui::Sense::hover(),
                                    );
                                    let mut left = bar.left();
                                    for (count, tone) in counts.into_iter().zip([
                                        Tone::Good,
                                        Tone::Warning,
                                        Tone::Failed,
                                    ]) {
                                        let width = bar.width() * (count as f32 / total as f32);
                                        ui.painter().rect_filled(
                                            egui::Rect::from_min_size(
                                                egui::pos2(left, bar.top()),
                                                egui::vec2(width, bar.height()),
                                            ),
                                            0.,
                                            tone_color(ui, tone),
                                        );
                                        left += width;
                                    }
                                }
                                theme::strong(
                                    ui,
                                    format!(
                                        "{} completed    {} skipped    {} failed",
                                        day.counts.completed, day.counts.skipped, day.counts.failed
                                    ),
                                );
                            } else {
                                ui.weak("No reported totals");
                            }
                            ui.weak(format!(
                                "{} of {} runs with totals · {} scanned",
                                day.with_totals, day.finished, day.scanned
                            ));
                            ui.weak("Includes failed and cancelled runs.");
                            if day.partial {
                                dot(ui, Tone::Warning, "Partial");
                            }
                        }
                        2 => {
                            activity(ui, day);
                            if day.partial {
                                ui.weak("Partial history");
                            }
                        }
                        _ => {
                            let (pending, total) =
                                s.batches.iter().fold((0u128, 0u128), |(p, t), b| {
                                    (p + b.pending as u128, t + b.total as u128)
                                });
                            metric(ui, "Pending", pending);
                            metric(ui, "Total items", total);
                            meter(ui, pending, total);
                            if s.batches_capped {
                                ui.weak("Loaded batches only");
                            }
                        }
                    }
                });
            }
        });
    }
}

fn list_height(ui: &Ui) -> f32 {
    (ui.ctx().content_rect().height() * 0.52).max(255.)
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum Group {
    Attention,
    Active,
    Rest,
}

/// The group follows the operator's latest run only. An older run that needs review is not
/// visible here, and the section says so.
fn group(row: &OperatorRow) -> Group {
    match row.latest.as_ref().map(|run| run.status) {
        Some(RunStatus::NeedsReview | RunStatus::Failed) => Group::Attention,
        Some(RunStatus::Running | RunStatus::Queued) => Group::Active,
        _ => Group::Rest,
    }
}

fn operator(ui: &mut Ui, row: &OperatorRow, stale: bool, intents: &mut Vec<Intent>) {
    card(ui, |ui| {
        ui.horizontal_wrapped(|ui| {
            theme::title(ui, &row.name, 16.);
            ui.monospace(&row.id);
            if !row.active {
                dot(ui, Tone::Neutral, "Inactive");
            }
        });
        let Some(run) = &row.latest else {
            ui.weak("No runs");
            return;
        };
        ui.horizontal_wrapped(|ui| {
            crate::runs::view::run_status(ui, run.status);
            let since = if group(row) == Group::Active {
                "since "
            } else {
                ""
            };
            let time = wib(run.time).format("%d %b %H:%M:%S");
            ui.weak(format!("{since}{time} WIB"));
        });
        match (run.status, &run.progress) {
            (RunStatus::Running, Some(count)) => {
                ui.label(format!(
                    "So far {} completed, {} skipped, {} failed",
                    count.completed, count.skipped, count.failed
                ));
            }
            (RunStatus::Running, None) => {
                ui.weak("Progress unknown. No outcome could be read yet.");
            }
            (RunStatus::Queued, _) => {
                ui.weak("Waiting for the worker.");
            }
            (RunStatus::NeedsReview, _) => {
                ui.label("Check the sale in Rekap Penjualan before queueing again.");
            }
            (RunStatus::Failed, _) => {
                ui.label("The run stopped early. Check its details before starting another.");
            }
            _ => {}
        }
        let verb = match group(row) {
            Group::Attention => "Review",
            Group::Active => "Watch",
            Group::Rest => "View run",
        };
        ui.horizontal(|ui| {
            if ui
                .add_enabled(!stale, egui::Button::new(format!("{verb} {}", row.id)))
                .clicked()
            {
                intents.push(Intent::Navigate(Page::Runs));
                intents.push(Intent::Browse(crate::controller::BrowseIntent::Run(run.id)));
            }
        });
    });
}

/// What to act on, then what is running, above the numbers.
fn current(ui: &mut Ui, s: &Snapshot, stale: bool, intents: &mut Vec<Intent>) {
    if s.operators.is_empty() {
        return;
    }
    let mut found = false;
    for (kind, title) in [
        (Group::Attention, "Needs attention"),
        (Group::Active, "Active now"),
    ] {
        let rows: Vec<_> = s
            .operators
            .iter()
            .filter(|row| group(row) == kind)
            .collect();
        if rows.is_empty() {
            continue;
        }
        found = true;
        ui.heading(format!("{title} ({})", rows.len()));
        let columns = match ui.available_width() {
            width if width >= 980. => 3,
            width if width >= 700. => 2,
            _ => 1,
        };
        for line in rows.chunks(columns) {
            ui.columns(columns, |cols| {
                for (col, row) in cols.iter_mut().zip(line) {
                    operator(col, row, stale, intents);
                }
            });
        }
    }
    if !found {
        ui.label("No latest run needs attention, and no run is active.");
    }
    ui.weak(if stale {
        "Based on each operator's latest run at the last successful check. It may have changed."
    } else {
        "Based on each operator's latest run. Open Runs for older ones."
    });
    ui.add_space(8.);
}

fn operators(ui: &mut Ui, s: &Snapshot, stale: bool, intents: &mut Vec<Intent>) {
    ui.heading("Other operators");
    let rows: Vec<_> = s
        .operators
        .iter()
        .filter(|row| group(row) == Group::Rest)
        .collect();
    if s.operators.is_empty() {
        ui.weak("No operators");
    } else if rows.is_empty() {
        ui.weak("Every operator is listed above.");
    }
    egui::ScrollArea::vertical()
        .id_salt("latest-operators")
        .max_height(list_height(ui))
        .min_scrolled_height(list_height(ui))
        .show(ui, |ui| {
            for row in rows {
                operator(ui, row, stale, intents);
            }
        });
}

fn batches(ui: &mut Ui, s: &Snapshot) {
    ui.horizontal(|ui| {
        ui.heading("Open batches");
        ui.weak(format!(
            "{}{}",
            s.batches.len(),
            if s.batches_capped { "+" } else { "" }
        ));
    });
    if s.batches.is_empty() {
        ui.weak("No open batches");
    }
    egui::ScrollArea::vertical()
        .id_salt("open-batches")
        .max_height(list_height(ui))
        .min_scrolled_height(list_height(ui))
        .show(ui, |ui| {
            for row in &s.batches {
                card(ui, |ui| {
                    metric(
                        ui,
                        &row.operator,
                        format!("{}/{} pending", row.pending, row.total),
                    );
                    meter(ui, row.pending.into(), row.total.into());
                    ui.monospace(row.id.to_string());
                });
            }
        });
}

fn recent(ui: &mut Ui, s: &Snapshot, stale: bool, intents: &mut Vec<Intent>) {
    if s.recent.is_empty() {
        return;
    }
    ui.add_space(8.);
    ui.heading("Recent finished runs");
    card(ui, |ui| {
        table::show(
            ui,
            "recent-finished",
            &[
                table::text("Ended · WIB", 160.),
                table::text("Operator", 106.),
                table::text("Status", 165.),
                table::text("Run ID", 298.),
                table::text("Action", 92.),
            ],
            s.recent.len(),
            |ui, i, col| {
                let run = &s.recent[i];
                match col {
                    0 => {
                        if let Some(end) = run.ended_at {
                            ui.label(wib(end).format("%d %b %Y %H:%M:%S").to_string());
                        }
                    }
                    1 => {
                        ui.monospace(&run.operator);
                    }
                    2 => crate::runs::view::run_status(ui, run.status),
                    3 => {
                        ui.monospace(run.id.to_string());
                    }
                    _ => {
                        if ui
                            .add_enabled(!stale, egui::Button::new("View details"))
                            .clicked()
                        {
                            intents.push(Intent::Navigate(Page::Runs));
                            intents
                                .push(Intent::Browse(crate::controller::BrowseIntent::Run(run.id)));
                        }
                    }
                }
            },
        );
    });
}

pub(crate) fn dashboard(ui: &mut Ui, model: &Model, intents: &mut Vec<Intent>) {
    ui.horizontal_wrapped(|ui| {
        ui.heading(RichText::new("Dashboard").size(26.));
        if ui.button("View all runs").clicked() {
            intents.push(Intent::Navigate(Page::Runs));
        }
    });

    if let Some(snapshot) = &model.snapshot {
        current(ui, snapshot, model.stale, intents);
    }
    crate::hold::status::show(ui, model.holds.as_ref(), intents);
    overview(ui, model);
    let Some(s) = &model.snapshot else { return };
    ui.add_space(8.);
    ui.columns(if ui.available_width() >= 780. { 2 } else { 1 }, |cols| {
        operators(&mut cols[0], s, model.stale, intents);
        batches(cols.last_mut().unwrap(), s);
    });
    recent(ui, s, model.stale, intents);
    card(ui, |ui| {
        crate::runs::evidence::card(ui, s.evidence.as_deref())
    });
}

#[cfg(test)]
mod worker_tests {
    use super::*;
    use crate::model::WorkerReading;

    #[test]
    fn a_held_lock_never_reads_as_healthy_and_a_missing_one_is_named() {
        let reading = |lock_held, running_runs, queued_runs| WorkerReading {
            lock_held,
            running_runs,
            queued_runs,
        };
        for (value, tone) in [
            (reading(true, 0, 0), Tone::Good),
            (reading(true, 1, 0), Tone::Good),
            (reading(false, 0, 0), Tone::Neutral),
            (reading(false, 0, 2), Tone::Warning),
            (reading(false, 1, 0), Tone::Failed),
        ] {
            let (actual, label) = worker_label(value);
            assert_eq!(
                std::mem::discriminant(&actual),
                std::mem::discriminant(&tone),
                "{label}"
            );
            assert!(!label.to_lowercase().contains("healthy"));
            assert_eq!(label.contains("not running"), !value.lock_held);
        }
    }
}
