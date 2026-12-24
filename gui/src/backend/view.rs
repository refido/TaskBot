use std::{fs, path::PathBuf, time::Duration};

use eframe::egui;

use crate::{
    backend::{self, Activity, Backend, Purpose, Status},
    client::Origin,
    controller::Controller,
    status::{Tone, sentence},
};

pub struct Panel {
    backend: Backend,
    session: crate::backend::session::Session,
    local: Option<PathBuf>,
    folder: String,
    error: Option<&'static str>,
    force_confirmation: bool,
    close_pending: bool,
    close_allowed: bool,
    close_after_stop: bool,
}

impl Panel {
    pub fn new(ctx: &egui::Context) -> Self {
        let local = backend::local_folder();
        let folder = local
            .as_ref()
            .and_then(|local| fs::read_to_string(local.join("backend-folder")).ok())
            .filter(|folder| !folder.is_empty())
            .or_else(|| {
                std::env::current_exe()
                    .ok()
                    .and_then(|exe| backend::default_folder(&exe))
                    .map(|path| path.to_string_lossy().into_owned())
            })
            .unwrap_or_default();
        let context = ctx.clone();
        Self {
            session: Default::default(),
            backend: Backend::new(move || context.request_repaint()),
            local,
            folder,
            error: None,
            force_confirmation: false,
            close_pending: false,
            close_allowed: false,
            close_after_stop: false,
        }
    }

    /// The API runs under a launcher of this Windows user, so its files are on this PC.
    pub fn local(&self) -> bool {
        self.backend.owned || self.session.local()
    }

