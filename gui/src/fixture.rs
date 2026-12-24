//! Synthetic loopback fixture shared by the standalone binary and contract tests.
mod anomalies;
mod correction;
mod customers;
mod dedupe;
pub(crate) mod diagnostics;
mod maintenance;
mod owner_action;
mod recovery;
mod rekap_capture;
mod run_queue;
mod search;
mod session_export;
pub(crate) mod standalone_runs;
mod writes;
use writes::{
    create_batch, create_operator, credentials, delete_batch, delete_operator, patch_operator,
    patch_settings, settings,
};

use std::{
    collections::HashMap,
    net::{Ipv4Addr, SocketAddr},
    sync::{Arc, Mutex},
    time::Duration,
};

use axum::{
    Json, Router,
    extract::{DefaultBodyLimit, Path, Query, Request, State},
    http::{StatusCode, header},
    middleware::{self, Next},
    response::{IntoResponse, Response},
    routing::get,
};
use chrono::{DateTime, TimeDelta, Utc};
use serde::Deserialize;
use serde_json::json;
#[cfg(any(test, feature = "fixture"))]
use tokio::net::TcpListener;
use uuid::Uuid;

use crate::{
    model::{MAX_BATCH_SIZE, MAX_BODY_BYTES},
    wire::*,
};

pub use crate::synthetic::TOKEN;
pub use anomalies::AnomalyEdge;
pub use correction::CorrectionEdge;
pub use dedupe::Kind as DedupeScenario;
#[cfg(test)]
pub use dedupe::REFUSALS as DEDUPE_REFUSALS;
pub use maintenance::MaintenanceEdge;
pub use owner_action::OwnerActionEdge;
#[cfg(test)]
pub use owner_action::{JOB, PASSPHRASE};
pub use rekap_capture::RekapCaptureEdge;
pub use session_export::SessionExportEdge;

#[derive(Clone, Copy)]
pub enum Scenario {
    Populated,
    Empty,
    DbDown,
    ApiSlow,
    Large,
    ReadOnly,
    DependencyDown,
    TotalsDown,
    WrongLocation,
    LostBatchReply,
    RunQueue,
    LostRunReply,
    #[cfg(test)]
    RunServerError,
    RunClaimRace,
    BatchValidation,
    BatchBodyLimit,
    BatchInUse,
    CustomerEmpty,
    CustomerRaw,
    #[cfg(test)]
    CustomerRawDespiteMask,
    #[cfg(test)]
    SummaryWrongPageRun,
    #[cfg(test)]
    SearchExactFilters,
    #[cfg(test)]
    SearchInvalidField,
    #[cfg(test)]
    SearchWrongOffset,
    #[cfg(test)]
    SearchMaskedDespiteSetting,
    #[cfg(test)]
    CustomerInterleaved,
    PreviewUnavailable,
    Deduplication(DedupeScenario),
    /// The logging levels route; every other scenario has it switched off.
    Diagnostics(diagnostics::Kind),
    #[cfg(test)]
    SummaryLifecycle,
    #[cfg(test)]
    RekapShadow,
    RecoveryEmpty,
    RecoveryBusy,
    RecoveryUnreadable,
    RecoveryMissing,
    RecoveryIdentity,
    RecoveryNumberUnavailable,
    #[cfg(test)]
    RecoveryEdge(RecoveryEdge),
    /// TASKBOT_REKAP_MANUAL_CORRECTION=1: the correction list, preview and submit.
    RecoveryCorrection(CorrectionEdge),
    /// The three-month rule: how its list and its return answer.
    OwnerReview(AnomalyEdge),
    /// Database maintenance: how its requests and jobs answer.
    Maintenance(MaintenanceEdge),
    /// The owner's confirmation: how its challenge and the confirmed request answer.
    OwnerAction(OwnerActionEdge),
    /// Shop tools: how the export's job and its list answer.
    SessionExport(SessionExportEdge),
    /// Shop tools: how the capture's job answers.
    RekapCapture(RekapCaptureEdge),
    /// The backend runs with `TASKBOT_API_DOCS=0`: `/v1/docs` and `/v1/openapi.json` are 404.
    DocsOff,
    /// The docs paths answer 307 to the same path on another loopback port, so a test can
    /// prove the desktop probe follows no redirect.
    #[cfg(test)]
    DocsRedirect(u16),
}

#[cfg(test)]
#[derive(Clone, Copy)]
pub enum RecoveryEdge {
    OtherFolders,
    Incomplete,
    Outstanding,
    DirectoryBusy,
    OperatorBusy,
    UnknownJournal,
    CountUnavailable,
    HostileData,
}

