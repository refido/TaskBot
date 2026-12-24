use eframe::egui::{self, Ui};
use zeroize::Zeroizing;

use crate::{calendar, number_visibility, table, table::Key};
use crate::{
    controller::Intent,
    model::{Drafts, Model, Page, Problem, wib},
    privacy::Gate,
    search::{self, Action, Area, Filter, Preset, Sort},
    status::{Tone, sentence},
    theme::card,
};

pub fn show(ui: &mut Ui, model: &Model, drafts: &mut Drafts, intents: &mut Vec<Intent>) {
    let state = &model.search;
    egui::ScrollArea::vertical()
        .id_salt("customer-search")
        .show(ui, |ui| {
            crate::theme::page_title(ui, "Customer search", |_| {});
            if let Some(problem) = state.problem {
                let words = if problem == Problem::PreviewUnavailable {
                    "Customer search needs the read-only preview login."
                } else {
                    problem.label()
                };
                sentence(ui, Tone::Failed, words);
            }
            if state.stale {
                let words = "Displayed customer data is stale. Load it again to check for updates.";
                sentence(ui, Tone::Warning, words);
            }
            ui.add_enabled_ui(!state.busy, |ui| {
                card(ui, |ui| {
                    crate::theme::bar(ui, |ui| {
                        if ui.button("Today's Lowokwaru queue preview").clicked() {
                            intents.push(Intent::Navigate(Page::QueuePreview));
                        }
                        egui::ComboBox::from_id_salt("search-presets")
                            .selected_text("Saved searches")
                            .show_ui(ui, |ui| {
                                for (name, preset) in [
                                    ("Outside Lowokwaru", Preset::Outside),
                                    ("Both operators in Lowokwaru", Preset::Both),
                                    ("By customer number", Preset::Number),
                                    ("Quota from 1 to 4", Preset::Quota),
                                    ("Status code 409 or 422", Preset::Status),
                                    ("Updated since today", Preset::Recent),
                                ] {
                                    if ui.button(name).clicked() {
                                        intents.push(Intent::Search(Action::Preset(preset)));
                                        ui.close();
                                    }
                                }
                            });
                    });
                    filters(ui, state, drafts, intents);
                });
            });
            if state.busy && state.records.is_none() {
                crate::skeleton::table(ui, "Loading customer search data");
            } else if state.busy {
                ui.weak("Loading customer search data");
            }
            if let Some(page) = &state.records {
                let gate = model
                    .privacy
                    .gate(Some(page.settings_version), !state.stale);
                card(ui, |ui| results(ui, page, state, gate, intents));
            }
            card(ui, |ui| {
                crate::theme::bar(ui, |ui| {
                    crate::theme::title(ui, "Status counts", 16.);
                    action(
                        ui,
                        !state.busy,
                        "Load status counts",
                        Action::Counts,
                        intents,
                    );
                });
                if let Some(counts) = &state.counts {
                    let totals: Vec<_> = counts
                        .totals
                        .iter()
                        .map(|(source, count)| (source.as_str(), count.to_string()))
                        .collect();
                    crate::facts::counts(ui, &totals);
                    // The count belongs in view, so the description gives way first.
                    let status = (ui.available_width() - 444.).clamp(140., 244.);
                    table::show(
                        ui,
                        "search-counts-table",
                        &[
                            table::text("Source table", 108.),
                            table::text("Operator", 110.),
                            table::center("Conflict", 78.),
                            table::center("Code", 62.),
                            table::text("Status", status),
                            table::number("Count", 70.),
                        ],
                        counts.groups.len(),
                        |ui, index, col| {
                            let row = &counts.groups[index];
                            let text = [
                                row.source_table.clone(),
                                row.operator.as_deref().unwrap_or("—").into(),
                                row.conflict
                                    .map_or("—", |value| if value { "Yes" } else { "No" })
                                    .into(),
                                row.status_code
                                    .map_or_else(|| "—".into(), |code| code.to_string()),
                                row.status_description.as_deref().unwrap_or("—").into(),
                                row.count.to_string(),
                            ];
                            ui.label(&text[col]);
                        },
                    );
                }
            });
        });
}

