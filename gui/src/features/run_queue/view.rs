use eframe::egui::{self, Ui};

use crate::{
    controller::Intent,
    facts::{self, fact},
    model::{Model, RunStatus, wib},
    read::Run,
    run_queue::{Action, Draft, Mode, Review, Setup, Waiting},
    status::{Tone, dot, sentence},
};

pub fn panel(ui: &mut Ui, model: &Model, draft: &mut Draft, intents: &mut Vec<Intent>) {
    let state = &model.run_queue;
    let can_write = model.can_write();
    let mut action = None;
    if let Some(notice) = &state.notice {
        crate::theme::prose(ui, notice);
    }
    if let Some(ids) = &model.browse.submitted_runs {
        ui.horizontal(|ui| {
            ui.label(format!("Submitted runs ({})", ids.len()));
            if ui.button("Show all runs").clicked() {
                action = Some(Action::ClearFilter);
            }
        });
        if let Some(result) = &state.result {
            ui.label(format!(
                "{} · {}",
                result.mode.label(),
                if result.replayed {
                    "200 · Existing runs"
                } else {
                    "202 · Queued"
                }
            ));
            if model.read.is_none() {
                for (id, operator, status) in result.runs.iter().take(crate::read::PAGE_SIZE) {
                    ui.label(format!("{operator} · {} · {id}", status.label()));
                }
            }
            for (operator, reason) in &result.skipped {
                ui.label(format!("{operator} · Skipped · {reason}"));
            }
            if result.replayed {
                ui.weak("The replay response can omit operators skipped by the original request.");
            }
        }
    }

    if state.retry.is_some() || state.reconcile {
        crate::theme::card(ui, |ui| {
            sentence(
                ui,
                Tone::Warning,
                "A run submission may have succeeded. Check the Runs list before starting new work.",
            );
            ui.horizontal_wrapped(|ui| {
                if state.retry.is_some()
                    && ui
                        .add_enabled(can_write, egui::Button::new("Replay exact request"))
                        .clicked()
                {
                    action = Some(Action::Replay);
                }
                if ui
                    .add_enabled(
                        can_write,
                        egui::Button::new("I checked Runs. Allow a new request"),
                    )
                    .clicked()
                {
                    action = Some(Action::Reconcile);
                }
            });
        });
    } else if model.browse.run.is_none()
        && let Some(setup) = &state.setup
    {
        crate::theme::card(ui, |ui| {
            crate::theme::title(ui, "Start a run", 20.);
            ui.add_enabled_ui(!model.editor.busy && state.review.is_none(), |ui| {
                if ui.available_width() >= 720. {
                    ui.columns(2, |cols| {
                        // Columns justify their content, which stretches buttons and text.
                        cols[0].vertical(|ui| form(ui, setup, draft));
                        cols[1].vertical(|ui| summary(ui, setup, draft));
                    });
                } else {
                    form(ui, setup, draft);
                    summary(ui, setup, draft);
                }
                ui.separator();
                ui.horizontal_wrapped(|ui| {
                    if ui
                        .add_enabled(can_write, crate::action::primary("Review live run"))
                        .clicked()
                    {
                        action = Some(Action::Review);
                    }
                    if ui.button("Close form").clicked() {
                        action = Some(Action::Dismiss);
                    }
                    crate::action::blocked(ui, model.run_block());
                });
            });
        });
    }
    if model.editor.busy && state.review.is_none() {
        ui.spinner();
    }
    if let Some(review) = &state.review {
        let modal = crate::theme::modal(ui.style(), "review_live_run").show(ui.ctx(), |ui| {
            let window = ui.ctx().content_rect().size();
            ui.set_width((window.x - 88.).clamp(240., 560.));
            crate::theme::title(ui, "Review live run", 20.);
            crate::theme::warning_banner(ui, "This can make real sales at the configured shop.");
            // The body scrolls so that both choices stay on screen in a short window.
            // A fixed limit also stops the modal from growing step by step as it opens.
            let body = (window.y - 270.).max(80.);
            egui::ScrollArea::vertical()
                .id_salt("review-body")
                .max_height(body)
                .min_scrolled_height(body)
                .show(ui, |ui| show_review(ui, review, intents));
            ui.separator();
            ui.horizontal_wrapped(|ui| {
                let dismiss = ui.add(egui::Button::new("Dismiss").min_size(egui::vec2(96., 32.)));
                if just_opened(ui) {
                    dismiss.request_focus();
                }
                if dismiss.clicked() {
                    action = Some(Action::Dismiss);
                }
                if ui
                    .add_enabled(can_write, crate::action::primary("Start live run"))
                    .clicked()
                {
                    action = Some(Action::Confirm);
                }
                crate::action::blocked(ui, model.write_block());
            });
        });
        if action.is_none() && modal.should_close() {
            action = Some(Action::Dismiss);
        }
    }
    if let Some(id) = state.cancel {
        let modal = crate::theme::modal(ui.style(), "cancel_queued_run").show(ui.ctx(), |ui| {
            crate::theme::title(ui, "Cancel queued run?", 20.);
            ui.label(id.to_string());
            ui.horizontal(|ui| {
                if ui
                    .add_enabled(can_write, egui::Button::new("Cancel queued run"))
                    .clicked()
                {
                    action = Some(Action::Cancel);
                }
                if ui.button("Keep run").clicked() {
                    action = Some(Action::Dismiss);
                }
            });
        });
        if action.is_none() && modal.should_close() {
            action = Some(Action::Dismiss);
        }
    }
    if let Some(action) = action {
        intents.push(Intent::RunQueue(action));
    }
}

