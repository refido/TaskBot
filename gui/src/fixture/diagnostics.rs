//! Synthetic logging levels for the fixture server (LG1).
//!
//! `Scenario::Diagnostics` picks the kind. `diagnostics_tests.rs` also serves these
//! through its own small router, to record the request.
use axum::{Json, http::StatusCode, response::IntoResponse};
use serde_json::{Value, json};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Kind {
    /// Nothing configured: console INFO and files DEBUG, both default.
    Default,
    /// Both set in the configuration.
    Configured,
    /// A value that is not a level. The API sends null and never the raw value.
    Unrecognized,
    /// The API has `TASKBOT_API_DIAGNOSTICS` off.
    Hidden,
    /// The API answers with a server error.
    Broken,
}

impl Kind {
    /// The names the fixture binary accepts: `diagnostics_default` and so on.
    #[cfg(feature = "fixture")]
    pub fn parse(raw: &str) -> Option<Self> {
        Some(match raw {
            "diagnostics_default" => Self::Default,
            "diagnostics_configured" => Self::Configured,
            "diagnostics_unrecognized" => Self::Unrecognized,
            "diagnostics_hidden" => Self::Hidden,
            "diagnostics_broken" => Self::Broken,
            _ => return None,
        })
    }
}

pub fn body(kind: Kind) -> Value {
    let (console, files) = match kind {
        Kind::Configured => (
            json!({"level": "WARNING", "origin": "configured"}),
            json!({"level": "DEBUG", "origin": "configured"}),
        ),
        Kind::Unrecognized => (
            json!({"level": null, "origin": "unrecognized"}),
            json!({"level": "DEBUG", "origin": "default"}),
        ),
        _ => (
            json!({"level": "INFO", "origin": "default"}),
            json!({"level": "DEBUG", "origin": "default"}),
        ),
    };
    json!({
        "source": "api_process_configuration",
        "run_logs": {"console": console, "files": files},
        "api_server": {"level": "INFO", "origin": "fixed"},
        "launcher_output": {"level": "INFO", "origin": "fixed"}
    })
}

pub fn response(kind: Kind) -> impl IntoResponse {
    match kind {
        Kind::Hidden => (
            StatusCode::NOT_FOUND,
            Json(json!({"code": "not_found", "message": "Not Found"})),
        )
            .into_response(),
        Kind::Broken => (
            StatusCode::INTERNAL_SERVER_ERROR,
            Json(json!({"code": "internal_error", "message": "Internal error"})),
        )
            .into_response(),
        _ => Json(body(kind)).into_response(),
    }
}
