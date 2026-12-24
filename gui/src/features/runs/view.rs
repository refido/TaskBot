use eframe::egui::{self, Ui};

use crate::{
    controller::{BrowseIntent as Browse, Intent},
    facts::{self, fact},
    glossary,
    model::{Drafts, Model, RunStatus, wib},
    number_visibility::{self, Kind, Tally},
    page::{back, filter, id_button, time, waiting, waiting_record},
    pagination,
    privacy::{Gate, Privacy, Why},
    read::{self, Data, Report, ReportItems},
    status::{Tone, dot},
    table::{self, Key},
    theme::card,
};

pub(crate) fn show(ui: &mut Ui, model: &Model, drafts: &mut Drafts, intents: &mut Vec<Intent>) {
    let standalone = model.standalone_runs.active;
    crate::theme::page_title(ui, "Run queue", |ui| {
        if standalone {
            return;
        }
        crate::run_queue::view::start_button(ui, model, intents);
        if model.browse.run.is_some() {
            back(ui, "Back to runs", intents);
            if let Some(Data::Run(detail)) = &model.read {
                crate::run_queue::view::cancel_button(ui, model, &detail.run, intents);
            }
        }
    });
    if !standalone {
        crate::run_queue::view::start_block(ui, model);
    }
    crate::standalone_runs::view::tabs(ui, &model.standalone_runs, intents);
    if standalone {
        crate::standalone_runs::view::show(ui, &model.standalone_runs, intents);
        return;
    }
    crate::run_queue::view::panel(ui, model, &mut drafts.queue, intents);
    if model.browse.run.is_some() {
        if let Some(Data::Run(detail)) = &model.read {
            if matches!(detail.run.status, RunStatus::Running | RunStatus::Queued) {
                ui.horizontal_wrapped(|ui| {
                    crate::theme::title(ui, &detail.run.operator, 16.);
                    run_status(ui, detail.run.status);
                    if matches!(detail.run.status, RunStatus::Running)
                        && !model.stale
                        && !model.run_summary.stale
                    {
                        ui.weak("Checking every 3 seconds while visible");
                    }
                });
            }
            let live = matches!(detail.run.status, RunStatus::Running | RunStatus::Queued);
            ui.columns(if ui.available_width() >= 1150. { 2 } else { 1 }, |cols| {
                let last = cols.len() - 1;
                // Beside the run, a long summary scrolls by itself. Alone, the page scrolls.
                let height =
                    (last > 0).then(|| (cols[0].ctx().content_rect().height() * 0.42).max(240.));
                if live {
                    run_summary(
                        &mut cols[0],
                        &model.run_summary,
                        &model.privacy,
                        height,
                        intents,
                    );
                    run_detail(&mut cols[last], model, detail, intents);
                } else {
                    run_detail(&mut cols[0], model, detail, intents);
                    run_summary(
                        &mut cols[last],
                        &model.run_summary,
                        &model.privacy,
                        height,
                        intents,
                    );
                }
            });
        } else {
            waiting_record(ui, model);
        }
        return;
    }
    crate::hold::status::show(ui, model.holds.as_ref(), intents);
    if model.browse.submitted_runs.is_none() {
        card(ui, |ui| {
            crate::theme::bar(ui, |ui| {
                filter(
                    ui,
                    "Run status",
                    read::RUN_STATUSES,
                    model.browse.run_status,
                    Browse::RunStatus,
                    intents,
                );
                let label = ui.label("Operator ID");
                ui.add(
                    egui::TextEdit::singleline(&mut drafts.run_operator)
                        .char_limit(64)
                        .desired_width(110.0),
                )
                .labelled_by(label.id);
                if ui.button("Apply operator filter").clicked() {
                    intents.push(Intent::Browse(Browse::ApplyRunOperator));
                }
                glossary::help(ui, glossary::Term::RunStatus);
            })
        });
    }
    if let Some(Data::Runs(rows)) = &model.read {
        let loaded = rows.len();
        let rows = crate::read::page(rows);
        card(ui, |ui| {
            if rows.is_empty() {
                ui.weak("No runs match this page");
            }
            let compact = ui.available_width() < 1190.;
            let time_width = if compact { 118. } else { 165. };
            // The way into a run stays in view. The smallest window has the later times after it.
            let mut order = if ui.available_width() >= 780. {
                vec![0, 1, 2, 3, 4, 5, 6]
            } else {
                vec![0, 1, 2, 5, 6, 3, 4]
            };
            if !rows.iter().any(|r| matches!(r.status, RunStatus::Queued)) {
                order.retain(|column| *column != 6);
            }
            let columns = [
                table::text("Operator", 104.).sortable(),
                table::text("Status", 168.).sortable(),
                table::text("Submitted · WIB", time_width + 6.).sortable(),
                table::text("Started · WIB", time_width).sortable(),
                table::text("Ended · WIB", time_width).sortable(),
                table::text("Run ID", if compact { 74. } else { 305. }),
                table::text("Action", 78.),
            ];
            let shown: Vec<_> = order.iter().map(|column| columns[*column]).collect();
            table::show_sorted(
                ui,
                "runs-list",
                &shown,
                rows.len(),
                None,
                |index, col| {
                    let run = &rows[index];
                    match order[col] {
                        0 => Key::text(Some(&run.operator)),
                        1 => Key::text(Some(run.status.label())),
                        2 => Key::time(Some(run.submitted)),
                        3 => Key::time(run.started),
                        4 => Key::time(run.ended),
                        _ => Key::Missing,
                    }
                },
                |ui, index, col| {
                    let run = &rows[index];
                    let col = order[col];
                    match col {
                        0 => {
                            ui.monospace(&run.operator);
                        }
                        1 => run_status(ui, run.status),
                        2..=4 => {
                            let timestamp = [Some(run.submitted), run.started, run.ended][col - 2];
                            if let Some(t) = timestamp {
                                let pattern = if compact {
                                    "%d %b %H:%M:%S"
                                } else {
                                    "%d %b %Y %H:%M:%S"
                                };
                                ui.label(wib(t).format(pattern).to_string())
                                    .on_hover_text(time(Some(t)));
                            } else {
                                ui.weak("—");
                            }
                        }
                        5 => {
                            ui.spacing_mut().button_padding.x = 4.;
                            if id_button(ui, &run.id.to_string(), !compact).clicked() {
                                intents.push(Intent::Browse(Browse::Run(run.id)));
                            }
                        }
                        _ if matches!(run.status, RunStatus::Queued) => {
                            ui.spacing_mut().button_padding.x = 5.;
                            crate::run_queue::view::cancel_button(ui, model, run, intents)
                        }
                        _ => {
                            ui.weak("—")
                                .on_hover_text("Only queued runs can be cancelled.");
                        }
                    }
                },
            );
            pagination::show(ui, model.browse.offset, loaded, intents);
        });
    } else {
        waiting(ui, model);
    }
}

