use super::*;
use std::io::{BufRead as _, BufReader, Write as _};

const CHILD_TEST: &str = "backend::tests::fake_backend_process";

#[test]
#[ignore = "Spawned by the launcher fixture only"]
fn fake_backend_process() {
    let control = PathBuf::from(std::env::var_os("TASKBOT_GUI_TEST_CONTROL").unwrap());
    let port: u16 = std::env::var("TASKBOT_GUI_TEST_PORT")
        .unwrap()
        .parse()
        .unwrap();
    let stuck = std::env::var_os("TASKBOT_GUI_TEST_STUCK").is_some();
    // Like the launcher, which writes `finished` only after its check; this fixture
    // can also end without it, or report a forced stop.
    let finished = std::env::var("TASKBOT_GUI_TEST_FINISHED").unwrap_or_else(|_| "stopped".into());
    let watch = control.clone();
    std::thread::spawn(move || {
        // The GUI's end closes this pipe; the launcher reads it the same way.
        let _ = std::io::copy(&mut std::io::stdin(), &mut std::io::sink());
        let _ = File::create(watch.join("stdin-closed"));
    });
    println!("synthetic stdout");
    eprintln!("synthetic stderr");
    if stuck {
        loop {
            std::thread::sleep(Duration::from_secs(5));
        }
    }
    let listener = std::net::TcpListener::bind((Ipv4Addr::LOCALHOST, port)).unwrap();
    listener.set_nonblocking(true).unwrap();
    while !control.join("stop").exists() {
        if let Ok((mut socket, _)) = listener.accept() {
            // Windows can inherit the listener's nonblocking mode. The fixture
            // reads one complete request with a deadline before replying.
            socket.set_nonblocking(false).unwrap();
            socket
                .set_read_timeout(Some(Duration::from_millis(500)))
                .unwrap();
            let mut reader = BufReader::new(&mut socket);
            let mut req = String::new();
            loop {
                match reader.read_line(&mut req) {
                    Ok(0) | Err(_) => break,
                    Ok(_) if req.ends_with("\r\n\r\n") => break,
                    Ok(_) => {}
                }
            }
            if !req.is_empty() {
                let invalid =
                    req.starts_with("GET /v1/runs") && !req.contains(crate::synthetic::TOKEN);
                let response = if req.starts_with("GET /v1/health") {
                    r#"{"status":"ok"}"#.into()
                } else if (req.contains("status=running") && control.join("active").exists())
                    || (req.contains("status=queued") && control.join("queued").exists())
                {
                    let mut active = crate::fixture::example_run(chrono::Utc::now(), 1);
                    active.status = if req.contains("status=running") {
                        crate::wire::RunStatus::Running
                    } else {
                        crate::wire::RunStatus::Queued
                    };
                    serde_json::to_string(&[active]).unwrap()
                } else {
                    "[]".to_owned()
                };
                let status = if invalid {
                    "401 Unauthorized"
                } else {
                    "200 OK"
                };
                let _ = write!(
                    socket,
                    "HTTP/1.1 {status}\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{response}",
                    response.len()
                );
            }
        }
        std::thread::sleep(Duration::from_millis(15));
    }
    if finished != "none" {
        fs::write(control.join("finished"), format!("{finished}\n")).unwrap();
    }
    File::create(control.join("fixture-exited")).unwrap();
}

struct Scratch(PathBuf);

impl Scratch {
    fn new() -> Self {
        let path = std::env::temp_dir().join(format!("taskbot-launcher-test-{}", Uuid::new_v4()));
        fs::create_dir_all(&path).unwrap();
        File::create(path.join("taskbot_serve.py")).unwrap();
        Self(path)
    }
}