/// The way into the form, beside the name of the page. Nothing is drawn while the form is open
/// or while an earlier submission still has to be checked.
pub fn start_button(ui: &mut Ui, model: &Model, intents: &mut Vec<Intent>) {
    if !offers_start(model) {
        return;
    }
    let button = crate::action::primary("Start a run");
    if ui.add_enabled(model.can_write(), button).clicked() {
        intents.push(Intent::RunQueue(Action::Open));
    }
}

/// Why that button is off, on a line of its own below the name of the page.
pub fn start_block(ui: &mut Ui, model: &Model) {
    if offers_start(model) {
        crate::action::blocked(ui, model.run_block());
    }
}

fn offers_start(model: &Model) -> bool {
    let state = &model.run_queue;
    model.browse.run.is_none() && state.setup.is_none() && state.retry.is_none() && !state.reconcile
}

fn form(ui: &mut Ui, setup: &Setup, draft: &mut Draft) {
    ui.horizontal_wrapped(|ui| {
        crate::theme::option_value(ui, &mut draft.single, false, "Multi-operator");
        if crate::theme::option_value(ui, &mut draft.single, true, "Single operator").changed()
            && draft.selected.len() > 1
        {
            draft.selected.clear();
            draft.batches.clear();
        }
    });
    let queue = setup.queue_mode(draft.single).label();
    let batch_chosen = ui
        .horizontal_wrapped(|ui| {
            crate::theme::option_value(ui, &mut draft.batch_source, false, queue);
            crate::theme::option_value(ui, &mut draft.batch_source, true, "Batch").changed()
        })
        .inner;
    if batch_chosen {
        // Only operators with a batch to run stay selected. The owner picks each batch.
        draft
            .selected
            .retain(|id| setup.runnable(id).next().is_some());
    }
    let mode = setup.mode(draft);
    if !draft.single && mode != Mode::Batch {
        ui.checkbox(
            &mut draft.server_all,
            "Let the API select across all registered operators",
        );
        if draft.server_all {
            ui.weak("The API can skip ineligible operators. Explicitly selected operators must all be eligible.");
        }
    }
    let selection_changed = ui
        .add_enabled_ui(!draft.everyone(), |ui| {
            let mut changed = false;
            // A tall window shows more operators at once.
            let height = (ui.ctx().content_rect().height() * 0.28).clamp(138., 320.);
            egui::ScrollArea::vertical()
                .max_height(height)
                .min_scrolled_height(height)
                .id_salt("queue_operators")
                .show(ui, |ui| {
                    for operator in setup.operators.iter().filter(|row| row.active) {
                        let id = &operator.operator_id;
                        let mut selected = draft.selected.contains(id);
                        if ui
                            .checkbox(&mut selected, format!("{} ({id})", operator.display_name))
                            .changed()
                        {
                            if selected {
                                if draft.single {
                                    draft.selected.clear();
                                }
                                draft.selected.insert(id.clone());
                            } else {
                                draft.selected.remove(id);
                            }
                            changed = true;
                        }
                    }
                });
            changed
        })
        .inner;
    if selection_changed {
        draft.batches.retain(|id, _| draft.selected.contains(id));
        draft
            .numbers
            .retain(|id, _| draft.selected.contains(id) || draft.server_all);
    }
    let targets: Vec<_> = setup
        .target(draft)
        .map(|row| row.operator_id.clone())
        .collect();
    if mode == Mode::Batch {
        if targets.is_empty() {
            ui.weak("Select an operator to see its open batches.");
        }
        for id in &targets {
            batch_picker(ui, setup, draft, id);
        }
    }
    input(ui, "Item cap (blank for all)", &mut draft.cap);
    if mode == Mode::Database {
        crate::form::row(ui, "Area", |ui, _| {
            crate::theme::option_value(ui, &mut draft.outside, false, "Inside");
            crate::theme::option_value(ui, &mut draft.outside, true, "Outside");
        });
        ui.checkbox(&mut draft.first_day, "First processing day");
    }
    if mode == Mode::Database && draft.outside {
        ui.label("Confirmed sales for the current WIB month");
        for id in &targets {
            ui.push_id(id, |ui| {
                ui.label(id);
                let sale = draft.sales.entry(id.clone()).or_default();
                input(ui, "Inside", &mut sale.inside);
                input(ui, "Outside", &mut sale.outside);
                ui.checkbox(&mut sale.closed, "Outside selection closed");
            });
        }
    }
    if mode == Mode::Input {
        for id in &targets {
            let numbers = draft.numbers.entry(id.clone()).or_default();
            ui.push_id(id, |ui| {
                let label = ui.label(format!(
                    "{} · Inline customer numbers (blank to use an open batch)",
                    id
                ));
                ui.add(
                    egui::TextEdit::singleline(&mut **numbers)
                        .password(true)
                        .char_limit(900_000),
                )
                .labelled_by(label.id);
            });
        }
    }
}

