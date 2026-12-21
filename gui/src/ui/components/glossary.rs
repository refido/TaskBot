//! Short explanations of TaskBot terms. The button takes keyboard focus, and the text opens
//! on click or Enter, so nothing depends on hovering.
use eframe::egui::{self, Ui};

#[derive(Clone, Copy)]
pub enum Term {
    Db2,
    Recovery,
    RunStatus,
    ItemState,
}

impl Term {
    fn name(self) -> &'static str {
        match self {
            Self::Db2 => "DB2 preview",
            Self::Recovery => "Recovery",
            Self::RunStatus => "Run status",
            Self::ItemState => "Item state",
        }
    }

    fn lines(self) -> &'static [(&'static str, &'static str)] {
        match self {
            Self::Db2 => &[
                (
                    "DB2 preview",
                    "Shows which customers the database queue would pick and in which order. It only reads. It starts no run.",
                ),
                (
                    "Queue list",
                    "The customers waiting for one operator today, with the reason a customer is held.",
                ),
            ],
            Self::Recovery => &[
                (
                    "Rekap Penjualan",
                    "The shop's own list of sales. It decides whether an unconfirmed sale really happened.",
                ),
                (
                    "Rekap hold",
                    "A customer kept out of new runs until the sale is checked against that list.",
                ),
                (
                    "Recovery event",
                    "A sale that started but was not recorded as finished. Check it in Rekap Penjualan before running the customer again.",
                ),
                (
                    "Interrupted run",
                    "A run whose worker stopped before the end. Check its outcome before starting new work.",
                ),
            ],
            Self::RunStatus => &[
                (
                    "Queued",
                    "Waiting for the worker. Only these runs can be cancelled.",
                ),
                ("Running", "The worker is processing customers now."),
                ("Completed", "Every customer in the run was processed."),
                (
                    "Completed with errors",
                    "The run reached the end, but some customers failed.",
                ),
                (
                    "Needs review",
                    "The worker stopped early, or a sale was not confirmed. Check Rekap Penjualan first.",
                ),
                ("Failed", "The run stopped before the end."),
                (
                    "Cancelled",
                    "The run left the queue before the worker started it.",
                ),
            ],
            Self::ItemState => &[
                ("Pending", "Waiting for a run."),
                ("In run", "Taken by a run that has not finished with it."),
                ("Done", "Processed by a run."),
                ("Skipped", "Left out. The reason column says why."),
                ("Held", "Kept back until an unconfirmed sale is settled."),
            ],
        }
    }
}

pub fn help(ui: &mut Ui, term: Term) {
    let name = format!("Explain {}", term.name());
    let button = ui.add(
        egui::Button::new(egui::RichText::new("?").strong())
            .corner_radius(12)
            .min_size(egui::vec2(24., 24.)),
    );
    button.widget_info(|| egui::WidgetInfo::labeled(egui::WidgetType::Button, true, &name));
    egui::Popup::menu(&button)
        .close_behavior(egui::PopupCloseBehavior::CloseOnClickOutside)
        .show(|ui| {
            ui.set_max_width(340.);
            // The menu layout justifies text, which stretches the spaces in a sentence.
            ui.with_layout(egui::Layout::top_down(egui::Align::LEFT), |ui| {
                for (title, text) in term.lines() {
                    crate::theme::strong(ui, *title);
                    ui.label(*text);
                }
            });
        });
}

#[cfg(test)]
mod tests {
    use super::*;
    use egui_kittest::{Harness, kittest::Queryable};

    #[test]
    fn help_opens_from_the_keyboard() {
        let mut h = Harness::new_ui(|ui| help(ui, Term::Recovery));
        h.get_by_label("Explain Recovery").focus();
        h.run();
        h.key_press(egui::Key::Enter);
        h.run();
        h.get_by_label("Rekap Penjualan");
        h.key_press(egui::Key::Escape);
        h.run();
        assert!(h.query_by_label("Rekap Penjualan").is_none());
    }
}
