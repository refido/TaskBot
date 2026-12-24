//! Discover a launcher without adopting a PID. Commands are bound to a single
//! authenticated UUID inside the current user's control directory.
use crate::{
    backend::{self, Activity, Auth},
    client::{Api, Origin},
};
use eframe::egui;
use std::{
    fs,
    path::{Path, PathBuf},
    sync::mpsc,
    time::{Duration, Instant},
};

#[derive(Default)]
pub struct Session {
    key: Option<(String, u64)>,
    next: Option<Instant>,
    pending: Option<mpsc::Receiver<Observation>>,
    observation: Observation,
    confirming: Option<PathBuf>,
    stopping: Option<(PathBuf, Instant)>,
    forcing: bool,
    checking_stop: Option<PathBuf>,
    notice: Option<&'static str>,
}

#[derive(Default)]
struct Observation {
    busy: bool,
    healthy: bool,
    control: Option<(PathBuf, Activity)>,
}

pub(crate) fn plain(dir: &Path) -> bool {
    let Ok(meta) = fs::symlink_metadata(dir) else {
        return false;
    };
    #[cfg(windows)]
    {
        use std::os::windows::fs::MetadataExt;
        if meta.file_attributes() & 0x400 != 0 {
            return false;
        }
    }
    meta.is_dir() && !meta.is_symlink()
}

fn valid(dir: &Path) -> bool {
    plain(dir) && dir.parent().is_some_and(plain) && !dir.join("finished").exists()
}

async fn observe(
    origin: Origin,
    auth: Auth,
    root: Option<PathBuf>,
    check_activity: bool,
) -> Observation {
    let mut found = Observation {
        busy: backend::port_in_use(origin.port()),
        ..Default::default()
    };
    if !found.busy {
        return found;
    }
    let Ok(api) = Api::from_origin(origin.clone()) else {
        return found;
    };
    found.healthy = api.health("").await.is_ok();
    if found.healthy
        && let Some(root) = root
        && let Some((bound, token)) = &auth
        && bound == &origin.canonical()
        && let Some(id) = api.launcher(token).await
    {
        let dir = root.join(id.to_string());
        if valid(&dir) && !check_activity {
            found.control = Some((dir, Activity::Unknown));
        } else if valid(&dir) {
            let activity = backend::activity(&api, &origin, auth.as_ref()).await;
            if activity != Activity::Unknown && api.launcher(token).await == Some(id) {
                found.control = Some((dir, activity));
            }
        }
    }
    found
}

fn signal(dir: &Path, command: &str) -> bool {
    valid(dir) && fs::File::create_new(dir.join(command)).is_ok()
}

impl Session {
    pub fn busy(&self) -> bool {
        self.observation.busy || self.stopping.is_some() || self.next.is_none()
    }

    /// The API runs under a launcher of this Windows user.
    pub fn local(&self) -> bool {
        self.observation.control.is_some()
    }