impl Scenario {
    #[cfg(feature = "fixture")]
    fn parse(raw: &str) -> Option<Self> {
        Some(match raw {
            "populated" => Self::Populated,
            "empty" => Self::Empty,
            "db_down" => Self::DbDown,
            "api_slow" => Self::ApiSlow,
            "large" => Self::Large,
            "read_only" => Self::ReadOnly,
            "dependency_down" => Self::DependencyDown,
            "totals_down" => Self::TotalsDown,
            "wrong_location" => Self::WrongLocation,
            "lost_batch_reply" => Self::LostBatchReply,
            "run_queue" => Self::RunQueue,
            "lost_run_reply" => Self::LostRunReply,
            "run_claim_race" => Self::RunClaimRace,
            "batch_validation" => Self::BatchValidation,
            "batch_body_limit" => Self::BatchBodyLimit,
            "batch_in_use" => Self::BatchInUse,
            "customer_empty" => Self::CustomerEmpty,
            "customer_raw" => Self::CustomerRaw,
            "preview_unavailable" => Self::PreviewUnavailable,
            "recovery_empty" => Self::RecoveryEmpty,
            "recovery_busy" => Self::RecoveryBusy,
            "recovery_unreadable" => Self::RecoveryUnreadable,
            "recovery_missing" => Self::RecoveryMissing,
            "recovery_identity" => Self::RecoveryIdentity,
            "recovery_number_unavailable" => Self::RecoveryNumberUnavailable,
            "recovery_correction" => Self::RecoveryCorrection(CorrectionEdge::Plain),
            "owner_review_many" => Self::OwnerReview(AnomalyEdge::Many),
            "owner_review_stale" => Self::OwnerReview(AnomalyEdge::Stale),
            "owner_review_lost_reply" => Self::OwnerReview(AnomalyEdge::LostReply),
            "owner_review_gone" => Self::OwnerReview(AnomalyEdge::Gone),
            "owner_review_no_grant" => Self::OwnerReview(AnomalyEdge::NoGrant),
            "owner_review_no_route" => Self::OwnerReview(AnomalyEdge::NoRoute),
            "owner_review_not_installed" => Self::OwnerReview(AnomalyEdge::NotInstalled),
            "owner_review_unreadable" => Self::OwnerReview(AnomalyEdge::Unreadable),
            "owner_review_stopped" => Self::OwnerReview(AnomalyEdge::Stopped),
            "owner_review_moved" => Self::OwnerReview(AnomalyEdge::Moved),
            "owner_review_foreign" => Self::OwnerReview(AnomalyEdge::Foreign),
            "maintenance_off" => Self::Maintenance(MaintenanceEdge::Off),
            "maintenance_not_installed" => Self::Maintenance(MaintenanceEdge::NotInstalled),
            "maintenance_lost_reply" => Self::Maintenance(MaintenanceEdge::LostReply),
            "maintenance_queued" => Self::Maintenance(MaintenanceEdge::Queued),
            "maintenance_masked" => Self::Maintenance(MaintenanceEdge::Rejected("report_masked")),
            "maintenance_refused" => Self::Maintenance(MaintenanceEdge::Ended(
                "refused",
                "journal_events_outstanding",
            )),
            "owner_action_off" => Self::OwnerAction(OwnerActionEdge::Off),
            "owner_action_not_installed" => Self::OwnerAction(OwnerActionEdge::NotInstalled),
            "owner_action_locked" => Self::OwnerAction(OwnerActionEdge::Locked),
            "owner_action_lost_reply" => Self::OwnerAction(OwnerActionEdge::LostReply),
            "owner_action_busy" => Self::OwnerAction(OwnerActionEdge::Busy),
            "session_export_off" => Self::SessionExport(SessionExportEdge::Off),
            "session_export_queued" => Self::SessionExport(SessionExportEdge::Queued),
            "session_export_failed" => {
                Self::SessionExport(SessionExportEdge::Ended("failed", "export_failed"))
            }
            "session_export_in_use" => Self::SessionExport(SessionExportEdge::InUse),
            "rekap_capture_off" => Self::RekapCapture(RekapCaptureEdge::Off),
            "rekap_capture_queued" => Self::RekapCapture(RekapCaptureEdge::Queued),
            "rekap_capture_incomplete" => Self::RekapCapture(RekapCaptureEdge::Incomplete),
            "rekap_capture_leak" => Self::RekapCapture(RekapCaptureEdge::Leak),
            "rekap_capture_failed" => {
                Self::RekapCapture(RekapCaptureEdge::Ended("failed", "capture_failed"))
            }
            "rekap_capture_no_worker" => Self::RekapCapture(RekapCaptureEdge::NoWorker),
            "docs_off" => Self::DocsOff,
            _ => match diagnostics::Kind::parse(raw) {
                Some(kind) => Self::Diagnostics(kind),
                None => Self::Deduplication(DedupeScenario::parse(raw)?),
            },
        })
    }

    fn operator_count(self) -> usize {
        match self {
            Self::Empty => 0,
            Self::Large => 180,
            _ => 8,
        }
    }
}

#[derive(Clone)]
struct Fixture {
    scenario: Scenario,
    now: DateTime<Utc>,
    store: Arc<Mutex<Store>>,
}

struct Store {
    settings: Settings,
    batch_keys: HashMap<(String, String), (zeroize::Zeroizing<String>, Uuid)>,
    operators: std::collections::BTreeMap<String, Option<Operator>>,
    submitted: HashMap<Uuid, writes::Submitted>,
    deleted_batches: std::collections::HashSet<Uuid>,
    dedupe: dedupe::Ledger,
    queue: run_queue::Ledger,
    correction: correction::Ledger,
    anomalies: anomalies::Ledger,
    maintenance: maintenance::Ledger,
    owner_action: owner_action::Ledger,
    session_export: session_export::Ledger,
    rekap_capture: rekap_capture::Ledger,
    #[cfg(test)]
    summary_reads: usize,
    #[cfg(test)]
    recovery_requests: Vec<(String, String)>,
}

type FixtureError = (StatusCode, &'static str, &'static str);

