//! DTOs for the Phase 1–3 contract. Phase 1 dispatches only dashboard reads.
//! The future-screen DTOs are exercised independently of GUI dispatch.
#![allow(
    dead_code,
    reason = "Phase 2 and 3 DTOs are reserved for their screens"
)]

use chrono::{DateTime, NaiveDate, Utc};
use serde::{Deserialize, Deserializer, Serialize};
use serde_json::Value;
use std::collections::BTreeMap;
use uuid::Uuid;

type Instant = DateTime<Utc>;

fn nullable<'de, D: Deserializer<'de>, T: Deserialize<'de>>(d: D) -> Result<Option<T>, D::Error> {
    Option::deserialize(d)
}

#[derive(Deserialize)]
pub struct CustomerState {
    #[serde(deserialize_with = "customer_text")]
    pub nik: zeroize::Zeroizing<String>,
    #[serde(deserialize_with = "nullable_customer_text")]
    pub name: Option<zeroize::Zeroizing<String>>,
    #[serde(deserialize_with = "nullable")]
    pub updated_at: Option<Instant>,
    #[serde(deserialize_with = "nullable")]
    pub status_description: Option<String>,
    #[serde(deserialize_with = "nullable")]
    pub status_code: Option<i64>,
    #[serde(deserialize_with = "nullable")]
    pub last_transaction_at: Option<Instant>,
    #[serde(deserialize_with = "nullable")]
    pub quota: Option<i64>,
}

pub(crate) fn customer_text<'de, D: Deserializer<'de>>(
    d: D,
) -> Result<zeroize::Zeroizing<String>, D::Error> {
    String::deserialize(d).map(Into::into)
}

fn nullable_customer_text<'de, D: Deserializer<'de>>(
    d: D,
) -> Result<Option<zeroize::Zeroizing<String>>, D::Error> {
    nullable::<D, String>(d).map(|text| text.map(Into::into))
}

#[derive(Deserialize)]
pub struct QueuePreviewRow {
    #[serde(flatten)]
    pub customer: CustomerState,
    #[serde(deserialize_with = "nullable")]
    pub position: Option<usize>,
    pub reason: String,
}

#[derive(Deserialize)]
pub struct QueuePreview {
    pub business_day: NaiveDate,
    pub first_processing_day: bool,
    pub eligible_count: usize,
    pub total_count: usize,
    pub rows: Vec<QueuePreviewRow>,
}

#[derive(Deserialize)]
pub struct DailyCustomers {
    pub day: NaiveDate,
    pub limit: usize,
    pub offset: usize,
    pub total: usize,
    pub rows: Vec<CustomerState>,
}

#[derive(Serialize, Deserialize)]
pub struct Health {
    pub status: HealthStatus,
}

#[derive(Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum HealthStatus {
    Ok,
}

#[derive(Deserialize)]
pub struct ErrorEnvelope {
    pub error: ErrorBody,
}

#[derive(Deserialize)]
pub struct ErrorBody {
    pub code: String,
    pub message: String,
    #[serde(default)]
    pub items: Vec<ErrorItem>,
    /// From the `Retry-After` header, not from the body.
    #[serde(skip)]
    pub retry_after: Option<std::time::Duration>,
}

#[derive(Deserialize)]
pub struct ErrorItem {
    pub position: Option<u64>,
    pub field: Option<String>,
    pub reason: String,
}

#[derive(Clone, Serialize, Deserialize)]
pub struct Operator {
    pub operator_id: String,
    pub display_name: String,
    pub legacy_table: String,
    pub active: bool,
    pub has_credentials: bool,
    #[serde(deserialize_with = "nullable")]
    pub credentials_updated_at: Option<Instant>,
    pub created_at: Instant,
    pub updated_at: Instant,
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct OperatorCreate {
    pub operator_id: String,
    pub display_name: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub legacy_table: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub active: Option<bool>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub email: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub pin: Option<String>,
}

#[derive(Default, Serialize, Deserialize)]
pub struct OperatorPatch {
    #[serde(skip_serializing_if = "Option::is_none")]
    pub display_name: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub legacy_table: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub active: Option<bool>,
}

#[derive(Serialize, Deserialize)]
pub struct Credentials {
    pub email: String,
    pub pin: String,
}

#[derive(Serialize, Deserialize)]
pub struct OperatorDeleted {
    pub operator_id: String,
    pub result: OperatorDeleteResult,
}

#[derive(Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum OperatorDeleteResult {
    Deleted,
    Deactivated,
}