/// The batch choice of one operator. It offers only that operator's own batches.
fn batch_picker(ui: &mut Ui, setup: &Setup, draft: &mut Draft, operator: &str) {
    if setup.runnable(operator).next().is_none() {
        ui.weak(format!(
            "{operator} has no batch with pending items. Paste one in Batches first."
        ));
        return;
    }
    let shown = |batch: &crate::wire::Batch| {
        format!("{} · {} pending", batch.batch_id, batch.pending_count)
    };
    let mut picked = draft.batches.get(operator).copied();
    ui.horizontal_wrapped(|ui| {
        let label = ui.label(format!("Batch of {operator}"));
        egui::ComboBox::from_id_salt(("run_batch", operator))
            .width(330.)
            .selected_text(
                setup
                    .chosen(draft, operator)
                    .map_or_else(|| "Select an open batch".into(), shown),
            )
            .show_ui(ui, |ui| {
                for batch in setup.runnable(operator) {
                    ui.selectable_value(&mut picked, Some(batch.batch_id), shown(batch));
                }
            })
            .response
            .labelled_by(label.id);
    });
    if let Some(id) = picked {
        draft.batches.insert(operator.to_owned(), id);
    }
}

fn input(ui: &mut Ui, label: &str, value: &mut String) {
    crate::form::row(ui, label, |ui, label| {
        ui.add(
            egui::TextEdit::singleline(value)
                .char_limit(20)
                .desired_width(110.0),
        )
        .labelled_by(label.id);
    });
}

/// True on the first pass that draws the review, so the safe choice starts with the focus.
fn just_opened(ui: &Ui) -> bool {
    let id = egui::Id::new("review-live-run-pass");
    let pass = ui.ctx().cumulative_pass_nr();
    let previous = ui.data_mut(|data| {
        let previous = data.get_temp::<u64>(id);
        data.insert_temp(id, pass);
        previous
    });
    previous.is_none_or(|previous| previous + 1 < pass)
}

fn at(time: chrono::DateTime<chrono::Utc>) -> String {
    format!("{} WIB", wib(time).format("%d %b %Y %H:%M:%S"))
}

/// The form's choices in one place while the owner edits. It is not the review: nothing here
/// has been checked with the API since the form was opened.
fn summary(ui: &mut Ui, setup: &Setup, draft: &Draft) {
    crate::theme::title(ui, "Draft", 16.);
    crate::theme::hint(
        ui,
        "Not checked yet. Review live run reads the current state before anything starts.",
    );
    let mut rows: Vec<_> = setup
        .summary(draft)
        .into_iter()
        .map(|(label, value)| fact(label, value))
        .collect();
    rows.push(fact("Form data read", at(setup.read_at)));
    facts::list(ui, &rows);
}