fn router(scenario: Scenario, now: DateTime<Utc>) -> Router {
    let state = Fixture {
        scenario,
        now,
        store: Arc::new(Mutex::new(Store {
            settings: writes::seed_settings(scenario, now),
            batch_keys: HashMap::new(),
            operators: Default::default(),
            submitted: Default::default(),
            deleted_batches: Default::default(),
            dedupe: Default::default(),
            queue: Default::default(),
            correction: Default::default(),
            anomalies: Default::default(),
            maintenance: Default::default(),
            owner_action: Default::default(),
            session_export: Default::default(),
            rekap_capture: Default::default(),
            #[cfg(test)]
            summary_reads: 0,
            #[cfg(test)]
            recovery_requests: Vec::new(),
        })),
    };
    let router = Router::new()
        .route("/v1/health", get(health))
        .route("/v1/docs", get(docs_page))
        .route("/v1/openapi.json", get(docs_schema))
        .route("/v1/operators", get(operators).post(create_operator))
        .route(
            "/v1/operators/{operator_id}",
            get(operator).patch(patch_operator).delete(delete_operator),
        )
        .route(
            "/v1/operators/{operator_id}/credentials",
            axum::routing::put(credentials),
        )
        .route(
            "/v1/operators/{operator_id}/batches",
            axum::routing::post(create_batch),
        )
        .route("/v1/settings", get(settings).patch(patch_settings))
        .route("/v1/diagnostics/logging", get(logging_levels))
        .route(
            "/v1/operators/{operator_id}/queue-preview",
            get(customers::queue_preview),
        )
        .route("/v1/operators/{operator_id}/daily", get(customers::daily))
        .route(
            "/v1/operators/{operator_id}/anomalies",
            get(anomalies::list),
        )
        .route(
            "/v1/operators/{operator_id}/anomalies/{review_id}/return",
            axum::routing::post(anomalies::give_back),
        )
        .route(
            "/v1/customers/search",
            axum::routing::post(search::customers),
        )
        .route("/v1/customers/status-counts", get(search::counts))
        .route("/v1/deduplication/preview", get(dedupe::preview))
        .route("/v1/deduplication/plans", axum::routing::post(dedupe::plan))
        .route(
            "/v1/deduplication/plans/{plan_id}/confirm",
            axum::routing::post(dedupe::confirm),
        )
        .route("/v1/deduplication/jobs/{job_id}", get(dedupe::job))
        .route(
            "/v1/deduplication/jobs/{job_id}/cancel",
            axum::routing::post(dedupe::cancel),
        )
        .route("/v1/settings/history", get(settings_history))
        .route("/v1/batches", get(batches))
        .route("/v1/batches/{batch_id}", get(batch).delete(delete_batch))
        .route("/v1/batches/{batch_id}/items", get(batch_items))
        .route("/v1/runs", get(runs).post(run_queue::all))
        .route(
            "/v1/operators/{operator_id}/runs",
            axum::routing::post(run_queue::one),
        )
        .route(
            "/v1/runs/{run_id}/cancel",
            axum::routing::post(run_queue::cancel),
        )
        .route("/v1/runs/{run_id}", get(read_run))
        .route("/v1/worker", get(worker_status))
        .route("/v1/run-evidence", get(run_evidence))
        .route("/v1/runs/{run_id}/items", get(run_items))
        .route("/v1/runs/{run_id}/totals", get(totals))
        .route("/v1/runs/{run_id}/summary", get(run_summary))
        .route(
            "/v1/runs/{run_id}/summary/customers",
            get(summary_customers),
        )
        .route(
            "/v1/database/init",
            axum::routing::post(maintenance::initialize),
        )
        .route(
            "/v1/runs/{run_id}/sync-report",
            axum::routing::post(maintenance::synchronize),
        )
        .route("/v1/maintenance/jobs/{job_id}", get(maintenance::job))
        .route(
            "/v1/maintenance/jobs/{job_id}/cancel",
            axum::routing::post(maintenance::cancel),
        )
        .route("/v1/standalone-runs", get(standalone_runs::list))
        .route(
            "/v1/standalone-runs/{report_run_id}",
            get(standalone_runs::detail),
        )
        .route("/v1/recovery/events", get(recovery::inventory))
        .route("/v1/recovery/events/{event_id}", get(recovery::detail))
        .route(
            "/v1/recovery/events/{event_id}/customer-number",
            get(recovery::number),
        )
        .route("/v1/recovery/corrections", get(correction::list))
        .route(
            "/v1/recovery/events/{event_id}/correction-preview",
            get(correction::preview),
        )
        .route(
            "/v1/recovery/events/{event_id}/corrections",
            axum::routing::post(correction::submit),
        )
        .route(
            "/v1/recovery/corrections/jobs/{job_id}",
            get(correction::read_job),
        )
        .route(
            "/v1/owner-actions/challenges",
            axum::routing::post(owner_action::challenge),
        )
        .route(
            "/v1/owner-actions/challenges/{challenge_id}/close",
            axum::routing::post(owner_action::close),
        )
        .route(
            "/v1/operators/{operator_id}/session-exports",
            axum::routing::post(owner_action::export),
        )
        .route(
            "/v1/operators/{operator_id}/rekap-captures",
            axum::routing::post(owner_action::capture),
        )
        .route("/v1/rekap-captures/jobs/{job_id}", get(rekap_capture::job))
        .route("/v1/session-exports", get(session_export::list))
        .route(
            "/v1/session-exports/jobs/{job_id}",
            get(session_export::job),
        )
        .route(
            "/v1/session-exports/{export_name}",
            axum::routing::delete(session_export::delete),
        );
    #[cfg(test)]
    let router = router
        .route("/__recovery_requests", get(recovery::requests))
        .route("/__correction_submits", get(correction::submits))
        .route("/__anomaly_returns", get(anomalies::returns))
        .route("/__maintenance_submits", get(maintenance::submits))
        .route("/__owner_action_sent", get(owner_action::sent));
    router
        .fallback(|| async { not_found().into_response() })
        .layer(DefaultBodyLimit::max(MAX_BODY_BYTES))
        .layer(middleware::from_fn_with_state(state.clone(), guard))
        .with_state(state)
        // The preview routes check the bearer token themselves.
        .merge(crate::db2_preview::fixture::routes(
            crate::db2_preview::fixture::state(crate::db2_preview::fixture::Scenario::Masked),
        ))
}

async fn guard(State(state): State<Fixture>, request: Request, next: Next) -> Response {
    #[cfg(test)]
    if request.uri().path().starts_with("/v1/recovery/") {
        state.store.lock().unwrap().recovery_requests.push((
            request.method().as_str().to_owned(),
            request.uri().to_string(),
        ));
    }
    if is_docs_path(request.uri().path()) {
        // Like the backend, the docs need neither the token nor the database.
        return next.run(request).await;
    }
    if request.uri().path() != "/v1/health"
        && request
            .headers()
            .get(header::AUTHORIZATION)
            .and_then(|value| value.to_str().ok())
            .and_then(|value| value.strip_prefix("Bearer "))
            != Some(TOKEN)
    {
        let mut response = fixture_error(
            StatusCode::UNAUTHORIZED,
            "unauthorized",
            "A fixture bearer token is required.",
        )
        .into_response();
        response.headers_mut().insert(
            header::WWW_AUTHENTICATE,
            header::HeaderValue::from_static("Bearer"),
        );
        return response;
    }
    if matches!(state.scenario, Scenario::DbDown) {
        return fixture_error(
            StatusCode::SERVICE_UNAVAILABLE,
            "database_unavailable",
            "The database is unavailable.",
        )
        .into_response();
    }
    if matches!(state.scenario, Scenario::DependencyDown) {
        return fixture_error(
            StatusCode::SERVICE_UNAVAILABLE,
            "credential_key_missing",
            "Fixture dependency is unavailable.",
        )
        .into_response();
    }
    if matches!(state.scenario, Scenario::ApiSlow) {
        tokio::time::sleep(Duration::from_millis(700)).await;
    }
    next.run(request).await
}

struct ErrorResponse(FixtureError);

impl IntoResponse for ErrorResponse {
    fn into_response(self) -> Response {
        let (status, code, message) = self.0;
        (
            status,
            Json(json!({"error":{"code":code,"message":message,"items":[]}})),
        )
            .into_response()
    }
}

fn fixture_error(status: StatusCode, code: &'static str, message: &'static str) -> ErrorResponse {
    ErrorResponse((status, code, message))
}

fn not_found() -> ErrorResponse {
    fixture_error(
        StatusCode::NOT_FOUND,
        "not_found",
        "No fixture resource has this ID.",
    )
}

const DOCS_PATHS: [&str; 2] = ["/v1/docs", "/v1/openapi.json"];

fn is_docs_path(path: &str) -> bool {
    DOCS_PATHS.contains(&path)
}

/// The fixture is stricter than the backend: a docs request carrying a bearer token or any
/// query is refused, so a desktop that leaks either cannot see the docs as available.
fn docs_refusal(state: &Fixture, request: &Request) -> Option<Response> {
    if matches!(state.scenario, Scenario::DocsOff) {
        return Some(not_found().into_response());
    }
    #[cfg(test)]
    if let Scenario::DocsRedirect(port) = state.scenario {
        let location = format!("http://127.0.0.1:{port}{}", request.uri().path());
        return Some(
            (
                StatusCode::TEMPORARY_REDIRECT,
                [(header::LOCATION, location)],
            )
                .into_response(),
        );
    }
    if request.headers().contains_key(header::AUTHORIZATION) || request.uri().query().is_some() {
        return Some(
            fixture_error(
                StatusCode::BAD_REQUEST,
                "docs_request_not_clean",
                "Docs requests carry no token and no query.",
            )
            .into_response(),
        );
    }
    None
}

