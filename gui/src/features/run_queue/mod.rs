#[cfg(test)]
pub(crate) mod tests;
pub(crate) mod transport;
pub(crate) mod view;

use std::{
    collections::{BTreeMap, BTreeSet},
    sync::Arc,
};

use chrono::{DateTime, Utc};
use serde_json::{Value, json};
use uuid::Uuid;
use zeroize::Zeroizing;

use crate::{
    model::{MAX_BODY_BYTES, RunStatus},
    wire::{Batch, Operator, OutsideSales, Settings},
};

#[derive(Default)]
pub struct State {
    pub setup: Option<Setup>,
    pub review: Option<Review>,
    pub retry: Option<Arc<Submission>>,
    pub cancel: Option<Uuid>,
    pub result: Option<ResultRows>,
    pub notice: Option<String>,
    pub reconcile: bool,
    pub pending_submission: bool,
}

#[derive(Default)]
pub struct Draft {
    pub selected: BTreeSet<String>,
    pub server_all: bool,
    pub single: bool,
    pub batch_source: bool,
    /// The one batch chosen for each operator. Only the batch source reads it.
    pub batches: BTreeMap<String, Uuid>,
    pub cap: String,
    pub outside: bool,
    pub first_day: bool,
    pub sales: BTreeMap<String, SalesDraft>,
    pub numbers: BTreeMap<String, Zeroizing<String>>,
}

impl Draft {
    /// The form for these batches, one per operator. More than one makes them run together.
    pub fn for_batches(batches: BTreeMap<String, Uuid>) -> Self {
        Self {
            single: batches.len() == 1,
            batch_source: true,
            selected: batches.keys().cloned().collect(),
            batches,
            ..Default::default()
        }
    }

    /// Whether the API picks the operators. Named batches always name their operators.
    pub fn everyone(&self) -> bool {
        self.server_all && !self.single && !self.batch_source
    }
}

#[derive(Default)]
pub struct SalesDraft {
    pub inside: String,
    pub outside: String,
    pub closed: bool,
}

pub struct Setup {
    pub settings: Settings,
    pub operators: Vec<Operator>,
    pub batches: Vec<Batch>,
    pub read_at: DateTime<Utc>,
}

#[derive(PartialEq, Eq)]
pub struct Preview {
    pub version: u64,
    pub shop: String,
    pub operators: Vec<(String, String)>,
    pub batches: Vec<(String, Uuid, u64)>,
    /// How many operators the worker runs at the same time. None is no limit.
    pub parallel: Option<u64>,
    pub attention: BTreeSet<String>,
    /// The operators whose run stays queued at first, with what it waits for.
    pub waiting: BTreeMap<String, Waiting>,
    pub recovery_complete: bool,
    pub mode: Mode,
}

/// The sales that keep one operator's next run in the queue.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct Waiting {
    /// The owner must answer these in Recovery.
    pub undecided: usize,
    /// Their result is known. TaskBot records them without the owner.
    pub known: usize,
}

#[derive(Clone, Copy, PartialEq, Eq)]
pub enum Mode {
    Database,
    Batch,
    Input,
}

impl Mode {
    pub fn label(self) -> &'static str {
        match self {
            Self::Database => "Database queue",
            Self::Batch => "Batch",
            Self::Input => "Input batches",
        }
    }
}

pub struct Request {
    pub operator: Option<String>,
    pub ids: Option<BTreeSet<String>>,
    pub batches: BTreeMap<String, Uuid>,
    pub inline: BTreeSet<String>,
    pub mode: Mode,
    pub outside: bool,
    pub first_day: bool,
    pub cap: Option<u64>,
    pub sales: BTreeMap<String, OutsideSales>,
    pub body: Zeroizing<Vec<u8>>,
}

pub struct Review {
    pub request: Request,
    pub preview: Preview,
    /// When the preview was read. Outside `Preview`, which is compared before submission.
    pub checked_at: DateTime<Utc>,
}

pub struct Submission {
    pub review: Review,
    pub key: Uuid,
}

impl Submission {
    pub fn confirmed(review: Review) -> Self {
        Self {
            review,
            key: Uuid::new_v4(),
        }
    }
}

pub struct ResultRows {
    pub mode: Mode,
    pub replayed: bool,
    pub runs: Vec<(Uuid, String, RunStatus)>,
    pub skipped: Vec<(String, String)>,
}

