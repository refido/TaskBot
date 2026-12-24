#[cfg(test)]
mod tests;
pub(crate) mod transport;
pub(crate) mod view;

use std::{collections::BTreeMap, fmt, sync::Arc, time::Duration};

use chrono::{Datelike, NaiveDate};
use serde::{Deserialize, Serialize};
use zeroize::{Zeroize, Zeroizing};

use crate::{customer, model::Problem, wire};

pub const LIMIT: usize = 100;
pub const NUMBER_INPUT_BYTES: usize = 4096;
pub const REVEAL_DURATION: Duration = Duration::from_secs(10);
pub type Issues = BTreeMap<&'static str, &'static str>;

#[derive(Clone, Default)]
pub struct Numbers(Arc<Zeroizing<String>>);

impl PartialEq for Numbers {
    fn eq(&self, other: &Self) -> bool {
        Arc::ptr_eq(&self.0, &other.0)
    }
}

impl Eq for Numbers {}

impl fmt::Debug for Numbers {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str("Numbers(<masked>)")
    }
}

impl Numbers {
    pub fn replace(&mut self, raw: Zeroizing<String>) -> Result<(), &'static str> {
        if raw.len() > NUMBER_INPUT_BYTES {
            return Err("Paste up to 4,096 bytes, including separators.");
        }
        let numbers = Self(Arc::new(raw));
        if numbers.values().count() > LIMIT {
            return Err("Paste up to 100 customer numbers.");
        }
        if numbers
            .values()
            .any(|number| number.len() != 16 || !number.bytes().all(|byte| byte.is_ascii_digit()))
        {
            return Err("Use exactly 16 digits per customer number.");
        }
        *self = numbers;
        Ok(())
    }

    pub fn values(&self) -> impl Iterator<Item = &str> {
        self.0
            .split(|ch: char| ch == ',' || ch.is_whitespace())
            .filter(|part| !part.is_empty())
    }
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Area {
    #[default]
    All,
    Inside,
    Outside,
}

