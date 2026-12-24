use std::time::Instant;

use chrono::Utc;
use eframe::egui;

use crate::{
    client::{Api, Origin},
    controller::{Clock, Controller, Docs, Intent, LocalAction},
    shell,
    storage::{NativeVault, PreferenceFile, Preferences, QueueJournal},
    theme,
    transport::Transport,
};

const DEFAULT_ORIGIN: &str = "http://127.0.0.1:8765";

struct App {
    controller: Controller,
    origin: Result<Origin, &'static str>,
    transport: Option<Transport>,
    preferences: PreferenceFile,
    session_override: bool,
    transport_error: Option<&'static str>,
    start: Instant,
    backend: crate::backend::view::Panel,
    docs_probe: Option<crate::read_transport::docs::DocsProbe>,
    standalone_probe: Option<crate::standalone_runs::transport::Probe>,
    diagnostics_probe: Option<crate::diagnostics::Probe>,
    anomaly_task: Option<crate::anomaly::transport::Task>,
    maintenance_task: Option<crate::maintenance::transport::Task>,
    owner_action_task: Option<crate::owner_action::transport::Task>,
    session_export_task: Option<crate::session_export::transport::Task>,
    rekap_capture_task: Option<crate::rekap_capture::transport::Task>,
    privacy_task: Option<crate::privacy::Task>,
    window: crate::window::Watch,
    db2_probe: Option<crate::db2_preview::transport::Task>,
    /// DB2 requests in flight, each with the token it was sent with. A request is never
    /// dropped unanswered: an open that answers after Lock must still be discarded.
    db2_tasks: Vec<(
        crate::db2_preview::transport::Task,
        std::sync::Arc<zeroize::Zeroizing<String>>,
    )>,
    #[cfg(all(feature = "bench", windows))]
    bench: crate::bench::Bench,
}

pub fn run() -> eframe::Result {
    let start = Instant::now();
    let override_origin = std::env::var("TASKBOT_GUI_API_ORIGIN").ok();
    let session_override = override_origin.is_some();
    let preferences = PreferenceFile::current_user();
    let saved = if session_override {
        Preferences::default()
    } else {
        preferences.load()
    };
    let origin = override_origin.unwrap_or_else(|| {
        if saved.origin.is_empty() {
            DEFAULT_ORIGIN.into()
        } else {
            saved.origin
        }
    });
    let options = eframe::NativeOptions {
        viewport: egui::ViewportBuilder::default()
            .with_inner_size([1100.0, 760.0])
            .with_min_inner_size([720.0, 520.0])
            .with_icon(crate::brand::icon()),
        ..Default::default()
    };
    eframe::run_native(
        "TaskBot",
        options,
        Box::new(move |cc| {
            theme::configure(&cc.egui_ctx);
            let parsed = Origin::parse(&origin);
            let mut controller = Controller::default();
            if let Ok(valid) = &parsed {
                controller.set_origin(valid.canonical());
                controller.model.run_queue.reconcile = !session_override
                    && QueueJournal::for_origin(valid).is_some_and(|journal| journal.pending());
            } else {
                controller.drafts.origin = origin.clone();
            }
            controller.model.theme = saved.theme;
            if !session_override {
                controller.model.hold_label = preferences.load_hold_label();
                controller.model.backdrop = preferences.load_backdrop();
            }
            let window = crate::window::Watch::start(cc);
            if !window.works() {
                controller.model.privacy.window_unwatched();
            }
            controller.model.page = saved.page;
            controller.model.vault_enabled = cfg!(windows) && !session_override;
            Ok(Box::new(App {
                controller,
                origin: parsed,
                preferences,
                session_override,
                transport: None,
                transport_error: None,
                start,
                backend: crate::backend::view::Panel::new(&cc.egui_ctx),
                docs_probe: None,
                standalone_probe: None,
                diagnostics_probe: None,
                anomaly_task: None,
                maintenance_task: None,
                owner_action_task: None,
                session_export_task: None,
                rekap_capture_task: None,
                privacy_task: None,
                window,
                db2_probe: None,
                db2_tasks: Vec::new(),
                #[cfg(all(feature = "bench", windows))]
                bench: crate::bench::Bench::new(&origin),
            }))
        }),
    )
}