fn filters(ui: &mut Ui, state: &search::State, drafts: &mut Drafts, intents: &mut Vec<Intent>) {
    let draft = &mut drafts.search;
    let mut edited = false;
    crate::theme::hint(
        ui,
        "All filters are optional. Start with an operator or area, or paste specific customer numbers.",
    );
    ui.columns(if ui.available_width() >= 560. { 3 } else { 1 }, |cols| {
        let last = cols.len() - 1;
        let ui = &mut cols[0];
        let operator = ui.label("Search operators");
        let previous = draft.operator.clone();
        egui::ComboBox::from_id_salt("search-operator")
            .selected_text(draft.operator.as_deref().unwrap_or("Both operators"))
            .show_ui(ui, |ui| {
                ui.selectable_value(&mut draft.operator, None, "Both operators");
                for (id, table) in &state.operators {
                    ui.selectable_value(
                        &mut draft.operator,
                        Some(id.clone()),
                        format!("{id} ({table})"),
                    );
                }
            })
            .response
            .labelled_by(operator.id);
        edited |= previous != draft.operator;
        issue(ui, state, "operator_ids");
        if state.operators.is_empty() && state.problem.is_some() {
            action(
                ui,
                true,
                "Reload search operators",
                Action::Operators,
                intents,
            );
        }
        let ui = &mut cols[last.min(1)];
        edited |= choice(ui, "Search area", &mut draft.area, &Area::CHOICES);
        issue(ui, state, "area");
        let ui = &mut cols[last];
        edited |= choice(ui, "Search sort", &mut draft.sort, &Sort::CHOICES);
        issue(ui, state, "sort");
    });
    let mut picked = false;
    crate::theme::bar(ui, |ui| {
        action(
            ui,
            !state.busy,
            if state.counts.is_some() {
                "Refresh status list"
            } else {
                "Load status list"
            },
            Action::Counts,
            intents,
        );
        if let Some(counts) = &state.counts {
            picked = status_picker(ui, counts, draft);
        } else {
            ui.label("See available codes and descriptions from both tables.");
        }
    });
    edited |= picked;
    let chips = draft.active();
    let active = chips
        .iter()
        .filter(|(filter, _)| !matches!(filter, Filter::Operator | Filter::Area | Filter::Numbers))
        .count();
    let invalid = state.issues.keys().any(|key| {
        !matches!(
            *key,
            "form" | "customer_numbers" | "operator_ids" | "area" | "sort"
        )
    });
    ui.separator();
    egui::CollapsingHeader::new(format!(
        "Status, quota and dates · {active} {} set",
        if active == 1 { "filter" } else { "filters" }
    ))
    .id_salt("advanced-search")
    .default_open(ui.ctx().content_rect().height() >= 1200.)
    .open((invalid || picked).then_some(true))
    .show(ui, |ui| {
        edited |= advanced_filters(ui, state, draft);
    });
    // Always drawn, so a first filter does not move the focus of the controls below.
    crate::theme::bar(ui, |ui| {
        ui.weak(if chips.is_empty() {
            "No active filters"
        } else {
            "Active filters"
        });
        for (filter, text) in chips {
            if chip(ui, &text) {
                intents.push(Intent::Search(Action::Remove(filter)));
            }
        }
    });
    ui.separator();
    if edited {
        intents.push(Intent::Search(Action::Edited));
    }
    crate::theme::bar(ui, |ui| {
        let paste = ui.button("Paste customer numbers");
        if paste.clicked() {
            paste.request_focus();
            ui.ctx()
                .send_viewport_cmd(egui::ViewportCommand::RequestPaste);
        }
        if paste.has_focus()
            && let Some(text) = take_paste(ui)
        {
            drafts.search_paste = Some(Zeroizing::new(text));
            intents.push(Intent::Search(Action::Paste));
        }
        let count = draft.numbers.values().count();
        action(
            ui,
            count != 0 || state.issues.contains_key("customer_numbers"),
            "Clear customer numbers",
            Action::ClearNumbers,
            intents,
        );
        ui.label(if count == 0 {
            "Up to 100 numbers, separated by commas or whitespace".into()
        } else {
            let noun = if count == 1 { "number" } else { "numbers" };
            format!("{count} customer {noun} entered (masked)")
        });
    });
    issue(ui, state, "customer_numbers");
    issue(ui, state, "form");
    crate::theme::bar(ui, |ui| {
        if ui.add(crate::action::primary("Search customers")).clicked() {
            intents.push(Intent::Search(Action::Search));
        }
        action(
            ui,
            !draft.active().is_empty() || state.records.is_some(),
            "Reset all filters",
            Action::Reset,
            intents,
        );
    });
}