impl Area {
    pub const CHOICES: [(Self, &'static str); 3] = [
        (Self::All, "All areas"),
        (Self::Inside, "Inside Lowokwaru"),
        (Self::Outside, "Outside Lowokwaru"),
    ];
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Sort {
    #[default]
    UpdatedNewest,
    UpdatedOldest,
    MaxQuotaAsc,
}

impl Sort {
    pub const CHOICES: [(Self, &'static str); 3] = [
        (Self::UpdatedNewest, "Newest update first"),
        (Self::UpdatedOldest, "Oldest update first"),
        (Self::MaxQuotaAsc, "Lowest max quota first"),
    ];
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
pub struct Filters {
    #[serde(skip_serializing_if = "Option::is_none")]
    operator_ids: Option<[String; 1]>,
    area: Area,
    #[serde(skip_serializing_if = "Vec::is_empty")]
    statuses: Vec<String>,
    #[serde(skip_serializing_if = "Vec::is_empty")]
    exclude_statuses: Vec<String>,
    #[serde(skip_serializing_if = "Vec::is_empty")]
    status_codes: Vec<i32>,
    #[serde(skip_serializing_if = "Option::is_none")]
    quota_min: Option<i32>,
    #[serde(skip_serializing_if = "Option::is_none")]
    quota_max: Option<i32>,
    #[serde(skip_serializing_if = "Option::is_none")]
    max_quota_min: Option<i32>,
    #[serde(skip_serializing_if = "Option::is_none")]
    max_quota_max: Option<i32>,
    #[serde(skip_serializing_if = "Option::is_none")]
    updated_from: Option<NaiveDate>,
    #[serde(skip_serializing_if = "Option::is_none")]
    updated_to: Option<NaiveDate>,
    sort: Sort,
    pub limit: usize,
    pub offset: usize,
}

#[derive(Default)]
pub struct Draft {
    pub operator: Option<String>,
    pub area: Area,
    pub status_lookup: String,
    pub statuses: String,
    pub exclude_statuses: String,
    pub blank_status: bool,
    pub exclude_blank: bool,
    pub status_codes: String,
    pub quota_min: String,
    pub quota_max: String,
    pub max_quota_min: String,
    pub max_quota_max: String,
    pub updated_from: String,
    pub updated_to: String,
    pub sort: Sort,
    pub numbers: Numbers,
}

fn optional<T>(
    raw: &str,
    parse: impl FnOnce(&str) -> Option<T>,
    key: &'static str,
    hint: &'static str,
    issues: &mut Issues,
) -> Option<T> {
    if raw.trim().is_empty() {
        return None;
    }
    let result = parse(raw.trim());
    if result.is_none() {
        issues.insert(key, hint);
    }
    result
}

fn day(raw: &str) -> Option<NaiveDate> {
    let day: NaiveDate = raw.parse().ok()?;
    (day.to_string() == raw && (1..=9999).contains(&day.year())).then_some(day)
}

fn statuses(raw: &str, blank: bool, key: &'static str, issues: &mut Issues) -> Vec<String> {
    let mut values: Vec<_> = raw
        .lines()
        .filter(|value| !value.is_empty())
        .take(LIMIT + 1)
        .map(str::to_owned)
        .collect();
    if blank {
        values.push(String::new());
    }
    if values.len() > LIMIT
        || values
            .iter()
            .any(|value| value.contains('\0') || value.chars().count() > 200)
    {
        issues.insert(key, "Use up to 100 descriptions of at most 200 characters.");
    }
    values
}

impl Draft {
    pub fn filters(&self, offset: usize) -> Result<Filters, Issues> {
        let mut issues = Issues::new();
        let statuses_in = statuses(&self.statuses, self.blank_status, "statuses", &mut issues);
        let statuses_out = statuses(
            &self.exclude_statuses,
            self.exclude_blank,
            "exclude_statuses",
            &mut issues,
        );
        let mut codes = Vec::new();
        for value in self
            .status_codes
            .split(|ch: char| ch == ',' || ch.is_ascii_whitespace())
            .filter(|value| !value.is_empty())
        {
            match value.parse::<i32>() {
                Ok(code) if codes.len() < LIMIT => codes.push(code),
                _ => {
                    issues.insert("status_codes", "Use up to 100 whole status codes.");
                    break;
                }
            }
        }
        let mut integer = |raw, field| {
            optional(
                raw,
                |text| text.parse::<i32>().ok(),
                field,
                "Enter a whole number in the 32-bit range.",
                &mut issues,
            )
        };
        let (quota_min, quota_max) = (
            integer(&self.quota_min, "quota_min"),
            integer(&self.quota_max, "quota_max"),
        );
        let (max_quota_min, max_quota_max) = (
            integer(&self.max_quota_min, "max_quota_min"),
            integer(&self.max_quota_max, "max_quota_max"),
        );
        let updated_from = optional(
            &self.updated_from,
            day,
            "updated_from",
            "Use YYYY-MM-DD (WIB).",
            &mut issues,
        );
        let updated_to = optional(
            &self.updated_to,
            day,
            "updated_to",
            "Use YYYY-MM-DD (WIB).",
            &mut issues,
        );
        for (invalid, field) in [
            (
                quota_min.zip(quota_max).is_some_and(|(min, max)| min > max),
                "quota_max",
            ),
            (
                max_quota_min
                    .zip(max_quota_max)
                    .is_some_and(|(min, max)| min > max),
                "max_quota_max",
            ),
            (
                updated_from
                    .zip(updated_to)
                    .is_some_and(|(min, max)| min > max),
                "updated_to",
            ),
        ] {
            if invalid {
                issues.insert(field, "The upper bound must be at least the lower bound.");
            }
        }
        if !issues.is_empty() {
            return Err(issues);
        }
        Ok(Filters {
            operator_ids: self.operator.clone().map(|id| [id]),
            area: self.area,
            statuses: statuses_in,
            exclude_statuses: statuses_out,
            status_codes: codes,
            quota_min,
            quota_max,
            max_quota_min,
            max_quota_max,
            updated_from,
            updated_to,
            sort: self.sort,
            limit: LIMIT,
            offset,
        })
    }
}

/// One active filter the owner can remove on its own.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Filter {
    Operator,
    Area,
    Include,
    Exclude,
    Codes,
    Quota,
    MaxQuota,
    UpdatedFrom,
    UpdatedTo,
    Numbers,
}

fn bounds(name: &str, min: &str, max: &str) -> Option<String> {
    match (min.trim(), max.trim()) {
        ("", "") => None,
        (min, "") => Some(format!("{name} from {min}")),
        ("", max) => Some(format!("{name} up to {max}")),
        (min, max) => Some(format!("{name} {min} to {max}")),
    }
}

fn list(name: &str, raw: &str, blank: bool) -> Option<String> {
    let mut values = raw.lines().filter(|line| !line.is_empty());
    let first = values.next().or(blank.then_some("blank status"))?;
    let more = values.count() + usize::from(blank && !raw.trim().is_empty());
    let first: String = first.chars().take(40).collect();
    Some(if more == 0 {
        format!("{name}: {first}")
    } else {
        format!("{name}: {first} and {more} more")
    })
}

impl Draft {
    /// The filters in use, in form order. Customer numbers appear only as a count.
    pub fn active(&self) -> Vec<(Filter, String)> {
        let text = |name: &str, raw: &str| {
            let raw = raw.trim();
            (!raw.is_empty())
                .then(|| format!("{name} {}", raw.chars().take(40).collect::<String>()))
        };
        let area = Area::CHOICES
            .iter()
            .find(|(area, _)| *area == self.area && *area != Area::All);
        let count = self.numbers.values().count();
        [
            (Filter::Operator, self.operator.clone()),
            (Filter::Area, area.map(|(_, label)| (*label).to_owned())),
            (
                Filter::Include,
                list("Include", &self.statuses, self.blank_status),
            ),
            (
                Filter::Exclude,
                list("Exclude", &self.exclude_statuses, self.exclude_blank),
            ),
            (Filter::Codes, text("Codes", &self.status_codes)),
            (
                Filter::Quota,
                bounds("Quota", &self.quota_min, &self.quota_max),
            ),
            (
                Filter::MaxQuota,
                bounds("Max quota", &self.max_quota_min, &self.max_quota_max),
            ),
            (
                Filter::UpdatedFrom,
                text("Updated from", &self.updated_from),
            ),
            (Filter::UpdatedTo, text("Updated to", &self.updated_to)),
            (
                Filter::Numbers,
                (count > 0)
                    .then(|| format!("{count} pasted number{}", if count == 1 { "" } else { "s" })),
            ),
        ]
        .into_iter()
        .filter_map(|(filter, text)| Some((filter, text?)))
        .collect()
    }

    pub fn remove(&mut self, filter: Filter) {
        match filter {
            Filter::Operator => self.operator = None,
            Filter::Area => self.area = Area::All,
            Filter::Include => {
                self.statuses.clear();
                self.blank_status = false;
            }
            Filter::Exclude => {
                self.exclude_statuses.clear();
                self.exclude_blank = false;
            }
            Filter::Codes => self.status_codes.clear(),
            Filter::Quota => {
                self.quota_min.clear();
                self.quota_max.clear();
            }
            Filter::MaxQuota => {
                self.max_quota_min.clear();
                self.max_quota_max.clear();
            }
            Filter::UpdatedFrom => self.updated_from.clear(),
            Filter::UpdatedTo => self.updated_to.clear(),
            Filter::Numbers => self.numbers = Default::default(),
        }
    }

    /// The typed dates, when they are complete. The calendar uses them as its limits.
    pub fn updated_range(&self) -> (Option<NaiveDate>, Option<NaiveDate>) {
        (day(self.updated_from.trim()), day(self.updated_to.trim()))
    }
}

#[derive(Clone, Copy)]
pub enum Preset {
    Outside,
    Both,
    Number,
    Quota,
    Status,
    Recent,
}

pub enum Action {
    Remove(Filter),
    /// Back to an empty form: filters, pasted numbers and old results go, nothing is sent.
    Reset,
    Edited,
    Paste,
    ClearNumbers,
    Preset(Preset),
    Search,
    Page(bool),
    Refresh,
    Counts,
    Reveal(bool),
    Operators,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Query {
    Operators,
    Rows(Filters, Numbers),
    Counts,
    Reveal(u64),
}

pub enum Reply {
    Operators(Vec<(String, String)>),
    Rows(Records),
    Counts(StatusCounts),
    Reveal(bool),
    Invalid(Issues),
}

#[derive(Default)]
pub struct State {
    pub operators: Vec<(String, String)>,
    pub records: Option<Records>,
    pub counts: Option<StatusCounts>,
    pub issues: Issues,
    pub problem: Option<Problem>,
    pub busy: bool,
    pub stale: bool,
    pub reveal: bool,
    pub reveal_until: Option<Duration>,
}

impl State {
    /// The API masks numbers now, so the ones from before must go.
    pub fn drop_numbers(&mut self) {
        self.reveal = false;
        self.reveal_until = None;
        if let Some(page) = &mut self.records {
            page.clear_numbers();
            page.masked = true;
        }
    }
}

pub struct Records {
    pub rows: Vec<Row>,
    pub offset: usize,
    pub total: usize,
    pub settings_version: u64,
    pub allows_reveal: bool,
    /// Customer-number masking was on in Settings when this page was read.
    pub masked: bool,
}

impl Records {
    pub fn clear_numbers(&mut self) {
        self.allows_reveal = false;
        for row in &mut self.rows {
            row.customer.nik.zeroize();
        }
    }
}

pub struct Row {
    pub source_table: String,
    pub customer: customer::Row,
}

#[derive(Deserialize)]
pub struct WireRow {
    pub source_table: String,
    #[serde(flatten)]
    pub customer: wire::CustomerState,
}

#[derive(Deserialize)]
pub struct WireRecords {
    pub rows: Vec<WireRow>,
    pub limit: usize,
    pub offset: usize,
    pub total: usize,
}

#[derive(Deserialize)]
pub struct StatusCounts {
    pub totals: BTreeMap<String, u64>,
    pub groups: Vec<StatusGroup>,
}

#[derive(Deserialize)]
pub struct StatusGroup {
    pub source_table: String,
    pub operator: Option<String>,
    pub conflict: Option<bool>,
    pub status_code: Option<i64>,
    pub status_description: Option<String>,
    pub count: u64,
}
