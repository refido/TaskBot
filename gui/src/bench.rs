//! Instrumentation for a fixed synthetic fixture. Production builds omit this module.
use std::{
    fs::{self, OpenOptions},
    io::Write,
    path::PathBuf,
    time::Duration,
};

use eframe::egui;
use windows_sys::Win32::System::Performance::QueryPerformanceCounter;

use crate::{
    controller::{BrowseIntent, Intent},
    model::{Drafts, Model, Page},
    synthetic,
};

pub struct Bench {
    markers: Option<PathBuf>,
    paste_signal: Option<PathBuf>,
    auto_unlock: bool,
    shell: Marker,
    dashboard: Marker,
    paste: Marker,
    inject_paste: bool,
    report_mode: bool,
}

#[derive(Default, PartialEq, Eq)]
enum Marker {
    #[default]
    Waiting,
    Rendered,
    Reported,
}

impl Marker {
    fn rendered(&mut self, ctx: &egui::Context) {
        if *self == Self::Waiting {
            *self = Self::Rendered;
            ctx.request_repaint();
        }
    }

    fn take(&mut self) -> bool {
        if *self == Self::Rendered {
            *self = Self::Reported;
            true
        } else {
            false
        }
    }
}

impl Bench {
    pub fn new(origin: &str) -> Self {
        let fixture_port = origin
            .strip_prefix("http://127.0.0.1:")
            .and_then(|port| port.parse::<u16>().ok())
            .is_some_and(|port| port != 0 && port != 8765);
        let markers = std::env::var_os("TASKBOT_GUI_BENCH_MARKERS").map(PathBuf::from);
        let auto_unlock = markers.is_some()
            && fixture_port
            && std::env::var("TASKBOT_GUI_BENCH_TOKEN")
                .is_ok_and(|token| token == synthetic::TOKEN);
        let paste_signal = if auto_unlock {
            std::env::var_os("TASKBOT_GUI_BENCH_PASTE_SIGNAL").map(PathBuf::from)
        } else {
            None
        };
        Self {
            markers,
            paste_signal,
            auto_unlock,
            shell: Marker::Waiting,
            dashboard: Marker::Waiting,
            paste: Marker::Waiting,
            inject_paste: false,
            report_mode: std::env::var("TASKBOT_GUI_BENCH_ACTION")
                .is_ok_and(|mode| mode == "report"),
        }
    }

    pub fn frame_start(&mut self, input: &mut egui::RawInput) {
        // raw_input_hook runs for each native frame, after the previous frame was painted
        // and swapped, even if egui required multiple passes to finish layout.
        if self.shell.take() {
            self.marker("shell");
        }
        if self.dashboard.take() {
            self.marker("dashboard");
        }
        if self.paste.take() {
            self.marker(if self.report_mode {
                "report_rendered"
            } else {
                "paste_rendered"
            });
        }
        if std::mem::take(&mut self.inject_paste) {
            if self.report_mode {
                self.marker("report_start");
            } else {
                self.marker("paste_start");
                input
                    .events
                    .push(egui::Event::Paste(synthetic::maximum_paste()));
            }
        }
    }

    pub fn after_render(
        &mut self,
        ctx: &egui::Context,
        model: &Model,
        drafts: &mut Drafts,
        intents: &mut Vec<Intent>,
    ) {
        if self.markers.is_none() || ctx.will_discard() {
            return;
        }
        if self.shell == Marker::Waiting {
            self.shell.rendered(ctx);
            if std::mem::take(&mut self.auto_unlock) {
                drafts.token.push_str(synthetic::TOKEN);
                intents.push(Intent::Unlock);
            }
        }
        if model.page == Page::Dashboard && model.snapshot.is_some() {
            self.dashboard.rendered(ctx);
        }
        // Metrics are displayed only on the frame following measurement.
        let report_ready = model.page == Page::Runs
            && matches!(&model.read, Some(crate::read::Data::Run(detail))
                if matches!(&detail.items, Some(crate::read::ReportItems::Rows(rows)) if rows.len() == 50_000));
        if (self.report_mode && report_ready)
            || (!self.report_mode && model.page == Page::Batches && model.paste.metrics.is_some())
        {
            self.paste.rendered(ctx);
        }
        if self.dashboard == Marker::Reported
            && let Some(signal) = &self.paste_signal
        {
            if signal.is_file() {
                self.paste_signal = None;
                self.inject_paste = true;
                if self.report_mode {
                    intents.push(Intent::Navigate(Page::Runs));
                    intents.push(Intent::Browse(BrowseIntent::Run(uuid::Uuid::from_u128(
                        0xf175_0000_0000_4000_8000_0000_0000_0000,
                    ))));
                    intents.push(Intent::Browse(BrowseIntent::LoadReport));
                } else {
                    intents.push(Intent::Browse(BrowseIntent::PasteSurface));
                }
            } else {
                ctx.request_repaint_after(Duration::from_millis(40));
            }
        }
    }

    fn marker(&self, name: &str) {
        let Some(path) = &self.markers else {
            return;
        };
        let mut tick = 0_i64;
        // SAFETY: the pointer is valid for the function to fill a single i64.
        if unsafe { QueryPerformanceCounter(&mut tick) } == 0 {
            return;
        }
        let _ = (|| -> std::io::Result<()> {
            if let Some(parent) = path
                .parent()
                .filter(|parent| !parent.as_os_str().is_empty())
            {
                fs::create_dir_all(parent)?;
            }
            writeln!(
                OpenOptions::new().create(true).append(true).open(path)?,
                "{name} {tick}"
            )
        })();
    }
}
