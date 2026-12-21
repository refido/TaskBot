use std::{
    fs::{self, File},
    io::{self, Read, Seek, SeekFrom},
    net::{Ipv4Addr, Ipv6Addr, SocketAddr, TcpStream},
    path::{Path, PathBuf},
    process::{Child, Command, Stdio},
    sync::{Arc, mpsc},
    time::{Duration, Instant},
};

use uuid::Uuid;
use zeroize::Zeroizing;

pub(crate) mod session;
#[cfg(test)]
pub(crate) mod tests;
pub(crate) mod view;

use crate::{
    client::{Api, Origin},
    wire::Run,
};

const START_TIMEOUT: Duration = Duration::from_secs(60);
pub const STOP_TIMEOUT: Duration = Duration::from_secs(180);
const CHECK_INTERVAL: Duration = Duration::from_secs(2);

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Status {
    Stopped,
    Starting,
    Running(bool),
    External,
    StartupTimedOut,
    Stopping(Instant),
    /// The launcher ended after writing `finished`: everything it started has ended.
    /// The flag says the stop was forced.
    Exited(Option<i32>, bool),
    /// The launcher ended without `finished`, so nothing proves that its processes
    /// ended. Only the launcher writes that file (F746).
    Unverified(Option<i32>, bool),
    Failed(&'static str),
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Activity {
    Idle,
    Running,
    Queued,
    Unknown,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Purpose {
    Stop,
    Close,
}

pub type Auth = Option<(String, Arc<Zeroizing<String>>)>;

enum Request {
    Start(PathBuf, Origin, PathBuf),
    Check(Purpose, Auth),
    Stop(Purpose, Auth, bool),
}

enum Update {
    Status(Status, Option<PathBuf>, bool),
    Decision(Purpose, Activity),
}

pub struct Backend {
    commands: mpsc::Sender<Request>,
    updates: mpsc::Receiver<Update>,
    pub status: Status,
    pub log_dir: Option<PathBuf>,
    pub owned: bool,
    pub decision: Option<(Purpose, Activity)>,
    pub checking: bool,
}

impl Backend {
    pub fn new(repaint: impl Fn() + Send + 'static) -> Self {
        Self::spawn(repaint, None)
    }

    fn spawn(repaint: impl Fn() + Send + 'static, owned: Option<Owned>) -> Self {
        let (commands, requests) = mpsc::channel();
        let (updates, replies) = mpsc::channel();
        let (status, log_dir, has_child) = owned
            .as_ref()
            .map_or((Status::Stopped, None, false), |child| {
                (child.status.clone(), Some(child.control.clone()), true)
            });
        std::thread::spawn(move || monitor(requests, updates, repaint, owned));
        Self {
            commands,
            updates: replies,
            status,
            log_dir,
            owned: has_child,
            decision: None,
            checking: false,
        }
    }

    pub fn refresh(&mut self) {
        while let Ok(update) = self.updates.try_recv() {
            match update {
                Update::Status(status, log, owned) => {
                    self.status = status;
                    self.log_dir = log;
                    self.owned = owned;
                    if !owned || matches!(self.status, Status::Failed(_)) {
                        self.checking = false;
                    }
                }
                Update::Decision(purpose, activity) => {
                    self.checking = false;
                    if self.owned {
                        self.decision = Some((purpose, activity));
                    }
                }
            }
        }
    }

    pub fn start(&mut self, folder: PathBuf, origin: Origin, logs: PathBuf) {
        if !self.owned
            && self
                .commands
                .send(Request::Start(folder, origin, logs))
                .is_ok()
        {
            self.owned = true;
            self.status = Status::Starting;
        }
    }

    pub fn check(&mut self, purpose: Purpose, auth: Auth) {
        if self.owned && !self.checking && self.commands.send(Request::Check(purpose, auth)).is_ok()
        {
            self.checking = true;
        }
    }

    pub fn stop(&mut self, purpose: Purpose, auth: Auth, confirmed: bool) {
        self.decision = None;
        if self
            .commands
            .send(Request::Stop(purpose, auth, confirmed))
            .is_ok()
        {
            self.checking = true;
        }
    }
}

struct Owned {
    child: Child,
    control: PathBuf,
    origin: Origin,
    api: Api,
    status: Status,
    starting: Instant,
    check_at: Instant,
    stopping: Option<Instant>,
    forced: bool,
}

fn monitor(
    requests: mpsc::Receiver<Request>,
    replies: mpsc::Sender<Update>,
    repaint: impl Fn(),
    mut owned: Option<Owned>,
) {
    let runtime = match tokio::runtime::Builder::new_current_thread()
        .enable_all()
        .build()
    {
        Ok(runtime) => runtime,
        Err(_) => {
            let _ = replies.send(Update::Status(
                Status::Failed("Could not initialize the launcher."),
                None,
                false,
            ));
            repaint();
            return;
        }
    };
    let send = |update| {
        let _ = replies.send(update);
        repaint();
    };
    loop {
        match requests.recv_timeout(Duration::from_millis(200)) {
            Ok(Request::Start(folder, origin, logs)) if owned.is_none() => {
                match runtime.block_on(start(&folder, origin, &logs)) {
                    Ok(process) => {
                        send(Update::Status(
                            Status::Starting,
                            Some(process.control.clone()),
                            true,
                        ));
                        owned = Some(process);
                    }
                    Err(status) => send(Update::Status(status, None, false)),
                }
            }
            Ok(Request::Check(purpose, auth)) => {
                let state = owned.as_ref().map_or(Activity::Idle, |process| {
                    runtime.block_on(process.activity(auth.as_ref()))
                });
                if purpose == Purpose::Stop && state == Activity::Idle {
                    if let Some(process) = &mut owned {
                        send(process.stop());
                    }
                } else {
                    send(Update::Decision(purpose, state));
                }
            }
            Ok(Request::Stop(purpose, auth, confirmed)) => {
                if let Some(process) = &mut owned {
                    let state = if confirmed {
                        Activity::Idle
                    } else {
                        runtime.block_on(process.activity(auth.as_ref()))
                    };
                    if state == Activity::Idle {
                        send(process.stop());
                    } else {
                        send(Update::Decision(purpose, state));
                    }
                }
            }
            Ok(Request::Start(..)) | Err(mpsc::RecvTimeoutError::Timeout) => {}
            // Dropping a Child handle does not stop it. The Python launcher owns
            // the processes and logs even after the GUI has closed.
            Err(mpsc::RecvTimeoutError::Disconnected) => return,
        }
        if let Some(process) = &mut owned
            && let Some(update) = runtime.block_on(process.tick())
        {
            if matches!(update, Update::Status(_, _, false)) {
                owned = None;
            }
            send(update);
        }
    }
}

async fn start(folder: &Path, origin: Origin, logs: &Path) -> Result<Owned, Status> {
    start_with(folder, origin, logs, Some(8765), uv_command).await
}

fn uv_command(control: &Path) -> Command {
    let mut command = Command::new("uv");
    command
        .args([
            "run",
            "--locked",
            "python",
            "taskbot_serve.py",
            "--gui-control",
        ])
        .arg(control);
    command
}

async fn start_with(
    folder: &Path,
    origin: Origin,
    logs: &Path,
    reserved_port: Option<u16>,
    build: impl FnOnce(&Path) -> Command,
) -> Result<Owned, Status> {
    let api = Api::from_origin(origin.clone()).map_err(Status::Failed)?;
    if reserved_port.is_some_and(port_in_use)
        || port_in_use(origin.port())
        || api.answers_health().await
    {
        return Err(Status::External);
    }
    if !folder.is_absolute() || !folder.join("taskbot_serve.py").is_file() {
        return Err(Status::Failed(
            "Choose the TaskBot folder containing taskbot_serve.py.",
        ));
    }
    let control = logs.join(Uuid::new_v4().to_string());
    fs::create_dir_all(&control)
        .map_err(|_| Status::Failed("Could not create the backend log directory."))?;
    prune_logs(logs);
    let boot = File::create(control.join("startup.log"))
        .map_err(|_| Status::Failed("Could not create the startup log."))?;
    let stderr = boot
        .try_clone()
        .map_err(|_| Status::Failed("Could not open the startup log."))?;
    let mut command = build(&control);
    // The launcher's stdin stays open, unused, for as long as this GUI holds the child.
    // Windows closes it when the GUI ends, however it ends; then the launcher applies
    // its own stop limit, because nobody is left to confirm a force stop (F746).
    command
        .current_dir(folder)
        .stdin(Stdio::piped())
        .stdout(boot)
        .stderr(stderr);
    hidden(&mut command);
    let child = command
        .spawn()
        .map_err(|_| Status::Failed("Could not start uv. Check that it is on PATH."))?;
    let now = Instant::now();
    Ok(Owned {
        child,
        control,
        origin,
        api,
        status: Status::Starting,
        starting: now,
        check_at: now,
        stopping: None,
        forced: false,
    })
}

impl Owned {
    async fn activity(&self, auth: Option<&(String, Arc<Zeroizing<String>>)>) -> Activity {
        activity(&self.api, &self.origin, auth).await
    }

    fn stop(&mut self) -> Update {
        if self.stopping.is_none() {
            // The GUI keeps the backend either way: a failed request can be retried.
            if let Err(cause) = request_stop(&self.control) {
                return Update::Status(Status::Failed(cause), Some(self.control.clone()), true);
            }
            let requested = Instant::now();
            self.stopping = Some(requested);
            self.status = Status::Stopping(requested);
        }
        Update::Status(self.status.clone(), Some(self.control.clone()), true)
    }

    async fn tick(&mut self) -> Option<Update> {
        match self.child.try_wait() {
            Ok(Some(exit)) => {
                // `finished` is the launcher's proof, written before it exits. The GUI
                // never writes it: an exit alone says nothing about grandchildren.
                let ending = ending(&self.control);
                let forced = self.forced
                    || self.control.join("force").exists()
                    || ending == Some(Ending::Forced);
                let status = if ending.is_some() {
                    Status::Exited(exit.code(), forced)
                } else {
                    Status::Unverified(exit.code(), forced)
                };
                return Some(Update::Status(status, Some(self.control.clone()), false));
            }
            Err(_) => {
                return Some(Update::Status(
                    Status::Failed("Could not read the backend exit status."),
                    Some(self.control.clone()),
                    true,
                ));
            }
            Ok(None) => {}
        }
        if let Some(stopping) = self.stopping {
            if stopping.elapsed() >= STOP_TIMEOUT && !self.forced {
                if self.control.join("job-ready").exists()
                    || self.control.join("job-unavailable").exists()
                {
                    self.forced = self.control.join("force").exists();
                    return None;
                }
                self.forced = force_tree(&mut self.child).is_ok();
                if !self.forced {
                    self.stopping = None;
                    return Some(Update::Status(
                        Status::Failed("The backend did not stop. Check the log before retrying."),
                        Some(self.control.clone()),
                        true,
                    ));
                }
            }
            return None;
        }
        if Instant::now() < self.check_at {
            return None;
        }
        self.check_at = Instant::now() + CHECK_INTERVAL;
        let healthy = self.api.health("").await.is_ok();
        let status = match self.status {
            _ if healthy => Status::Running(true),
            Status::Running(_) => Status::Running(false),
            _ if self.starting.elapsed() >= START_TIMEOUT => Status::StartupTimedOut,
            _ => Status::Starting,
        };
        if self.status == status {
            return None;
        }
        self.status = status.clone();
        Some(Update::Status(status, Some(self.control.clone()), true))
    }
}

/// How the launcher says its processes ended, from its `finished` file.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum Ending {
    Stopped,
    Forced,
}

pub(crate) fn ending(control: &Path) -> Option<Ending> {
    let text = fs::read_to_string(control.join("finished")).ok()?;
    // An empty file comes from a launcher older than this contract.
    Some(if text.trim() == "forced" {
        Ending::Forced
    } else {
        Ending::Stopped
    })
}

/// Write the stop file the launcher and its processes watch. A control folder that
/// was removed is made again, so the request still reaches them. An existing stop
/// file means a stop has already begun, which is not a failure.
pub(crate) fn request_stop(control: &Path) -> Result<(), &'static str> {
    let stop = control.join("stop");
    let created = fs::create_dir_all(control).and_then(|()| File::create(&stop).map(drop));
    match created {
        Ok(()) => Ok(()),
        Err(_) if stop.is_file() => Ok(()),
        Err(error) => Err(match error.kind() {
            io::ErrorKind::PermissionDenied => {
                "Could not send the stop request: access to the backend control folder was denied. The backend keeps running."
            }
            io::ErrorKind::NotFound => {
                "Could not send the stop request: the backend control folder is missing. The backend keeps running."
            }
            _ => {
                "Could not send the stop request. The backend keeps running; check its control folder."
            }
        }),
    }
}

pub(crate) fn port_in_use(port: u16) -> bool {
    [
        SocketAddr::from((Ipv4Addr::LOCALHOST, port)),
        SocketAddr::from((Ipv6Addr::LOCALHOST, port)),
    ]
    .iter()
    .any(|addr| TcpStream::connect_timeout(addr, Duration::from_millis(200)).is_ok())
}

fn hidden(_command: &mut Command) {
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        _command.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    }
}