/// A filter in use. The whole chip removes it, and its spoken name says so.
fn chip(ui: &mut Ui, text: &str) -> bool {
    let response = ui.add(
        egui::Button::new(format!("{text}  ×"))
            .corner_radius(12)
            .min_size(egui::vec2(0., 26.)),
    );
    response.widget_info(|| {
        egui::WidgetInfo::labeled(
            egui::WidgetType::Button,
            true,
            format!("Remove filter {text}"),
        )
    });
    response.clicked()
}

// Counts are grouped by table, operator and conflict too. Each distinct pair
// is one choice, even when one code has multiple descriptions.
fn status_picker(ui: &mut Ui, counts: &search::StatusCounts, draft: &mut search::Draft) -> bool {
    let mut changed = false;
    let caption = ui.label("Status filter");
    egui::ComboBox::from_id_salt("status-picker")
        .selected_text("Find a code or description")
        .width(230.)
        .height(350.)
        .close_behavior(egui::PopupCloseBehavior::CloseOnClickOutside)
        .show_ui(ui, |ui| {
            ui.set_width((ui.ctx().content_rect().width() - 70.).clamp(230., 480.));
            let search_label = ui.label("Search status list");
            let response = ui
                .add(
                    egui::TextEdit::singleline(&mut draft.status_lookup)
                        .hint_text("Search codes or descriptions")
                        .desired_width(f32::INFINITY)
                        .char_limit(200),
                )
                .labelled_by(search_label.id);
            if ui.is_sizing_pass() {
                response.request_focus();
            }
            let needle = draft.status_lookup.trim().to_lowercase();
            let mut groups = std::collections::BTreeMap::new();
            for group in &counts.groups {
                *groups
                    .entry((group.status_code, group.status_description.as_deref()))
                    .or_insert(0u64) += group.count;
            }
            let mut found = false;
            for ((code, desc), count) in groups {
                let number = code.map_or_else(|| "No code".into(), |v| v.to_string());
                let label = match desc {
                    None => "No description",
                    Some("") => "Blank status",
                    Some(v) => v,
                };
                let title = format!("{number} · {label}");
                if !title.to_lowercase().contains(&needle) {
                    continue;
                }
                found = true;
                ui.separator();
                ui.label(format!("{title}  ({count})"));
                ui.horizontal_wrapped(|ui| {
                    if let Some(description) =
                        desc.filter(|v| !v.contains(['\n', '\r', '\0']) && v.chars().count() <= 200)
                    {
                        for (text, input, blank) in [
                            (
                                "Include description",
                                &mut draft.statuses,
                                &mut draft.blank_status,
                            ),
                            (
                                "Exclude description",
                                &mut draft.exclude_statuses,
                                &mut draft.exclude_blank,
                            ),
                        ] {
                            let selected = if description.is_empty() {
                                *blank
                            } else {
                                input.lines().any(|line| line == description)
                            };
                            if crate::theme::option(ui, selected, text).clicked() {
                                if description.is_empty() {
                                    *blank = !*blank;
                                } else {
                                    let mut lines: Vec<_> =
                                        input.lines().filter(|line| *line != description).collect();
                                    if !selected {
                                        lines.push(description);
                                    }
                                    *input = lines.join("\n");
                                }
                                changed = true;
                            }
                        }
                    }
                    if let Some(value) = code.and_then(|c| i32::try_from(c).ok()) {
                        let mut codes: Vec<_> = draft
                            .status_codes
                            .split(|ch: char| ch == ',' || ch.is_ascii_whitespace())
                            .filter(|v| !v.is_empty())
                            .collect();
                        let selected = codes.iter().any(|v| v.parse() == Ok(value));
                        if crate::theme::option(ui, selected, "Filter by code").clicked() {
                            codes.retain(|v| v.parse() != Ok(value));
                            if !selected {
                                codes.push(&number);
                            }
                            draft.status_codes = codes.join(", ");
                            changed = true;
                        }
                    }
                    if changed {
                        draft.status_lookup.clear();
                        ui.close();
                    }
                });
                if changed {
                    break;
                }
            }
            if !found {
                ui.label("No matching statuses in either table.");
            }
        })
        .response
        .labelled_by(caption.id);
    changed
}

