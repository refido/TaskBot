use std::collections::BTreeMap;

use chrono::{DateTime, Utc};
use serde::Deserialize;
use zeroize::Zeroizing;

pub type Metrics = BTreeMap<String, serde_json::Number>;
const FINAL_ATTEMPTS: u8 = 3;

#[derive(Deserialize)]
pub struct RekapShadow {
    pub counts: Metrics,
    pub reason_counts: Metrics,
    pub rereads: u64,
    pub max_visible_after_seconds: Option<f64>,
}

#[derive(Deserialize)]
pub struct Snapshot {
    pub running: bool,
    pub last_updated_at: Option<DateTime<Utc>>,
    pub progress: Metrics,
    pub counts: Metrics,
    pub summary: Metrics,
    pub performance: Metrics,
    pub puzzle_metrics: Metrics,
    pub breakdown_by_status: BTreeMap<String, Metrics>,
    pub skip_reasons: Metrics,
    pub error_metrics: Metrics,
    pub error_frequency: Metrics,
    pub error_labels: Metrics,
    pub retry_counts: Metrics,
    pub retry_by_process: Metrics,
    pub retry_by_trigger: Metrics,
    pub workflow_counts: Metrics,
    pub parsing_failures: Metrics,
    pub parsing_failure_reasons: Metrics,
    pub customer_groups: BTreeMap<String, usize>,
    pub rekap_shadow: Option<RekapShadow>,
    pub rekap_policy: Option<super::rekap_policy::RekapPolicy>,
}

#[derive(Default)]
pub struct State {
    pub snapshot: Option<Box<Snapshot>>,
    pub stale: bool,
    pub not_ready: bool,
    pub final_read: bool,
    pub unavailable: bool,
    pub selection: Option<Selection>,
    pub page: Option<Page>,
    pub page_unavailable: bool,
    pub page_current: bool,
    pub reveal: bool,
    etag: Option<String>,
    page_etag: Option<String>,
    final_failures: u8,
}

#[derive(Clone, PartialEq, Eq)]
pub struct Selection {
    pub group: String,
    pub offset: usize,
}

pub enum Action {
    Open(String),
    Close,
    Offset(usize),
    Reveal(bool),
}

pub struct Request {
    pub read_snapshot: bool,
    pub etag: Option<String>,
    pub page: Option<(Selection, Option<String>)>,
}

impl Default for Request {
    fn default() -> Self {
        State::default().request()
    }
}

pub enum Response<T> {
    Updated(T, String),
    Unchanged,
    NotReady,
    Unavailable,
    Failed,
}

#[derive(Default)]
pub struct Update {
    pub snapshot: Option<Response<Box<Snapshot>>>,
    pub page: Option<Response<Page>>,
    pub terminal: bool,
}

impl Update {
    /// The settings that the customer page in this answer was read under.
    pub fn settings_version(&self) -> Option<u64> {
        match &self.page {
            Some(Response::Updated(page, _)) => Some(page.settings_version),
            _ => None,
        }
    }
}

#[derive(Deserialize)]
pub struct WirePage {
    pub run_id: uuid::Uuid,
    pub group: String,
    pub offset: usize,
    pub total: usize,
    pub allows_reveal: bool,
    pub settings_version: u64,
    pub customers: Vec<String>,
}

pub struct Page {
    pub offset: usize,
    pub total: usize,
    pub allows_reveal: bool,
    pub settings_version: u64,
    pub customers: Vec<Option<Zeroizing<String>>>,
}

impl Page {
    pub fn from_wire(wire: WirePage) -> Self {
        Self {
            offset: wire.offset,
            total: wire.total,
            allows_reveal: wire.allows_reveal,
            settings_version: wire.settings_version,
            customers: wire
                .customers
                .into_iter()
                .map(|value| {
                    let value = Zeroizing::new(value);
                    (wire.allows_reveal
                        && value.len() == 16
                        && value.bytes().all(|byte| byte.is_ascii_digit()))
                    .then_some(value)
                })
                .collect(),
        }
    }
}

impl State {
    pub fn request(&self) -> Request {
        Request {
            read_snapshot: !self.final_read && self.final_failures < FINAL_ATTEMPTS,
            etag: self.etag.clone(),
            page: self
                .selection
                .clone()
                .map(|selection| (selection, self.page_etag.clone())),
        }
    }

    pub fn apply(&mut self, update: Update) {
        if let Some(snapshot) = update.snapshot {
            let success = matches!(snapshot, Response::Updated(_, _) | Response::Unchanged);
            if update.terminal {
                self.final_read = success;
                if !success {
                    self.final_failures += 1;
                }
            }
            self.unavailable =
                matches!(snapshot, Response::Unavailable) || self.final_failures == FINAL_ATTEMPTS;
            self.not_ready = matches!(snapshot, Response::NotReady) && !self.unavailable;
            self.stale = !success;
            if self.stale {
                self.reveal = false;
            }
            if let Response::Updated(data, etag) = snapshot {
                self.snapshot = Some(data);
                self.etag = Some(etag);
            }
        }
        match update.page {
            Some(Response::Updated(page, etag)) => {
                self.reveal &= page.allows_reveal
                    && self
                        .page
                        .as_ref()
                        .is_some_and(|previous| previous.settings_version == page.settings_version);
                self.page = Some(page);
                self.page_etag = Some(etag);
                self.page_unavailable = false;
                self.page_current = true;
            }
            Some(Response::Failed | Response::NotReady | Response::Unavailable) => {
                self.page_failed()
            }
            Some(Response::Unchanged) => {
                self.page_unavailable = false;
                self.page_current = true;
            }
            None => {}
        }
    }

    /// The API masks numbers now. The page stays, and its next read is a full one.
    pub fn drop_numbers(&mut self) {
        self.reveal = false;
        self.page_etag = None;
        if let Some(page) = &mut self.page {
            page.allows_reveal = false;
            page.customers.iter_mut().for_each(|number| *number = None);
        }
    }

    pub fn fast_refresh(&self) -> bool {
        self.selection.is_some()
            || (!self.final_read && (1..FINAL_ATTEMPTS).contains(&self.final_failures))
    }

    pub fn page_failed(&mut self) {
        self.reveal = false;
        self.page = None;
        self.page_etag = None;
        self.page_unavailable = true;
        self.page_current = false;
    }

    pub fn change_selection(&mut self, selection: Option<Selection>) {
        self.selection = selection;
        self.page_failed();
        self.page_unavailable = false;
    }
}
