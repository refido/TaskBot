//! One WIB day's run evidence (`GET /v1/run-evidence`) and the text the owner shares (P0).
//!
//! The text replaces the totals copied by hand after each run. It holds counts, codes and
//! operator labels only. A sum the API could not read says "unavailable", and each Rekap
//! sum says how many runs it covers, so a partial total never looks complete.
use std::collections::BTreeMap;
use std::fmt::Write as _;

use chrono::NaiveDate;
use eframe::egui::{self, Ui};
use serde::Deserialize;
use uuid::Uuid;

use super::diagnosis::{self, Diagnosis};

#[derive(Deserialize, Clone, Debug, PartialEq)]
pub struct Operator {
    pub operator_id: String,
    pub runs: u64,
    pub finished_runs: u64,
    pub statuses: BTreeMap<String, u64>,
    pub outcomes: BTreeMap<String, Option<u64>>,
    pub unreadable: BTreeMap<String, u64>,
    pub rekap_fence_runs: u64,
    pub selection_held: Option<u64>,
    pub sale_step_held: Option<u64>,
    pub fence_failed_runs: Option<u64>,
    pub settlement_states: BTreeMap<String, u64>,
    pub rekap_shadow_runs: u64,
    pub rekap_shadow: Option<BTreeMap<String, u64>>,
    pub held_runs: u64,
    pub held: Option<u64>,
}

#[derive(Deserialize, Clone, Debug, PartialEq)]
pub struct Run {
    pub run_id: Uuid,
    pub operator_id: String,
    pub status: String,
    pub diagnosis: Diagnosis,
    pub held: Option<u64>,
}

#[derive(Deserialize, Clone, Debug, PartialEq)]
pub struct Evidence {
    pub day: NaiveDate,
    pub runs: u64,
    pub partial: bool,
    pub statuses: BTreeMap<String, u64>,
    pub causes: BTreeMap<String, u64>,
    pub operators: Vec<Operator>,
    pub items: Vec<Run>,
}

const OUTCOMES: [(&str, &str); 8] = [
    ("requested", "requested"),
    ("processed", "processed"),
    ("remaining", "left in the queue"),
    ("completed", "completed"),
    ("transaction_errors", "transaction errors"),
    ("unconfirmed", "unconfirmed sales"),
    ("customers_skipped", "customers skipped"),
    ("out_of_stock", "out of stock"),
];

fn value(value: Option<u64>) -> String {
    value.map_or_else(|| "unavailable".into(), |value| value.to_string())
}

fn status_label(code: &str) -> &str {
    match code {
        "queued" => "Queued",
        "running" => "Running",
        "completed" => "Completed",
        "completed_with_errors" => "Completed with errors",
        "failed" => "Failed",
        "needs_review" => "Needs review",
        "cancelled" => "Cancelled",
        other => other,
    }
}

fn counts(map: &BTreeMap<String, u64>, label: impl Fn(&str) -> String) -> String {
    map.iter()
        .map(|(key, count)| format!("{} {count}", label(key)))
        .collect::<Vec<_>>()
        .join(", ")
}

fn covered(runs: u64, of: u64) -> String {
    if runs == of {
        format!("{runs} runs")
    } else {
        format!("{runs} of {of} runs")
    }
}

