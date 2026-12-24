use crate::{
    controller::{EditIntent as Edit, Intent},
    edit::{Editor, Form, HISTORY_DEFAULT_ROWS, HISTORY_LIMITS, HistoryLimit, SettingsDraft},
    facts, form,
    model::{Drafts, MAX_BATCH_SIZE, MAX_BODY_BYTES, MAX_PASTE_CHARS, Model},
    status::{Tone, sentence},
    theme::card,
};
use eframe::egui::{self, Ui};

pub fn action(ui: &mut Ui, enabled: bool, label: &str, intent: Edit, intents: &mut Vec<Intent>) {
    if ui.add_enabled(enabled, egui::Button::new(label)).clicked() {
        intents.push(Intent::Edit(intent));
    }
}

/// The action that ends a form, with the way out beside it.
fn finish(
    ui: &mut Ui,
    model: &Model,
    save: Option<&str>,
    destructive: bool,
    intents: &mut Vec<Intent>,
) {
    let idle = !model.editor.busy;
    crate::theme::bar(ui, |ui| {
        // It keeps its place when a review adds the next step, and so the keyboard focus.
        if model.editor.form == Some(Form::Settings) && model.editor.conflict.is_none() {
            // As tall as the button that a review adds, so both stand on one line.
            let preview = egui::Button::new("Preview changes").min_size(egui::vec2(96., 32.));
            if ui.add_enabled(idle, preview).clicked() {
                intents.push(Intent::Edit(Edit::Preview));
            }
        }
        if let Some(label) = save {
            let enabled = idle && model.can_write();
            let clicked = if destructive {
                ui.add_enabled(enabled, egui::Button::new(label)).clicked()
            } else {
                ui.add_enabled(enabled, crate::action::primary(label))
                    .clicked()
            };
            if clicked {
                intents.push(Intent::Edit(Edit::Confirm));
            }
        }
        action(ui, idle, "Cancel", Edit::Dismiss, intents);
    });
}

/// Settings-history row selector. `shown` is the number of history rows on screen;
/// when it reaches the limit, older changes may exist beyond it.
pub fn history_limit(ui: &mut Ui, model: &Model, shown: usize, intents: &mut Vec<Intent>) {
    let current = model.editor.history_limit;
    let mut chosen = current;
    crate::theme::bar(ui, |ui| {
        let label = ui.label("Settings history rows").id;
        egui::ComboBox::from_id_salt("settings-history-limit")
            .selected_text(history_text(current))
            .show_ui(ui, |ui| {
                ui.selectable_value(&mut chosen, None, history_text(None));
                for &rows in HISTORY_LIMITS {
                    let limit = HistoryLimit::new(rows);
                    ui.selectable_value(&mut chosen, limit, history_text(limit));
                }
            })
            .response
            .labelled_by(label);
    });
    let rows = current.map_or(HISTORY_DEFAULT_ROWS, |limit| usize::from(limit.rows()));
    if shown >= rows {
        ui.weak(format!(
            "The newest {rows} changes are shown. Older changes may exist."
        ));
    }
    if chosen != current {
        intents.push(Intent::Edit(Edit::HistoryLimit(chosen)));
    }
}

#[allow(
    dead_code,
    reason = "used once the integrator registers the card in settings.rs (P3b Registration request)"
)]
fn plural(count: usize, one: &str, many: &str) -> String {
    format!("{count} {}", if count == 1 { one } else { many })
}