#[derive(Clone, Serialize, Deserialize)]
pub struct Settings {
    pub url_application: String,
    pub headless: bool,
    pub mask_nik: bool,
    #[serde(deserialize_with = "nullable")]
    pub max_concurrent_accounts: Option<u64>,
    pub customer_update_min_interval_seconds: f64,
    pub customer_update_jitter_seconds: f64,
    pub max_batch_size: u64,
    pub batch_retention_days: u64,
    pub max_attempts: u64,
    pub database_queue_enabled: bool,
    // `null` without migration 013. An older API does not send these six at all.
    #[serde(default)]
    pub wait_puzzle_result_seconds: Option<f64>,
    #[serde(default)]
    pub wait_puzzle_image_seconds: Option<f64>,
    #[serde(default)]
    pub wait_sale_result_seconds: Option<f64>,
    #[serde(default)]
    pub wait_login_stock_seconds: Option<f64>,
    #[serde(default)]
    pub wait_ranges: Vec<WaitRange>,
    /// Only in the answer to a change.
    #[serde(default)]
    pub warnings: Vec<SettingWarning>,
    pub version: u64,
    pub updated_at: Instant,
}

#[derive(Clone, Serialize, Deserialize)]
pub struct WaitRange {
    pub field: String,
    pub default_seconds: f64,
    pub slow_from_seconds: f64,
    pub slow_to_seconds: f64,
    pub maximum_seconds: f64,
}

/// An invalid value was replaced. The API never repeats that value.
#[derive(Clone, Serialize, Deserialize)]
pub struct SettingWarning {
    pub field: String,
    pub reason: String,
    pub used_seconds: f64,
}

fn supplied<'de, D: Deserializer<'de>, T: Deserialize<'de>>(d: D) -> Result<Option<T>, D::Error> {
    T::deserialize(d).map(Some)
}

#[derive(Default, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct SettingsPatch {
    #[serde(
        default,
        deserialize_with = "supplied",
        skip_serializing_if = "Option::is_none"
    )]
    pub url_application: Option<String>,
    #[serde(
        default,
        deserialize_with = "supplied",
        skip_serializing_if = "Option::is_none"
    )]
    pub headless: Option<bool>,
    #[serde(
        default,
        deserialize_with = "supplied",
        skip_serializing_if = "Option::is_none"
    )]
    pub mask_nik: Option<bool>,
    #[serde(
        default,
        deserialize_with = "supplied",
        skip_serializing_if = "Option::is_none"
    )]
    pub max_concurrent_accounts: Option<Option<u64>>,
    #[serde(
        default,
        deserialize_with = "supplied",
        skip_serializing_if = "Option::is_none"
    )]
    pub customer_update_min_interval_seconds: Option<f64>,
    #[serde(
        default,
        deserialize_with = "supplied",
        skip_serializing_if = "Option::is_none"
    )]
    pub customer_update_jitter_seconds: Option<f64>,
    #[serde(
        default,
        deserialize_with = "supplied",
        skip_serializing_if = "Option::is_none"
    )]
    pub max_batch_size: Option<u64>,
    #[serde(
        default,
        deserialize_with = "supplied",
        skip_serializing_if = "Option::is_none"
    )]
    pub batch_retention_days: Option<u64>,
    #[serde(
        default,
        deserialize_with = "supplied",
        skip_serializing_if = "Option::is_none"
    )]
    pub max_attempts: Option<u64>,
    #[serde(
        default,
        deserialize_with = "supplied",
        skip_serializing_if = "Option::is_none"
    )]
    pub database_queue_enabled: Option<bool>,
    // `null` asks for the default: the text in the form was not a number.
    #[serde(
        default,
        deserialize_with = "supplied",
        skip_serializing_if = "Option::is_none"
    )]
    pub wait_puzzle_result_seconds: Option<Option<f64>>,
    #[serde(
        default,
        deserialize_with = "supplied",
        skip_serializing_if = "Option::is_none"
    )]
    pub wait_puzzle_image_seconds: Option<Option<f64>>,
    #[serde(
        default,
        deserialize_with = "supplied",
        skip_serializing_if = "Option::is_none"
    )]
    pub wait_sale_result_seconds: Option<Option<f64>>,
    #[serde(
        default,
        deserialize_with = "supplied",
        skip_serializing_if = "Option::is_none"
    )]
    pub wait_login_stock_seconds: Option<Option<f64>>,
}

#[derive(Serialize, Deserialize)]
pub struct SettingsChange {
    pub version: u64,
    pub changed_at: Instant,
    pub changes: BTreeMap<String, BTreeMap<String, Value>>,
}

#[derive(Serialize, Deserialize)]
pub struct BatchCreate<'a> {
    pub customer_numbers: &'a str,
}

#[derive(Clone, Serialize, Deserialize, Default)]
#[serde(default)]
pub struct BatchCounts {
    pub pending: u64,
    pub in_run: u64,
    pub done: u64,
    pub skipped: u64,
    pub skip_reasons: BTreeMap<String, u64>,
    pub outcomes: BTreeMap<String, u64>,
}

