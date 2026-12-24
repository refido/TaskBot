use eframe::egui::{self, Ui};

use crate::{
    controller::Intent,
    model::Model,
    read_transport::docs::{DocsAvailability, DocsPage, docs_url},
    theme::card,
};

pub(crate) fn show(ui: &mut Ui, model: &Model, intents: &mut Vec<Intent>) {
    crate::theme::page_title(ui, "TaskBot help", |_| {});
    ui.columns(if ui.available_width() >= 920. { 2 } else { 1 }, |cols| {
        let last = cols.len() - 1;
        card(&mut cols[0], |ui| {
            crate::theme::title(ui, "Local guides", 16.);
            ui.weak("Open a guide from the TaskBot checkout.");
            for (label, path) in [
                ("GUI user guide", "guides/gui-user-guide.md"),
                ("Operator API guide", "guides/operator-api-guide.md"),
                ("Desktop GUI plan", "plans/2026-11-29-plan-gui.md"),
            ] {
                if document(ui, label, true, &format!("docs/{path}")) {
                    intents.push(Intent::OpenDoc(path));
                }
            }
        });
        if api_docs(&mut cols[last], &model.origin, model.api_docs) {
            intents.push(Intent::CheckApiDocs);
        }
    });
}

/// One row of a list of documents: the buttons in one column, where each one is beside it.
fn document(ui: &mut Ui, label: &str, enabled: bool, place: &str) -> bool {
    ui.horizontal(|ui| {
        let button = egui::Button::new(label).min_size(egui::vec2(140., 27.));
        let clicked = ui.add_enabled(enabled, button).clicked();
        let place = egui::RichText::new(place).monospace().weak();
        ui.add(egui::Label::new(place).truncate());
        clicked
    })
    .inner
}

/// Help card for the running backend's API docs (P2, G03). Opens only
/// `<origin>/v1/docs` or `<origin>/v1/openapi.json` in the system browser and never adds the
/// token or a query. Returns true when the owner asks to check availability again.
pub(crate) fn api_docs(ui: &mut Ui, origin: &str, docs: DocsAvailability) -> bool {
    let mut recheck = false;
    card(ui, |ui| {
        crate::theme::title(ui, "Backend API", 16.);
        ui.weak("Open the interactive reference or schema in your browser.");
        let urls = [
            ("API documentation", docs_url(origin, DocsPage::Swagger)),
            ("API schema", docs_url(origin, DocsPage::Schema)),
        ];
        let ready = docs.enabled() && urls.iter().all(|(_, url)| url.is_some());
        for (label, url) in urls {
            if document(ui, label, ready, url.as_deref().unwrap_or("—"))
                && let Some(url) = &url
            {
                ui.ctx().open_url(egui::OpenUrl::new_tab(url));
            }
        }
        let notice = if docs_url(origin, DocsPage::Swagger).is_some() {
            match docs {
                DocsAvailability::Checking => Some("Checking whether the backend serves API docs…"),
                DocsAvailability::Available => None,
                DocsAvailability::Disabled => Some(
                    "API docs were not found. TASKBOT_API_DOCS=0 on the backend is one possible cause.",
                ),
                DocsAvailability::Unavailable => {
                    Some("Backend unavailable. Start the backend, then check again.")
                }
            }
        } else {
            Some("Set a loopback backend origin to use the API docs.")
        };
        if let Some(notice) = notice {
            ui.weak(notice);
        }
        if !matches!(docs, DocsAvailability::Checking)
            && ui.horizontal(|ui| ui.button("Check again").clicked()).inner
        {
            recheck = true;
        }
    });
    recheck
}