/// The database queue switch card (Parity Q7). It is separate from the settings
/// form and its save. Hidden unless the build gate is on.
#[allow(
    dead_code,
    reason = "used once the integrator registers the card in settings.rs (P3b Registration request)"
)]
pub fn queue_switch(ui: &mut Ui, model: &Model, intents: &mut Vec<Intent>) {
    let editor = &model.editor;
    if !editor.queue_switch_gate.0 {
        return;
    }
    let Some(crate::read::Data::Settings(settings)) = &model.read else {
        return;
    };
    card(ui, |ui| {
        ui.heading("Database queue switch");
        let send = |intent, intents: &mut Vec<Intent>| intents.push(Intent::Edit(intent));
        let Some(review) = &editor.queue_switch else {
            ui.label(if settings.database_queue {
                "The database queue is on. Database runs can be queued."
            } else {
                "The database queue is off. Database runs cannot be queued."
            });
            let (label, target) = if settings.database_queue {
                ("Turn database queue off…", false)
            } else {
                ("Turn database queue on…", true)
            };
            action(
                ui,
                model.can_write() && editor.form.is_none(),
                label,
                Edit::QueueSwitchStart(target),
                intents,
            );
            return;
        };
        if let Some(server) = &review.conflict {
            ui.label(format!(
                "Settings changed on the server (version {}). The database queue is now {}.",
                server.version,
                if server.enabled { "on" } else { "off" }
            ));
            ui.label("Nothing was changed. Review the switch again before confirming.");
            action(
                ui,
                model.can_write(),
                "Review again",
                Edit::QueueSwitchStart(review.target),
                intents,
            );
        } else if review.current == review.target {
            ui.label(if review.target {
                "The database queue is already on."
            } else {
                "The database queue is already off."
            });
        } else if review.target {
            ui.label("Database runs can then be queued.");
            if review.confirmations == 0 {
                action(
                    ui,
                    model.can_write(),
                    "Turn database queue on",
                    Edit::QueueSwitchConfirm,
                    intents,
                );
            }
        } else {
            let count = review.runs.len();
            ui.label("Turning the queue off cancels queued database runs with the reason `database_queue_disabled`.");
            if review.runs_truncated {
                sentence(
                    ui,
                    Tone::Warning,
                    "The list is incomplete: only the first queued runs were read, so more queued database runs may exist and be cancelled.",
                );
            }
            if count == 0 {
                ui.label(if review.runs_truncated {
                    "No database runs were found in the part that was read."
                } else {
                    "No queued database runs will be cancelled."
                });
            } else {
                let more = if review.runs_truncated {
                    "At least "
                } else {
                    ""
                };
                crate::theme::strong(
                    ui,
                    format!(
                        "{more}{} will be cancelled",
                        plural(count, "queued database run", "queued database runs")
                    ),
                );
                egui::ScrollArea::vertical()
                    .id_salt("queue-switch-runs")
                    .max_height(115.0)
                    .show_rows(ui, 20.0, count, |ui, visible| {
                        for run in &review.runs[visible] {
                            ui.monospace(format!("{} · {}", run.operator_id, run.run_id));
                        }
                    });
            }
            let enabled = model.can_write();
            if review.confirmations == 0 {
                action(
                    ui,
                    enabled,
                    "Continue to final confirmation",
                    Edit::QueueSwitchConfirm,
                    intents,
                );
            } else {
                crate::theme::strong(
                    ui,
                    "Final confirmation: this cannot be undone for the cancelled runs.",
                );
                let label = match (count, review.runs_truncated) {
                    (0, false) => "Turn database queue off".to_string(),
                    (0, true) => {
                        "Turn database queue off; more queued runs may be cancelled".to_string()
                    }
                    (_, truncated) => format!(
                        "Turn database queue off and cancel {}{}",
                        if truncated { "at least " } else { "" },
                        plural(count, "queued run", "queued runs")
                    ),
                };
                action(ui, enabled, &label, Edit::QueueSwitchConfirm, intents);
            }
        }
        if editor.busy {
            ui.label("Working…");
        }
        if ui
            .add_enabled(!editor.busy, egui::Button::new("Cancel"))
            .clicked()
        {
            send(Edit::QueueSwitchDismiss, intents);
        }
    });
}

fn history_text(limit: Option<HistoryLimit>) -> String {
    limit.map_or_else(
        || format!("Server default ({HISTORY_DEFAULT_ROWS})"),
        |limit| format!("{} changes", limit.rows()),
    )
}

