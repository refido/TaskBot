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
    setup::{Facts, Step, checklist},
    theme::card,
};

pub fn show(ui: &mut Ui, facts: Option<&Facts>, failed: bool, intents: &mut Vec<Intent>) {
    egui::ScrollArea::vertical()
        .id_salt("setup")
        .show(ui, |ui| {
            ui.heading("First-run setup");
            ui.label(
                "Work through these steps on the existing screens. The checklist \
             refreshes from the API and never shows a login or a customer number.",
            );
            let Some(facts) = facts else {
                // Same wording as the other read pages when the first read fails.
                ui.label(if failed {
                    "No data available"
                } else {
                    "Reading setup status…"
                });
                return;
            };
            let list = checklist(facts);
            if !list.items.is_empty() {
                ui.add(
                    egui::ProgressBar::new(list.done() as f32 / list.items.len() as f32)
                        .desired_height(8.),
                );
            }
            ui.label(format!(
                "{} of {} steps done.",
                list.done(),
                list.items.len()
            ));
            if list.ready() {
                ui.label("Setup is complete. Start runs from the Runs screen.");
                if ui.button("Open Runs").clicked() {
                    intents.push(Intent::Navigate(Page::Runs));
                }
            } else if let Some(step) = list.next() {
                ui.label(format!("Next: {}", step.title()));
            }
            for (index, item) in list.items.iter().enumerate() {
                card(ui, |ui| {
                    crate::theme::strong(
                        ui,
                        format!(
                            "{}. {} ({})",
                            index + 1,
                            item.step.title(),
                            item.status.label()
                        ),
                    );
                    ui.label(&item.detail);
                    // Done steps keep their button so the owner can review them.
                    if ui.button(action(item.step)).clicked() {
                        intents.push(Intent::Navigate(item.step.page()));
                    }
                });
            }
            ui.separator();
            ui.label(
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
