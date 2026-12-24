use std::collections::BTreeMap;

use eframe::egui::{self, Ui};
use uuid::Uuid;

use crate::{
    action::{blocked, primary},
    controller::{BrowseIntent as Browse, Intent},
    facts::{self, fact},
    glossary,
    model::{Drafts, MAX_BATCH_SIZE, MAX_BODY_BYTES, MAX_PASTE_CHARS, Model, PasteDraft},
    number_visibility::{self, Tally},
    page::{back, filter, id_button, waiting, waiting_record},
    pagination,
    privacy::Gate,
    read::{self, Data},
    status::{Tone, dot},
    table::{self, Key},
    theme::card,
};

pub(crate) fn show(
    ui: &mut Ui,
    model: &Model,
    picks: &mut BTreeMap<String, Uuid>,
    intents: &mut Vec<Intent>,
) {
    if model.browse.batch.is_some() {
        crate::theme::page_title(ui, "Customer batches", |ui| {
            back(ui, "Back to batches", intents);
        });
        if let Some(Data::Batch(detail)) = &model.read {
            card(ui, |ui| {
                let batch = &detail.batch;
                ui.horizontal_wrapped(|ui| {
                    crate::theme::title(ui, &batch.operator, 16.);
                    ui.label(batch.status);
                    ui.monospace(batch.id.to_string());
                });
                facts::counts(
                    ui,
                    &[
                        ("Entries", batch.total.to_string()),
                        ("Pending", batch.pending.to_string()),
                        ("In run", batch.in_run.to_string()),
                        ("Done", batch.done.to_string()),
                        ("Skipped", batch.skipped.to_string()),
                    ],
                );
                if !batch.reasons.is_empty() {
                    ui.add_space(4.);
                    crate::theme::strong(ui, "Skip reasons");
                    let reasons: Vec<_> = batch
                        .reasons
                        .iter()
                        .map(|(reason, count)| {
                            fact(model.hold_label.apply(reason), count.to_string()).whole(" · ")
                        })
                        .collect();
                    facts::show(ui, &reasons);
                }
                ui.separator();
                ui.horizontal_wrapped(|ui| {
                    if detail.batch.runnable() {
                        let block = model.run_block();
                        if ui
                            .add_enabled(
                                model.can_write() && block.is_none(),
                                primary("Run batch…"),
                            )
                            .clicked()
                        {
                            intents.push(Intent::PrepareBatch(detail.batch.id));
                        }
                        ui.label(
                            block.unwrap_or(
                                "Review the operator and pending items before starting.",
                            ),
                        );
                    } else if detail.batch.status == "Open" {
                        ui.weak("No pending items, so there is nothing to run.");
                    } else {
                        ui.weak(format!("{} batches cannot be run.", detail.batch.status));
                    }
                    if ui.available_width() < 116. {
                        ui.end_row();
                    }
                    ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
                        crate::edit::view::action(
                            ui,
                            model.can_write(),
                            "Delete batch",
                            crate::controller::EditIntent::Open(crate::edit::Form::DeleteBatch(
                                detail.batch.id,
                            )),
                            intents,
                        );
                    });
                });
            });
            card(ui, |ui| {
                crate::theme::title(ui, "Batch items", 16.);
                item_filters(ui, model, intents);
                let items = crate::read::page(&detail.items);
                if items.is_empty() {
                    if matches!(detail.batch.status, "Finished" | "Expired") {
                        ui.label(format!(
                            "{} batch retains counts. Item rows have been removed.",
                            detail.batch.status
                        ));
                    } else {
                        ui.weak("No items match this page");
                    }
                }
                let numbers = detail.numbers.as_ref();
                let gate = model
                    .privacy
                    .gate(numbers.map(|read| read.settings_version), !model.stale);
                // This page has no reveal of its own, so it says nothing while the mode is on.
                if gate == Gate::Manual || items.is_empty() {
                    ui.skip_ahead_auto_ids(1);
                } else {
                    let rows = numbers.map_or(&[][..], |read| &read.values);
                    let rows = rows.iter().take(items.len());
                    let tally = Tally::of(rows.map(|row| row.as_ref().map_or("", |n| n.as_str())));
                    let page = number_visibility::Page {
                        masked: false,
                        tally,
                    };
                    crate::privacy::view::line(ui, gate, page);
                }
                let full = numbers.filter(|_| gate == Gate::Shown);
                table::show(
                    ui,
                    "batch-items",
                    &[
                        table::center("Position", 90.),
                        table::text("Customer number", 164.),
                        table::text("State", 116.),
                        table::text("Reason", 170.),
                    ],
                    items.len(),
                    |ui, index, col| {
                        let item = &items[index];
                        match col {
                            0 => {
                                ui.monospace(item.position.to_string());
                            }
                            1 => {
                                let number = full.and_then(|read| read.values.get(index));
                                ui.monospace(match number {
                                    Some(number) => {
                                        let number = number.as_ref().map_or("", |n| n.as_str());
                                        number_visibility::cell(number, true)
                                    }
                                    None => item.customer.as_deref().unwrap_or("—"),
                                });
                            }
                            2 => {
                                ui.label(item.state);
                            }
                            _ => {
                                ui.label(
                                    item.reason
                                        .map_or("—", |reason| model.hold_label.apply(reason)),
                                );
                            }
                        }
                    },
                );
                pagination::show(ui, model.browse.offset, detail.items.len(), intents);
            });
        } else {
            waiting_record(ui, model);
        }
        return;
    }
    crate::theme::page_title(ui, "Customer batches", |_| {});
    card(ui, |ui| {
        crate::theme::bar(ui, |ui| {
            filter(
                ui,
                "Batch status",
                read::BATCH_STATUSES,
                model.browse.batch_status,
                Browse::BatchStatus,
                intents,
            );
            if ui.button("Paste measurement").clicked() {
                intents.push(Intent::Browse(Browse::PasteSurface));
            }
        });
        crate::theme::hint(
            ui,
            "Select a batch ID for details. Run batch opens a review before submission. Tick one batch per operator to run several operators together.",
        );
    });
    blocked(ui, model.run_block());
    if let Some(Data::Batches(rows)) = &model.read {
        let loaded = rows.len();
        let rows = crate::read::page(rows);
        // A ticked batch that this page shows as finished or empty can no longer run.
        picks.retain(|_, id| {
            rows.iter()
                .find(|row| row.id == *id)
                .is_none_or(read::Batch::runnable)
        });
        picked(ui, model, picks, intents);
        card(ui, |ui| {
            if rows.is_empty() {
                ui.weak("No batches match this page");
            }
            // The row's action must be in view, so the whole ID waits for a wide window.
            // The smallest window has the counts after it: they are on the batch itself too.
            let whole_id = ui.available_width() >= 1070.;
            let order = if ui.available_width() >= 780. {
                [0, 1, 2, 3, 4, 5, 6, 7]
            } else {
                [0, 1, 2, 3, 7, 4, 5, 6]
            };
            let columns = [
                table::text("Batch ID", if whole_id { 310. } else { 96. }),
                table::text("Operator", 104.).sortable(),
                table::text("Status", 78.).sortable(),
                table::number("Pending / total", 142.).sortable(),
                table::number("In run", 72.).sortable(),
                table::number("Done", 66.).sortable(),
                table::number("Skipped", 84.).sortable(),
                table::text("Action", 146.),
            ];
            table::show_sorted(
                ui,
                "batch-list",
                &order.map(|column| columns[column]),
                rows.len(),
                None,
                |index, col| {
                    let row = &rows[index];
                    let count = |value: u64| Key::number(i64::try_from(value).ok());
                    match order[col] {
                        1 => Key::text(Some(&row.operator)),
                        2 => Key::text(Some(row.status)),
                        3 => count(row.pending),
                        4 => count(row.in_run),
                        5 => count(row.done),
                        6 => count(row.skipped),
                        _ => Key::Missing,
                    }
                },
                |ui, index, col| {
                    let row = &rows[index];
                    match order[col] {
                        0 => {
                            if id_button(ui, &row.id.to_string(), whole_id).clicked() {
                                intents.push(Intent::Browse(Browse::Batch(row.id)));
                            }
                        }
                        1 => {
                            ui.monospace(&row.operator);
                        }
                        2 => {
                            ui.label(row.status);
                        }
                        3 => {
                            ui.monospace(format!("{}/{} pending", row.pending, row.total));
                        }
                        4 => {
                            ui.monospace(row.in_run.to_string());
                        }
                        5 => {
                            ui.monospace(row.done.to_string());
                        }
                        6 => {
                            ui.monospace(row.skipped.to_string());
                        }
                        _ if row.runnable() => {
                            pick(ui, row, picks);
                            let block = model.run_block();
                            let ready = model.can_write() && block.is_none();
                            if ui
                                .add_enabled(ready, primary("Run batch…"))
                                .on_disabled_hover_text(block.unwrap_or_default())
                                .clicked()
                            {
                                intents.push(Intent::PrepareBatch(row.id));
                            }
                        }
                        _ => {
                            if ui.button("Details").clicked() {
                                intents.push(Intent::Browse(Browse::Batch(row.id)));
                            }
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

/// Which items of one batch the table shows.
fn item_filters(ui: &mut Ui, model: &Model, intents: &mut Vec<Intent>) {
    crate::theme::bar(ui, |ui| {
        filter(
            ui,
            "Item state",
            read::ITEM_STATES,
            model.browse.item_state,
            Browse::ItemState,
            intents,
        );
        let reasons: Vec<(&'static str, &str)> = read::SKIP_REASONS
            .iter()
            .filter(|(key, _)| model.holds_enabled || *key != "rekap_hold")
            .map(|(key, label)| (*key, model.hold_label.apply(label)))
            .collect();
        filter(
            ui,
            "Skip reason",
            &reasons,
            model.browse.item_reason,
            Browse::ItemReason,
            intents,
        );
        glossary::help(ui, glossary::Term::ItemState);
    });
}

/// The tick box of one row. An operator runs one batch at a time, so a second batch of the
/// same operator stays off until the first is cleared.
fn pick(ui: &mut Ui, row: &read::Batch, picks: &mut BTreeMap<String, Uuid>) {
    let current = picks.get(&row.operator);
    let mut selected = current == Some(&row.id);
    let free = selected || current.is_none();
    let response = ui
        .add_enabled(free, egui::Checkbox::without_text(&mut selected))
        .on_hover_text("Run together with the other ticked batches")
        .on_disabled_hover_text(format!(
            "Another batch of {} is ticked. Clear it first.",
            row.operator
        ));
    response.widget_info(|| {
        egui::WidgetInfo::selected(
            egui::WidgetType::Checkbox,
            free,
            selected,
            format!("Tick batch {} of {}", row.id, row.operator),
        )
    });
    if response.changed() {
        if selected {
            picks.insert(row.operator.clone(), row.id);
        } else {
            picks.remove(&row.operator);
        }
    }
}

/// The ticked batches, also those on another page, and the way to run them together.
fn picked(
    ui: &mut Ui,
    model: &Model,
    picks: &mut BTreeMap<String, Uuid>,
    intents: &mut Vec<Intent>,
) {
    if picks.is_empty() {
        return;
    }
    let mut clear = false;
    card(ui, |ui| {
        crate::theme::strong(ui, format!("Ticked batches ({})", picks.len()));
        let ids: Vec<_> = picks
            .iter()
            .map(|(operator, id)| fact(operator, id.to_string()).code())
            .collect();
        facts::list(ui, &ids);
        ui.horizontal_wrapped(|ui| {
            let ready = model.can_write() && model.run_block().is_none();
            if ui
                .add_enabled(ready, primary("Run ticked batches…"))
                .clicked()
            {
                intents.push(Intent::PrepareBatches);
            }
            clear = ui.button("Clear ticks").clicked();
        });
    });
    if clear {
        picks.clear();
    }
}

pub(crate) fn paste(
    ui: &mut Ui,
    draft: &PasteDraft,
    show_numbers: bool,
    limit: Option<usize>,
    drafts: &mut Drafts,
    intents: &mut Vec<Intent>,
) {
    crate::theme::title(ui, "Batch paste", 20.);
    ui.label("Paste comma-separated customer numbers to check their size.");
    let pasted = ui.input_mut(|input| {
        let index = input
            .events
            .iter()
            .rposition(|event| matches!(event, egui::Event::Paste(_)))?;
        match input.events.remove(index) {
            egui::Event::Paste(text) => Some(text),
            _ => unreachable!(),
        }
    });
    if let Some(text) = pasted {
        drafts.incoming_paste = Some(zeroize::Zeroizing::new(text));
        intents.push(Intent::AcceptPaste);
        ui.ctx().request_repaint();
    }
    ui.horizontal(|ui| {
        if ui.add(primary("Paste")).clicked() {
            ui.ctx()
                .send_viewport_cmd(egui::ViewportCommand::RequestPaste);
        }
        if ui
            .add_enabled(!draft.text.is_empty(), egui::Button::new("Clear"))
            .clicked()
        {
            intents.push(Intent::ClearPaste);
        }
    });
    if !draft.text.is_empty() {
        crate::theme::strong(ui, "Preview");
        if show_numbers {
            ui.monospace(draft.preview());
        } else {
            ui.monospace(draft.masked_preview());
        }
    }
    if let Some(metrics) = &draft.metrics {
        ui.add_space(4.);
        metric(
            ui,
            if limit.is_some() {
                "Entries"
            } else {
                "Entries (default limit)"
            },
            metrics.entries,
            limit.unwrap_or(MAX_BATCH_SIZE),
        );
        metric(ui, "Characters", metrics.characters, MAX_PASTE_CHARS);
        metric(ui, "JSON body bytes", metrics.json_bytes, MAX_BODY_BYTES);
    }
}

pub(crate) fn metric(ui: &mut Ui, label: &str, measured: usize, limit: usize) {
    crate::form::row(ui, label, |ui, _| {
        ui.monospace(format!("{measured} / {limit}"));
        if measured > limit {
            dot(ui, Tone::Failed, "Above limit");
        }
    });
}