/// The plain text the owner shares: totals per operator, then one line per run.
pub fn text(evidence: &Evidence) -> String {
    let mut out = String::new();
    let _ = writeln!(out, "TaskBot run evidence, {} (WIB)", evidence.day);
    let _ = writeln!(
        out,
        "Runs: {}{}",
        evidence.runs,
        if evidence.statuses.is_empty() {
            String::new()
        } else {
            format!(
                " ({})",
                counts(&evidence.statuses, |code| status_label(code).into())
            )
        }
    );
    if evidence.partial {
        let _ = writeln!(
            out,
            "Partial: the day has more runs than were read. The totals cover the first {}.",
            evidence.runs
        );
    }
    for row in &evidence.operators {
        let finished = row.finished_runs;
        let _ = writeln!(
            out,
            "\n{}: {} runs, {finished} finished",
            row.operator_id, row.runs
        );
        let outcome = |key: &str| value(row.outcomes.get(key).copied().flatten());
        let line = OUTCOMES
            .iter()
            .map(|(key, label)| format!("{label} {}", outcome(key)))
            .collect::<Vec<_>>()
            .join(", ");
        let _ = writeln!(out, "  {line}");
        if !row.unreadable.is_empty() {
            let missing = row
                .unreadable
                .iter()
                .map(|(key, runs)| {
                    let label = OUTCOMES
                        .iter()
                        .find(|(code, _)| code == key)
                        .map_or(key.as_str(), |(_, label)| label);
                    format!("{label} in {runs} runs")
                })
                .collect::<Vec<_>>()
                .join(", ");
            let _ = writeln!(out, "  Not readable: {missing}");
        }
        if row.rekap_fence_runs == 0 {
            let _ = writeln!(out, "  Rekap hold checks: unavailable");
        } else {
            let _ = writeln!(
                out,
                "  Rekap hold checks ({}): held at selection {}, held during the run {}, \
                 runs stopped by an unreadable check {}",
                covered(row.rekap_fence_runs, finished),
                value(row.selection_held),
                value(row.sale_step_held),
                value(row.fence_failed_runs),
            );
            let _ = writeln!(
                out,
                "  Rekap settlement: {}",
                counts(&row.settlement_states, |code| {
                    let state = (code != "did_not_run").then_some(code);
                    diagnosis::settlement_state(state).to_lowercase()
                })
            );
        }
        if row.held_runs == 0 {
            let _ = writeln!(out, "  Sales still held: unavailable");
        } else {
            let _ = writeln!(
                out,
                "  Sales still held ({}): {}",
                covered(row.held_runs, finished),
                value(row.held)
            );
        }
        match &row.rekap_shadow {
            Some(shadow) => {
                let verdicts = diagnosis::SHADOW_VERDICTS
                    .iter()
                    .map(|(key, label)| {
                        format!(
                            "{} {}",
                            label.to_lowercase(),
                            value(shadow.get(*key).copied())
                        )
                    })
                    .collect::<Vec<_>>()
                    .join(", ");
                let _ = writeln!(
                    out,
                    "  Rekap shadow ({}): {verdicts}",
                    covered(row.rekap_shadow_runs, finished)
                );
            }
            None => {
                let _ = writeln!(out, "  Rekap shadow: unavailable");
            }
        }
    }
    if !evidence.items.is_empty() {
        let _ = writeln!(out, "\nRuns:");
    }
    for run in &evidence.items {
        let id = run.run_id.to_string();
        let mut line = format!(
            "  {}…{} {} {}: {}",
            &id[..4],
            &id[id.len() - 4..],
            run.operator_id,
            status_label(&run.status),
            diagnosis::cause(&run.diagnosis.cause).1
        );
        if let Some(name) = &run.diagnosis.error_type {
            let _ = write!(line, " Error: {name}.");
        }
        if !run.diagnosis.factors.is_empty() {
            let factors = run
                .diagnosis
                .factors
                .iter()
                .map(|code| diagnosis::factor(code).to_lowercase())
                .collect::<Vec<_>>()
                .join(", ");
            let _ = write!(line, " Reasons: {factors}.");
        }
        let _ = writeln!(out, "{line}");
    }
    out
}

