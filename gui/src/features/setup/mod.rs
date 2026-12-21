//! First-run setup checklist (parity package P7, gap G14).
//!
//! The checklist walks a new owner through the screens that already exist:
//! Settings, Operators (including the write-only login) and Batches. It is the
//! GUI counterpart of `scripts/import_env_settings.py`, which stays a terminal
//! command. It reads only existing routes and keeps counts and booleans, never
//! a credential, a customer number or the shop address itself.
#[cfg(test)]
mod tests;
pub(crate) mod transport;
pub(crate) mod view;

use crate::model::Page;

/// What the three existing reads say about the deployment, reduced to counts.
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct Facts {
    pub shop_url_set: bool,
    pub settings_version: u64,
    pub database_queue: bool,
    pub active_operators: usize,
    pub inactive_operators: usize,
    pub active_without_credentials: usize,
    pub any_batch: bool,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Step {
    Settings,
    Operators,
    Credentials,
    Batches,
}

impl Step {
    pub const ALL: [Self; 4] = [
        Self::Settings,
        Self::Operators,
        Self::Credentials,
        Self::Batches,
    ];

    pub fn title(self) -> &'static str {
        match self {
            Self::Settings => "Set the shop address and run settings",
            Self::Operators => "Add an active operator",
            Self::Credentials => "Save each active operator's login",
            Self::Batches => "Add a customer batch",
        }
    }

    /// The existing screen that completes this step.
    pub fn page(self) -> Page {
        match self {
            Self::Settings => Page::Settings,
            Self::Operators | Self::Credentials => Page::Operators,
            Self::Batches => Page::Batches,
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Status {
    Done,
    Todo,
    /// Not needed for a run in the current configuration.
    Optional,
}

impl Status {
    pub fn label(self) -> &'static str {
        match self {
            Self::Done => "Done",
            Self::Todo => "To do",
            Self::Optional => "Optional",
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Item {
    pub step: Step,
    pub status: Status,
    pub detail: String,
}

pub struct Checklist {
    pub items: Vec<Item>,
}

impl Checklist {
    pub fn done(&self) -> usize {
        self.items
            .iter()
            .filter(|item| item.status == Status::Done)
            .count()
    }

    /// True when every step is done or not needed.
    pub fn ready(&self) -> bool {
        self.items.iter().all(|item| item.status != Status::Todo)
    }

    /// The first step that still needs the owner.
    pub fn next(&self) -> Option<Step> {
        self.items
            .iter()
            .find(|item| item.status == Status::Todo)
            .map(|item| item.step)
    }
}

pub fn checklist(facts: &Facts) -> Checklist {
    let items = Step::ALL
        .into_iter()
        .map(|step| {
            let (status, detail) = match step {
                Step::Settings => settings(facts),
                Step::Operators => operators(facts),
                Step::Credentials => credentials(facts),
                Step::Batches => batches(facts),
            };
            Item {
                step,
                status,
                detail,
            }
        })
        .collect();
    Checklist { items }
}

fn settings(facts: &Facts) -> (Status, String) {
    if facts.shop_url_set {
        (
            Status::Done,
            format!(
                "Shop address is set (settings version {}).",
                facts.settings_version
            ),
        )
    } else {
        (
            Status::Todo,
            "Replace the placeholder shop address, then review headless mode, masking and pacing."
                .into(),
        )
    }
}

fn operators(facts: &Facts) -> (Status, String) {
    match (facts.active_operators, facts.inactive_operators) {
        (0, 0) => (
            Status::Todo,
            "No operator exists yet. Add one with its ID, name and table.".into(),
        ),
        (0, inactive) => (
            Status::Todo,
            format!("{inactive} operators exist but none is active. Activate one or add one."),
        ),
        (active, _) => (Status::Done, format!("{active} active operators.")),
    }
}

fn credentials(facts: &Facts) -> (Status, String) {
    // An operator without a saved login cannot run, so the step is done only
    // when at least one operator is active and every active one has a login.
    match (facts.active_operators, facts.active_without_credentials) {
        (0, _) => (
            Status::Todo,
            "Add an operator first, then save its login.".into(),
        ),
        (active, 0) => (
            Status::Done,
            format!("Every active operator ({active}) has a saved login."),
        ),
        (active, 1) => (
            Status::Todo,
            format!("1 of {active} active operators has no saved login."),
        ),
        (active, missing) => (
            Status::Todo,
            format!("{missing} of {active} active operators have no saved login."),
        ),
    }
}

fn batches(facts: &Facts) -> (Status, String) {
    if facts.any_batch {
        (Status::Done, "At least one customer batch exists.".into())
    } else if facts.database_queue {
        (
            Status::Optional,
            "The database queue is on, so runs can select customers without a batch.".into(),
        )
    } else {
        (
            Status::Todo,
            "Paste the customer numbers for an operator as a batch.".into(),
        )
    }
}

/// True when `raw` is an http(s) address with a host that is not a placeholder.
///
/// Migration `004-taskbot-app.sql` inserts `https://your-app.example` until the
/// owner replaces it. Any host under the reserved `.example` name counts as a
/// placeholder.
pub fn shop_url_set(raw: &str) -> bool {
    let Ok(url) = reqwest::Url::parse(raw) else {
        return false;
    };
    if !matches!(url.scheme(), "http" | "https") {
        return false;
    }
    let Some(host) = url.host_str() else {
        return false;
    };
    let host = host.trim_end_matches('.').to_ascii_lowercase();
    // `.example` is reserved (RFC 2606) and never a real shop.
    !(host.is_empty() || host == "example" || host.ends_with(".example"))
}