async fn docs_page(State(state): State<Fixture>, request: Request) -> Response {
    docs_refusal(&state, &request).unwrap_or_else(|| {
        (
            [(header::CONTENT_TYPE, "text/html; charset=utf-8")],
            "<!doctype html><title>TaskBot operator API</title><div id=\"swagger-ui\"></div>",
        )
            .into_response()
    })
}

async fn docs_schema(State(state): State<Fixture>, request: Request) -> Response {
    docs_refusal(&state, &request).unwrap_or_else(|| {
        (
            [(header::CONTENT_TYPE, "application/json")],
            include_str!("../../docs/api/openapi.json"),
        )
            .into_response()
    })
}

async fn logging_levels(State(state): State<Fixture>) -> Response {
    let kind = match state.scenario {
        Scenario::Diagnostics(kind) => kind,
        _ => diagnostics::Kind::Hidden,
    };
    diagnostics::response(kind).into_response()
}

async fn health() -> Json<Health> {
    Json(Health {
        status: HealthStatus::Ok,
    })
}

fn operator_id(index: usize) -> String {
    format!("operator_{:02}", index + 1)
}

fn fixture_operator(now: DateTime<Utc>, index: usize) -> Operator {
    Operator {
        operator_id: operator_id(index),
        display_name: format!("Fixture Operator {:02}", index + 1),
        legacy_table: format!("OPERATOR_{}", index + 1),
        active: index % 7 != 6,
        has_credentials: index % 7 != 6,
        credentials_updated_at: Some(now),
        created_at: now,
        updated_at: now,
    }
}

fn find_operator(state: &Fixture, id: &str) -> Option<Operator> {
    if let Some(row) = state.store.lock().unwrap().operators.get(id) {
        return row.clone();
    }
    (0..state.scenario.operator_count())
        .find(|index| operator_id(*index) == id)
        .map(|index| fixture_operator(state.now, index))
}

async fn operators(State(state): State<Fixture>) -> Json<Vec<Operator>> {
    let store = state.store.lock().unwrap();
    let mut rows: std::collections::BTreeMap<_, _> = (0..state.scenario.operator_count())
        .map(|index| (operator_id(index), fixture_operator(state.now, index)))
        .collect();
    for (key, value) in &store.operators {
        if let Some(row) = value {
            rows.insert(key.clone(), row.clone());
        } else {
            rows.remove(key);
        }
    }
    Json(rows.into_values().collect())
}

async fn operator(
    State(state): State<Fixture>,
    Path(id): Path<String>,
) -> Result<Json<Operator>, ErrorResponse> {
    find_operator(&state, &id).map(Json).ok_or_else(not_found)
}

pub(crate) fn run_id(index: usize) -> Uuid {
    Uuid::from_u128(0xf175_0000_0000_4000_8000_0000_0000_0000 + index as u128)
}

pub fn example_run(now: DateTime<Utc>, index: usize) -> Run {
    let status = match index % 5 {
        0 => RunStatus::Completed,
        1 => RunStatus::Running,
        2 => RunStatus::Queued,
        3 => RunStatus::CompletedWithErrors,
        _ => RunStatus::Failed,
    };
    let started = status != RunStatus::Queued;
    let finished = started && status != RunStatus::Running;
    let midnight = crate::model::wib(now)
        .date_naive()
        .and_hms_opt(0, 0, 0)
        .unwrap()
        .and_local_timezone(crate::model::wib(now).offset().to_owned())
        .unwrap()
        .to_utc();
    Run {
        run_id: run_id(index),
        operator_id: operator_id(index),
        source: RunSource::Batch,
        batch_id: None,
        max_items: None,
        first_processing_day: false,
        area: None,
        outside_sales: None,
        status,
        status_reason: None,
        settings_version: Some(1),
        report_run_id: started.then(|| format!("fixture-run-{index}")),
        execution_status: None,
        persistence_status: None,
        counts: None,
        submitted_at: midnight - TimeDelta::minutes(2 + index as i64),
        started_at: started.then_some(midnight - TimeDelta::minutes(1 + index as i64)),
        ended_at: finished.then_some(midnight),
        diagnosis: None,
        rekap_settlement: None,
    }
}

fn fixture_run(state: &Fixture, id: Uuid) -> Option<Run> {
    if let Some(run) = state.store.lock().unwrap().queue.rows.get(&id).cloned() {
        return Some(run);
    }
    (0..state.scenario.operator_count())
        .find(|index| run_id(*index) == id)
        .map(|index| scenario_run(state, index))
}

fn scenario_run(state: &Fixture, index: usize) -> Run {
    let mut run = example_run(state.now, index);
    #[cfg(test)]
    if matches!(state.scenario, Scenario::SummaryLifecycle)
        && index == 1
        && state.store.lock().unwrap().summary_reads >= 4
    {
        run.status = RunStatus::Completed;
        run.ended_at = Some(state.now);
    }
    if matches!(state.scenario, Scenario::ReadOnly) {
        if index == 6 || index == 7 {
            run.status = if index == 6 {
                RunStatus::Cancelled
            } else {
                RunStatus::NeedsReview
            };
            run.ended_at = Some(state.now);
            run.report_run_id = None;
            if index == 6 {
                run.started_at = None;
            }
        }
        if run.ended_at.is_some() {
            run.execution_status = Some(
                if run.status == RunStatus::Failed {
                    "failed"
                } else {
                    "completed"
                }
                .into(),
            );
            run.persistence_status = Some("successful".into());
        }
    }
    run
}

#[derive(Default, Deserialize)]
struct Filters {
    operator_id: Option<String>,
    status: Option<String>,
    limit: Option<usize>,
    offset: Option<usize>,
    state: Option<String>,
    skip_reason: Option<String>,
}

async fn runs(State(state): State<Fixture>, Query(query): Query<Filters>) -> Json<Vec<Run>> {
    let added = state
        .store
        .lock()
        .unwrap()
        .queue
        .rows
        .values()
        .cloned()
        .collect::<Vec<_>>();
    Json(
        added
            .into_iter()
            .chain((0..state.scenario.operator_count()).map(|i| scenario_run(&state, i)))
            .filter(|run| {
                query
                    .operator_id
                    .as_ref()
                    .is_none_or(|id| id == &run.operator_id)
            })
            .filter(|run| {
                query
                    .status
                    .as_deref()
                    .is_none_or(|wanted| enum_key(run.status) == wanted)
            })
            .skip(query.offset.unwrap_or(0))
            .take(query.limit.unwrap_or(100))
            .collect(),
    )
}

async fn read_run(
    State(state): State<Fixture>,
    Path(id): Path<Uuid>,
) -> Result<Json<Run>, ErrorResponse> {
    let mut run = fixture_run(&state, id).ok_or_else(not_found)?;
    // Like the API, only the detail explains the run.
    run.diagnosis = fixture_diagnosis(&run);
    Ok(Json(run))
}