/// The Dashboard card: per-operator lines and a button that copies the text.
pub(crate) fn card(ui: &mut Ui, evidence: Option<&Evidence>) {
    crate::theme::title(ui, "Today's run evidence", 16.);
    let Some(evidence) = evidence else {
        ui.weak("Run evidence unavailable. An older backend may not provide it.");
        return;
    };
    if evidence.partial {
        crate::status::dot(
            ui,
            crate::status::Tone::Warning,
            "Partial: more runs than were read",
        );
    }
    if evidence.operators.is_empty() {
        ui.weak("No runs submitted today.");
    }
    for row in &evidence.operators {
        let outcome = |key: &str| value(row.outcomes.get(key).copied().flatten());
        ui.label(format!(
            "{}: {} runs · completed {} · errors {} · skipped {} · out of stock {} · left {}",
            row.operator_id,
            row.runs,
            outcome("completed"),
            outcome("transaction_errors"),
            outcome("customers_skipped"),
            outcome("out_of_stock"),
            outcome("remaining"),
        ));
    }
    let shared = text(evidence);
    ui.horizontal(|ui| {
        if ui
            .button("Copy evidence")
            .on_hover_text("Counts and codes only, no customer numbers.")
            .clicked()
        {
            ui.ctx().copy_text(shared.clone());
        }
        ui.weak("Share this text instead of copying totals by hand.");
    });
    egui::CollapsingHeader::new("Show evidence text")
        .id_salt("run-evidence-text")
        .show(ui, |ui| {
            ui.monospace(shared);
        });
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn evening() -> serde_json::Value {
        json!({
            "day": "2026-12-16", "runs": 2, "partial": false,
            "statuses": {"completed_with_errors": 1, "needs_review": 1},
            "causes": {"customer_outcomes": 1, "preparation_failed": 1},
            "operators": [
                {
                    "operator_id": "operator_01", "runs": 1, "finished_runs": 1,
                    "statuses": {"completed_with_errors": 1},
                    "outcomes": {
                        "requested": 1952, "processed": 102, "remaining": 1850,
                        "completed": 100, "transaction_errors": 0,
                        "customers_skipped": 1, "out_of_stock": 1, "unconfirmed": 0
                    },
                    "unreadable": {}, "rekap_fence_runs": 1, "selection_held": 0,
                    "sale_step_held": 0, "fence_failed_runs": 0,
                    "settlement_states": {"nothing_held": 1}, "rekap_shadow_runs": 1,
                    "rekap_shadow": {"match": 100, "no_match_yet": 0, "ambiguous": 0,
                                     "error": 0},
                    "held_runs": 0, "held": null
                },
                {
                    "operator_id": "operator_02", "runs": 1, "finished_runs": 1,
                    "statuses": {"needs_review": 1},
                    "outcomes": {
                        "requested": null, "processed": null, "remaining": null,
                        "completed": null, "transaction_errors": null,
                        "customers_skipped": null, "out_of_stock": null, "unconfirmed": null
                    },
                    "unreadable": {"completed": 1}, "rekap_fence_runs": 0,
                    "selection_held": null, "sale_step_held": null, "fence_failed_runs": null,
                    "settlement_states": {}, "rekap_shadow_runs": 0, "rekap_shadow": null,
                    "held_runs": 0, "held": null
                }
            ],
            "items": [
                {
                    "run_id": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaa9766",
                    "operator_id": "operator_02", "status": "needs_review", "held": null,
                    "diagnosis": {
                        "cause": "preparation_failed",
                        "error_type": "SettlementSourceUnsupportedError",
                        "factors": [],
                        "outcomes": {
                            "requested": null, "processed": null, "remaining": null,
                            "completed": null, "transaction_errors": null,
                            "customers_skipped": null, "out_of_stock": null,
                            "unconfirmed": null
                        },
                        "rekap_fence": null, "rekap_shadow": null
                    }
                }
            ]
        })
    }

    #[test]
    fn the_text_names_every_count_and_never_turns_unavailable_into_zero() {
        let evidence: Evidence = serde_json::from_value(evening()).unwrap();
        let text = text(&evidence);
        assert!(text.starts_with("TaskBot run evidence, 2026-12-16 (WIB)"));
        assert!(text.contains("requested 1952, processed 102, left in the queue 1850"));
        assert!(text.contains("customers skipped 1, out of stock 1"));
        assert!(text.contains("Rekap settlement: nothing held 1"));
        assert!(text.contains("Rekap shadow (1 runs): match 100, no match yet 0"));
        let second = &text[text.find("\noperator_02:").unwrap()..text.rfind("\nRuns:").unwrap()];
        assert!(second.contains("completed unavailable"));
        assert!(second.contains("Rekap hold checks: unavailable"));
        assert!(second.contains("Rekap shadow: unavailable"));
        assert!(!second.contains("completed 0"));
        assert!(text.contains("Error: SettlementSourceUnsupportedError."));
        let lower = text.to_lowercase();
        for word in ["replay", "start again", "try again", "retry"] {
            assert!(!lower.contains(word), "{word}");
        }
        assert!(!text.chars().collect::<String>().contains("Partial"));
    }

    #[test]
    fn partial_days_and_partial_coverage_are_named() {
        let mut value = evening();
        value["partial"] = json!(true);
        value["operators"][0]["finished_runs"] = json!(3);
        let evidence: Evidence = serde_json::from_value(value).unwrap();
        let text = text(&evidence);
        assert!(text.contains("Partial: the day has more runs than were read."));
        assert!(text.contains("Rekap shadow (1 of 3 runs)"));
        assert!(text.contains("Rekap hold checks (1 of 3 runs)"));
    }

    #[test]
    fn the_text_never_holds_a_full_customer_number() {
        let evidence: Evidence = serde_json::from_value(evening()).unwrap();
        let text = text(&evidence);
        let digits = text
            .split(|c: char| !c.is_ascii_digit())
            .map(str::len)
            .max()
            .unwrap_or(0);
        assert!(digits < 16);
    }
}