pub(crate) fn run_status(ui: &mut Ui, status: RunStatus) {
    let tone = match status {
        RunStatus::Completed => Tone::Good,
        RunStatus::Failed => Tone::Failed,
        RunStatus::Running => Tone::Good,
        RunStatus::CompletedWithErrors | RunStatus::NeedsReview => Tone::Warning,
        RunStatus::Queued | RunStatus::Cancelled => Tone::Neutral,
    };
    dot(ui, tone, status.label());
}

fn run_detail(ui: &mut Ui, model: &Model, detail: &read::RunDetail, intents: &mut Vec<Intent>) {
    let run = &detail.run;
    card(ui, |ui| {
        if !matches!(run.status, RunStatus::Running | RunStatus::Queued) {
            ui.horizontal_wrapped(|ui| {
                crate::theme::title(ui, &run.operator, 16.);
                run_status(ui, run.status);
            });
        }
        if run.stopped_by_owner {
            ui.label("Stopped by owner. Remaining customers can be processed in a new run.");
        }
        if let Some(review) = &run.review {
            let queued = matches!(run.status, RunStatus::Queued);
            facts::list(
                ui,
                &[
                    fact(
                        "Events to settle",
                        review
                            .hold_count
                            .map_or_else(|| "Unavailable".into(), |count| count.to_string()),
                    ),
                    fact(
                        if queued {
                            "This run waits for"
                        } else {
                            "Stop cause"
                        },
                        review.stop_cause,
                    ),
                ],
            );
            if queued {
                ui.weak("It starts by itself afterwards. The other operators do not wait for it.");
            }
            if ui.button("Open Recovery inventory").clicked() {
                intents.push(Intent::RecoveryForRun(crate::recovery::Focus {
                    operator_id: run.operator.clone(),
                    report_reference: review.report_reference.clone(),
                }));
            }
        } else if matches!(run.status, RunStatus::NeedsReview)
            && run
                .diagnosis
                .as_ref()
                .is_none_or(|diagnosis| diagnosis.cause != "preparation_failed")
        {
            ui.label("Check the sale in Rekap Penjualan before queueing again.");
            if ui.button("Open the Rekap Penjualan procedure").clicked() {
                intents.push(Intent::OpenDoc("guides/operator-api-guide.md"));
            }
        }
        facts::show(
            ui,
            &[
                fact("Submitted", time(Some(run.submitted))),
                fact("Started", time(run.started)),
                fact("Ended", time(run.ended)),
                fact(
                    "Settings version (claim-time)",
                    run.settings_version
                        .map_or_else(|| "—".into(), |version| version.to_string()),
                ),
                fact("Execution status", run.execution),
                fact("Persistence status", run.persistence),
            ],
        );
        // The ID has a line of its own, because it is longer than a column.
        facts::list(ui, &[fact("Run ID", run.id.to_string()).code()]);
        if let Some(diagnosis) = &run.diagnosis {
            ui.separator();
            crate::runs::diagnosis::show(ui, diagnosis, run.settlement.as_ref());
        }
    });
    card(ui, |ui| {
        crate::theme::title(ui, "Run report", 16.);
        match &detail.report {
            Report::Unlinked => {
                ui.label("Report not linked yet");
            }
            Report::Missing => {
                ui.label("Report folder is missing");
            }
            Report::Unreadable => {
                ui.label("Report cannot be read");
            }
            Report::Pending => {
                ui.label("Report is not available yet");
            }
            Report::Totals(totals) => {
                if !detail.totals_final
                    && matches!(run.status, RunStatus::Running | RunStatus::NeedsReview)
                {
                    ui.label("Partial report totals");
                }
                facts::counts(
                    ui,
                    &[
                        ("Completed", totals.completed.to_string()),
                        ("Skipped", totals.skipped.to_string()),
                        ("Failed", totals.failed.to_string()),
                    ],
                );
                let load = |ui: &mut Ui, intents: &mut Vec<Intent>| {
                    if ui.button("Load report rows").clicked() {
                        intents.push(Intent::Browse(Browse::LoadReport));
                    }
                };
                if matches!(run.status, RunStatus::Running | RunStatus::Queued) {
                    load(ui, intents);
                } else {
                    crate::maintenance::view::report(ui, &model.maintenance, run.id, load, intents);
                }
            }
        }
        match &detail.items {
            Some(ReportItems::Rows(rows)) if rows.is_empty() => {
                ui.label("No rows returned");
            }
            Some(ReportItems::Rows(rows)) => {
                let current = !model.stale && model.problem.is_none();
                let gate = model.privacy.gate(detail.numbers_version, current);
                let mut show = gate.reveals(model.browse.reveal_report && current);
                let manual = |ui: &mut Ui| {
                    let hint = if !current {
                        Some("Refresh to reveal NIKs from current data.")
                    } else {
                        detail.report_hint
                    };
                    if ui
                        .add_enabled(
                            hint.is_none(),
                            egui::Checkbox::new(&mut show, "Show full NIK"),
                        )
                        .changed()
                    {
                        intents.push(Intent::Browse(Browse::RevealReport(show)));
                    }
                    if let Some(hint) = hint {
                        ui.weak(hint);
                    } else if show && model.browse.load_report {
                        ui.weak("Checking masking…");
                    } else if show {
                        ui.weak("Hidden again on the next refresh.");
                    }
                };
                if gate == Gate::Manual {
                    ui.horizontal_wrapped(manual);
                }
                let tally = Tally::of_kinds(rows.iter().map(|row| row.kind));
                // With full numbers present, a hint already names the setting or the failed check.
                let tally = if detail.report_hint.is_none() || tally.full == 0 {
                    tally
                } else {
                    Tally::default()
                };
                let numbers = number_visibility::Page {
                    masked: false,
                    tally,
                };
                match detail.report_hint {
                    // It says more than that the rows have no numbers.
                    Some(hint) if gate == Gate::Hidden(Why::NotRead) => {
                        ui.weak(hint);
                    }
                    _ => crate::privacy::view::line(ui, gate, numbers),
                }
                table::show_sorted(
                    ui,
                    "report-rows",
                    &[
                        table::text("Customer number", 174.),
                        table::text("Status", 145.).sortable(),
                        table::number("Duration", 94.).sortable(),
                    ],
                    rows.len(),
                    None,
                    |index, col| {
                        let row = &rows[index];
                        match col {
                            1 => Key::text(Some(row.status)),
                            2 => Key::number(row.duration.map(|value| (value * 1000.) as i64)),
                            _ => Key::Missing,
                        }
                    },
                    |ui, index, col| {
                        let row = &rows[index];
                        match col {
                            0 => {
                                // While the numbers are still on their way the masked one stays.
                                let settled = show && !model.browse.load_report;
                                ui.monospace(match (&row.revealed, row.kind) {
                                    (Some(number), _) if show => number.as_str(),
                                    (None, Kind::Masked) if settled => "Masked by the API",
                                    (None, _) if settled => "Unavailable",
                                    _ => row.customer.as_deref().unwrap_or("—"),
                                });
                            }
                            1 => {
                                ui.label(row.status);
                            }
                            _ => {
                                ui.label(
                                    row.duration.map_or_else(
                                        || "—".into(),
                                        |value| format!("{value:.1} s"),
                                    ),
                                );
                            }
                        }
                    },
                );
            }
            Some(ReportItems::Unavailable) => {
                ui.label("Report rows are unavailable");
            }
            None => {}
        }
    });
}

