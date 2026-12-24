#[cfg(test)]
mod tests;
pub(crate) mod transport;
pub(crate) mod view;

use chrono::{DateTime, NaiveDate, Utc};
use zeroize::{Zeroize, Zeroizing};

use crate::model::{Page, Problem};

pub const PAGE_SIZE: usize = 100;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum View {
    Queue { first_processing_day: bool },
    Daily { day: NaiveDate, offset: usize },
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Query {
    pub operator: Option<String>,
    pub view: View,
}

#[derive(Default)]
pub struct Browse {
    pub operator: Option<String>,
    pub first_processing_day: bool,
    pub day: Option<NaiveDate>,
    pub offset: usize,
    pub reveal: bool,
}

pub enum Action {
    Operator(String),
    FirstDay(bool),
    ApplyDay,
    StepDay(bool),
    Page(bool),
    Refresh,
    Reveal(bool),
}

pub fn is_customer_page(page: Page) -> bool {
    matches!(page, Page::QueuePreview | Page::DailyList)
}

pub struct ResultPage {
    pub operators: Vec<crate::read::Operator>,
    pub operator: Option<String>,
    pub settings_version: u64,
    pub allows_reveal: bool,
    /// Why some or all numbers on this page stay hidden, read before they were cleared.
    pub numbers: crate::number_visibility::Page,
    pub result: Result<Option<Rows>, Problem>,
}

impl ResultPage {
    /// The API masks numbers now, so the ones from before must go.
    pub fn drop_numbers(&mut self) {
        self.allows_reveal = false;
        self.numbers.masked = true;
        if let Ok(Some(rows)) = &mut self.result {
            forget_numbers(&mut rows.rows);
        }
    }
}

pub struct Rows {
    pub day: NaiveDate,
    pub total: usize,
    pub eligible: Option<usize>,
    pub rows: Vec<Row>,
}

// Customer rows are intentionally neither Debug nor serializable.
pub struct Row {
    pub nik: Zeroizing<String>,
    pub name: Option<Zeroizing<String>>,
    pub updated_at: Option<DateTime<Utc>>,
    pub status_description: Option<String>,
    pub status_code: Option<i64>,
    pub last_transaction_at: Option<DateTime<Utc>>,
    pub quota: Option<i64>,
    pub position: Option<usize>,
    pub reason: Option<String>,
}

pub fn forget_numbers<'a>(rows: impl IntoIterator<Item = &'a mut Row>) {
    for row in rows {
        row.nik.zeroize();
    }
}

impl Row {
    pub fn has_full_nik(&self) -> bool {
        self.nik.len() == 16 && self.nik.bytes().all(|digit| digit.is_ascii_digit())
    }

    pub fn nik_label(&self, reveal: bool) -> &str {
        crate::number_visibility::cell(&self.nik, reveal)
    }
}