pub fn show(ui: &mut Ui, model: &Model, drafts: &mut Drafts, intents: &mut Vec<Intent>) -> bool {
    let Some(form) = model.editor.form else {
        return false;
    };
    let editor = &model.editor;
    card(ui, |ui| {
        form::show(ui, |ui| {
            crate::theme::title(
                ui,
                match form {
                    Form::Settings => "Edit API settings",
                    Form::CreateOperator => "New operator",
                    Form::EditOperator => "Edit operator",
                    Form::Credentials => "Set credentials",
                    Form::DeleteOperator => "Confirm operator removal",
                    Form::DeleteBatch(_) => "Confirm batch deletion",
                },
                20.,
            );
            if editor.busy {
                ui.weak("Saving…");
            }
            ui.add_enabled_ui(!editor.busy, |ui| {
                fields(ui, model, form, drafts, intents);
            });
            field_error(ui, editor, "Request");
            let reviewed = editor.conflict.is_none() && !editor.review.is_empty();
            let (save, destructive) = match form {
                Form::Settings => (reviewed.then_some("Save settings"), false),
                Form::CreateOperator | Form::EditOperator => (Some("Save operator"), false),
                Form::Credentials => (Some("Save credentials"), false),
                Form::DeleteOperator => (Some("Confirm operator removal"), true),
                Form::DeleteBatch(_) => (Some("Confirm delete batch"), true),
            };
            finish(ui, model, save, destructive, intents);
        });
    });
    true
}

fn fields(ui: &mut Ui, model: &Model, form: Form, drafts: &mut Drafts, intents: &mut Vec<Intent>) {
    let editor = &model.editor;
    match form {
        Form::Settings => settings(ui, model, &mut drafts.settings, intents),
        Form::CreateOperator | Form::EditOperator => {
            if form == Form::CreateOperator {
                text(ui, editor, "Operator ID", &mut drafts.operator.id);
            }
            text(ui, editor, "Display name", &mut drafts.operator.name);
            text(ui, editor, "Legacy table", &mut drafts.operator.table);
            if form == Form::CreateOperator {
                ui.weak("Leave the legacy table blank to assign the next available table.");
            }
            toggle(ui, editor, "Active", &mut drafts.operator.active);
        }
        Form::Credentials => {
            secure(ui, editor, "Email", &mut drafts.credentials.email, false);
            secure(ui, editor, "PIN", &mut drafts.credentials.pin, true);
        }
        Form::DeleteOperator => {
            ui.label("Operators with batch or run history are deactivated.");
            ui.monospace(&drafts.operator.id);
        }
        Form::DeleteBatch(id) => {
            ui.label("Delete this batch and its remaining items?");
            ui.monospace(id.to_string());
        }
    }
}

fn secure(ui: &mut Ui, editor: &Editor, name: &str, value: &mut String, masked: bool) {
    let id = ui.id().with(("credential", name));
    form::row(ui, name, |ui, label| {
        let mut output = egui::TextEdit::singleline(value)
            .id(id)
            .password(masked)
            .char_limit(256)
            .desired_width(f32::INFINITY)
            .show(ui);
        output.response.labelled_by(label.id);
        output.state.clear_undoer();
        output.state.store(ui.ctx(), id);
    });
    field_error(ui, editor, name);
}

fn text(ui: &mut Ui, editor: &Editor, name: &str, value: &mut String) {
    row(ui, editor, name, |ui, label| {
        ui.add(
            egui::TextEdit::singleline(value)
                .char_limit(2048)
                .desired_width(f32::INFINITY),
        )
        .labelled_by(label);
    });
}

fn row(ui: &mut Ui, editor: &Editor, name: &str, control: impl FnOnce(&mut Ui, egui::Id)) {
    form::row(ui, name, |ui, label| control(ui, label.id));
    field_error(ui, editor, name);
}

/// The box stands under the controls of the other rows and carries the name itself.
fn toggle(ui: &mut Ui, editor: &Editor, name: &str, value: &mut bool) {
    ui.checkbox(value, name);
    field_error(ui, editor, name);
}

fn field_error(ui: &mut Ui, editor: &Editor, field: &str) {
    for issue in editor.issues.iter().filter(|issue| issue.field == field) {
        let text = format!("{} — {}", issue.field, issue.reason);
        sentence(ui, Tone::Failed, &text);
    }
}