/// `Empty` plays an older backend without these routes: the GUI must keep "unknown".
async fn worker_status(State(state): State<Fixture>) -> Result<Response, ErrorResponse> {
    if matches!(state.scenario, Scenario::Empty) {
        return Err(not_found());
    }
    Ok(Json(json!({
        "supervisor_lock": "held", "running_runs": 1, "queued_runs": 1,
        "checked_at": state.now,
    }))
    .into_response())
}

async fn run_evidence(State(state): State<Fixture>) -> Result<Response, ErrorResponse> {
    if matches!(state.scenario, Scenario::Empty) {
        return Err(not_found());
    }
    let unread = json!({
        "requested": null, "processed": null, "remaining": null, "completed": null,
        "transaction_errors": null, "customers_skipped": null, "out_of_stock": null,
        "unconfirmed": null
    });
    Ok(Json(json!({
        "day": crate::model::wib(state.now).date_naive(), "runs": 2, "partial": false,
        "statuses": {"completed_with_errors": 1, "needs_review": 1},
        "causes": {"customer_outcomes": 1, "preparation_failed": 1},
        "operators": [
            {
                "operator_id": "operator_01", "runs": 1, "finished_runs": 1,
                "statuses": {"completed_with_errors": 1},
                "outcomes": {
                    "requested": 12, "processed": 4, "remaining": 8, "completed": 2,
                    "transaction_errors": 0, "customers_skipped": 1, "out_of_stock": 1,
                    "unconfirmed": 0
                },
                "unreadable": {}, "rekap_fence_runs": 1, "selection_held": 0,
                "sale_step_held": 0, "fence_failed_runs": 0,
                "settlement_states": {"nothing_held": 1}, "rekap_shadow_runs": 0,
                "rekap_shadow": null, "held_runs": 0, "held": null
            },
            {
                "operator_id": "operator_02", "runs": 1, "finished_runs": 1,
                "statuses": {"needs_review": 1}, "outcomes": unread,
                "unreadable": {"completed": 1}, "rekap_fence_runs": 0,
                "selection_held": null, "sale_step_held": null, "fence_failed_runs": null,
                "settlement_states": {}, "rekap_shadow_runs": 0, "rekap_shadow": null,
                "held_runs": 0, "held": null
            }
        ],
        "items": [{
            "run_id": run_id(1), "operator_id": "operator_02", "status": "needs_review",
            "held": null,
            "diagnosis": {
                "cause": "preparation_failed",
                "error_type": "SettlementSourceUnsupportedError",
                "factors": [], "outcomes": unread, "rekap_fence": null, "rekap_shadow": null
            }
        }]
    }))
    .into_response())
}

/// A synthetic explanation: finished runs only, with the evening run's shape (P0).
fn fixture_diagnosis(run: &Run) -> Option<crate::runs::diagnosis::Diagnosis> {
    let cause = match run.status {
        RunStatus::Completed => "all_completed",
        RunStatus::CompletedWithErrors => "customer_outcomes",
        RunStatus::Failed => "account_failed",
        RunStatus::NeedsReview => "worker_stopped",
        _ => return None,
    };
    serde_json::from_value(json!({
        "cause": cause,
        "error_type": null,
        "factors": if cause == "customer_outcomes" {
            json!(["customers_skipped", "out_of_stock", "queue_remaining"])
        } else {
            json!([])
        },
        "outcomes": {
            "requested": 12, "processed": 4, "remaining": 8, "completed": 2,
            "transaction_errors": 0, "customers_skipped": 1, "out_of_stock": 1,
            "unconfirmed": null
        },
        "rekap_fence": null,
        "rekap_shadow": null
    }))
    .ok()
}

fn summary_json(headers: &axum::http::HeaderMap, etag: &str, value: serde_json::Value) -> Response {
    let reply = if headers
        .get(header::IF_NONE_MATCH)
        .and_then(|value| value.to_str().ok())
        == Some(etag)
    {
        StatusCode::NOT_MODIFIED.into_response()
    } else {
        Json(value).into_response()
    };
    let (mut parts, body) = reply.into_parts();
    parts
        .headers
        .insert(header::ETAG, header::HeaderValue::from_str(etag).unwrap());
    Response::from_parts(parts, body)
}

async fn run_summary(
    State(state): State<Fixture>,
    Path(id): Path<Uuid>,
    headers: axum::http::HeaderMap,
) -> Result<Response, ErrorResponse> {
    let run = fixture_run(&state, id).ok_or_else(not_found)?;
    let running = run.status == RunStatus::Running;
    #[cfg(test)]
    if matches!(state.scenario, Scenario::SummaryLifecycle) {
        let mut store = state.store.lock().unwrap();
        store.summary_reads += 1;
        match store.summary_reads {
            1 | 5 => {
                return Err(fixture_error(
                    StatusCode::CONFLICT,
                    "run_summary_not_ready",
                    "The summary is not ready.",
                ));
            }
            4 | 6 => {
                return Err(fixture_error(
                    StatusCode::SERVICE_UNAVAILABLE,
                    "summary_unavailable",
                    "The summary is unavailable.",
                ));
            }
            8.. => {
                return Err(fixture_error(
                    StatusCode::INTERNAL_SERVER_ERROR,
                    "unexpected_poll",
                    "The completed summary was polled.",
                ));
            }
            _ => {}
        }
    }
    let total = if running { 4_990 } else { 5_000 };
    #[allow(unused_mut)]
    let mut payload = json!({
        "run_id": id,
        "operator_id": run.operator_id,
        "status": run.status,
        "running": running,
        "started_at": run.started_at,
        "last_updated_at": state.now,
        "progress": {"total_niks": total, "completed": total},
        "counts": {"completed": total},
        "summary": {"success_rate_percent": 100},
        "performance": {"total_runtime_seconds": 80},
        "puzzle_metrics": {},
        "breakdown_by_status": {},
        "skip_reasons": {},
        "error_metrics": {},
        "error_frequency": {},
        "error_labels": {},
        "retry_counts": {},
        "retry_by_process": {},
        "retry_by_trigger": {},
        "workflow_counts": {},
        "parsing_failures": {},
        "parsing_failure_reasons": {},
        "customer_groups": {"successful": total}
    });
    #[cfg(test)]
    if matches!(state.scenario, Scenario::RekapShadow) {
        payload["rekap_shadow"] = json!({
            "counts": {"match": 2, "no_match_yet": 1, "ambiguous": 0, "error": 0},
            "reason_counts": {"confirmed_matched": 2, "confirmed_missing": 1},
            "rereads": 3,
            "max_visible_after_seconds": 12.5
        });
        payload["rekap_policy"] = json!({
            "status": "on",
            "limits": {
                "seconds": 90, "requests": 25, "interval_ms": 750, "rereads": 1,
                "reread_seconds": 12, "skew": 7, "window_seconds": 240
            },
            "limits_used": true
        });
    }
    Ok(summary_json(
        &headers,
        if running {
            "\"live-fixture\""
        } else {
            "\"final-fixture\""
        },
        payload,
    ))
}