impl Drop for Scratch {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

struct Guard(Owned);
impl Drop for Guard {
    fn drop(&mut self) {
        if matches!(self.0.child.try_wait(), Ok(None)) {
            let _ = force_tree(&mut self.0.child);
            let _ = self.0.child.wait();
        }
    }
}

async fn fixture(root: &Path, stuck: bool) -> Guard {
    Guard(fixture_owned(root, stuck).await)
}

async fn fixture_owned(root: &Path, stuck: bool) -> Owned {
    fixture_finishing(root, stuck, None).await
}

async fn fixture_finishing(root: &Path, stuck: bool, finished: Option<&str>) -> Owned {
    let listener = std::net::TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
    let port = listener.local_addr().unwrap().port();
    let origin = Origin::parse(&format!("http://127.0.0.1:{port}")).unwrap();
    drop(listener);
    start_with(root, origin, &root.join("logs"), None, |control| {
        let mut command = Command::new(std::env::current_exe().unwrap());
        command
            .args(["--exact", CHILD_TEST, "--ignored", "--nocapture"])
            .env("TASKBOT_GUI_TEST_CONTROL", control)
            .env("TASKBOT_GUI_TEST_PORT", port.to_string());
        if stuck {
            command.env("TASKBOT_GUI_TEST_STUCK", "1");
        }
        if let Some(finished) = finished {
            command.env("TASKBOT_GUI_TEST_FINISHED", finished);
        }
        command
    })
    .await
    .ok()
    .unwrap()
}

async fn wait(process: &mut Owned, expected: impl Fn(&Status) -> bool) -> Status {
    let deadline = Instant::now() + Duration::from_secs(12);
    while Instant::now() < deadline {
        if let Some(Update::Status(status, _, _)) = process.tick().await
            && expected(&status)
        {
            return status;
        }
        tokio::time::sleep(Duration::from_millis(30)).await;
    }
    panic!("backend fixture status wait timed out");
}

pub(crate) struct MonitorFixture {
    pub control: PathBuf,
    pub origin: String,
    _scratch: Scratch,
}

impl Drop for MonitorFixture {
    fn drop(&mut self) {
        let _ = File::create(self.control.join("stop"));
        let deadline = Instant::now() + Duration::from_secs(2);
        while !self.control.join("fixture-exited").exists() && Instant::now() < deadline {
            std::thread::sleep(Duration::from_millis(15));
        }
    }
}

pub(crate) fn monitor_fixture(activity: Activity) -> (Backend, MonitorFixture) {
    let scratch = Scratch::new();
    let runtime = tokio::runtime::Builder::new_current_thread()
        .enable_all()
        .build()
        .unwrap();
    let mut process = runtime.block_on(fixture_owned(&scratch.0, false));
    runtime.block_on(wait(&mut process, |status| {
        status == &Status::Running(true)
    }));
    let state = if activity == Activity::Running {
        "active"
    } else {
        "queued"
    };
    File::create(process.control.join(state)).unwrap();
    let fixture = MonitorFixture {
        control: process.control.clone(),
        origin: process.origin.canonical(),
        _scratch: scratch,
    };
    (Backend::spawn(|| {}, Some(process)), fixture)
}

fn until(backend: &mut Backend, predicate: impl Fn(&Backend) -> bool) {
    let deadline = Instant::now() + Duration::from_secs(5);
    loop {
        backend.refresh();
        if predicate(backend) {
            return;
        }
        assert!(
            Instant::now() < deadline,
            "launcher did not respond as expected: {:?}, {:?}",
            backend.status,
            backend.decision
        );
        std::thread::sleep(Duration::from_millis(15));
    }
}

#[test]
fn monitor_requires_confirmation_for_running_and_queued_work() {
    for activity in [Activity::Running, Activity::Queued] {
        let (mut backend, fixture) = monitor_fixture(activity);
        let auth = Some((
            fixture.origin.clone(),
            Arc::new(Zeroizing::new(crate::synthetic::TOKEN.into())),
        ));
        let stop = fixture.control.join("stop");
        backend.check(Purpose::Stop, auth.clone());
        until(&mut backend, |value| {
            value.decision == Some((Purpose::Stop, activity))
        });
        assert!(!stop.exists());
        backend.check(Purpose::Close, auth.clone());
        until(&mut backend, |value| {
            value.decision == Some((Purpose::Close, activity))
        });
        assert!(!stop.exists());
        backend.stop(Purpose::Close, auth.clone(), false);
        until(&mut backend, |value| {
            value.decision == Some((Purpose::Close, activity))
        });
        assert!(!stop.exists());
        backend.stop(Purpose::Stop, auth, true);
        until(&mut backend, |value| {
            matches!(value.status, Status::Exited(..))
        });
        assert_eq!(backend.status, Status::Exited(Some(0), false));
        assert!(stop.exists());
    }
}

#[tokio::test]
async fn startup_health_existing_listener_activity_graceful_shutdown_and_logs() {
    let scratch = Scratch::new();
    let mut guard = fixture(&scratch.0, false).await;
    let process = &mut guard.0;
    assert!(process.status == Status::Starting);
    wait(process, |status| status == &Status::Running(true)).await;
    let duplicate = start_with(&scratch.0, process.origin.clone(), &scratch.0, None, |_| {
        panic!("an existing listener must prevent spawn")
    })
    .await;
    assert!(matches!(duplicate, Err(Status::External)));
    let auth = (
        process.origin.canonical(),
        Arc::new(Zeroizing::new(crate::synthetic::TOKEN.into())),
    );
    assert!(process.activity(Some(&auth)).await == Activity::Idle);
    assert!(process.activity(Some(&auth)).await == Activity::Idle);
    File::create(process.control.join("active")).unwrap();
    assert!(process.activity(Some(&auth)).await == Activity::Running);
    assert!(process.activity(Some(&auth)).await == Activity::Running);
    assert!(process.activity(None).await == Activity::Unknown);
    assert!(!process.control.join("stop").exists());

    assert!(matches!(
        process.stop(),
        Update::Status(Status::Stopping(_), _, true)
    ));
    assert!(
        wait(process, |status| matches!(status, Status::Exited(..))).await
            == Status::Exited(Some(0), false)
    );
    let log = tail(&process.control);
    assert!(log.contains("synthetic stdout") && log.contains("synthetic stderr"));
    assert!(!log.contains(crate::synthetic::TOKEN));
}

#[test]
fn stop_waits_three_minutes_for_open_sales_before_force() {
    // A shorter wait ends an open sale before its result is recorded. Change it
    // only together with the limits of one sale in the Python code.
    assert_eq!(STOP_TIMEOUT, Duration::from_secs(180));
}

#[tokio::test]
async fn health_timeout_and_forced_shutdown() {
    let scratch = Scratch::new();
    let mut guard = fixture(&scratch.0, true).await;
    let process = &mut guard.0;
    process.starting -= START_TIMEOUT;
    wait(process, |status| status == &Status::StartupTimedOut).await;
    assert!(matches!(
        process.stop(),
        Update::Status(Status::Stopping(_), _, true)
    ));
    assert!(!process.forced);
    process.stopping = process.stopping.map(|started| started - STOP_TIMEOUT);
    // The GUI forced a launcher without a private job: nothing proves the tree ended.
    assert!(matches!(
        wait(process, |status| matches!(
            status,
            Status::Exited(..) | Status::Unverified(..)
        ))
        .await,
        Status::Unverified(_, true)
    ));
    assert!(!process.control.join("finished").exists());
}

#[tokio::test]
async fn only_the_launcher_proves_the_end_and_the_gui_never_writes_finished() {
    for (finished, expected) in [
        ("stopped", Status::Exited(Some(0), false)),
        ("forced", Status::Exited(Some(0), true)),
        ("none", Status::Unverified(Some(0), false)),
    ] {
        let scratch = Scratch::new();
        let mut guard = Guard(fixture_finishing(&scratch.0, false, Some(finished)).await);
        let process = &mut guard.0;
        wait(process, |status| status == &Status::Running(true)).await;
        assert!(matches!(
            process.stop(),
            Update::Status(Status::Stopping(_), _, true)
        ));
        let status = wait(process, |status| {
            matches!(status, Status::Exited(..) | Status::Unverified(..))
        })
        .await;
        assert_eq!(status, expected, "launcher wrote {finished}");
        assert_eq!(
            process.control.join("finished").exists(),
            finished != "none",
            "the GUI must not write finished"
        );
    }
}

#[tokio::test]
async fn failed_stop_request_names_the_cause_and_keeps_the_backend() {
    let scratch = Scratch::new();
    let mut guard = fixture(&scratch.0, false).await;
    let process = &mut guard.0;
    wait(process, |status| status == &Status::Running(true)).await;
    // A directory where the stop file belongs: Windows refuses to create the file.
    fs::create_dir(process.control.join("stop")).unwrap();
    let Update::Status(Status::Failed(message), _, true) = process.stop() else {
        panic!("a refused stop request must be shown and keep the backend owned");
    };
    assert!(
        message.starts_with("Could not send the stop request"),
        "{message}"
    );
    assert!(message.contains("keeps running"), "{message}");
    assert!(process.stopping.is_none());
    assert!(matches!(process.child.try_wait(), Ok(None)));
    // The owner can try again once the cause is gone.
    fs::remove_dir(process.control.join("stop")).unwrap();
    assert!(matches!(
        process.stop(),
        Update::Status(Status::Stopping(_), _, true)
    ));
    assert_eq!(
        wait(process, |status| matches!(status, Status::Exited(..))).await,
        Status::Exited(Some(0), false)
    );
}

#[test]
fn stop_request_remakes_a_removed_folder_and_accepts_a_stop_already_begun() {
    let scratch = Scratch::new();
    let control = scratch.0.join("control");
    assert_eq!(request_stop(&control), Ok(()));
    assert!(control.join("stop").is_file());
    // A read-only stop file cannot be rewritten, but the stop it asks for has begun.
    let stop = control.join("stop");
    let mut permissions = fs::metadata(&stop).unwrap().permissions();
    permissions.set_readonly(true);
    fs::set_permissions(&stop, permissions.clone()).unwrap();
    assert!(File::create(&stop).is_err());
    assert_eq!(request_stop(&control), Ok(()));
    #[allow(clippy::permissions_set_readonly_false)]
    permissions.set_readonly(false);
    fs::set_permissions(&stop, permissions).unwrap();
}

#[tokio::test]
async fn launcher_stdin_stays_open_until_the_gui_lets_go() {
    let scratch = Scratch::new();
    let mut guard = fixture(&scratch.0, false).await;
    let process = &mut guard.0;
    wait(process, |status| status == &Status::Running(true)).await;
    let closed = process.control.join("stdin-closed");
    tokio::time::sleep(Duration::from_millis(300)).await;
    assert!(
        !closed.exists(),
        "stdin must stay open while the GUI holds the child"
    );
    // What Windows does when the GUI ends.
    drop(process.child.stdin.take());
    let deadline = Instant::now() + Duration::from_secs(5);
    while !closed.exists() {
        assert!(
            Instant::now() < deadline,
            "the launcher never saw the GUI leave"
        );
        tokio::time::sleep(Duration::from_millis(20)).await;
    }
    assert!(matches!(process.child.try_wait(), Ok(None)));
}

#[tokio::test]
#[ignore = "Requires the coordinator-approved isolated GUI runs rehearsal"]
async fn isolated_gui_runs_rehearsal() {
    let required = |name| std::env::var(name).expect("required isolated harness input");
    let origin_url = required("TASKBOT_GUI_RUNS_ORIGIN");
    let origin = Origin::parse(&origin_url).unwrap();
    let token = Zeroizing::new(required("TASKBOT_API_TOKEN"));
    let shop = required("TASKBOT_GUI_RUNS_SHOP");
    let folder = PathBuf::from(required("TASKBOT_GUI_RUNS_PROJECT"))
        .canonicalize()
        .unwrap();
    let logs = PathBuf::from(required("TASKBOT_GUI_RUNS_LOGS"));
    let database = required("DB_NAME");
    assert_eq!(required("DB_HOST"), "127.0.0.1");
    assert_eq!(required("DB_PORT"), "55432");
    assert_eq!(required("PYTHON_DOTENV_DISABLED"), "1");
    assert_eq!(required("TASKBOT_API_HOST"), "127.0.0.1");
    assert_eq!(required("TASKBOT_API_PORT"), origin.port().to_string());
    assert!(origin_url.starts_with("http://127.0.0.1:") && origin.port() != 8765);
    assert!(
        shop.strip_prefix("http://127.0.0.1:")
            .and_then(|port| port.parse::<u16>().ok())
            .is_some_and(|port| port != 8765 && port != 0)
    );
    let suffix = database.strip_prefix("taskbot_quota_test_").unwrap();
    assert!(
        (8..=12).contains(&suffix.len())
            && suffix
                .bytes()
                .all(|byte| byte.is_ascii_hexdigit() && !byte.is_ascii_uppercase())
    );
    assert!(logs.is_absolute() && Path::new(&required("LOCALAPPDATA")).is_absolute());

    // Use the production command against the verified synthetic origin only.
    let mut guard = Guard(
        start_with(&folder, origin, &logs, None, uv_command)
            .await
            .unwrap_or_else(|status| match status {
                Status::External => panic!("a listener already owns the synthetic port"),
                Status::Failed(message) => panic!("{message}"),
                _ => panic!("backend startup refused"),
            }),
    );
    wait_long(&mut guard.0).await;
    println!("GUI_RUNS_STEP launcher_healthy");
    let duplicate = start_with(&folder, guard.0.origin.clone(), &logs, None, |_| {
        panic!("the configured test port must prevent a second spawn")
    })
    .await;
    assert!(matches!(duplicate, Err(Status::External)));
    println!("GUI_RUNS_STEP same_port_detected");
    use futures_util::FutureExt as _;
    let rehearsal = std::panic::AssertUnwindSafe(crate::run_queue::tests::rehearse_two_operators(
        &origin_url,
        token.as_str(),
        &shop,
    ))
    .catch_unwind()
    .await;
    let auth = (origin_url, Arc::new(token));
    if rehearsal.is_ok() {
        assert!(guard.0.activity(Some(&auth)).await == Activity::Idle);
    }
    guard.0.stop();
    let stopping = Instant::now();
    // Exited, not Unverified: the production launcher proved the end with `finished`.
    assert!(
        wait(&mut guard.0, |status| matches!(
            status,
            Status::Exited(..) | Status::Unverified(..)
        ))
        .await
            == Status::Exited(Some(0), false)
    );
    println!("GUI_RUNS_STOP_MS {}", stopping.elapsed().as_millis());
    println!("GUI_RUNS_STEP graceful_exit");
    if let Err(error) = rehearsal {
        std::panic::resume_unwind(error);
    }
}

async fn wait_long(process: &mut Owned) {
    let deadline = Instant::now() + START_TIMEOUT + Duration::from_secs(6);
    while Instant::now() < deadline {
        match process.tick().await {
            Some(Update::Status(Status::Running(true), _, _)) => return,
            Some(Update::Status(Status::Exited(code, _), _, _)) => {
                panic!("isolated backend exited during startup: {code:?}")
            }
            Some(Update::Status(Status::StartupTimedOut, _, _)) => {
                panic!("isolated backend health timed out")
            }
            _ => tokio::time::sleep(Duration::from_millis(100)).await,
        }
    }
    panic!("isolated launcher timed out");
}
