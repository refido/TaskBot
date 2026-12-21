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
    pub batch_id: Option<Uuid>,
    pub cap: String,
    pub outside: bool,
    pub first_day: bool,
    pub sales: BTreeMap<String, SalesDraft>,
    pub numbers: BTreeMap<String, Zeroizing<String>>,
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
    pub attention: BTreeSet<String>,
    pub recovery_complete: bool,
    pub mode: Mode,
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
    pub batch: Option<Uuid>,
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
        if draft.single {
            if draft.batch_source {
                Mode::Batch
            } else {
                Mode::Database
            }
        } else if self.settings.database_queue_enabled {
            Mode::Database
        } else {
            Mode::Input
        }
    }

    pub fn target<'a>(&'a self, draft: &'a Draft) -> impl Iterator<Item = &'a Operator> {
        self.operators.iter().filter(move |operator| {
            (!draft.single && draft.server_all) || draft.selected.contains(&operator.operator_id)
        })
    }

    /// The choices as they stand in the form, for display only. It reads no customer number
    /// and calls nothing, so it can follow every edit.
    pub fn summary(&self, draft: &Draft) -> Vec<(&'static str, String)> {
        let mode = self.mode(draft);
        let mut rows = vec![(
            "Operators",
            if !draft.single && draft.server_all {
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
                let batch = self.batches.iter().find(|batch| {
                    Some(batch.batch_id) == draft.batch_id
                        && draft.selected.contains(&batch.operator_id)
                });
                rows.push((
                    "Batch",
                    batch.map_or_else(
                        || "None selected".into(),
                        |batch| format!("{} pending when the form was read", batch.pending_count),
                    ),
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
        let mut batch = None;
        if let Some(operator) = &operator {
            body.insert(
                "source",
                json!(if mode == Mode::Batch {
                    "batch"
                } else {
                    "database_queue"
                }),
            );
            if mode == Mode::Batch {
                let id = draft
                    .batch_id
                    .filter(|id| {
                        self.batches.iter().any(|batch| {
                            batch.batch_id == *id
                                && batch.operator_id == *operator
                                && batch.pending_count > 0
                        })
                    })
                    .ok_or("Select an open batch with pending items for this operator.")?;
                batch = Some(id);
                body.insert("batch_id", json!(id));
            }
        }
        let ids = (!draft.single && !draft.server_all).then(|| draft.selected.clone());
        if let Some(ids) = &ids {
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
                if draft.server_all
                    && !draft.single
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
            batch,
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