/// Why one operator's run starts later than the others, and who has to act.
fn show_waiting(ui: &mut Ui, operator: &str, waiting: Waiting, intents: &mut Vec<Intent>) {
    let sales = |count: usize| format!("{count} sale{}", if count == 1 { "" } else { "s" });
    if waiting.undecided == 0 {
        dot(
            ui,
            Tone::Neutral,
            format!("TaskBot records {} first", sales(waiting.known)),
        );
        ui.label("Their result is known, so you have nothing to do. The run starts afterwards.");
        return;
    }
    dot(
        ui,
        Tone::Warning,
        format!("Waits for your decision on {}", sales(waiting.undecided)),
    );
    ui.label("This run stays queued until you settle them in Recovery. The other operators start without it.");
    if ui.button(format!("Open Recovery for {operator}")).clicked() {
        intents.extend([
            Intent::RunQueue(Action::Dismiss),
            Intent::RecoveryForRun(crate::recovery::Focus {
                operator_id: operator.to_owned(),
                report_reference: None,
            }),
        ]);
    }
}

fn show_review(ui: &mut Ui, review: &Review, intents: &mut Vec<Intent>) {
    let preview = &review.preview;
    let request = &review.request;
    let mut rows = vec![
        fact("Shop", &preview.shop).code(),
        fact("Checked", at(review.checked_at)),
        fact("Customers from", preview.mode.label()),
    ];
    if preview.mode == Mode::Database {
        let area = if request.outside { "Outside" } else { "Inside" };
        rows.push(fact("Area", area));
        let first = if request.first_day { "Yes" } else { "No" };
        rows.push(fact("First processing day", first));
    }
    let cap = request
        .cap
        .map_or_else(|| "All".into(), |cap| format!("{cap} per run"));
    rows.push(fact("Item cap", cap));
    if preview.operators.len() > 1 {
        let parallel = match preview.parallel {
            None => "All operators".into(),
            Some(1) => "One operator after another. Raise the limit in Settings.".into(),
            Some(limit) => format!("Up to {limit} operators"),
        };
        rows.push(fact("At the same time", parallel));
    }
    facts::list(ui, &rows);
    ui.weak("The worker reads the shop setting again when it starts.");
    ui.separator();
    let attention = preview.attention.len();
    if attention > 0 {
        dot(
            ui,
            Tone::Warning,
            format!(
                "{attention} operator{} with a needs-review run or open recovery",
                if attention == 1 { "" } else { "s" }
            ),
        );
        ui.label("Check outstanding sales in Rekap Penjualan before starting more work.");
    } else if preview.recovery_complete {
        ui.label("No operator here has a needs-review run or open recovery.");
    }
    if !preview.recovery_complete {
        dot(ui, Tone::Warning, "Recovery inventory is incomplete");
        ui.label("The count covers visible records only, so zero does not mean there is nothing to check.");
    }
    crate::theme::strong(ui, format!("Operators ({})", preview.operators.len()));
    for (id, name) in &preview.operators {
        crate::theme::card(ui, |ui| {
            crate::theme::strong(ui, format!("{name} ({id})"));
            if let Some(waiting) = preview.waiting.get(id) {
                show_waiting(ui, id, *waiting, intents);
            } else if preview.attention.contains(id) {
                dot(ui, Tone::Warning, "Check this operator first");
            }
            if let Some(sales) = request.sales.get(id) {
                let closed = if sales.closed { "closed" } else { "open" };
                ui.label(format!(
                    "Sales this month: {} inside, {} outside. Outside selection {closed}.",
                    sales.inside, sales.outside
                ));
            }
            if request.inline.contains(id) {
                ui.label("Inline customer numbers");
            }
            for (_, batch, pending) in preview
                .batches
                .iter()
                .filter(|(operator, _, _)| operator == id)
            {
                ui.label(format!("{pending} pending"));
                ui.monospace(batch.to_string());
            }
        });
    }
}

pub fn cancel_button(ui: &mut Ui, model: &Model, run: &Run, intents: &mut Vec<Intent>) {
    if matches!(run.status, RunStatus::Queued)
        && ui
            .add_enabled(model.can_write(), egui::Button::new("Cancel…"))
            .clicked()
    {
        intents.push(Intent::RunQueue(Action::AskCancel(run.id)));
    }
}