#[derive(Deserialize)]
struct SummaryPage {
    group: String,
    offset: usize,
    limit: usize,
}

async fn summary_customers(
    State(state): State<Fixture>,
    Path(id): Path<Uuid>,
    Query(page): Query<SummaryPage>,
    headers: axum::http::HeaderMap,
) -> Result<Response, ErrorResponse> {
    fixture_run(&state, id).ok_or_else(not_found)?;
    if page.group != "successful" {
        return Err(not_found());
    }
    let (reveal, version) = {
        let store = state.store.lock().unwrap();
        (!store.settings.mask_nik, store.settings.version)
    };
    let raw_fixture = reveal;
    #[cfg(test)]
    let raw_fixture = raw_fixture || matches!(state.scenario, Scenario::CustomerRawDespiteMask);
    #[cfg(test)]
    let id = if matches!(state.scenario, Scenario::SummaryWrongPageRun) {
        run_id(3)
    } else {
        id
    };
    let mut customers = Vec::new();
    for index in page.offset..page.offset.saturating_add(page.limit.min(100)).min(5_000) {
        let raw = synthetic_number(index);
        customers.push(if raw_fixture && index != 1 {
            raw
        } else {
            format!("{}****{}", &raw[..6], &raw[10..])
        });
    }
    Ok(summary_json(
        &headers,
        &format!("\"page-{id}-{version}-{}-{}\"", page.offset, page.limit),
        json!({
            "run_id": id, "group": page.group, "offset": page.offset, "limit": page.limit, "total": 5000,
            "allows_reveal": reveal, "settings_version": version, "customers": customers
        }),
    ))
}

async fn run_items(
    State(state): State<Fixture>,
    Path(id): Path<Uuid>,
) -> Result<Json<Vec<RunItem>>, ErrorResponse> {
    let run = fixture_run(&state, id).ok_or_else(not_found)?;
    if matches!(state.scenario, Scenario::Large) && id == run_id(0) {
        let rows = (0..50_000)
            .map(|index| RunItem {
                nik: Some(synthetic_number(index)),
                status: Some("completed".into()),
                duration_seconds: Some(0.75),
                ..RunItem::default()
            })
            .collect();
        return Ok(Json(rows));
    }
    if matches!(state.scenario, Scenario::ReadOnly | Scenario::CustomerRaw)
        && run.run_id == run_id(0)
    {
        let row = serde_json::from_value(json!({
            "nik": synthetic_number(1), "status": "completed", "duration_seconds": 1.25,
            "nama_pengguna": "Synthetic name", "error": "Synthetic raw error"
        }))
        .unwrap();
        let mut rows = vec![row];
        if matches!(state.scenario, Scenario::CustomerRaw) {
            // One number the API already masked, and one it never had.
            for nik in [Some("999900****000002".to_owned()), None] {
                rows.push(RunItem {
                    nik,
                    status: Some("completed".into()),
                    ..RunItem::default()
                });
            }
        }
        return Ok(Json(rows));
    }
    Ok(Json(vec![]))
}

#[cfg(test)]
pub fn raw_report_number() -> String {
    synthetic_number(1)
}

fn synthetic_number(index: usize) -> String {
    format!("{index:016}")
}

fn enum_key(value: impl serde::Serialize) -> String {
    match serde_json::to_value(value).unwrap() {
        serde_json::Value::String(value) => value,
        _ => unreachable!("fixture enum should have a string representation"),
    }
}

async fn totals(
    State(state): State<Fixture>,
    Path(id): Path<Uuid>,
) -> Result<Json<RunTotals>, ErrorResponse> {
    let run = fixture_run(&state, id).ok_or_else(not_found)?;
    if matches!(state.scenario, Scenario::TotalsDown) {
        return Err(fixture_error(
            StatusCode::SERVICE_UNAVAILABLE,
            "database_unavailable",
            "The totals database is unavailable.",
        ));
    }
    if matches!(state.scenario, Scenario::ReadOnly) {
        if id == run_id(3) {
            return Err(fixture_error(
                StatusCode::NOT_FOUND,
                "report_missing",
                "The report is missing.",
            ));
        }
        if id == run_id(4) {
            return Err(fixture_error(
                StatusCode::CONFLICT,
                "report_unreadable",
                "The report is unreadable.",
            ));
        }
    }
    let ended = run.ended_at.ok_or_else(|| {
        fixture_error(
            StatusCode::CONFLICT,
            "report_pending",
            "The fixture report is pending.",
        )
    })?;
    // These counts include the sample operator only, like the real per-run route.
    let failed = u64::from(run.status != RunStatus::Completed);
    let totals = RunTotals {
        run_id: run.report_run_id.unwrap(),
        status: "finished".into(),
        started_at: run.started_at.map(|time| time.to_rfc3339()),
        ended_at: Some(ended.to_rfc3339()),
        finished: true,
        completed: 8,
        skipped: 2,
        failed,
        operators: vec![OperatorTotals {
            operator_id: run.operator_id,
            status: Some("finished".into()),
            completed: 8,
            skipped: 2,
            failed,
            requested: Some(10 + failed),
            processed: Some(10 + failed),
            remaining: Some(0),
            results_found: true,
        }],
    };
    Ok(Json(totals))
}

fn fixture_batch(now: DateTime<Utc>, index: usize) -> Batch {
    Batch {
        batch_id: Uuid::from_u128(0xba7c_0000_0000_4000_8000_0000_0000_0000 + index as u128),
        operator_id: operator_id(index),
        status: BatchStatus::Open,
        total_count: 32,
        pending_count: 18,
        counts: BatchCounts {
            pending: 18,
            done: 14,
            ..BatchCounts::default()
        },
        submitted_at: now,
        last_activity_at: now,
        finished_at: None,
    }
}

fn find_batch(state: &Fixture, id: Uuid) -> Option<Batch> {
    visible_batches(state)
        .into_iter()
        .find(|batch| batch.batch_id == id)
}

fn fixture_batches(state: &Fixture) -> impl Iterator<Item = Batch> + '_ {
    let count = state.scenario.operator_count().min(4)
        + if matches!(state.scenario, Scenario::ReadOnly) {
            2
        } else {
            0
        };
    (0..count).map(|index| {
        let mut batch = fixture_batch(state.now, index);
        if matches!(state.scenario, Scenario::ReadOnly) {
            if index == 0 {
                let skipped = sample_reasons().len() as u64;
                batch.total_count = 60;
                batch.pending_count = 60 - skipped;
                batch.counts = BatchCounts {
                    pending: 60 - skipped,
                    skipped,
                    skip_reasons: sample_reasons(),
                    ..Default::default()
                };
            }
            if index >= 4 {
                batch.status = if index == 4 {
                    BatchStatus::Finished
                } else {
                    BatchStatus::Expired
                };
                let skipped = sample_reasons().len() as u64;
                batch.total_count = skipped;
                batch.pending_count = 0;
                batch.finished_at = Some(state.now);
                batch.counts = BatchCounts {
                    skipped,
                    skip_reasons: sample_reasons(),
                    ..Default::default()
                };
            }
        }
        batch
    })
}