    pub fn render(
        &mut self,
        ctx: &egui::Context,
        origin: Option<&Origin>,
        controller: &Controller,
    ) {
        self.backend.refresh();
        if !matches!(self.backend.status, Status::Stopping(_)) {
            self.force_confirmation = false;
        }
        let discover = !self.backend.owned && origin.is_some();
        if let Some(origin) = origin.filter(|_| discover) {
            self.session.poll(
                ctx,
                origin,
                controller.backend_auth(),
                controller.session(),
                self.local.as_ref().map(|p| p.join("backend-logs")),
            );
        } else {
            self.session = Default::default();
        }
        let status = if discover {
            self.session
                .label()
                .or_else(|| matches!(self.backend.status, Status::External).then_some("Stopped"))
        } else {
            None
        };
        if self.close_after_stop && needs_attention(&self.backend.status) {
            self.close_after_stop = false;
        }
        if self.close_after_stop && !self.backend.owned {
            self.close(ctx);
        }
        if ctx.input(|input| input.viewport().close_requested())
            && self.backend.owned
            && !self.close_allowed
        {
            ctx.send_viewport_cmd(egui::ViewportCommand::CancelClose);
            self.close_pending = true;
        }
        if self.close_pending && !self.backend.checking && self.backend.decision.is_none() {
            self.close_pending = false;
            if self.backend.owned {
                self.backend
                    .check(Purpose::Close, controller.backend_auth());
            } else {
                self.close(ctx);
            }
        }
        let visuals = &ctx.style().visuals;
        egui::TopBottomPanel::bottom("backend_panel")
            .frame(
                egui::Frame::new()
                    .fill(visuals.window_fill)
                    .stroke(egui::Stroke::new(
                        1.0_f32,
                        crate::theme::border(visuals.dark_mode),
                    ))
                    .inner_margin(egui::Margin::symmetric(16, 7)),
            )
            .show(ctx, |ui| {
                ui.spacing_mut().item_spacing = egui::vec2(12., 8.);
                egui::CollapsingHeader::new(
                    egui::RichText::new(format!(
                        "Backend · {}",
                        status.unwrap_or_else(|| label(&self.backend.status))
                    ))
                    .font(egui::FontId::new(
                        14.,
                        egui::TextStyle::Heading.resolve(ui.style()).family,
                    ))
                    .color(ui.visuals().text_color()),
                )
                .id_salt("backend_controls")
                .default_open(!controller.model.unlocked)
                .show(ui, |ui| {
                    if discover {
                        self.session.controls(ui);
                    }
                    crate::theme::bar(ui, |ui| {
                        let label = ui.label("TaskBot folder");
                        ui.add_enabled(
                            !self.backend.owned,
                            egui::TextEdit::singleline(&mut self.folder)
                                .hint_text("Paste the folder path")
                                .desired_width((ui.available_width() - 275.).clamp(190., 650.)),
                        )
                        .labelled_by(label.id);
                        if let Some(origin) = origin
                            && ui
                                .add_enabled(
                                    !self.backend.owned
                                        && !self.session.busy()
                                        && !self.folder.trim().is_empty(),
                                    egui::Button::new("Start backend"),
                                )
                                .clicked()
                        {
                            self.start(origin.clone());
                        }
                        if self.backend.owned
                            && ui
                                .add_enabled(
                                    !self.backend.checking
                                        && !matches!(self.backend.status, Status::Stopping(_)),
                                    egui::Button::new("Stop backend"),
                                )
                                .clicked()
                        {
                            self.close_after_stop = false;
                            self.backend.check(Purpose::Stop, controller.backend_auth());
                        }
                    });
                    if let Some(error) = self.error {
                        sentence(ui, Tone::Failed, error);
                    }
                    match self.backend.status {
                        Status::Failed(message) => {
                            sentence(ui, Tone::Failed, message);
                        }
                        Status::StartupTimedOut => {
                            sentence(
                                ui,
                                Tone::Failed,
                                "Health did not respond before the startup timeout. Check the log.",
                            );
                        }
                        Status::Stopping(requested) => {
                            let left = backend::STOP_TIMEOUT.saturating_sub(requested.elapsed());
                            if let Some(dir) = &self.backend.log_dir
                                && (dir.join("job-ready").exists()
                                    || dir.join("job-unavailable").exists())
                            {
                                if left.is_zero() {
                                    crate::backend::session::force_controls(
                                        ui,
                                        dir,
                                        &mut self.force_confirmation,
                                    );
                                } else {
                                    ui.label(format!(
                                        "Finishing the current customer… {} s before escalation",
                                        left.as_secs() + 1
                                    ));
                                }
                            } else {
                                ui.label(format!(
                                    "Finishing the current customer… {} s until forced stop",
                                    left.as_secs()
                                        .saturating_add(u64::from(left.subsec_nanos() != 0))
                                ));
                            }
                            ctx.request_repaint_after(Duration::from_secs(1));
                        }
                        Status::Exited(code, forced) => {
                            ui.label(exit_text(code, forced));
                        }
                        Status::Unverified(code, forced) => {
                            ui.label(exit_text(code, forced));
                            sentence(
                                ui,
                                Tone::Warning,
                                "The launcher ended without confirming that every backend process stopped. Check the backend log, Needs review and Rekap Penjualan before starting again.",
                            );
                        }
                        _ => {}
                    }
                    if let Some(dir) = &self.backend.log_dir {
                        egui::CollapsingHeader::new("Backend log")
                            .default_open(matches!(
                                self.backend.status,
                                Status::StartupTimedOut
                                    | Status::Exited(..)
                                    | Status::Unverified(..)
                                    | Status::Failed(_)
                            ))
                            .show(ui, |ui| {
                                let tail = backend::tail(dir);
                                if tail.is_empty() {
                                    ui.weak("Waiting for backend output");
                                }
                                egui::Frame::new()
                                    .fill(ui.visuals().panel_fill)
                                    .inner_margin(10)
                                    .corner_radius(5)
                                    .show(ui, |ui| {
                                        ui.set_min_width(ui.available_width());
                                        log_view(
                                            ui,
                                            &tail,
                                            (ctx.content_rect().height() * 0.16).clamp(65., 155.),
                                        );
                                    });
                                if self.backend.owned {
                                    ctx.request_repaint_after(Duration::from_secs(2));
                                }
                            });
                    }
                });
            });
        if let Some((purpose, activity)) = self.backend.decision {
            self.confirm(ctx, controller, purpose, activity);
        }
    }

    fn start(&mut self, origin: Origin) {
        let folder = PathBuf::from(self.folder.trim().trim_matches('"'));
        if !folder.is_absolute() || !folder.join("taskbot_serve.py").is_file() {
            self.error = Some("Choose an absolute folder path containing taskbot_serve.py.");
            return;
        }
        let Some(local) = &self.local else {
            self.error = Some("LOCALAPPDATA is needed to store backend preferences and logs.");
            return;
        };
        self.error = fs::create_dir_all(local)
            .and_then(|()| {
                fs::write(
                    local.join("backend-folder"),
                    folder.to_string_lossy().as_bytes(),
                )
            })
            .err()
            .map(|_| "Could not save the backend folder preference.");
        self.backend
            .start(folder, origin, local.join("backend-logs"));
    }