fn advanced_filters(ui: &mut Ui, state: &search::State, draft: &mut search::Draft) -> bool {
    let mut edited = false;
    crate::theme::hint(
        ui,
        "Choose a filter or type one exact description per line. Codes and descriptions must both match when set.",
    );

    ui.columns(if ui.available_width() < 680. { 1 } else { 2 }, |columns| {
        let last = columns.len() - 1;
        for (index, (label, key, input, blank)) in [
            (
                "Include statuses",
                "statuses",
                &mut draft.statuses,
                &mut draft.blank_status,
            ),
            (
                "Exclude statuses",
                "exclude_statuses",
                &mut draft.exclude_statuses,
                &mut draft.exclude_blank,
            ),
        ]
        .into_iter()
        .enumerate()
        {
            let ui = &mut columns[index.min(last)];
            let caption = ui.label(label);
            edited |= ui
                .add(
                    egui::TextEdit::multiline(input)
                        .desired_rows(2)
                        .desired_width(f32::INFINITY)
                        .char_limit(20_100)
                        .hint_text(if index == 0 {
                            "Transaction successful"
                        } else {
                            "Transaction skipped"
                        }),
                )
                .labelled_by(caption.id)
                .changed();
            edited |= ui
                .checkbox(
                    blank,
                    if index == 0 {
                        "Include blank status"
                    } else {
                        "Exclude blank status"
                    },
                )
                .changed();
            issue(ui, state, key);
        }
    });
    edited |= field(
        ui,
        state,
        "Status codes",
        "status_codes",
        &mut draft.status_codes,
        1300,
    );
    ui.columns(if ui.available_width() < 680. { 1 } else { 2 }, |columns| {
        let last = columns.len() - 1;
        edited |= field(
            &mut columns[0],
            state,
            "Minimum quota",
            "quota_min",
            &mut draft.quota_min,
            12,
        );
        edited |= field(
            &mut columns[last],
            state,
            "Maximum quota",
            "quota_max",
            &mut draft.quota_max,
            12,
        );
        edited |= field(
            &mut columns[0],
            state,
            "Minimum max quota",
            "max_quota_min",
            &mut draft.max_quota_min,
            12,
        );
        edited |= field(
            &mut columns[last],
            state,
            "Maximum max quota",
            "max_quota_max",
            &mut draft.max_quota_max,
            12,
        );
        let (from, to) = draft.updated_range();
        let (no_earlier, no_later) = (
            calendar::Range {
                from,
                ..calendar::Range::ANY
            },
            calendar::Range {
                to,
                ..calendar::Range::ANY
            },
        );
        edited |= date(
            &mut columns[0],
            state,
            "Updated from (WIB)",
            "updated_from",
            &mut draft.updated_from,
            &no_later,
        );
        edited |= date(
            &mut columns[last],
            state,
            "Updated to (WIB)",
            "updated_to",
            &mut draft.updated_to,
            &no_earlier,
        );
    });
    if let (Some(from), Some(to)) = draft.updated_range()
        && from > to
    {
        sentence(
            ui,
            Tone::Failed,
            "Updated from is later than Updated to. No customer can match.",
        );
    }
    edited
}

fn take_paste(ui: &Ui) -> Option<String> {
    ui.input_mut(|input| {
        let index = input
            .events
            .iter()
            .rposition(|event| matches!(event, egui::Event::Paste(_)))?;
        let egui::Event::Paste(text) = input.events.remove(index) else {
            unreachable!()
        };
        Some(text)
    })
}

fn action(ui: &mut Ui, enabled: bool, label: &str, action: Action, intents: &mut Vec<Intent>) {
    if ui.add_enabled(enabled, egui::Button::new(label)).clicked() {
        intents.push(Intent::Search(action));
    }
}

fn issue(ui: &mut Ui, state: &search::State, field: &str) {
    if let Some(error) = state.issues.get(field) {
        sentence(ui, Tone::Failed, *error);
    }
}

fn field(
    ui: &mut Ui,
    state: &search::State,
    label: &'static str,
    key: &'static str,
    text: &mut String,
    max: usize,
) -> bool {
    let label = ui.label(label);
    let changed = ui
        .add(
            egui::TextEdit::singleline(text)
                .char_limit(max)
                .desired_width(ui.available_width().min(340.))
                .hint_text(match key {
                    "status_codes" => "409, 422",
                    "quota_min" | "max_quota_min" => "1",
                    _ => "4",
                }),
        )
        .labelled_by(label.id)
        .changed();
    issue(ui, state, key);
    changed
}

fn date(
    ui: &mut Ui,
    state: &search::State,
    label: &'static str,
    key: &'static str,
    text: &mut String,
    range: &calendar::Range,
) -> bool {
    let caption = ui.label(label);
    let mut changed = false;
    ui.horizontal(|ui| {
        changed = ui
            .add(
                egui::TextEdit::singleline(text)
                    .char_limit(10)
                    .desired_width(110.)
                    .hint_text("YYYY-MM-DD"),
            )
            .labelled_by(caption.id)
            .changed();
        let today = wib(chrono::Utc::now()).date_naive();
        if let Some(day) = calendar::pick(ui, label, text, today, range) {
            *text = day.to_string();
            changed = true;
        }
    });
    issue(ui, state, key);
    changed
}