pub enum Action {
    Open,
    Dismiss,
    Review,
    Confirm,
    Replay,
    Reconcile,
    AskCancel(Uuid),
    Cancel,
    ClearFilter,
}

impl Setup {
    pub fn mode(&self, draft: &Draft) -> Mode {
        if draft.batch_source {
            Mode::Batch
        } else {
            self.queue_mode(draft.single)
        }
    }

    /// The source besides a named batch.
    pub fn queue_mode(&self, single: bool) -> Mode {
        if single || self.settings.database_queue_enabled {
            Mode::Database
        } else {
            Mode::Input
        }
    }

    /// The open batches with pending items of one operator.
    pub fn runnable<'a>(&'a self, operator: &'a str) -> impl Iterator<Item = &'a Batch> {
        self.batches
            .iter()
            .filter(move |batch| batch.operator_id == operator && batch.pending_count > 0)
    }

    /// The batch chosen for this operator, only while it is this operator's and can run.
    pub fn chosen<'a>(&'a self, draft: &Draft, operator: &'a str) -> Option<&'a Batch> {
        let id = draft.batches.get(operator)?;
        self.runnable(operator).find(|batch| batch.batch_id == *id)
    }

    pub fn target<'a>(&'a self, draft: &'a Draft) -> impl Iterator<Item = &'a Operator> {
        self.operators.iter().filter(move |operator| {
            draft.everyone() || draft.selected.contains(&operator.operator_id)
        })
    }

    /// The choices as they stand in the form, for display only. It reads no customer number
    /// and calls nothing, so it can follow every edit.
    pub fn summary(&self, draft: &Draft) -> Vec<(&'static str, String)> {
        let mode = self.mode(draft);
        let mut rows = vec![(
            "Operators",
            if draft.everyone() {
                "Chosen by the API at start".into()
            } else {
                match self.target(draft).count() {
                    0 => "None selected".into(),
                    1 => self
                        .target(draft)
                        .map(|row| format!("{} ({})", row.display_name, row.operator_id))
                        .collect(),
                    count => format!("{count} selected"),
                }
            },
        )];
        rows.push(("Customers from", mode.label().into()));
        rows.push((
            "Item cap",
            match optional_count(&draft.cap, 1, 50_000) {
                Ok(None) => "All".into(),
                Ok(Some(cap)) => format!("{cap} per run"),
                Err(()) => "Not valid. Enter 1 to 50,000.".into(),
            },
        ));
        match mode {
            Mode::Database => {
                let area = if draft.outside { "Outside" } else { "Inside" };
                rows.push(("Area", area.into()));
                let first = if draft.first_day { "Yes" } else { "No" };
                rows.push(("First processing day", first.into()));
            }
            Mode::Batch => {
                let targets = self.target(draft).count();
                let pending: Vec<_> = self
                    .target(draft)
                    .filter_map(|row| self.chosen(draft, &row.operator_id))
                    .map(|batch| batch.pending_count)
                    .collect();
                let total: u64 = pending.iter().sum();
                rows.push((
                    "Batch",
                    match pending.len() {
                        0 => "None selected".into(),
                        1 if targets == 1 => format!("{total} pending when the form was read"),
                        chosen => format!(
                            "{chosen} of {targets} selected, {total} pending when the form was read"
                        ),
                    },
                ));
            }
            Mode::Input => {
                let inline = self
                    .target(draft)
                    .filter(|row| {
                        draft
                            .numbers
                            .get(&row.operator_id)
                            .is_some_and(|value| !value.is_empty())
                    })
                    .count();
                rows.push((
                    "Inline lists",
                    match inline {
                        0 => "None. Open batches are used.".into(),
                        count => format!("{count} operator{}", if count == 1 { "" } else { "s" }),
                    },
                ));
            }
        }
        rows
    }

    pub fn request(&self, draft: &Draft) -> Result<Request, &'static str> {
        let targets: Vec<_> = self.target(draft).collect();
        if targets.is_empty() || draft.single && targets.len() != 1 {
            return Err("Select the operator or operators to run.");
        }