impl eframe::App for App {
    fn raw_input_hook(&mut self, _ctx: &egui::Context, _input: &mut egui::RawInput) {
        #[cfg(windows)]
        if self.controller.model.browse.paste_open {
            restore_windows_clipboard_line_endings(_input);
        }

        #[cfg(all(feature = "bench", windows))]
        self.bench.frame_start(_input);
    }

    fn update(&mut self, ctx: &egui::Context, _frame: &mut eframe::Frame) {
        let clock = Clock {
            elapsed: self.start.elapsed(),
            utc: Utc::now(),
        };
        // One frame counts as hidden for each time the window was out of view, also when it
        // is back by now. The next frame goes on as usual.
        let left = self.window.take_left();
        if left {
            ctx.request_repaint();
        }
        let visible = !left
            && self.window.in_view()
            && ctx.input(|input| !input.viewport().minimized.unwrap_or(false));

        // Drain completions.
        while let Some(reply) = self.transport.as_mut().and_then(Transport::next) {
            match reply {
                crate::transport::Reply::Read(completion) => {
                    self.controller.complete(completion, &clock)
                }
                crate::transport::Reply::Write(completion) => {
                    self.finish_write(completion, &clock);
                }
                crate::transport::Reply::Holds(session, holds) => {
                    self.controller.set_holds(session, holds);
                }
            }
        }
        if let Some(transport) = &self.transport {
            transport.session(self.controller.session());
        }
        self.controller.save_validated_token(&NativeVault);

        // Advance the controller.
        if self.controller.model.unlocked && self.transport.is_none() {
            let context = ctx.clone();
            let result = self
                .origin
                .clone()
                .and_then(Api::from_origin)
                .and_then(|api| Transport::start(api, move || context.request_repaint()));
            match result {
                Ok(transport) => {
                    transport.session(self.controller.session());
                    self.transport = Some(transport);
                }
                Err(error) => {
                    self.transport_error = Some(error);
                    self.controller
                        .dispatch(crate::controller::Intent::Lock, &clock);
                }
            }
        }
        if let Some(transport) = &self.transport
            && let Some(poll) = self.controller.advance(&clock, visible)
            && let Some(rejected) = transport.dispatch(poll)
        {
            self.controller.complete(rejected, &clock);
        }
        // After the controller has seen a hidden window, and before the next wake is set.
        self.poll_privacy(ctx, &clock);
        if visible && let Some(delay) = self.controller.wake_after(&clock) {
            ctx.request_repaint_after(delay);
        }

        self.backend
            .render(ctx, self.origin.as_ref().ok(), &self.controller);
        self.poll_api_docs(ctx);
        self.poll_standalone_probe(ctx);
        self.poll_diagnostics(ctx);
        self.poll_anomaly(ctx);
        self.poll_maintenance(ctx);
        self.poll_owner_action(ctx, &clock);
        self.controller.model.session_export.local = self.backend.local();
        self.poll_session_export(ctx, &clock);
        self.controller.drafts.rekap_capture.local = self.backend.local();
        self.poll_rekap_capture(ctx, &clock);
        self.poll_db2(ctx);

        // Render the model with scoped draft access.
        let intents = shell::render(
            ctx,
            &self.controller.model,
            &mut self.controller.drafts,
            self.transport_error.or(self.origin.as_ref().err().copied()),
        );

        // Dispatch view intents.
        #[cfg(all(feature = "bench", windows))]
        let intents = {
            let mut intents = intents;
            self.bench.after_render(
                ctx,
                &self.controller.model,
                &mut self.controller.drafts,
                &mut intents,
            );
            intents
        };

        if !intents.is_empty() {
            for intent in intents {
                self.dispatch(intent, &clock);
            }
            if let Some(transport) = &self.transport {
                transport.session(self.controller.session());
                if let Some(job) = self.controller.take_write() {
                    self.dispatch_write(job, &clock);
                }
            }
            ctx.request_repaint();
        }
    }
}

