//! Why a run ended as it did: the API's `diagnosis` and `rekap_settlement` blocks (P0).
//!
//! The run's technical `status` stays as it is; this only explains it. A count the API could
//! not read arrives as null and is shown as "Unavailable", never as zero. No text here asks
//! the owner to start a run again.
use std::collections::BTreeMap;

use eframe::egui::{self, Ui};
use serde::{Deserialize, Serialize};

use crate::{
    facts::{self, fact},
    status::Tone,
};

#[derive(Clone, Default, Serialize, Deserialize, PartialEq, Debug)]
pub struct Outcomes {
    pub requested: Option<u64>,
    pub processed: Option<u64>,
    pub remaining: Option<u64>,
    pub completed: Option<u64>,
    pub transaction_errors: Option<u64>,
    pub customers_skipped: Option<u64>,
    pub out_of_stock: Option<u64>,
    pub unconfirmed: Option<u64>,
}

#[derive(Clone, Serialize, Deserialize, PartialEq, Debug)]
pub struct RekapFence {
    pub selection_held: Option<u64>,
    pub sale_step_held: Option<u64>,
    pub fence_failed: Option<bool>,
    pub settlement_state: Option<String>,
}

#[derive(Clone, Serialize, Deserialize, PartialEq, Debug)]
pub struct Diagnosis {
    pub cause: String,
    pub error_type: Option<String>,
    pub factors: Vec<String>,
    pub outcomes: Outcomes,
    pub rekap_fence: Option<RekapFence>,
    pub rekap_shadow: Option<BTreeMap<String, Option<u64>>>,
}

/// The run detail's settlement block (`RekapSettlementOut`), as far as the GUI shows it.
#[derive(Clone, Serialize, Deserialize, PartialEq, Debug)]
pub struct Settlement {
    pub revision: u64,
    pub publication: String,
    pub outcomes: BTreeMap<String, u64>,
    pub held: u64,
    pub audit_holds: u64,
}

pub const UNAVAILABLE: &str = "Unavailable";

/// One sentence for the cause code, and how serious it is.
pub fn cause(code: &str) -> (Tone, &'static str) {
    match code {
        "queued" => (Tone::Neutral, "Waiting for the worker."),
        "running" => (Tone::Good, "The worker is processing customers."),
        "cancelled" => (Tone::Neutral, "Cancelled before the worker started it."),
        "database_queue_disabled" => (
            Tone::Neutral,
            "Cancelled because the database queue was switched off.",
        ),
        "all_completed" => (Tone::Good, "Every requested customer was completed."),
        "nothing_to_process" => (Tone::Good, "There was nothing to process."),
        "stopped_by_owner" => (Tone::Neutral, "Stopped by the owner."),
        "dashboard_unusable" => (
            Tone::Warning,
            "The shop dashboard could not be recovered, so the run stopped.",
        ),
        "customer_outcomes" => (
            Tone::Warning,
            "The run had no error of its own. Some customers were not completed; the split \
             below says why.",
        ),
        "worker_error" => (Tone::Failed, "The worker process stopped with an error."),
        "rekap_fence_failed" => (
            Tone::Failed,
            "The Rekap holds could not be read, so the run stopped before the next sale.",
        ),
        "account_failed" => (
            Tone::Failed,
            "The account stopped before the end, for example at login.",
        ),
        "preparation_failed" => (
            Tone::Failed,
            "The run was refused before login: no customer was sold and no report was \
             written.",
        ),
        "worker_stopped" => (
            Tone::Warning,
            "The worker stopped during the run. Check its sales in Rekap Penjualan.",
        ),
        "previous_quota_recovered" => (
            Tone::Warning,
            "An earlier run's quota updates were recovered first; this run sold nothing.",
        ),
        "sale_unconfirmed" => (
            Tone::Warning,
            "A sale's result was not confirmed. Check it in Rekap Penjualan.",
        ),
        "review_required" => (Tone::Warning, "The run needs review."),
        _ => (Tone::Neutral, "Cause unavailable."),
    }
}