    fn confirm(
        &mut self,
        ctx: &egui::Context,
        controller: &Controller,
        purpose: Purpose,
        activity: Activity,
    ) {
        let modal = crate::theme::modal(&ctx.style(), "backend_shutdown").show(ctx, |ui| {
            ui.set_max_width(480.);
            let title = if purpose == Purpose::Close { "Close TaskBot GUI?" } else { "Stop the backend?" };
            crate::theme::title(ui, title, 20.);
            match (purpose, activity) {
                (Purpose::Close, Activity::Idle) => { ui.label("No queued or running runs were found. Choose whether to stop the backend."); }
                (Purpose::Close, _) => { ui.label("The backend will keep running because runs are active or the GUI could not verify their status."); }
                (Purpose::Stop, Activity::Unknown) => {
                    ui.label("Run status could not be verified. Stopping may interrupt a live sale.");
                    ui.label("Interrupted runs need review. Check Rekap Penjualan before restarting that work.");
                }
                (Purpose::Stop, Activity::Queued) => {
                    ui.label("Queued runs will wait for the next backend start. A run that has just begun will finish its current customer first.");
                }
                (Purpose::Stop, _) => {
                    ui.label("The worker will finish its current customer before stopping. If it gets stuck and the backend is forced to stop, check Needs review and Rekap Penjualan before retrying.");
                }
            }
            crate::theme::bar(ui, |ui| {
                if purpose == Purpose::Close {
                    if ui.button("Close GUI, keep backend running").clicked() {
                        self.close(ctx);
                    }
                    if activity == Activity::Idle && ui.button("Stop backend and close").clicked() {
                        self.close_after_stop = true;
                        self.backend.stop(Purpose::Close, controller.backend_auth(), false);
                    }
                } else if ui.button("Confirm backend stop").clicked() {
                    self.backend.stop(Purpose::Stop, controller.backend_auth(), true);
                }
                if ui.button("Go back").clicked() {
                    self.backend.decision = None;
                    self.close_after_stop = false;
                }
            });
        });
        if modal.should_close() {
            self.backend.decision = None;
            self.close_after_stop = false;
        }
        if self.close_after_stop && needs_attention(&self.backend.status) {
            self.close_after_stop = false;
        }
    }

    fn close(&mut self, ctx: &egui::Context) {
        self.backend.decision = None;
        self.close_allowed = true;
        ctx.send_viewport_cmd(egui::ViewportCommand::Close);
    }
}

/// A stop that failed or could not be verified keeps the window open, so that the
/// owner sees it instead of the GUI closing as asked.
fn needs_attention(status: &Status) -> bool {
    matches!(status, Status::Failed(_) | Status::Unverified(..))
}

fn exit_text(code: Option<i32>, forced: bool) -> String {
    format!(
        "Exit code · {}{}",
        code.map_or_else(|| "unavailable".into(), |value| value.to_string()),
        if forced { " · Forced stop" } else { "" }
    )
}

