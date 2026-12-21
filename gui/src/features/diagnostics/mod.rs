//! Read-only logging levels (parity Q10a, package LG1).
//!
//! `GET /v1/diagnostics/logging` shows level names the API process read at start.
//! This module holds the wire type, the read and the wording. It never shows a
//! path, a secret or a raw configured value: the API sends a level name or null,
//! and a name outside the fixed list is treated as not a level here as well.

#[cfg(test)]
mod tests;
pub(crate) mod view;

use serde::Deserialize;

use crate::client::{Api, Error};

/// What the logging card shows. `Hidden` is a 404: the API has the switch off.
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub enum Reading {
    #[default]
    Loading,
    Hidden,
    Failed,
    Loaded(LoggingLevels),
}

#[derive(Clone, Copy, Debug, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum Origin {
    Default,
    Configured,
    Fixed,
    Unrecognized,
}

#[derive(Clone, Debug, Deserialize, PartialEq, Eq)]
pub struct Level {
    pub level: Option<String>,
    pub origin: Origin,
}

#[derive(Clone, Debug, Deserialize, PartialEq, Eq)]
pub struct RunLogs {
    pub console: Level,
    pub files: Level,
}

#[derive(Clone, Debug, Deserialize, PartialEq, Eq)]
pub struct LoggingLevels {
    pub source: String,
    pub run_logs: RunLogs,
    pub api_server: Level,
    pub launcher_output: Level,
}

const LEVEL_NAMES: [&str; 7] = [
    "TRACE", "DEBUG", "INFO", "SUCCESS", "WARNING", "ERROR", "CRITICAL",
];

/// The one source value this screen understands.
const SOURCE: &str = "api_process_configuration";

pub const TITLE: &str = "Diagnostics";
pub const SOURCE_NOTE: &str = "Levels the API process read when it started.";
pub const CHANGE_NOTE: &str =
    "To change a level, edit the configuration on this PC and restart the backend.";
pub const INVALID_NOTE: &str = "Not a valid level. The next run will fail to start its logs. Fix it in the configuration on this PC.";
pub const FAILED_NOTE: &str = "The logging levels could not be read.";

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum State {
    /// Nothing is set, or the level cannot be changed.
    Neutral,
    /// Set by the owner in the configuration.
    Configured,
    /// Not a valid level.
    Invalid,
}

/// One row of the card: the words and a state the view draws as a dot.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Row {
    pub text: String,
    pub state: State,
}

impl Level {
    /// The level name, only when it is on the fixed list.
    fn name(&self) -> Option<&str> {
        self.level
            .as_deref()
            .filter(|name| LEVEL_NAMES.contains(name))
    }
}

fn row(label: &str, level: &Level) -> Row {
    match (level.name(), level.origin) {
        (Some(name), Origin::Default) => Row {
            text: format!("{label}: {name}, default"),
            state: State::Neutral,
        },
        (Some(name), Origin::Configured) => Row {
            text: format!("{label}: {name}, set in the configuration"),
            state: State::Configured,
        },
        (Some(name), Origin::Fixed) => Row {
            text: format!("{label}: {name}, fixed"),
            state: State::Neutral,
        },
        // A missing or unknown name never shows the raw value.
        _ => Row {
            text: format!("{label}: {INVALID_NOTE}"),
            state: State::Invalid,
        },
    }
}

/// The card rows for a loaded reading. A source this screen does not know is
/// treated as unreadable, so the labels never describe the wrong configuration.
pub fn rows(levels: &LoggingLevels) -> Option<Vec<Row>> {
    (levels.source == SOURCE).then(|| {
        vec![
            row("Run log level (console)", &levels.run_logs.console),
            row("Run log level (files)", &levels.run_logs.files),
            row("API server", &levels.api_server),
            row("Launcher output", &levels.launcher_output),
        ]
    })
}

/// Read the levels. A 404 hides the card; any other failure shows a short note.
pub async fn read(api: &Api, token: &str) -> Reading {
    match api
        .get::<LoggingLevels>(token, &["v1", "diagnostics", "logging"], &[])
        .await
    {
        Ok(levels) => Reading::Loaded(levels),
        Err(Error::Http { status, .. }) if status.as_u16() == 404 => Reading::Hidden,
        Err(_) => Reading::Failed,
    }
}

/// One read on its own thread, so the shell's poll loop never waits for it.
///
/// The shell starts one probe per unlock when Settings opens and applies the
/// answer only if its session is still current.
pub struct Probe {
    session: u64,
    reply: std::sync::mpsc::Receiver<Reading>,
}

impl Probe {
    pub fn start(
        api: Api,
        token: std::sync::Arc<zeroize::Zeroizing<String>>,
        session: u64,
        repaint: impl Fn() + Send + 'static,
    ) -> Self {
        let (sender, reply) = std::sync::mpsc::channel();
        let failed = sender.clone();
        let spawned = std::thread::Builder::new()
            .name("taskbot-diagnostics-probe".into())
            .spawn(move || {
                let reading = tokio::runtime::Builder::new_current_thread()
                    .enable_all()
                    .build()
                    .map_or(Reading::Failed, |runtime| {
                        runtime.block_on(read(&api, token.as_str()))
                    });
                let _ = sender.send(reading);
                repaint();
            });
        if spawned.is_err() {
            let _ = failed.send(Reading::Failed);
        }
        Self { session, reply }
    }

    pub fn session(&self) -> u64 {
        self.session
    }

    /// The answer, once. A thread that died without one counts as a failed read.
    pub fn poll(&self) -> Option<Reading> {
        match self.reply.try_recv() {
            Ok(reading) => Some(reading),
            Err(std::sync::mpsc::TryRecvError::Empty) => None,
            Err(std::sync::mpsc::TryRecvError::Disconnected) => Some(Reading::Failed),
        }
    }
}