fn settings(ui: &mut Ui, model: &Model, draft: &mut SettingsDraft, intents: &mut Vec<Intent>) {
    let editor = &model.editor;
    if let Some(server) = &editor.conflict {
        ui.label("Compare the current server values with your draft. Reapply your changed fields before saving.");
        crate::theme::strong(ui, format!("Server settings version {}", server.version));
        let current = SettingsDraft::from(server);
        let rows: Vec<_> = values(&current)
            .into_iter()
            .zip(values(draft))
            .map(|((field, server), (_, local))| [field.to_owned(), server, local])
            .collect();
        facts::changes(ui, "settings-compare", ["Field", "Server", "Draft"], &rows);
        action(
            ui,
            model.can_write(),
            "Reapply changed fields",
            Edit::ReapplySettings,
            intents,
        );
        return;
    }
    text(ui, editor, "Shop URL", &mut draft.shop_url);
    toggle(ui, editor, "Headless", &mut draft.headless);
    toggle(ui, editor, "Customer-number masking", &mut draft.mask_nik);
    row(ui, editor, "Pacing interval", |ui, label| {
        ui.add(
            egui::DragValue::new(&mut draft.pacing)
                .range(0.0..=f64::MAX)
                .suffix(" s")
                .speed(0.1),
        )
        .labelled_by(label);
    });
    row(ui, editor, "Pacing jitter", |ui, label| {
        ui.add(
            egui::DragValue::new(&mut draft.jitter)
                .range(0.0..=f64::MAX)
                .suffix(" s")
                .speed(0.1),
        )
        .labelled_by(label);
    });
    row(ui, editor, "Concurrency", |ui, label| {
        egui::ComboBox::from_id_salt("concurrency-limit")
            .selected_text(if draft.limited {
                "Set limit"
            } else {
                "No configured limit"
            })
            .show_ui(ui, |ui| {
                ui.selectable_value(&mut draft.limited, false, "No configured limit");
                ui.selectable_value(&mut draft.limited, true, "Set limit");
            })
            .response
            .labelled_by(label);
        if draft.limited {
            ui.add(egui::DragValue::new(&mut draft.concurrency).range(1..=u32::MAX as u64))
                .labelled_by(label);
        }
    });
    row(ui, editor, "Batch size", |ui, label| {
        ui.add(egui::DragValue::new(&mut draft.max_batch_size).range(1..=MAX_BATCH_SIZE))
            .labelled_by(label);
    });
    row(ui, editor, "Batch retention", |ui, label| {
        ui.add(
            egui::DragValue::new(&mut draft.retention_days)
                .range(1..=3650)
                .suffix(" days"),
        )
        .labelled_by(label);
    });
    row(ui, editor, "Attempts", |ui, label| {
        ui.add(egui::DragValue::new(&mut draft.max_attempts).range(1..=10))
            .labelled_by(label);
    });
    super::waits::show(ui, &mut draft.waits);
    if !editor.review.is_empty() {
        crate::theme::strong(ui, "Proposed changes");
        let rows: Vec<_> = editor
            .review
            .iter()
            .map(|change| {
                [
                    change.field.to_owned(),
                    change.before.clone(),
                    change.after.clone(),
                ]
            })
            .collect();
        facts::changes(ui, "settings-changes", ["Field", "Now", "New"], &rows);
    }
}

fn values(draft: &SettingsDraft) -> Vec<(&'static str, String)> {
    let mut values = vec![
        ("Shop URL", draft.shop_url.clone()),
        ("Headless", draft.headless.to_string()),
        ("Customer-number masking", draft.mask_nik.to_string()),
        ("Pacing interval", draft.pacing.to_string()),
        ("Pacing jitter", draft.jitter.to_string()),
        (
            "Concurrency",
            draft
                .cap()
                .map_or_else(|| "No configured limit".into(), |count| count.to_string()),
        ),
        ("Batch size", draft.max_batch_size.to_string()),
        ("Batch retention", draft.retention_days.to_string()),
        ("Attempts", draft.max_attempts.to_string()),
    ];
    values.extend(
        draft
            .waits
            .iter()
            .map(|draft| (draft.wait.time.label(), draft.outcome())),
    );
    values
}