impl App {
    fn journal(&self) -> Option<QueueJournal> {
        if self.session_override {
            return None;
        }
        self.origin.as_ref().ok().and_then(QueueJournal::for_origin)
    }

    fn dispatch_write(&mut self, job: crate::controller::WriteJob, clock: &Clock) {
        use crate::{controller::WriteAction, run_queue::transport::Job};
        if let WriteAction::RunQueue(action) = &job.action
            && matches!(**action, Job::Submit(_) | Job::Replay(_))
            && let Some(journal) = self.journal()
            && journal.mark(matches!(**action, Job::Replay(_))).is_err()
        {
            self.controller
                .complete_write(crate::write_transport::not_sent(job), clock);
            self.controller.model.run_queue.reconcile = journal.pending();
            self.controller.model.run_queue.notice =
                Some("Could not record the pending submission. No run request was sent.".into());
            return;
        }
        if let Some(rejected) = self
            .transport
            .as_ref()
            .and_then(|transport| transport.dispatch_write(job))
        {
            self.finish_write(rejected, clock);
        }
    }

    fn finish_write(&mut self, completion: crate::controller::WriteCompletion, clock: &Clock) {
        use crate::controller::WriteIssue;
        let clear = self.controller.model.run_queue.pending_submission
            && self.controller.session() == completion.session
            && !matches!(
                &completion.result,
                Err(WriteIssue::RunQueueUncertain(..)
                    | WriteIssue::Problem(crate::model::Problem::Unauthorized))
            );
        self.controller.complete_write(completion, clock);
        if clear {
            self.clear_queue_journal();
        }
    }

    fn clear_queue_journal(&mut self) {
        if self
            .journal()
            .is_some_and(|journal| journal.clear().is_err())
        {
            self.controller.model.run_queue.reconcile = true;
            self.controller.model.run_queue.notice =
                Some("Could not clear the pending submission record. Check Runs before starting another run.".into());
        }
    }

    /// Ask once per unlock whether the backend has the standalone history route, so the tab
    /// is drawn only when it does. The request runs on its own thread, outside the poll.
    fn poll_standalone_probe(&mut self, ctx: &egui::Context) {
        use crate::standalone_runs::transport::Probe;
        if let Some(probe) = &self.standalone_probe
            && let Some(answer) = probe.poll()
        {
            let session = probe.session();
            self.standalone_probe = None;
            self.controller.standalone_runs_probe_done(session, answer);
        }
        if self.standalone_probe.is_none()
            && let Some(api) = self
                .origin
                .clone()
                .ok()
                .and_then(|origin| Api::from_origin(origin).ok())
            && let Some((session, token)) = self.controller.standalone_runs_probe_wanted()
        {
            let context = ctx.clone();
            self.standalone_probe = Some(Probe::start(api, token, session, move || {
                context.request_repaint()
            }));
        }
    }

    /// Read the logging levels once per unlock, on its own thread, when Settings opens.
    fn poll_diagnostics(&mut self, ctx: &egui::Context) {
        if let Some(probe) = &self.diagnostics_probe
            && let Some(reading) = probe.poll()
        {
            let session = probe.session();
            self.diagnostics_probe = None;
            self.controller.diagnostics_probe_done(session, reading);
            ctx.request_repaint();
        }
        if self.diagnostics_probe.is_none()
            && let Some(api) = self
                .origin
                .clone()
                .ok()
                .and_then(|origin| Api::from_origin(origin).ok())
            && let Some((session, token)) = self.controller.diagnostics_probe_wanted()
        {
            let context = ctx.clone();
            self.diagnostics_probe = Some(crate::diagnostics::Probe::start(
                api,
                token,
                session,
                move || context.request_repaint(),
            ));
        }
    }