        let cap = optional_count(&draft.cap, 1, 50_000)
            .map_err(|()| "Enter a cap from 1 to 50,000 or leave it blank.")?;
        let mode = self.mode(draft);
        let operator = draft.single.then(|| targets[0].operator_id.clone());
        let outside = mode == Mode::Database && draft.outside;
        let first_day = mode == Mode::Database && draft.first_day;
        let mut body = BTreeMap::<&str, Value>::new();
        if let Some(cap) = cap {
            body.insert("max_items", json!(cap));
        }
        let mut batches = BTreeMap::new();
        if mode == Mode::Batch {
            for row in &targets {
                let batch = self
                    .chosen(draft, &row.operator_id)
                    .ok_or("Select an open batch with pending items for each selected operator.")?;
                batches.insert(row.operator_id.clone(), batch.batch_id);
            }
        }
        if let Some(operator) = &operator {
            body.insert(
                "source",
                json!(if mode == Mode::Batch {
                    "batch"
                } else {
                    "database_queue"
                }),
            );
            if let Some(id) = batches.get(operator) {
                body.insert("batch_id", json!(id));
            }
        } else if mode == Mode::Batch {
            body.insert("batch_ids", json!(batches));
        }
        let ids = (!draft.single && !draft.everyone()).then(|| draft.selected.clone());
        if let Some(ids) = ids.as_ref().filter(|_| mode != Mode::Batch) {
            body.insert("operator_ids", json!(ids));
        }
        if mode == Mode::Database {
            body.insert("area", json!(if outside { "outside" } else { "inside" }));
            body.insert("first_processing_day", json!(first_day));
        }
        let mut sales = BTreeMap::new();
        if outside {
            for row in &targets {
                let sale = draft.sales.get(&row.operator_id);
                // In server-wide scope an omitted outside-sales row is skipped by the API.
                if draft.everyone()
                    && sale.is_none_or(|value| {
                        value.inside.is_empty() && value.outside.is_empty() && !value.closed
                    })
                {
                    continue;
                }
                let valid = |value: &str| optional_count(value, 0, u64::MAX).ok().flatten();
                let (inside, outside, closed) = sale
                    .and_then(|sale| {
                        Some((valid(&sale.inside)?, valid(&sale.outside)?, sale.closed))
                    })
                    .ok_or("Enter both monthly sales counts for each selected outside operator.")?;
                sales.insert(
                    row.operator_id.clone(),
                    OutsideSales {
                        inside,
                        outside,
                        closed,
                    },
                );
            }
            if let Some(id) = &operator {
                body.insert("outside_sales", json!(sales[id]));
            } else if !sales.is_empty() {
                body.insert("outside_sales", json!(sales));
            }
        }
        let mut numbers = BTreeMap::new();
        if mode == Mode::Input {
            for row in &targets {
                let id = &row.operator_id;
                if let Some(value) = draft.numbers.get(id).filter(|value| !value.is_empty()) {
                    if value.chars().count() > 900_000
                        || value.split(',').count() as u64 > self.settings.max_batch_size
                    {
                        return Err("An inline list exceeds the configured batch limit.");
                    }
                    numbers.insert(id, value.as_str());
                }
            }
        }
        // Serialize private input directly into a zeroizing buffer.
        #[derive(serde::Serialize)]
        struct Payload<'a> {
            #[serde(flatten)]
            fields: BTreeMap<&'static str, Value>,
            #[serde(skip_serializing_if = "BTreeMap::is_empty")]
            customer_numbers: BTreeMap<&'a String, &'a str>,
        }
        let inline = numbers.keys().map(|id| (*id).clone()).collect();
        let mut bytes = Zeroizing::new(Vec::new());
        serde_json::to_writer(
            &mut *bytes,
            &Payload {
                fields: body,
                customer_numbers: numbers,
            },
        )
        .expect("writing JSON to a byte buffer cannot fail");
        if bytes.len() > MAX_BODY_BYTES {
            return Err("The request exceeds the API body limit.");
        }
        Ok(Request {
            operator,
            ids,
            batches,
            inline,
            mode,
            outside,
            first_day,
            cap,
            sales,
            body: bytes,
        })
    }
}

fn optional_count(text: &str, min: u64, max: u64) -> Result<Option<u64>, ()> {
    if text.is_empty() {
        return Ok(None);
    }
    if !text.bytes().all(|byte| byte.is_ascii_digit()) {
        return Err(());
    }
    text.parse::<u64>()
        .ok()
        .filter(|value| (min..=max).contains(value))
        .map(Some)
        .ok_or(())
}