pub fn intake(ui: &mut Ui, model: &Model, intents: &mut Vec<Intent>) {
    let editor = &model.editor;
    if let Some(result) = &editor.batch_result {
        crate::theme::strong(
            ui,
            if result.replayed {
                "200 · Existing batch replayed"
            } else {
                "201 · New batch submitted"
            },
        );
        let batch = &result.batch;
        crate::facts::counts(
            ui,
            &[
                ("Entries", batch.total.to_string()),
                ("Pending", batch.pending.to_string()),
                ("Skipped", batch.skipped.to_string()),
            ],
        );
        let reasons: Vec<_> = batch
            .reasons
            .iter()
            .map(|(reason, count)| crate::facts::fact(reason, count.to_string()))
            .collect();
        crate::facts::list(ui, &reasons);
        action(
            ui,
            !editor.busy,
            "Open batch detail",
            Edit::OpenCreatedBatch,
            intents,
        );
    }
    if editor.batch_ambiguous && !model.intake_verified() {
        action(
            ui,
            model.can_write() && model.intake_verified(),
            "Check / resubmit same request",
            Edit::ReplayBatch,
            intents,
        );
        return;
    }
    if editor.busy {
        ui.label("Submitting batch…");
        return;
    }
    let Some(intake) = &editor.intake else {
        return;
    };
    form::row(ui, "Active operator", |ui, label| {
        egui::ComboBox::from_id_salt("intake-operator")
            .selected_text(
                editor
                    .target_operator
                    .as_deref()
                    .unwrap_or("Select operator"),
            )
            .show_ui(ui, |ui| {
                for operator in &intake.active_operators {
                    if ui
                        .selectable_label(
                            editor.target_operator.as_ref() == Some(&operator.id),
                            &operator.id,
                        )
                        .clicked()
                    {
                        intents.push(Intent::Edit(Edit::ChooseOperator(operator.id.clone())));
                    }
                }
            })
            .response
            .labelled_by(label.id);
    });
    if editor.target_operator.is_some() && intake.partial {
        ui.label(
            "The open-batch list reached its limit. Reconcile with the API before submitting.",
        );
    }
    if model.intake_verified() {
        crate::theme::strong(ui, "Existing open batches for this operator");
        if intake.open_batches.is_empty() {
            ui.weak("No existing open batches");
        }
        egui::ScrollArea::vertical()
            .id_salt("open-intake-batches")
            .max_height(115.0)
            .show_rows(ui, 20.0, intake.open_batches.len(), |ui, visible| {
                for batch in &intake.open_batches[visible] {
                    ui.monospace(format!("{} · {} pending", batch.id, batch.pending));
                }
            });
        if !editor.reconciled {
            action(
                ui,
                model.can_write(),
                "I reviewed the open batches",
                Edit::Reconciled,
                intents,
            );
        }
    }
    if editor.batch_ambiguous {
        action(
            ui,
            model.can_write() && model.intake_verified(),
            "Check / resubmit same request",
            Edit::ReplayBatch,
            intents,
        );
        return;
    }
    for issue in &editor.issues {
        let position = issue
            .position
            .map_or_else(|| issue.field.into(), |index| format!("Entry {index}"));
        let text = format!("{position} — {}", issue.reason);
        sentence(ui, Tone::Failed, &text);
    }
    let eligible = model.can_write()
        && model.intake_verified()
        && editor.reconciled
        && model.paste.metrics.as_ref().is_some_and(|m| {
            m.entries > 0
                && m.entries <= model.batch_limit.unwrap_or(MAX_BATCH_SIZE)
                && m.characters <= MAX_PASTE_CHARS
                && m.json_bytes <= MAX_BODY_BYTES
        });
    if editor.batch_confirm {
        ui.label("Submit this exact list for the selected operator?");
        crate::theme::bar(ui, |ui| {
            let submit = crate::action::primary("Submit batch");
            if ui.add_enabled(eligible, submit).clicked() {
                intents.push(Intent::Edit(Edit::SubmitBatch));
            }
            action(ui, true, "Cancel batch submission", Edit::Dismiss, intents);
        });
    } else {
        action(
            ui,
            eligible,
            "Review batch submission",
            Edit::ReviewBatch,
            intents,
        );
    }
}