    /// Whether the API masks numbers, asked beside the page's poll while privacy mode is off.
    fn poll_privacy(&mut self, ctx: &egui::Context, clock: &Clock) {
        if let Some(task) = &self.privacy_task
            && let Some(reply) = task.poll()
        {
            self.controller.privacy_reply(task.session(), reply, clock);
            self.privacy_task = None;
        }
        if let Some((ticket, token)) = self.controller.privacy_take_check(clock) {
            let context = ctx.clone();
            match self.origin.clone().and_then(Api::from_origin) {
                Ok(api) => {
                    self.privacy_task = Some(crate::privacy::Task::spawn(
                        "taskbot-privacy-check",
                        ticket,
                        move || context.request_repaint(),
                        async move { crate::privacy::check(&api, token.as_str()).await },
                    ));
                }
                Err(_) => self.controller.privacy_reply(ticket, None, clock),
            }
        }
    }

    /// One owner review request at a time. A newer request replaces an older one, whose
    /// answer then goes nowhere; a decision blocks new requests until it is answered.
    fn poll_anomaly(&mut self, ctx: &egui::Context) {
        if let Some(task) = &self.anomaly_task
            && let Some(reply) = task.poll()
        {
            self.controller.anomaly_reply(task.session(), reply);
            self.anomaly_task = None;
        }
        if let Some((session, token, request)) = self.controller.anomaly_take_request() {
            let api = self.origin.clone().and_then(Api::from_origin);
            let context = ctx.clone();
            match api {
                Ok(api) => {
                    self.anomaly_task = Some(crate::anomaly::transport::spawn(
                        api,
                        token,
                        request,
                        session,
                        move || context.request_repaint(),
                    ));
                }
                Err(_) => self.controller.anomaly_reply(session, None),
            }
        }
    }

    /// One maintenance request at a time, like the owner review. Only a read of the job is
    /// ever replaced; a request that changes something is always answered first.
    fn poll_maintenance(&mut self, ctx: &egui::Context) {
        if let Some(task) = &self.maintenance_task
            && let Some(reply) = task.poll()
        {
            self.controller.maintenance_reply(task.session(), reply);
            self.maintenance_task = None;
            ctx.request_repaint();
        }
        if let Some((token, request)) = self.controller.maintenance_take_request() {
            let api = self.origin.clone().and_then(Api::from_origin);
            let context = ctx.clone();
            match api {
                Ok(api) => {
                    self.maintenance_task = Some(crate::maintenance::transport::spawn(
                        api,
                        token,
                        request,
                        move || context.request_repaint(),
                    ));
                }
                Err(_) => self.controller.maintenance_reply(request.ticket, None),
            }
        }
    }

    /// One challenge at a time. The dialog drops an answer that it no longer waits for.
    fn poll_owner_action(&mut self, ctx: &egui::Context, clock: &Clock) {
        if let Some(task) = &self.owner_action_task
            && let Some(reply) = task.poll()
        {
            self.controller
                .owner_action_reply(task.session(), reply, clock);
            self.owner_action_task = None;
            ctx.request_repaint();
        }
        if let Some((token, request)) = self.controller.owner_action_take_request() {
            let api = self.origin.clone().and_then(Api::from_origin);
            let context = ctx.clone();
            match api {
                Ok(api) => {
                    self.owner_action_task = Some(crate::owner_action::transport::spawn(
                        api,
                        token,
                        request,
                        move || context.request_repaint(),
                    ));
                }
                Err(_) => self
                    .controller
                    .owner_action_reply(request.ticket, None, clock),
            }
        }
    }

    /// One request of Shop tools at a time. Only a read is ever replaced: the owner's
    /// confirmation and a deletion are always answered first.
    fn poll_session_export(&mut self, ctx: &egui::Context, clock: &Clock) {
        if let Some(task) = &self.session_export_task
            && let Some(reply) = task.poll()
        {
            self.controller
                .session_export_reply(task.session(), reply, clock);
            self.session_export_task = None;
            ctx.request_repaint();
        }
        if let Some((token, request)) = self.controller.session_export_take_request() {
            let api = self.origin.clone().and_then(Api::from_origin);
            let context = ctx.clone();
            match api {
                Ok(api) => {
                    self.session_export_task = Some(crate::session_export::transport::spawn(
                        api,
                        token,
                        request,
                        move || context.request_repaint(),
                    ));
                }
                Err(_) => self
                    .controller
                    .session_export_reply(request.ticket, None, clock),
            }
        }
    }