fn sample_reasons() -> std::collections::BTreeMap<String, u64> {
    crate::read::SKIP_REASONS
        .iter()
        .skip(1)
        .map(|(key, _)| ((*key).into(), 1))
        .collect()
}

fn visible_batches(state: &Fixture) -> Vec<Batch> {
    let store = state.store.lock().unwrap();
    let mut rows: Vec<_> = store
        .submitted
        .values()
        .map(|row| row.batch.clone())
        .collect();
    rows.sort_by_key(|row| row.batch_id);
    rows.extend(fixture_batches(state));
    rows.retain(|row| !store.deleted_batches.contains(&row.batch_id));
    rows
}

async fn batches(State(state): State<Fixture>, Query(query): Query<Filters>) -> Json<Vec<Batch>> {
    let values = visible_batches(&state)
        .into_iter()
        .filter(|batch| {
            query
                .operator_id
                .as_ref()
                .is_none_or(|id| id == &batch.operator_id)
        })
        .filter(|batch| {
            query
                .status
                .as_deref()
                .is_none_or(|status| status == enum_key(&batch.status))
        })
        .skip(query.offset.unwrap_or(0))
        .take(query.limit.unwrap_or(100))
        .collect();
    Json(values)
}

async fn batch(
    State(state): State<Fixture>,
    Path(id): Path<Uuid>,
) -> Result<Json<Batch>, ErrorResponse> {
    find_batch(&state, id).map(Json).ok_or_else(not_found)
}

async fn batch_items(
    State(state): State<Fixture>,
    Path(id): Path<Uuid>,
    Query(query): Query<Filters>,
) -> Result<Json<Vec<BatchItem>>, ErrorResponse> {
    let batch = find_batch(&state, id).ok_or_else(not_found)?;
    if let Some(submitted) = state.store.lock().unwrap().submitted.get(&id) {
        return Ok(Json(
            submitted
                .rows
                .iter()
                .filter(|row| {
                    query
                        .state
                        .as_deref()
                        .is_none_or(|state| enum_key(&row.state) == state)
                })
                .filter(|row| {
                    query
                        .skip_reason
                        .as_deref()
                        .is_none_or(|reason| row.skip_reason.as_deref() == Some(reason))
                })
                .skip(query.offset.unwrap_or(0))
                .take(query.limit.unwrap_or(500))
                .cloned()
                .collect(),
        ));
    }
    if !matches!(state.scenario, Scenario::ReadOnly)
        || batch.batch_id != fixture_batch(state.now, 0).batch_id
    {
        return Ok(Json(vec![]));
    }
    let rows = (0..60)
        .map(|index| {
            let reason = crate::read::SKIP_REASONS
                .get(index + 1)
                .map(|(value, _)| *value);
            let customer_number = (!matches!(reason, Some("invalid_format" | "empty")))
                .then(|| synthetic_number(index + 1));
            BatchItem {
                position: index as u64 + 1,
                customer_number,
                state: if reason.is_some() {
                    BatchItemState::Skipped
                } else {
                    BatchItemState::Pending
                },
                skip_reason: reason.map(str::to_owned),
                outcome: None,
                attempts: 0,
            }
        })
        .filter(|row| {
            query
                .state
                .as_deref()
                .is_none_or(|state| enum_key(&row.state) == state)
        })
        .filter(|row| {
            query
                .skip_reason
                .as_deref()
                .is_none_or(|reason| row.skip_reason.as_deref() == Some(reason))
        })
        .skip(query.offset.unwrap_or(0))
        .take(query.limit.unwrap_or(500))
        .collect();
    Ok(Json(rows))
}

async fn settings_history(State(state): State<Fixture>) -> Json<Vec<SettingsChange>> {
    if !matches!(state.scenario, Scenario::ReadOnly) {
        return Json(vec![]);
    }
    Json(vec![SettingsChange {
        version: 1,
        changed_at: state.now,
        changes: std::collections::BTreeMap::from([(
            "max_concurrent_accounts".into(),
            std::collections::BTreeMap::from([
                ("old".into(), json!(4)),
                ("new".into(), json!(null)),
            ]),
        )]),
    }])
}

#[cfg(feature = "fixture")]
pub fn run() -> Result<(), Box<dyn std::error::Error>> {
    let mut args = std::env::args().skip(1);
    let scenario = Scenario::parse(&args.next().unwrap_or_else(|| "populated".into()))
        .ok_or("Use populated, empty, db_down, api_slow, large, read_only or dependency_down.")?;
    let port: u16 = args.next().unwrap_or_else(|| "0".into()).parse()?;
    if args.next().is_some() || port == 8765 {
        return Err("Use an ephemeral port or a port other than 8765.".into());
    }
    tokio::runtime::Builder::new_current_thread()
        .enable_all()
        .build()?
        .block_on(async move {
            let listener = bind(port).await?;
            println!("http://{}", listener.local_addr()?);
            axum::serve(listener, router(scenario, Utc::now())).await?;
            Ok(())
        })
}

pub(crate) async fn bind(port: u16) -> std::io::Result<TcpListener> {
    loop {
        let listener = TcpListener::bind(SocketAddr::from((Ipv4Addr::LOCALHOST, port))).await?;
        if listener.local_addr()?.port() != 8765 {
            return Ok(listener);
        }
    }
}

#[cfg(test)]
pub async fn serve_test(scenario: Scenario, now: DateTime<Utc>) -> String {
    let listener = bind(0).await.unwrap();
    let address = listener.local_addr().unwrap();
    tokio::spawn(async move {
        axum::serve(listener, router(scenario, now)).await.unwrap();
    });
    format!("http://localhost:{}", address.port())
}

#[cfg(test)]
mod tests {
    use std::sync::Arc;

    use zeroize::Zeroizing;

    use super::*;
    use crate::{
        client::{Api, Error},
        controller::{
            Poll,
            write_policy::{BatchSubmission, SettingsBaseline},
        },
        model::{Problem, wib},
        transport,
    };

    async fn serve(scenario: Scenario) -> Api {
        Api::new(&serve_test(scenario, Utc::now()).await).unwrap()
    }

    fn poll() -> Poll {
        Poll {
            summary: Default::default(),
            numbers: false,
            query: crate::read::Query::Dashboard,
            finished_totals: Default::default(),
            generation: 1,
            session: 1,
            token: Arc::new(Zeroizing::new(TOKEN.into())),
            day: wib(Utc::now()).date_naive(),
        }
    }