fn label(status: &Status) -> &'static str {
    match status {
        Status::Stopped => "Stopped",
        Status::Starting => "Starting",
        Status::Running(true) => "Running · API and database reachable",
        Status::Running(false) => "Running · Health unavailable",
        Status::External => "Already running (started outside the GUI)",
        Status::StartupTimedOut => "Startup timed out",
        Status::Stopping(_) => "Finishing the current customer…",
        Status::Exited(..) => "Exited",
        Status::Unverified(..) => "Exited · shutdown not verified",
        Status::Failed(_) => "Launcher error",
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use egui_kittest::{Harness, kittest::Queryable};

    #[test]
    fn stop_button_requests_running_confirmation_before_signaling_backend() {
        use crate::controller::{Clock, Intent};
        let (backend, fixture) = backend::tests::monitor_fixture(Activity::Running);
        let ctx = egui::Context::default();
        let mut panel = Panel::new(&ctx);
        panel.backend = backend;
        let mut controller = Controller::default();
        controller.set_origin(fixture.origin.clone());
        controller.drafts.token.push_str(crate::synthetic::TOKEN);
        controller.dispatch(
            Intent::Unlock,
            &Clock {
                elapsed: Duration::ZERO,
                utc: chrono::Utc::now(),
            },
        );
        let mut harness = Harness::builder()
            .with_size(egui::vec2(900.0, 600.0))
            .build_state(
                move |ctx, panel: &mut Panel| panel.render(ctx, None, &controller),
                panel,
            );
        harness
            .get_by_label("Backend · Running · API and database reachable")
            .click();
        harness.run();
        harness.get_by_label("Stop backend").click();
        let deadline = std::time::Instant::now() + Duration::from_secs(5);
        while harness.state_mut().backend.decision.is_none() {
            harness.run();
            assert!(!fixture.control.join("stop").exists());
            assert!(
                std::time::Instant::now() < deadline,
                "stop confirmation did not appear"
            );
            std::thread::sleep(Duration::from_millis(15));
        }
        harness.get_by_label("Confirm backend stop").click();
        harness.run();
        let deadline = std::time::Instant::now() + Duration::from_secs(5);
        while !fixture.control.join("stop").exists() {
            assert!(
                std::time::Instant::now() < deadline,
                "confirmed stop was not signaled"
            );
            std::thread::sleep(Duration::from_millis(15));
        }
    }

    #[test]
    fn unverified_stop_keeps_the_window_open_and_says_so() {
        for (status, closes, header) in [
            (Status::Exited(Some(0), false), true, "Backend · Exited"),
            (
                Status::Unverified(Some(1), true),
                false,
                "Backend · Exited · shutdown not verified",
            ),
        ] {
            let ctx = egui::Context::default();
            let mut panel = Panel::new(&ctx);
            panel.backend.status = status.clone();
            panel.close_after_stop = true;
            let mut harness = Harness::builder()
                .with_size(egui::vec2(900.0, 600.0))
                .build_state(
                    |ctx, panel: &mut Panel| panel.render(ctx, None, &Controller::default()),
                    panel,
                );
            // A window that closes keeps asking for frames, so run a fixed number.
            harness.run_steps(2);
            assert_eq!(harness.state_mut().close_allowed, closes, "{status:?}");
            harness.get_by_label(header);
            if !closes {
                assert!(!harness.state_mut().close_after_stop);
                harness.get_by_label("Exit code · 1 · Forced stop");
            }
        }
    }

    #[test]
    fn live_stop_has_a_second_confirmation_and_active_close_leaves_backend_running() {
        for (purpose, activity) in [
            (Purpose::Stop, Activity::Running),
            (Purpose::Close, Activity::Running),
            (Purpose::Close, Activity::Idle),
            (Purpose::Close, Activity::Unknown),
        ] {
            let ctx = egui::Context::default();
            let mut panel = Panel::new(&ctx);
            panel.backend.owned = true;
            panel.backend.decision = Some((purpose, activity));
            let mut harness = Harness::builder()
                .with_size(egui::vec2(900.0, 600.0))
                .build_state(
                    |ctx, panel: &mut Panel| panel.render(ctx, None, &Controller::default()),
                    panel,
                );
            if purpose == Purpose::Stop {
                harness.get_by_label("Confirm backend stop");
                harness.get_by_label("Go back").click();
                harness.run();
                assert!(harness.state_mut().backend.decision.is_none());
            } else {
                assert_eq!(
                    harness.query_by_label("Stop backend and close").is_some(),
                    activity == Activity::Idle
                );
                harness
                    .get_by_label("Close GUI, keep backend running")
                    .click();
                harness.run();
                assert!(harness.state_mut().close_allowed);
                assert!(harness.state_mut().backend.owned);
            }
        }
    }
}

fn log_view(ui: &mut egui::Ui, tail: &str, height: f32) -> egui::Rect {
    egui::ScrollArea::vertical()
        .auto_shrink([false, true])
        .max_height(height)
        .stick_to_bottom(true)
        .show(ui, |ui| {
            ui.add(egui::Label::new(egui::RichText::new(tail).monospace()).wrap());
        })
        .inner_rect
}

#[test]
fn log_view_tracks_panel_width_for_short_and_long_lines() {
    for width in [360., 1500.] {
        let ctx = egui::Context::default();
        for tail in ["ok\n".repeat(50), "x".repeat(5000)] {
            let input = egui::RawInput {
                screen_rect: Some(egui::Rect::from_min_size(
                    egui::Pos2::ZERO,
                    egui::vec2(width, 350.),
                )),
                ..Default::default()
            };
            let _ = ctx.run(input, |ctx| {
                egui::CentralPanel::default().show(ctx, |ui| {
                    let available = ui.available_width();
                    let rect = log_view(ui, &tail, 120.);
                    assert!((available - rect.width()).abs() <= 20.);
                    assert!((rect.height() - 120.).abs() < 1.);
                    assert!(ui.min_rect().width() <= available + 1.);
                });
            });
        }
    }
}