    /// Like the export, and beside it: neither waits for the answer of the other.
    fn poll_rekap_capture(&mut self, ctx: &egui::Context, clock: &Clock) {
        if let Some(task) = &self.rekap_capture_task
            && let Some(reply) = task.poll()
        {
            self.controller
                .rekap_capture_reply(task.session(), reply, clock);
            self.rekap_capture_task = None;
            ctx.request_repaint();
        }
        if let Some((token, request)) = self.controller.rekap_capture_take_request() {
            let api = self.origin.clone().and_then(Api::from_origin);
            let context = ctx.clone();
            match api {
                Ok(api) => {
                    self.rekap_capture_task = Some(crate::rekap_capture::transport::spawn(
                        api,
                        token,
                        request,
                        move || context.request_repaint(),
                    ));
                }
                Err(_) => self
                    .controller
                    .rekap_capture_reply(request.ticket, None, clock),
            }
        }
    }

    /// The DB2 preview's route check and requests run on their own threads, outside the
    /// read poll: a preview read can take longer than the poll's timeout.
    fn poll_db2(&mut self, ctx: &egui::Context) {
        use crate::db2_preview::transport::{Done, Task};
        if let Some(task) = &self.db2_probe
            && let Some(done) = task.poll()
        {
            let answer = match done {
                Some(Done::Probe(answer)) => answer,
                _ => None,
            };
            self.controller.db2_probe_done(task.session(), answer);
            self.db2_probe = None;
        }
        let mut running = Vec::with_capacity(self.db2_tasks.len());
        for (task, token) in std::mem::take(&mut self.db2_tasks) {
            match task.poll() {
                None => running.push((task, token)),
                Some(done) => {
                    let reply = match done {
                        Some(Done::Reply(reply)) => Some(reply),
                        _ => None,
                    };
                    self.controller.db2_reply_from(task.session(), token, reply);
                }
            }
        }
        self.db2_tasks = running;
        // Taken before the origin check: without an API the discards and their tokens go.
        let discards = self.controller.db2_take_discards();
        let Ok(origin) = self.origin.clone() else {
            return;
        };
        let api = || Api::from_origin(origin.clone()).ok();
        let repaint = || {
            let context = ctx.clone();
            move || context.request_repaint()
        };
        if let Some((session, token)) = self.controller.db2_probe_wanted()
            && let Some(api) = api()
        {
            self.db2_probe = Some(Task::probe(api, token, session, repaint()));
        }
        if let Some((session, token, request)) = self.controller.db2_take_request()
            && let Some(api) = api()
        {
            let task = Task::run(api, token.clone(), request, session, repaint());
            self.db2_tasks.push((task, token));
        }
        // Fire and forget: the thread ends on its own, and a 404 means it already ended.
        for (token, request) in discards {
            if let Some(api) = api() {
                drop(Task::run(api, token, request, 0, || {}));
            }
        }
    }

    /// Probe `/v1/docs` while Help is open, again after an origin change or "Check again".
    fn poll_api_docs(&mut self, ctx: &egui::Context) {
        use crate::read_transport::docs::{DocsAvailability, DocsProbe};
        let model = &mut self.controller.model;
        if model.page != crate::model::Page::Help {
            return;
        }
        if self
            .docs_probe
            .as_ref()
            .is_none_or(|probe| probe.origin() != model.origin)
        {
            let context = ctx.clone();
            self.docs_probe = Some(DocsProbe::start(model.origin.clone(), move || {
                context.request_repaint()
            }));
            model.api_docs = DocsAvailability::Checking;
        }
        if let Some(state) = self.docs_probe.as_ref().and_then(DocsProbe::poll) {
            model.api_docs = state;
        }
    }