    #[tokio::test]
    async fn dashboard_scenarios_over_real_loopback_http() {
        let populated = serve(Scenario::Populated).await;
        let data = transport::dashboard(&populated, &poll()).await.unwrap();
        assert_eq!(data.operators.len(), 8);
        assert!(data.operators.iter().all(|row| row.latest.is_some()));
        assert_eq!(data.batches.len(), 4);
        assert!(data.history.iter().any(|row| row.counts.is_some()));

        let empty = transport::dashboard(&serve(Scenario::Empty).await, &poll())
            .await
            .unwrap();
        assert!(empty.operators.is_empty() && empty.batches.is_empty() && empty.history.is_empty());
        // An older backend without the P0 routes: still a Dashboard, the worker unknown.
        assert!(empty.worker.is_none() && empty.evidence.is_none());
        assert_eq!(
            data.worker,
            Some(crate::model::WorkerReading {
                lock_held: true,
                running_runs: 1,
                queued_runs: 1
            })
        );
        let evidence = data.evidence.expect("the fixture serves the evidence");
        assert_eq!(evidence.operators.len(), 2);
        assert_eq!(evidence.operators[1].outcomes["completed"], None);

        let down = transport::dashboard(&serve(Scenario::DbDown).await, &poll()).await;
        assert_eq!(down.err(), Some(Problem::DatabaseUnavailable));

        let large = transport::dashboard(&serve(Scenario::Large).await, &poll())
            .await
            .unwrap();
        assert!(large.history_capped);
        assert_eq!(large.operators.len(), 180);
    }

    #[tokio::test]
    async fn bearer_envelopes_etag_location_and_empty_replies() {
        let api = serve(Scenario::Populated).await;
        assert!(api.health("wrong").await.is_ok()); // Real health is public.
        let Err(Error::Http { status, body }) = api.operators("wrong").await else {
            panic!("expected 401");
        };
        assert_eq!(status, StatusCode::UNAUTHORIZED);
        assert_eq!(body.code, "unauthorized");
        assert!(!body.message.is_empty());
        assert!(body.items.is_empty());
        let (settings, etag) = api.settings(TOKEN).await.ok().unwrap();
        assert_eq!(etag, "\"1\"");
        assert_eq!(settings.max_concurrent_accounts, Some(4));
        let baseline = SettingsBaseline::capture(etag);
        let (settings, next) = api
            .patch_settings(
                TOKEN,
                &baseline,
                &SettingsPatch {
                    max_concurrent_accounts: Some(None),
                    ..Default::default()
                },
            )
            .await
            .ok()
            .unwrap();
        assert_eq!(next, "\"2\"");
        assert!(settings.max_concurrent_accounts.is_none());
        assert!(matches!(
            api.patch_settings(TOKEN, &baseline, &SettingsPatch::default())
                .await,
            Err(Error::Http {
                status: StatusCode::PRECONDITION_FAILED,
                ..
            })
        ));

        let exact = format!("{:016}, {:016}", 1, 2);
        let submission = BatchSubmission::confirm("operator_01".into(), Zeroizing::new(exact));
        let (batch, location, created) = api.create_batch(TOKEN, &submission).await.ok().unwrap();
        assert!(created);
        assert_eq!(location, format!("/v1/batches/{}", batch.batch_id));
        let (replayed, location_again, created) =
            api.create_batch(TOKEN, &submission).await.ok().unwrap();
        assert!(!created);
        assert_eq!(replayed.batch_id, batch.batch_id);
        assert_eq!(location, location_again);
        assert!(api.delete_batch(TOKEN, batch.batch_id).await.is_ok());
        assert!(
            api.put_credentials(
                TOKEN,
                "operator_01",
                &Credentials {
                    email: "fixture@example.invalid".into(),
                    pin: "000000".into()
                }
            )
            .await
            .is_ok()
        );
    }

    #[tokio::test]
    async fn socket_failure_maps_to_api_unreachable() {
        let listener = bind(0).await.unwrap();
        let port = listener.local_addr().unwrap().port();
        // Hold the address so another process cannot take it. Accept and close without a response.
        let server = tokio::spawn(async move {
            drop(listener.accept().await.unwrap());
        });
        let api = Api::new(&format!("http://127.0.0.1:{port}")).unwrap();
        assert!(matches!(api.health(TOKEN).await, Err(Error::Unreachable)));
        server.await.unwrap();
    }

    #[tokio::test]
    async fn rejects_location_that_does_not_identify_the_returned_batch() {
        let api = serve(Scenario::WrongLocation).await;
        let submission =
            BatchSubmission::confirm("operator_01".into(), Zeroizing::new(synthetic_number(1)));
        assert!(matches!(
            api.create_batch(TOKEN, &submission).await,
            Err(Error::Protocol)
        ));
    }

    #[tokio::test]
    async fn totals_failures_surface_while_cached_or_cancelled_totals_stay_known() {
        let broken = serve(Scenario::TotalsDown).await;
        let mut poll = poll();
        assert!(matches!(
            transport::dashboard(&broken, &poll).await,
            Err(Problem::DatabaseUnavailable)
        ));
        let valid = serve(Scenario::Populated).await;
        let data = transport::dashboard(&valid, &poll).await.unwrap();
        poll.finished_totals = Arc::new(
            data.history
                .into_iter()
                .filter_map(|run| run.counts.map(|counts| (run.id, counts)))
                .collect(),
        );
        assert!(transport::dashboard(&broken, &poll).await.is_ok());
        let read_only = serve(Scenario::ReadOnly).await;
        let runs = transport::dashboard(&read_only, &poll).await.unwrap();
        let cancelled = runs.history.iter().find(|row| row.id == run_id(6)).unwrap();
        let counts = cancelled
            .counts
            .expect("pre-start cancellation contributes known zeros");
        assert_eq!((counts.completed, counts.skipped, counts.failed), (0, 0, 0));
    }

    #[tokio::test]
    async fn slow_fixture_completes_while_frames_keep_the_same_session() {
        let api = serve(Scenario::ApiSlow).await;
        let poll = poll();
        let mut transport =
            transport::Transport::start(api, || {}).expect("start background transport");
        transport.session(poll.session);
        assert!(transport.dispatch(poll).is_none());

        let completion = tokio::time::timeout(Duration::from_secs(5), async {
            loop {
                transport.session(1);
                if let Some(transport::Reply::Read(completion)) = transport.next() {
                    break completion;
                }
                tokio::time::sleep(Duration::from_millis(20)).await;
            }
        })
        .await
        .expect("poll should complete despite repeated frames");
        let crate::controller::Payload::Dashboard(data) = completion.result.unwrap() else {
            panic!("expected dashboard");
        };
        assert_eq!(data.operators.len(), 8);
    }
}