fn force_tree(child: &mut Child) -> io::Result<()> {
    #[cfg(windows)]
    {
        let system = std::env::var_os("SystemRoot")
            .map(PathBuf::from)
            .filter(|path| path.is_absolute())
            .ok_or_else(|| io::Error::other("Missing SystemRoot"))?;
        let mut kill = Command::new(system.join("System32").join("taskkill.exe"));
        kill.args(["/pid", &child.id().to_string(), "/t", "/f"])
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null());
        hidden(&mut kill);
        if kill.status()?.success() || child.try_wait()?.is_some() {
            Ok(())
        } else {
            Err(io::Error::other("Could not kill the backend tree"))
        }
    }
    #[cfg(not(windows))]
    child.kill()
}

pub fn default_folder(executable: &Path) -> Option<PathBuf> {
    executable
        .ancestors()
        .skip(1)
        .find(|path| path.join("taskbot_serve.py").is_file())
        .map(Path::to_path_buf)
}

pub fn local_folder() -> Option<PathBuf> {
    std::env::var_os("LOCALAPPDATA")
        .map(PathBuf::from)
        .map(|dir| dir.join("TaskBot").join("gui"))
}

pub fn tail(dir: &Path) -> String {
    let read = |name: &str| -> Option<String> {
        let mut file = File::open(dir.join(name)).ok()?;
        let len = file.metadata().ok()?.len();
        file.seek(SeekFrom::Start(len.saturating_sub(16_384)))
            .ok()?;
        let mut bytes = Vec::new();
        file.take(16_384).read_to_end(&mut bytes).ok()?;
        let decoded = String::from_utf8_lossy(&bytes);
        let lines: Vec<_> = decoded.lines().rev().take(24).collect();
        Some(lines.into_iter().rev().collect::<Vec<_>>().join("\n"))
    };
    read("backend.log")
        .filter(|text| !text.is_empty())
        .or_else(|| read("startup.log"))
        .unwrap_or_default()
}