    fn dispatch(&mut self, intent: Intent, clock: &Clock) {
        if let Intent::SessionExport(crate::session_export::Action::OpenFolder(name)) = &intent
            && !crate::session_export::folder::open(name)
        {
            self.controller.model.session_export.no_folder();
        }
        if let Intent::RekapCapture(crate::rekap_capture::Action::OpenFolder(name)) = &intent
            && !crate::rekap_capture::folder::open(name)
        {
            self.controller.drafts.rekap_capture.no_folder();
        }
        if matches!(
            intent,
            Intent::CheckApiDocs | Intent::Navigate(crate::model::Page::Help)
        ) {
            self.docs_probe = None;
        }
        let reconcile = matches!(
            &intent,
            Intent::RunQueue(crate::run_queue::Action::Reconcile)
        );
        let persist_label = matches!(&intent, Intent::HoldLabel(_));
        let persist_backdrop = matches!(&intent, Intent::Backdrop(_));
        let persist = matches!(
            &intent,
            Intent::Navigate(_) | Intent::Theme(_) | Intent::ApplyOrigin
        );
        match self
            .controller
            .local_action(intent, &NativeVault, &NativeDocs, clock)
        {
            LocalAction::Origin(origin) => {
                self.transport = None;
                self.transport_error = None;
                self.controller.model.run_queue.reconcile = !self.session_override
                    && QueueJournal::for_origin(&origin).is_some_and(|journal| journal.pending());
                self.origin = Ok(origin);
            }
            LocalAction::Dispatch(intent) => self.controller.dispatch(intent, clock),
            LocalAction::Handled => {}
        }
        if reconcile
            && !self.controller.model.run_queue.reconcile
            && self.controller.model.run_queue.retry.is_none()
            && !self.controller.model.editor.busy
        {
            self.clear_queue_journal();
        }
        if persist && !self.session_override {
            self.controller.save_preferences(&self.preferences);
        }
        if persist_backdrop
            && !self.session_override
            && self
                .preferences
                .save_backdrop(self.controller.model.backdrop)
                .is_err()
        {
            self.controller.model.local_notice = Some("Could not save desktop preferences.");
        }
        if persist_label
            && !self.session_override
            && self
                .preferences
                .save_hold_label(&self.controller.model.hold_label)
                .is_err()
        {
            self.controller.model.local_notice = Some("Could not save desktop preferences.");
        }
    }
}

struct NativeDocs;

impl Docs for NativeDocs {
    fn open(&self, path: &'static str) -> bool {
        let anchors = [std::env::current_dir().ok(), std::env::current_exe().ok()];
        let source = anchors
            .iter()
            .flatten()
            .flat_map(|anchor| anchor.ancestors())
            .map(|ancestor| ancestor.join("docs").join(path))
            .find(|candidate| candidate.is_file());
        #[cfg(windows)]
        let Some(root) = std::env::var_os("SystemRoot")
            .map(std::path::PathBuf::from)
            .filter(|path| path.is_absolute())
        else {
            return false;
        };
        #[cfg(windows)]
        return source.is_some_and(|file| {
            std::process::Command::new(root.join("System32").join("notepad.exe"))
                .arg(file)
                .spawn()
                .is_ok()
        });
        #[cfg(not(windows))]
        return source.is_some_and(|file| {
            std::process::Command::new("xdg-open")
                .arg(file)
                .spawn()
                .is_ok()
        });
    }
}

#[cfg(windows)]
fn restore_windows_clipboard_line_endings(input: &mut egui::RawInput) {
    for event in &mut input.events {
        if let egui::Event::Paste(text) = event
            && text.contains('\n')
            && let Ok(raw) = clipboard_win::get_clipboard_string()
            // The clipboard might have changed since egui read it. Preserve the captured
            // value unless this is the same content with its original line endings.
            && raw.replace("\r\n", "\n") == *text
        {
            *text = raw;
        }
    }
}