fn run_summary(
    ui: &mut Ui,
    state: &crate::runs::summary::State,
    privacy: &Privacy,
    height: Option<f32>,
    intents: &mut Vec<Intent>,
) {
    use crate::runs::summary::Action;

    card(ui, |ui| {
        ui.horizontal_wrapped(|ui| {
            crate::theme::title(ui, "Summary", 16.);
            if state.stale {
                dot(ui, Tone::Warning, "Update delayed");
            }
        });
        let Some(snapshot) = &state.snapshot else {
            ui.label(if state.unavailable {
                "Summary is unavailable"
            } else if state.stale && !state.not_ready {
                "Summary could not be read"
            } else {
                "Summary is not ready yet"
            });
            return;
        };
        if state.stale {
            ui.label("Summary is stale. Showing the last successful read.");
        }
        ui.weak(format!(
            "Summary updated {}",
            time(snapshot.last_updated_at)
        ));
        crate::theme::strong(ui, "Progress and rates");
        let counts = [
            ("total_niks", "Processed"),
            ("completed", "Completed"),
            ("skipped", "Skipped"),
            ("failed", "Failed"),
        ]
        .map(|(key, name)| {
            let count = snapshot.progress.get(key);
            (name, count.map_or_else(|| "–".into(), ToString::to_string))
        });
        facts::counts(ui, &counts);
        if let Some(rate) = snapshot
            .summary
            .get("success_rate_percent")
            .and_then(|n| n.as_f64())
            .filter(|r| (0.0..=100.0).contains(r))
        {
            ui.add(
                egui::ProgressBar::new(rate as f32 / 100.)
                    .fill(crate::theme::accent(ui.visuals().dark_mode))
                    .desired_height(6.)
                    .desired_width(ui.available_width()),
            )
            .on_hover_text(format!("Success rate {rate}%"));
        }
        let mut stats = Vec::new();
        for (key, value) in &snapshot.progress {
            if !matches!(
                key.as_str(),
                "total_niks" | "completed" | "skipped" | "failed"
            ) {
                stats.push((summary_label(key), value.to_string()));
            }
        }
        for (key, value) in &snapshot.summary {
            if matches!(key.as_str(), "completed" | "skipped" | "failed")
                && snapshot.progress.get(key) == Some(value)
            {
                continue;
            }
            if let Some(metric) = key.strip_suffix("_percent") {
                stats.push((summary_label(metric), format!("{value}%")));
            } else {
                stats.push((summary_label(key), value.to_string()));
            }
        }
        compact_metrics(ui, stats);
        ui.separator();
        let mut sections = |ui: &mut Ui| {
            if let Some(shadow) = &snapshot.rekap_shadow {
                ui.collapsing("Rekap shadow check", |ui| {
                    summary_metrics(ui, &shadow.counts);
                    crate::theme::strong(ui, "Reasons");
                    summary_metrics(ui, &shadow.reason_counts);
                    let mut more = vec![fact("Rereads", shadow.rereads.to_string())];
                    if let Some(seconds) = shadow.max_visible_after_seconds {
                        more.push(fact("Longest visibility delay", format!("{seconds} s")));
                    }
                    facts::list(ui, &more);
                });
            }
            super::rekap_policy::show(
                ui,
                snapshot.rekap_policy.as_ref(),
                snapshot.running,
                snapshot.rekap_shadow.is_some(),
            );
            for (title, metrics) in [
                ("Performance", &snapshot.performance),
                ("Puzzles", &snapshot.puzzle_metrics),
                ("Workflow", &snapshot.workflow_counts),
            ] {
                ui.collapsing(title, |ui| summary_metrics(ui, metrics));
            }
            ui.collapsing("Retries", |ui| {
                summary_metrics(ui, &snapshot.retry_counts);
                crate::theme::strong(ui, "By process");
                summary_metrics(ui, &snapshot.retry_by_process);
                crate::theme::strong(ui, "By trigger");
                summary_metrics(ui, &snapshot.retry_by_trigger);
            });
            ui.collapsing("Errors and parsing failures", |ui| {
                summary_metrics(ui, &snapshot.error_metrics);
                crate::theme::strong(ui, "Error frequency");
                summary_metrics(ui, &snapshot.error_frequency);
                crate::theme::strong(ui, "Error labels");
                summary_metrics(ui, &snapshot.error_labels);
                crate::theme::strong(ui, "Parsing failures");
                summary_metrics(ui, &snapshot.parsing_failures);
                summary_metrics(ui, &snapshot.parsing_failure_reasons);
            });
            ui.collapsing("Status breakdown and skip reasons", |ui| {
                summary_metrics(ui, &snapshot.counts);
                for (status, metrics) in &snapshot.breakdown_by_status {
                    ui.collapsing(summary_label(status), |ui| summary_metrics(ui, metrics));
                }
                crate::theme::strong(ui, "Skip reasons");
                summary_metrics(ui, &snapshot.skip_reasons);
            });
            if !snapshot.customer_groups.is_empty() {
                let expanded = ui.collapsing("Summary customer lists", |ui| {
                    let selected = state.selection.as_ref().map(|value| value.group.as_str());
                    let label = ui.label("Customer outcome group");
                    egui::ComboBox::from_id_salt("summary-customer-group")
                        .selected_text(
                            selected.map_or_else(|| "Select a group".into(), summary_label),
                        )
                        .show_ui(ui, |ui| {
                            for (group, count) in &snapshot.customer_groups {
                                if ui
                                    .selectable_label(
                                        selected == Some(group.as_str()),
                                        format!("{} ({count})", summary_label(group)),
                                    )
                                    .clicked()
                                {
                                    intents.push(Intent::Summary(Action::Open(group.clone())));
                                }
                            }
                        })
                        .response
                        .labelled_by(label.id);
                    if selected.is_none() {
                        return;
                    }
                    if state.page_unavailable {
                        ui.label("Customer page is unavailable");
                    } else if let Some(page) = &state.page {
                        let can_reveal = page.allows_reveal
                            && !state.stale
                            && page.customers.iter().any(Option::is_some);
                        let gate = privacy.gate(Some(page.settings_version), !state.stale);
                        if gate != Gate::Manual || !state.stale {
                            let full = page.customers.iter().flatten().count();
                            let numbers = number_visibility::Page {
                                masked: !page.allows_reveal,
                                tally: Tally {
                                    full,
                                    unavailable: page.customers.len() - full,
                                    ..Default::default()
                                },
                            };
                            crate::privacy::view::line(ui, gate, numbers);
                        }
                        let show = can_reveal && gate.reveals(state.page_current && state.reveal);
                        if can_reveal && gate == Gate::Manual {
                            let mut reveal = state.reveal;
                            if ui
                                .checkbox(&mut reveal, "Reveal summary customer numbers")
                                .changed()
                            {
                                intents.push(Intent::Summary(Action::Reveal(reveal)));
                            }
                        }
                        let end = page.offset + page.customers.len();
                        ui.label(format!(
                            "{}–{end} of {}",
                            page.offset + usize::from(end > page.offset),
                            page.total
                        ));
                        for number in &page.customers {
                            ui.monospace(if show {
                                number
                                    .as_ref()
                                    .map_or("Unavailable", |value| value.as_str())
                            } else {
                                "••••••••••••••••"
                            });
                        }
                        ui.horizontal(|ui| {
                            if ui
                                .add_enabled(
                                    page.offset > 0,
                                    egui::Button::new("Previous summary customers"),
                                )
                                .clicked()
                            {
                                intents.push(Intent::Summary(Action::Offset(
                                    page.offset.saturating_sub(read::PAGE_SIZE),
                                )));
                            }
                            if ui
                                .add_enabled(
                                    end < page.total,
                                    egui::Button::new("Next summary customers"),
                                )
                                .clicked()
                            {
                                intents.push(Intent::Summary(Action::Offset(
                                    page.offset + read::PAGE_SIZE,
                                )));
                            }
                        });
                    } else {
                        ui.label("Loading summary customer page");
                    }
                });
                if expanded.openness == 0.0 && state.selection.is_some() {
                    intents.push(Intent::Summary(Action::Close));
                }
            }
        };
        match height {
            Some(height) => {
                egui::ScrollArea::vertical()
                    .id_salt("summary-sections")
                    // The bar stays at the edge of the card, whatever is open.
                    .auto_shrink([false, true])
                    .max_height(height)
                    .show(ui, sections);
            }
            None => sections(ui),
        }
    });
}

fn summary_label(key: &str) -> String {
    let text = key.replace(':', " · ").replace('_', " ");
    let mut letters = text.chars();
    letters.next().map_or_else(String::new, |first| {
        first.to_uppercase().chain(letters).collect()
    })
}

fn summary_metrics(ui: &mut Ui, metrics: &crate::runs::summary::Metrics) {
    compact_metrics(
        ui,
        metrics
            .iter()
            .map(|(k, v)| (summary_label(k), v.to_string()))
            .collect(),
    );
}

pub(super) fn compact_metrics(ui: &mut Ui, values: Vec<(String, String)>) {
    let rows: Vec<_> = values
        .iter()
        .map(|(name, value)| fact(name, value))
        .collect();
    facts::show(ui, &rows);
}