#[derive(Clone, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum BatchStatus {
    Open,
    Finished,
    Expired,
}

#[derive(Clone, Serialize, Deserialize)]
pub struct Batch {
    pub batch_id: Uuid,
    pub operator_id: String,
    pub status: BatchStatus,
    pub total_count: u64,
    pub pending_count: u64,
    pub counts: BatchCounts,
    pub submitted_at: Instant,
    pub last_activity_at: Instant,
    #[serde(deserialize_with = "nullable")]
    pub finished_at: Option<Instant>,
}

#[derive(Clone, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum BatchItemState {
    Pending,
    InRun,
    Done,
    Skipped,
    /// The sale stayed Unverified under Rekap settlement; never retried.
    Held,
}

#[derive(Clone, Serialize, Deserialize)]
pub struct BatchItem {
    pub position: u64,
    pub state: BatchItemState,
    pub attempts: u64,
    #[serde(deserialize_with = "nullable")]
    pub customer_number: Option<String>,
    #[serde(deserialize_with = "nullable")]
    pub skip_reason: Option<String>,
    #[serde(deserialize_with = "nullable")]
    pub outcome: Option<String>,
}

#[derive(Clone, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum RunSource {
    Batch,
    DatabaseQueue,
}

#[derive(Clone, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum RunArea {
    Inside,
    Outside,
}

#[derive(Clone, Serialize, Deserialize)]
pub struct OutsideSales {
    pub inside: u64,
    pub outside: u64,
    pub closed: bool,
}

#[derive(Clone, Copy, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum RunStatus {
    Queued,
    Running,
    Completed,
    CompletedWithErrors,
    Failed,
    NeedsReview,
    Cancelled,
}

#[derive(Deserialize)]
pub struct RekapHold {
    pub run_id: Uuid,
    pub held_at: Instant,
    pub customer_number: String,
    pub age_seconds: u64,
    pub overdue: bool,
}

#[derive(Deserialize)]
pub struct RekapOperatorHolds {
    pub operator_id: String,
    pub open_count: u64,
    pub overdue_count: u64,
    #[serde(deserialize_with = "nullable")]
    pub oldest_age_seconds: Option<u64>,
    pub holds: Vec<RekapHold>,
}

#[derive(Deserialize)]
pub struct RekapHolds {
    pub enabled: bool,
    pub checked_at: Instant,
    pub operators: Vec<RekapOperatorHolds>,
}

#[derive(Clone, Serialize, Deserialize)]
pub struct Run {
    pub run_id: Uuid,
    pub operator_id: String,
    pub source: RunSource,
    #[serde(deserialize_with = "nullable")]
    pub batch_id: Option<Uuid>,
    #[serde(deserialize_with = "nullable")]
    pub max_items: Option<u64>,
    pub first_processing_day: bool,
    pub area: Option<RunArea>,
    pub outside_sales: Option<OutsideSales>,
    pub status: RunStatus,
    #[serde(deserialize_with = "nullable")]
    pub status_reason: Option<String>,
    #[serde(deserialize_with = "nullable")]
    pub settings_version: Option<u64>,
    #[serde(deserialize_with = "nullable")]
    pub report_run_id: Option<String>,
    #[serde(deserialize_with = "nullable")]
    pub execution_status: Option<String>,
    #[serde(deserialize_with = "nullable")]
    pub persistence_status: Option<String>,
    #[serde(deserialize_with = "nullable")]
    pub counts: Option<BTreeMap<String, Value>>,
    pub submitted_at: Instant,
    #[serde(deserialize_with = "nullable")]
    pub started_at: Option<Instant>,
    #[serde(deserialize_with = "nullable")]
    pub ended_at: Option<Instant>,
    /// On the run detail only; an older API without it leaves it out.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub diagnosis: Option<crate::runs::diagnosis::Diagnosis>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub rekap_settlement: Option<crate::runs::diagnosis::Settlement>,
}

/// `GET /v1/worker`. A held lock shows a live supervisor, not a healthy one.
#[derive(Deserialize)]
pub struct WorkerStatus {
    pub supervisor_lock: String,
    pub running_runs: u64,
    pub queued_runs: u64,
}

#[derive(Serialize, Deserialize)]
pub struct OperatorTotals {
    pub operator_id: String,
    #[serde(deserialize_with = "nullable")]
    pub status: Option<String>,
    pub completed: u64,
    pub skipped: u64,
    pub failed: u64,
    #[serde(deserialize_with = "nullable")]
    pub requested: Option<u64>,
    #[serde(deserialize_with = "nullable")]
    pub processed: Option<u64>,
    #[serde(deserialize_with = "nullable")]
    pub remaining: Option<u64>,
    pub results_found: bool,
}