pub fn factor(code: &str) -> &'static str {
    match code {
        "transaction_errors" => "Transaction errors",
        "sale_unconfirmed" => "Unconfirmed sales",
        "customers_skipped" => "Customers skipped",
        "out_of_stock" => "Out of stock",
        "queue_remaining" => "Customers left in the queue",
        "rekap_held" => "Customers held for Rekap settlement",
        "rekap_fence_failed" => "Rekap holds unreadable",
        "outcomes_unavailable" => "Counts unavailable",
        _ => "Other",
    }
}

pub fn settlement_state(code: Option<&str>) -> &'static str {
    match code {
        None => "Did not run",
        Some("nothing_held") => "Nothing held",
        Some("settled") => "Settled",
        Some("policy_unapproved") => "Policy not approved",
        Some("read_failed") => "Rekap could not be read",
        Some("apply_failed") => "A decision could not be applied",
        Some("failed") => "Settlement failed",
        Some(_) => UNAVAILABLE,
    }
}

pub fn count(value: Option<u64>) -> String {
    value.map_or_else(|| UNAVAILABLE.into(), |value| value.to_string())
}

/// The outcome split in display order.
pub fn outcome_rows(outcomes: &Outcomes) -> [(&'static str, Option<u64>); 8] {
    [
        ("Requested", outcomes.requested),
        ("Processed", outcomes.processed),
        ("Completed", outcomes.completed),
        ("Transaction errors", outcomes.transaction_errors),
        ("Unconfirmed sales", outcomes.unconfirmed),
        ("Customers skipped (shop rules)", outcomes.customers_skipped),
        ("Out of stock", outcomes.out_of_stock),
        ("Left in the queue", outcomes.remaining),
    ]
}

pub const SHADOW_VERDICTS: [(&str, &str); 4] = [
    ("match", "Match"),
    ("no_match_yet", "No match yet"),
    ("ambiguous", "Ambiguous"),
    ("error", "Error"),
];

/// Folded for a clean run, open otherwise, so the summary beside it stays in view.
pub(crate) fn show(ui: &mut Ui, diagnosis: &Diagnosis, settlement: Option<&Settlement>) {
    let clean = matches!(
        diagnosis.cause.as_str(),
        "all_completed" | "nothing_to_process" | "queued" | "running"
    );
    egui::CollapsingHeader::new("Why the run ended")
        .id_salt("run-diagnosis")
        .default_open(!clean)
        .show(ui, |ui| body(ui, diagnosis, settlement));
}

fn joined(parts: impl IntoIterator<Item = String>) -> String {
    parts.into_iter().collect::<Vec<_>>().join(" · ")
}

fn body(ui: &mut Ui, diagnosis: &Diagnosis, settlement: Option<&Settlement>) {
    let (tone, sentence) = cause(&diagnosis.cause);
    crate::status::sentence(ui, tone, sentence);
    let mut why = Vec::new();
    if let Some(name) = &diagnosis.error_type {
        why.push(fact("Error", name).code());
    }
    if !diagnosis.factors.is_empty() {
        let reasons = diagnosis.factors.iter().map(|code| factor(code).to_owned());
        why.push(fact("Reasons", joined(reasons)));
    }
    facts::list(ui, &why);
    if !matches!(diagnosis.cause.as_str(), "queued" | "running") {
        let split: Vec<_> = outcome_rows(&diagnosis.outcomes)
            .into_iter()
            .map(|(label, value)| (label, count(value)))
            .collect();
        facts::counts(ui, &split);
    }
    let mut rekap = Vec::new();
    if let Some(fence) = &diagnosis.rekap_fence {
        rekap.extend([
            fact(
                "Rekap settlement",
                settlement_state(fence.settlement_state.as_deref()),
            ),
            fact("Held at selection", count(fence.selection_held)),
            fact("Held during the run", count(fence.sale_step_held)),
            fact(
                "Rekap hold check",
                match fence.fence_failed {
                    Some(true) => "Could not be read",
                    Some(false) => "Read",
                    None => UNAVAILABLE,
                },
            ),
        ]);
    }
    if let Some(settlement) = settlement {
        rekap.extend([
            fact("Sales still held", settlement.held.to_string()),
            fact("Audit holds", settlement.audit_holds.to_string()),
        ]);
    }
    facts::show(ui, &rekap);
    if settlement.is_some_and(|settlement| settlement.publication == "pending") {
        ui.weak("Settlement decisions are still being published.");
    }
    if let Some(shadow) = &diagnosis.rekap_shadow {
        ui.label(shadow_text(shadow));
    }
}

/// A missing or unreadable verdict reads "Unavailable", never 0.
fn shadow_text(shadow: &BTreeMap<String, Option<u64>>) -> String {
    format!(
        "Rekap shadow check: {}",
        joined(
            SHADOW_VERDICTS.iter().map(|(key, label)| format!(
                "{label} {}",
                count(shadow.get(*key).copied().flatten())
            ))
        )
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn every_api_cause_and_factor_has_its_own_text() {
        let causes = [
            "queued",
            "running",
            "cancelled",
            "database_queue_disabled",
            "all_completed",
            "nothing_to_process",
            "stopped_by_owner",
            "dashboard_unusable",
            "customer_outcomes",
            "worker_error",
            "rekap_fence_failed",
            "account_failed",
            "preparation_failed",
            "worker_stopped",
            "previous_quota_recovered",
            "sale_unconfirmed",
            "review_required",
        ];
        let unknown = cause("future_code").1;
        let mut seen = std::collections::BTreeSet::new();
        for code in causes {
            let text = cause(code).1;
            assert_ne!(text, unknown, "{code}");
            assert!(seen.insert(text), "{code} repeats a text");
            let lower = text.to_lowercase();
            for word in ["replay", "start again", "try again", "retry", "queue again"] {
                assert!(!lower.contains(word), "{code} suggests {word}");
            }
        }
        for code in [
            "transaction_errors",
            "sale_unconfirmed",
            "customers_skipped",
            "out_of_stock",
            "queue_remaining",
            "rekap_held",
            "rekap_fence_failed",
            "outcomes_unavailable",
        ] {
            assert_ne!(factor(code), "Other", "{code}");
        }
    }

    #[test]
    fn null_counts_read_as_unavailable_never_zero() {
        let diagnosis: Diagnosis = serde_json::from_value(json!({
            "cause": "preparation_failed",
            "error_type": "SettlementSourceUnsupportedError",
            "factors": [],
            "outcomes": {
                "requested": null, "processed": null, "remaining": null, "completed": null,
                "transaction_errors": null, "customers_skipped": null, "out_of_stock": null,
                "unconfirmed": null
            },
            "rekap_fence": null,
            "rekap_shadow": null
        }))
        .unwrap();
        for (_, value) in outcome_rows(&diagnosis.outcomes) {
            assert_eq!(count(value), UNAVAILABLE);
        }
        assert_eq!(count(Some(0)), "0");
        assert_eq!(settlement_state(None), "Did not run");
        assert_eq!(settlement_state(Some("customer text")), UNAVAILABLE);
    }

    #[test]
    fn an_unreadable_shadow_verdict_is_unavailable_never_zero() {
        let shadow: BTreeMap<String, Option<u64>> =
            serde_json::from_value(json!({"match": 2, "no_match_yet": null, "ambiguous": 0}))
                .unwrap();
        assert_eq!(
            shadow_text(&shadow),
            "Rekap shadow check: Match 2 · No match yet Unavailable · Ambiguous 0 · Error Unavailable"
        );
    }
}