fn prune_logs(root: &Path) {
    let Ok(entries) = fs::read_dir(root) else {
        return;
    };
    let mut old: Vec<_> = entries
        .flatten()
        .filter_map(|entry| {
            let path = entry.path();
            if Uuid::parse_str(entry.file_name().to_str()?).is_err() {
                return None;
            }
            let metadata = path.join("finished").metadata().ok()?;
            Some((metadata.modified().ok()?, path))
        })
        .collect();
    old.sort_unstable();
    let remove = old.len().saturating_sub(4);
    for (_, path) in old.into_iter().take(remove) {
        for name in [
            "backend.log",
            "backend.log.1",
            "backend.log.2",
            "startup.log",
            "stop",
            "finished",
            "job-ready",
            "job-unavailable",
            "force",
            "force-failed",
        ] {
            let _ = fs::remove_file(path.join(name));
        }
        let _ = fs::remove_dir(path);
    }
}

pub(crate) async fn activity(
    api: &Api,
    origin: &Origin,
    auth: Option<&(String, Arc<Zeroizing<String>>)>,
) -> Activity {
    let Some((_, token)) = auth.filter(|(bound, _)| *bound == origin.canonical()) else {
        return Activity::Unknown;
    };
    async fn has(api: &Api, token: &str, status: &str) -> Result<bool, crate::client::Error> {
        let rows: Vec<Run> = api
            .get(
                token,
                &["v1", "runs"],
                &[("status", status), ("limit", "1")],
            )
            .await?;
        if rows.iter().any(|run| {
            !matches!(
                (status, run.status),
                ("running", crate::wire::RunStatus::Running)
                    | ("queued", crate::wire::RunStatus::Queued)
            )
        }) {
            return Err(crate::client::Error::Protocol);
        }
        Ok(!rows.is_empty())
    }
    // Read queued first so a claim between the two reads remains visible.
    let Ok(queued) = has(api, token.as_str(), "queued").await else {
        return Activity::Unknown;
    };
    match has(api, token.as_str(), "running").await {
        Ok(true) => Activity::Running,
        Ok(false) if queued => Activity::Queued,
        Ok(false) => Activity::Idle,
        Err(_) => Activity::Unknown,
    }
}