#[derive(Serialize, Deserialize)]
pub struct RunTotals {
    pub run_id: String,
    pub status: String,
    #[serde(deserialize_with = "nullable")]
    pub started_at: Option<String>,
    #[serde(deserialize_with = "nullable")]
    pub ended_at: Option<String>,
    pub finished: bool,
    pub completed: u64,
    pub skipped: u64,
    pub failed: u64,
    pub operators: Vec<OperatorTotals>,
}

#[derive(Default, Serialize, Deserialize)]
pub struct RunItem {
    pub run_id: Option<String>,
    pub operator_id: Option<String>,
    pub operator: Option<String>,
    pub nik: Option<String>,
    pub nama_pengguna: Option<String>,
    pub jenis_pengguna: Option<String>,
    pub status: Option<String>,
    pub started_at: Option<String>,
    pub finished_at: Option<String>,
    pub duration_seconds: Option<f64>,
    pub puzzle_solved: Option<bool>,
    pub puzzle_attempts: Option<i64>,
    pub puzzle_retry_count: Option<i64>,
    pub puzzle_retry_process: Option<Value>,
    pub url: Option<String>,
    pub error: Option<String>,
    pub error_label: Option<String>,
    pub reason: Option<String>,
}

impl Drop for Credentials {
    fn drop(&mut self) {
        use zeroize::Zeroize;
        self.email.zeroize();
        self.pin.zeroize();
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn independently_written_run_and_settings_json_matches_python_wire_names() {
        let run = r#"{
            "run_id":"aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa","operator_id":"operator_01",
            "source":"batch","batch_id":null,"max_items":null,"first_processing_day":false,
            "status":"queued","status_reason":null,"settings_version":null,"report_run_id":null,
            "execution_status":null,"persistence_status":null,"counts":null,
            "submitted_at":"2026-12-01T10:00:00Z","started_at":null,"ended_at":null
        }"#;
        let value = serde_json::from_str::<Run>(run).expect("Python uses ended_at");
        assert!(value.ended_at.is_none());
        assert!(value.area.is_none());
        let missing = run.replace(",\"ended_at\":null", "");
        assert!(
            serde_json::from_str::<Run>(&missing).is_err(),
            "ended_at must be present"
        );
        let ended = run.replace("\"ended_at\":null", "\"ended_at\":\"2026-12-01T11:00:00Z\"");
        assert!(
            serde_json::from_str::<Run>(&ended)
                .unwrap()
                .ended_at
                .is_some()
        );

        let settings = r#"{
            "url_application":"https://shop.example.invalid","headless":true,"mask_nik":true,
            "max_concurrent_accounts":null,"customer_update_min_interval_seconds":0.5,
            "customer_update_jitter_seconds":0.25,"max_batch_size":25000,"batch_retention_days":7,
            "max_attempts":3,"database_queue_enabled":false,"version":7,
            "updated_at":"2026-12-01T10:00:00Z"
        }"#;
        let value = serde_json::from_str::<Settings>(settings).expect("Python uses version");
        assert_eq!(value.version, 7);
        assert!(value.max_concurrent_accounts.is_none());
        assert!(
            serde_json::from_str::<Settings>(
                &settings.replace("\"max_concurrent_accounts\":null,", "")
            )
            .is_err()
        );
    }
    #[test]
    fn settings_patch_omitted_set_and_null() {
        for json in [
            "{}",
            r#"{"wait_sale_result_seconds":null}"#,
            r#"{"wait_puzzle_result_seconds":7.5,"wait_login_stock_seconds":12.0}"#,
            r#"{"max_concurrent_accounts":null}"#,
            r#"{"max_concurrent_accounts":3}"#,
            r#"{"mask_nik":false}"#,
        ] {
            let patch: SettingsPatch = serde_json::from_str(json).unwrap();
            assert_eq!(serde_json::to_string(&patch).unwrap(), json);
        }
        assert!(serde_json::from_str::<SettingsPatch>(r#"{"mask_nik":null}"#).is_err());
    }

    #[test]
    fn arbitrary_run_counts_are_required_and_nullable() {
        let mut run = crate::fixture::example_run(Utc::now(), 0);
        let null = serde_json::to_value(&run).unwrap();
        assert!(
            serde_json::from_value::<Run>(null.clone())
                .unwrap()
                .counts
                .is_none()
        );
        run.counts = Some(BTreeMap::from([(
            "nested".into(),
            serde_json::json!({"state": [1,null]}),
        )]));
        let value = serde_json::to_value(&run).unwrap();
        assert_eq!(
            serde_json::to_value(serde_json::from_value::<Run>(value.clone()).unwrap()).unwrap(),
            value
        );
        let mut missing = null;
        missing.as_object_mut().unwrap().remove("counts");
        assert!(serde_json::from_value::<Run>(missing).is_err());
    }
}