    pub fn label(&self) -> Option<&'static str> {
        if self.stopping.is_some() {
            Some("Waiting for launcher shutdown")
        } else if self.observation.control.is_some() {
            Some("Connected to existing TaskBot session")
        } else if self.observation.healthy {
            Some("API available · using existing connection")
        } else if self.observation.busy {
            Some("Port in use · API health unavailable")
        } else if self.next.is_none() {
            Some("Checking local backend…")
        } else {
            None
        }
    }

    pub fn poll(
        &mut self,
        ctx: &egui::Context,
        origin: &Origin,
        auth: Auth,
        session: u64,
        root: Option<PathBuf>,
    ) {
        let key = (origin.canonical(), session);
        if self.key.as_ref() != Some(&key) {
            *self = Self {
                key: Some(key),
                ..Default::default()
            };
        }
        if let Some((dir, _)) = &self.stopping {
            if !dir.join("finished").exists() {
                ctx.request_repaint_after(Duration::from_secs(1));
                return;
            }
            self.notice = Some(
                if backend::ending(dir) == Some(backend::Ending::Forced)
                    || dir.join("force").exists()
                {
                    "Launcher finished after a forced stop. Check Needs review and Rekap Penjualan before restarting."
                } else {
                    "Launcher finished. Checking the API again."
                },
            );
            self.stopping = None;
            self.observation = Default::default();
            self.forcing = false;
            self.next = None;
        }
        if let Some(rx) = &self.pending {
            match rx.try_recv() {
                Err(mpsc::TryRecvError::Empty) => return,
                answer => {
                    self.observation = answer.unwrap_or_else(|_| Observation {
                        busy: true,
                        ..Default::default()
                    });
                    self.pending = None;
                    self.next = Some(Instant::now() + Duration::from_secs(5));
                    if let Some(expected) = self.checking_stop.take() {
                        if self
                            .observation
                            .control
                            .as_ref()
                            .is_some_and(|(dir, activity)| {
                                dir == &expected && *activity != Activity::Unknown
                            })
                        {
                            self.confirming = Some(expected);
                        } else {
                            self.notice =
                                Some("Could not verify this session. No stop request sent.");
                        }
                    }
                    if self.confirming.as_ref()
                        != self.observation.control.as_ref().map(|pair| &pair.0)
                    {
                        self.confirming = None;
                    }
                }
            }
        }
        if let Some(next) = self.next
            && Instant::now() < next
        {
            ctx.request_repaint_after(next.saturating_duration_since(Instant::now()));
            return;
        }
        let (tx, rx) = mpsc::channel();
        self.pending = Some(rx);
        let check_activity = self.checking_stop.is_some() || self.confirming.is_some();
        let origin = origin.clone();
        let ctx = ctx.clone();
        std::thread::spawn(move || {
            if let Ok(runtime) = tokio::runtime::Builder::new_current_thread()
                .enable_all()
                .build()
            {
                let _ = tx.send(runtime.block_on(observe(origin, auth, root, check_activity)));
            }
            drop(tx);
            ctx.request_repaint();
        });
    }

    pub fn controls(&mut self, ui: &mut egui::Ui) {
        if let Some((dir, at)) = &self.stopping {
            ui.label("Stop requested. The worker can finish its current customer.");
            if dir.join("force").exists() {
                ui.label(if dir.join("force-failed").exists() {
                    "Force stop failed. Check the launcher."
                } else {
                    "Force requested. Shutdown is unverified. Check recovery before restarting."
                });
                if ui.button("Check API again").clicked() {
                    *self = Self::default();
                }
                return;
            }
            if at.elapsed() >= backend::STOP_TIMEOUT {
                force_controls(ui, dir, &mut self.forcing);
            } else {
                ui.weak(format!(
                    "{} s before escalation is available",
                    backend::STOP_TIMEOUT
                        .as_secs()
                        .saturating_sub(at.elapsed().as_secs())
                ));
            }
        } else if let Some((dir, activity)) = &self.observation.control {
            ui.label(match activity {
                Activity::Running => "Running work will finish its current customer.",
                Activity::Queued => "Queued work will wait for restart.",
                Activity::Idle => {
                    "No active or queued runs found. This stops the backend for all windows."
                }
                _ => "Using the running backend. Closing this window leaves it running.",
            });
            if self.confirming.as_ref() == Some(dir) {
                if ui
                    .add_enabled(
                        self.pending.is_none(),
                        egui::Button::new("Confirm stop of existing backend"),
                    )
                    .clicked()
                {
                    if signal(dir, "stop") {
                        self.pending = None;
                        self.stopping = Some((dir.clone(), Instant::now()));
                        self.notice = None;
                    } else if valid(dir) && dir.join("stop").is_file() {
                        // Another window or the launcher itself asked first: the stop
                        // has begun, so wait for it instead of reporting a failure.
                        self.pending = None;
                        self.stopping = Some((dir.clone(), Instant::now()));
                        self.notice =
                            Some("A stop was already requested. Waiting for the launcher.");
                    } else {
                        self.notice = Some("Session changed or stop failed. Check again.");
                    }
                    self.confirming = None;
                }
                if ui.button("Go back").clicked() {
                    self.confirming = None;
                }
            } else if self.checking_stop.is_some() {
                ui.label("Checking queued and running work…");
            } else if ui
                .add_enabled(
                    self.pending.is_none(),
                    egui::Button::new("Stop existing backend…"),
                )
                .clicked()
            {
                self.checking_stop = Some(dir.clone());
                self.next = None;
                self.notice = None;
                ui.ctx().request_repaint();
            }
        } else if self.observation.busy {
            ui.label("Unlock to use this API. If control cannot be verified, stop it from the original launcher.");
        }
        if let Some(message) = self.notice {
            ui.label(message);
        }
    }
}

