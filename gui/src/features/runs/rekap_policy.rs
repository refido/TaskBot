//! The Rekap check settings a run really had: the API's `rekap_policy` block (P4).
//!
//! Read-only. The run recorded them itself, so they hold whatever the backend is set to now.
//! A run without the block did not record them, and that is never shown as "Off".
use eframe::egui::Ui;
use serde::Deserialize;

use super::view::compact_metrics;

pub(crate) const TITLE: &str = "Rekap check settings";

#[derive(Deserialize)]
pub struct Limits {
    pub seconds: u32,
    pub requests: u32,
    pub interval_ms: u32,
    pub rereads: u32,
    pub reread_seconds: u32,
    pub skew: u32,
    pub window_seconds: u32,
}

#[derive(Deserialize)]
pub struct RekapPolicy {
    pub status: String,
    pub limits: Option<Limits>,
    pub limits_used: Option<bool>,
}

/// The state beside the title, and one sentence that explains it.
fn status(policy: Option<&RekapPolicy>, running: bool) -> (&'static str, &'static str) {
    let Some(policy) = policy else {
        return (
            "Not recorded",
            "This run has no record of its settings. The check may have been off, the run may be \
             from an older TaskBot version, or the record could not be read.",
        );
    };
    match (policy.status.as_str(), policy.limits_used) {
        ("on", Some(true)) => (
            "On",
            "The check started to read Rekap Penjualan with these limits.",
        ),
        ("on", Some(false)) => (
            "On",
            "The check ended before it could read Rekap Penjualan, so these limits were not used.",
        ),
        ("on", None) if running => (
            "On",
            "The check reads Rekap Penjualan after the last customer, with these limits.",
        ),
        ("on", None) => (
            "On",
            "The check left no result, so it is not known if these limits were used.",
        ),
        ("invalid_limits", _) => (
            "On, but a limit is not valid",
            "One of the backend's TASKBOT_REKAP_ limits was not valid when this run started, so \
             its check reads nothing.",
        ),
        ("not_started", _) => (
            "On, but could not start",
            "The check could not start, so this run sells without it.",
        ),
        ("off", _) => ("Off", "The check was switched off when this run started."),
        _ => (
            "Unknown",
            "This GUI does not know the state that the backend reported.",
        ),
    }
}

fn rows(limits: &Limits) -> Vec<(String, String)> {
    [
        ("Total time limit", limits.seconds, " s"),
        ("Most data requests", limits.requests, ""),
        ("Least time between requests", limits.interval_ms, " ms"),
        ("Most repeat reads", limits.rereads, ""),
        ("Wait before a repeat read", limits.reread_seconds, " s"),
        ("Extra time on each side of a sale", limits.skew, " s"),
        ("Longest sale that can match", limits.window_seconds, " s"),
    ]
    .map(|(label, value, unit)| (label.into(), format!("{value}{unit}")))
    .into()
}

/// `results` tells whether the check's own section is shown above this one.
pub(super) fn show(ui: &mut Ui, policy: Option<&RekapPolicy>, running: bool, results: bool) {
    let (state, explanation) = status(policy, running);
    eframe::egui::CollapsingHeader::new(format!("{TITLE} · {state}"))
        .id_salt("rekap-check-settings")
        .show(ui, |ui| {
            ui.label(explanation);
            let Some(policy) = policy else {
                return;
            };
            if policy.limits_used == Some(true) && !results {
                ui.weak(
                    "Its results are shown only while the backend runs with \
                     TASKBOT_REKAP_SHADOW=1.",
                );
            }
            if let Some(limits) = &policy.limits {
                compact_metrics(ui, rows(limits));
            }
        });
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::{Value, json};

    fn policy(status: &str, limits_used: Value) -> RekapPolicy {
        serde_json::from_value(
            json!({"status": status, "limits": null, "limits_used": limits_used}),
        )
        .unwrap()
    }

    #[test]
    fn a_run_without_a_record_is_never_called_off() {
        for running in [true, false] {
            assert_eq!(status(None, running).0, "Not recorded");
        }
        assert_eq!(status(Some(&policy("off", json!(null))), false).0, "Off");
        assert_eq!(
            status(Some(&policy("future_code", json!(null))), false).0,
            "Unknown"
        );
    }

    #[test]
    fn each_limit_stands_beside_its_own_name_and_unit() {
        let limits: Limits = serde_json::from_value(json!({
            "seconds": 90, "requests": 25, "interval_ms": 750, "rereads": 1,
            "reread_seconds": 12, "skew": 7, "window_seconds": 240
        }))
        .unwrap();
        let shown = rows(&limits);
        let shown: Vec<_> = shown
            .iter()
            .map(|(name, value)| (name.as_str(), value.as_str()))
            .collect();
        assert_eq!(
            shown,
            [
                ("Total time limit", "90 s"),
                ("Most data requests", "25"),
                ("Least time between requests", "750 ms"),
                ("Most repeat reads", "1"),
                ("Wait before a repeat read", "12 s"),
                ("Extra time on each side of a sale", "7 s"),
                ("Longest sale that can match", "240 s"),
            ]
        );
    }

    #[test]
    fn every_state_has_its_own_explanation() {
        let states = [
            (policy("on", json!(true)), false),
            (policy("on", json!(false)), false),
            (policy("on", json!(null)), true),
            (policy("on", json!(null)), false),
            (policy("invalid_limits", json!(null)), false),
            (policy("not_started", json!(null)), false),
            (policy("off", json!(null)), false),
            (policy("future_code", json!(null)), false),
        ];
        let mut texts: std::collections::BTreeSet<_> = states
            .iter()
            .map(|(policy, running)| status(Some(policy), *running).1)
            .collect();
        texts.insert(status(None, false).1);
        assert_eq!(texts.len(), states.len() + 1);
        // Only a finished read may say that the limits were used.
        for (policy, running) in &states {
            let used = status(Some(policy), *running)
                .1
                .starts_with("The check started to read ");
            assert_eq!(used, policy.limits_used == Some(true));
        }
    }
}
