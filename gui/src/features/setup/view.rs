//! First-run setup page: a checklist whose steps open the existing screens.
//!
//! `failed` is `model.problem.is_some()`: the last read failed.
//!
//! The page only navigates. Every change happens on the existing Settings,
//! Operators and Batches screens with their own review and confirmation.
use eframe::egui::{self, Ui};

use crate::{
    controller::Intent,
    model::Page,
    setup::{Facts, Status, Step, checklist},
    status::{Tone, dot},
    theme::card,
};

pub fn show(ui: &mut Ui, facts: Option<&Facts>, failed: bool, intents: &mut Vec<Intent>) {
    egui::ScrollArea::vertical()
        .id_salt("setup")
        .show(ui, |ui| {
            crate::theme::page_title(ui, "First-run setup", |_| {});
            crate::theme::hint(
                ui,
                "Work through these steps on the existing screens. The checklist \
             refreshes from the API and never shows a login or a customer number.",
            );
            let Some(facts) = facts else {
                // Same wording as the other read pages when the first read fails.
                if failed {
                    card(ui, |ui| {
                        ui.label("No data available");
                    });
                } else {
                    crate::skeleton::card(ui, "Reading setup status…");
                }
                return;
            };
            let list = checklist(facts);
            card(ui, |ui| {
                crate::theme::strong(
                    ui,
                    format!("{} of {} steps done.", list.done(), list.items.len()),
                );
                if !list.items.is_empty() {
                    let done = list.done() as f32 / list.items.len() as f32;
                    crate::theme::meter(ui, done);
                }
                if list.ready() {
                    ui.label("Setup is complete. Start runs from the Runs screen.");
                    if ui.button("Open Runs").clicked() {
                        intents.push(Intent::Navigate(Page::Runs));
                    }
                } else if let Some(step) = list.next() {
                    ui.label(format!("Next: {}", step.title()));
                }
            });
            for (index, item) in list.items.iter().enumerate() {
                card(ui, |ui| {
                    let tone = match item.status {
                        Status::Done => Tone::Good,
                        Status::Todo => Tone::Warning,
                        Status::Optional => Tone::Neutral,
                    };
                    let title = format!(
                        "{}. {} ({})",
                        index + 1,
                        item.step.title(),
                        item.status.label()
                    );
                    dot(ui, tone, crate::theme::strong_text(ui, title));
                    crate::theme::prose(ui, &item.detail);
                    // Done steps keep their button so the owner can review them.
                    if ui.button(action(item.step)).clicked() {
                        intents.push(Intent::Navigate(item.step.page()));
                    }
                });
            }
            crate::theme::hint(
                ui,
                "To copy an existing .env instead, the owner runs \
             scripts/import_env_settings.py in a terminal. That import stays CLI-only.",
            );
        });
}

fn action(step: Step) -> &'static str {
    match step {
        Step::Settings => "Open Settings",
        Step::Operators => "Open Operators",
        Step::Credentials => "Set operator logins",
        Step::Batches => "Open Batches",
    }
}