fn choice<T: Copy + PartialEq>(
    ui: &mut Ui,
    label: &'static str,
    value: &mut T,
    choices: &[(T, &'static str)],
) -> bool {
    let previous = *value;
    let label = ui.label(label);
    let selected = choices
        .iter()
        .find_map(|(item, label)| (*item == previous).then_some(*label))
        .unwrap_or_default();
    egui::ComboBox::from_id_salt(label.id)
        .selected_text(selected)
        .show_ui(ui, |ui| {
            for (item, title) in choices {
                ui.selectable_value(value, *item, *title);
            }
        })
        .response
        .labelled_by(label.id);
    previous != *value
}

fn results(
    ui: &mut Ui,
    page: &search::Records,
    state: &search::State,
    gate: Gate,
    intents: &mut Vec<Intent>,
) {
    crate::theme::title(ui, "Search results", 16.);
    let end = page.offset.saturating_add(page.rows.len());
    if page.rows.is_empty() {
        ui.label(format!("No rows on this page. {} matches.", page.total));
    } else {
        ui.label(format!("{}–{end} of {}", page.offset + 1, page.total));
    }
    let visible = gate.reveals(state.reveal && !state.stale && !state.busy);
    // Stale rows lost their numbers on purpose, so counting them would blame the API.
    if gate != Gate::Manual || !state.stale {
        let rows = page.rows.iter().map(|row| row.customer.nik.as_str());
        let numbers = number_visibility::Page {
            masked: page.masked,
            tally: number_visibility::Tally::of(rows),
        };
        crate::privacy::view::line(ui, gate, numbers);
    }
    if page.allows_reveal && gate == Gate::Manual {
        let mut reveal = state.reveal && !state.stale && !state.busy;
        if ui
            .add_enabled(
                !state.stale && !state.busy,
                egui::Checkbox::new(&mut reveal, "Reveal search customer numbers"),
            )
            .changed()
        {
            intents.push(Intent::Search(Action::Reveal(reveal)));
        }
    }
    table::show_sorted(
        ui,
        "search-results-table",
        &[
            table::text("Source table", 110.).sortable(),
            table::text("Customer number", 148.),
            table::text("Name", 134.).sortable(),
            table::text("Updated (WIB)", 132.).sortable(),
            table::center("Code", 76.).sortable(),
            table::text("Status", 136.).sortable(),
            table::number("Quota", 64.).sortable(),
        ],
        page.rows.len(),
        None,
        |index, col| {
            let row = &page.rows[index];
            let customer = &row.customer;
            match col {
                0 => Key::text(Some(&row.source_table)),
                2 => Key::text(customer.name.as_ref().map(|name| name.as_str())),
                3 => Key::time(customer.updated_at),
                4 => Key::number(customer.status_code),
                5 => Key::text(customer.status_description.as_deref()),
                6 => Key::number(customer.quota),
                _ => Key::Missing,
            }
        },
        |ui, index, col| {
            let row = &page.rows[index];
            let customer = &row.customer;
            match col {
                0 => {
                    ui.label(&row.source_table);
                }
                1 => {
                    ui.monospace(customer.nik_label(visible));
                }
                2 => {
                    ui.label(customer.name.as_ref().map_or("—", |n| n.as_str()));
                }
                3 => {
                    ui.label(customer.updated_at.map_or_else(
                        || "—".into(),
                        |at| wib(at).format("%Y-%m-%d %H:%M").to_string(),
                    ));
                }
                4 => {
                    ui.label(
                        customer
                            .status_code
                            .map_or_else(|| "—".into(), |v| v.to_string()),
                    );
                }
                5 => {
                    ui.label(customer.status_description.as_deref().unwrap_or("—"));
                }
                _ => {
                    ui.label(customer.quota.map_or_else(|| "—".into(), |v| v.to_string()));
                }
            }
        },
    );
    crate::theme::bar(ui, |ui| {
        action(
            ui,
            !state.busy && page.offset > 0,
            "Previous search page",
            Action::Page(false),
            intents,
        );
        action(
            ui,
            !state.busy && end < page.total && !page.rows.is_empty(),
            "Next search page",
            Action::Page(true),
            intents,
        );
        action(
            ui,
            !state.busy,
            "Refresh search results",
            Action::Refresh,
            intents,
        );
    });
}