pub fn force_controls(ui: &mut egui::Ui, dir: &Path, confirming: &mut bool) {
    if !dir.join("job-ready").is_file() {
        ui.label("No private process group. Stop from the original launcher.");
    } else if dir.join("force-failed").exists() {
        ui.label("Force stop failed. Check the launcher.");
    } else if dir.join("force").exists() {
        ui.label("Force stop requested. Check recovery before retrying.");
    } else if *confirming {
        ui.label("This can interrupt a sale. Review the run before retrying.");
        if ui.button("Confirm force stop").clicked() {
            if !signal(dir, "force") {
                ui.label("Force request failed.");
            } else {
                *confirming = false;
            }
        }
        if ui.button("Keep waiting").clicked() {
            *confirming = false;
        }
    } else if ui.button("Force stop…").clicked() {
        *confirming = true;
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use axum::{Json, Router, routing::get};
    use std::sync::Arc;
    use zeroize::Zeroizing;

    #[test]
    fn force_requires_a_second_action_and_a_private_job() {
        use egui_kittest::{Harness, kittest::Queryable};
        let root = std::env::temp_dir().join(uuid::Uuid::new_v4().to_string());
        let dir = root.join(uuid::Uuid::new_v4().to_string());
        fs::create_dir_all(&dir).unwrap();
        fs::File::create(dir.join("stop")).unwrap();
        let path = dir.clone();
        let mut h = Harness::builder().build_state(
            move |ctx, b: &mut bool| {
                egui::CentralPanel::default().show(ctx, |ui| force_controls(ui, &path, b));
            },
            false,
        );
        assert!(h.query_by_label("Force stop…").is_none());
        fs::File::create(dir.join("job-ready")).unwrap();
        h.run();
        h.get_by_label("Force stop…").click();
        h.run();
        assert!(!dir.join("force").exists());
        h.get_by_label("Confirm force stop").click();
        h.run();
        assert!(dir.join("force").is_file());
        for file in ["force", "stop", "job-ready"] {
            fs::remove_file(dir.join(file)).unwrap();
        }
        fs::remove_dir(dir).unwrap();
        fs::remove_dir(root).unwrap();
    }

    #[test]
    fn attachment_requests_a_fresh_check_and_confirmation_before_stop() {
        use egui_kittest::{Harness, kittest::Queryable};
        let root = std::env::temp_dir().join(uuid::Uuid::new_v4().to_string());
        let dir = root.join(uuid::Uuid::new_v4().to_string());
        fs::create_dir_all(&dir).unwrap();
        let origin = Origin::parse("http://127.0.0.1:19091").unwrap();
        let state = Session {
            key: Some((origin.canonical(), 1)),
            next: Some(Instant::now() + Duration::from_secs(60)),
            observation: Observation {
                busy: true,
                healthy: true,
                control: Some((dir.clone(), Activity::Unknown)),
            },
            ..Default::default()
        };
        let mut h = Harness::builder().build_state(
            move |ctx, s: &mut Session| {
                egui::CentralPanel::default().show(ctx, |ui| s.controls(ui));
            },
            state,
        );
        h.get_by_label("Stop existing backend…").click();
        h.run();
        assert_eq!(h.state().checking_stop.as_ref(), Some(&dir));
        assert!(!dir.join("stop").exists());
        let (tx, rx) = mpsc::channel();
        h.state_mut().pending = Some(rx);
        tx.send(Observation {
            busy: true,
            healthy: true,
            control: Some((dir.clone(), Activity::Running)),
        })
        .unwrap();
        h.state_mut()
            .poll(&egui::Context::default(), &origin, None, 1, None);
        h.run();
        h.get_by_label("Running work will finish its current customer.");
        assert!(!dir.join("stop").exists());
        h.get_by_label("Confirm stop of existing backend").click();
        h.run();
        assert!(dir.join("stop").is_file());
        assert!(!dir.join("force").exists());
        fs::remove_file(dir.join("stop")).unwrap();
        fs::remove_dir(dir).unwrap();
        fs::remove_dir(root).unwrap();
    }

    #[test]
    fn stop_already_begun_is_awaited_and_a_forced_end_is_named() {
        use egui_kittest::{Harness, kittest::Queryable};
        let root = std::env::temp_dir().join(uuid::Uuid::new_v4().to_string());
        let dir = root.join(uuid::Uuid::new_v4().to_string());
        fs::create_dir_all(&dir).unwrap();
        // Another window, or the launcher itself, asked first.
        fs::File::create(dir.join("stop")).unwrap();
        let origin = Origin::parse("http://127.0.0.1:19092").unwrap();
        let state = Session {
            key: Some((origin.canonical(), 1)),
            next: Some(Instant::now() + Duration::from_secs(60)),
            observation: Observation {
                busy: true,
                healthy: true,
                control: Some((dir.clone(), Activity::Running)),
            },
            confirming: Some(dir.clone()),
            ..Default::default()
        };
        let mut h = Harness::builder().build_state(
            move |ctx, s: &mut Session| {
                egui::CentralPanel::default().show(ctx, |ui| s.controls(ui));
            },
            state,
        );
        h.get_by_label("Confirm stop of existing backend").click();
        h.run();
        assert!(
            h.state()
                .stopping
                .as_ref()
                .is_some_and(|(stopping, _)| stopping == &dir)
        );
        h.get_by_label("A stop was already requested. Waiting for the launcher.");
        fs::write(dir.join("finished"), "forced\n").unwrap();
        h.state_mut()
            .poll(&egui::Context::default(), &origin, None, 1, None);
        assert!(h.state().stopping.is_none());
        assert_eq!(
            h.state().notice,
            Some(
                "Launcher finished after a forced stop. Check Needs review and Rekap Penjualan before restarting."
            )
        );
        for file in ["stop", "finished"] {
            fs::remove_file(dir.join(file)).unwrap();
        }
        fs::remove_dir(dir).unwrap();
        fs::remove_dir(root).unwrap();
    }

    #[tokio::test]
    async fn existing_launcher_needs_auth_and_a_live_local_control() {
        let root = std::env::temp_dir().join(uuid::Uuid::new_v4().to_string());
        let id = uuid::Uuid::new_v4();
        let control = root.join(id.to_string());
        fs::create_dir_all(&control).unwrap();
        let listener = crate::fixture::bind(0).await.unwrap();
        let origin = Origin::parse(&format!("http://{}", listener.local_addr().unwrap())).unwrap();
        let app = Router::new()
            .route(
                "/v1/health",
                get(|| async { Json(serde_json::json!({"status":"ok"})) }),
            )
            .route(
                "/v1/runs",
                get(move || async move {
                    (
                        [("x-taskbot-launcher", id.to_string())],
                        Json(Vec::<u8>::new()),
                    )
                }),
            );
        let server = tokio::spawn(async move { axum::serve(listener, app).await.unwrap() });
        let auth = Some((
            origin.canonical(),
            Arc::new(Zeroizing::new(crate::synthetic::TOKEN.into())),
        ));
        let locked = observe(origin.clone(), None, Some(root.clone()), true).await;
        assert!(locked.busy && locked.healthy && locked.control.is_none());
        let found = observe(origin.clone(), auth.clone(), Some(root.clone()), true).await;
        assert_eq!(found.control, Some((control.clone(), Activity::Idle)));
        assert!(!control.join("stop").exists());
        assert!(signal(&control, "stop"));
        assert!(!signal(&control, "stop"));
        fs::File::create(control.join("finished")).unwrap();
        assert!(!signal(&control, "force"));
        assert!(
            observe(origin, auth, Some(root.clone()), true)
                .await
                .control
                .is_none()
        );
        server.abort();
        fs::remove_file(control.join("finished")).unwrap();
        fs::remove_file(control.join("stop")).unwrap();
        fs::remove_dir(control).unwrap();
        fs::remove_dir(root).unwrap();
    }
}
