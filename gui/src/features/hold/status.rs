//! Open Rekap holds that need action (Operator API Q25, DEC-063), read-only.
//!
//! The API lists each operator's open holds, with the count, the count from an earlier WIB
//! day (a hold made on day D is overdue from 00:00 WIB on D+1) and the oldest age. The GUI shows them as a needing-action status on the
//! Dashboard and the Runs page. A hold shows its run ID, hold time (WIB) and the masked
//! customer number only; a number that arrives unmasked is hidden here too.
use crate::{
    controller::Intent,
    facts,
    model::{Page, wib},
    read, status, table, theme,
};
use chrono::{DateTime, Utc};
use eframe::egui;
use uuid::Uuid;

pub struct Hold {
    pub run_id: Uuid,
    pub held_at: DateTime<Utc>,
    pub customer: String,
    pub overdue: bool,
}

pub struct OperatorHolds {
    pub operator: String,
    pub open: u64,
    pub overdue: u64,
    pub oldest_seconds: Option<u64>,
    pub holds: Vec<Hold>,
}

pub struct HoldStatus {
    pub operators: Vec<OperatorHolds>,
}

impl HoldStatus {
    pub fn open(&self) -> u64 {
        self.operators.iter().map(|row| row.open).sum()
    }

    pub fn overdue(&self) -> u64 {
        self.operators.iter().map(|row| row.overdue).sum()
    }

    /// Nothing to show: the switch is off, or there are no open holds.
    pub fn is_empty(&self) -> bool {
        self.open() == 0
    }
}

pub fn age_text(seconds: u64) -> String {
    let (days, hours, minutes) = (
        seconds / 86_400,
        seconds % 86_400 / 3_600,
        seconds % 3_600 / 60,
    );
    match (days, hours) {
        (0, 0) => format!("{minutes} min"),
        (0, _) => format!("{hours} h {minutes} min"),
        _ => format!("{days} d {hours} h"),
    }
}

/// What one read of the route says about Rekap settlement.
pub enum Reading {
    /// Settlement is off: nothing to show, and the GUI stops asking for this session.
    Off,
    On(HoldStatus),
}

/// Whether to ask for the holds on this poll. Until the API has answered for this session
/// the GUI asks once, on any poll; after `enabled: false` (or a missing route) it never asks
/// again; with settlement on it asks with the Dashboard and Runs polls.
pub fn wants_reading(known: Option<(u64, bool)>, session: u64, query: &crate::read::Query) -> bool {
    match known {
        Some((known_session, enabled)) if known_session == session => {
            enabled
                && matches!(
                    query,
                    crate::read::Query::Dashboard | crate::read::Query::Runs { .. }
                )
        }
        _ => true,
    }
}

/// The answer of the route. A transient failure is `None`: nothing is learned.
pub fn reading(result: Result<crate::wire::RekapHolds, crate::client::Error>) -> Option<Reading> {
    match result {
        Ok(value) => Some(from_wire(value).map_or(Reading::Off, Reading::On)),
        Err(crate::client::Error::Http { status, .. }) if status.as_u16() == 404 => {
            Some(Reading::Off)
        }
        Err(_) => None,
    }
}

/// `None` when the API reports the feature off (`enabled: false`).
pub fn from_wire(value: crate::wire::RekapHolds) -> Option<HoldStatus> {
    value.enabled.then(|| HoldStatus {
        operators: value
            .operators
            .into_iter()
            .map(|row| OperatorHolds {
                operator: row.operator_id,
                open: row.open_count,
                overdue: row.overdue_count,
                oldest_seconds: row.oldest_age_seconds,
                holds: row
                    .holds
                    .into_iter()
                    .map(|hold| Hold {
                        run_id: hold.run_id,
                        held_at: hold.held_at,
                        customer: safe_number(&hold.customer_number),
                        overdue: hold.overdue,
                    })
                    .collect(),
            })
            .collect(),
    })
}

/// The API already masks the number; anything without a mask is hidden completely.
fn safe_number(value: &str) -> String {
    if value.contains('*') {
        value
            .chars()
            .filter(|c| c.is_ascii_digit() || *c == '*')
            .collect()
    } else {
        read::masked(Some(value)).unwrap_or_default()
    }
}

/// The needing-action status. Nothing is drawn when there is no open hold.
pub fn show(ui: &mut egui::Ui, status: Option<&HoldStatus>, intents: &mut Vec<Intent>) {
    let Some(status) = status.filter(|status| !status.is_empty()) else {
        return;
    };
    theme::card(ui, |ui| {
        theme::title(ui, "Rekap holds", 16.);
        let overdue = status.overdue();
        if overdue > 0 {
            status::dot(
                ui,
                status::Tone::Warning,
                format!(
                    "Needs action: {overdue} hold{} from an earlier day",
                    if overdue == 1 { "" } else { "s" },
                ),
            );
        } else {
            status::dot(
                ui,
                status::Tone::Neutral,
                format!("{} open, none from an earlier day", status.open()),
            );
        }
        theme::hint(
            ui,
            "A hold never expires on its own. Its operator starts no new run until you settle it in Recovery. The other operators go on.",
        );
        if ui.button("Open Recovery").clicked() {
            intents.push(Intent::Navigate(Page::Recovery));
        }
        let summaries: Vec<_> = status
            .operators
            .iter()
            .map(|operator| {
                let oldest = operator
                    .oldest_seconds
                    .map(|seconds| format!(" · oldest {}", age_text(seconds)))
                    .unwrap_or_default();
                let text = format!(
                    "{} open · {} need action{oldest}",
                    operator.open, operator.overdue
                );
                facts::fact(&operator.operator, text)
            })
            .collect();
        facts::list(ui, &summaries);
        overdue_holds(ui, status);
    });
}

/// The holds from an earlier day, one row each.
fn overdue_holds(ui: &mut egui::Ui, status: &HoldStatus) {
    let rows: Vec<(&str, &Hold)> = status
        .operators
        .iter()
        .flat_map(|operator| {
            let overdue = operator.holds.iter().filter(|hold| hold.overdue);
            overdue.map(|hold| (operator.operator.as_str(), hold))
        })
        .collect();
    if rows.is_empty() {
        return;
    }
    table::show_sized(
        ui,
        "rekap-holds",
        &[
            table::text("Operator", 104.),
            table::text("Held since (WIB)", 132.),
            table::text("Customer number", 156.),
            table::text("Run ID", 292.),
        ],
        rows.len(),
        rows.len().min(6) as f32 * 35.,
        |ui, index, col| {
            let (operator, hold) = rows[index];
            match col {
                0 => ui.monospace(operator),
                1 => ui.label(format!("{} WIB", wib(hold.held_at).format("%d %b %H:%M"))),
                2 => ui.monospace(&hold.customer),
                _ => ui.monospace(hold.run_id.to_string()),
            };
        },
    );
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::wire::{RekapHold, RekapHolds, RekapOperatorHolds};

    fn wire(enabled: bool, number: &str) -> RekapHolds {
        RekapHolds {
            enabled,
            checked_at: Utc::now(),
            operators: vec![RekapOperatorHolds {
                operator_id: "operator_01".into(),
                open_count: 2,
                overdue_count: 1,
                oldest_age_seconds: Some(97_000),
                holds: vec![RekapHold {
                    run_id: Uuid::from_u128(1),
                    held_at: Utc::now(),
                    customer_number: number.into(),
                    age_seconds: 97_000,
                    overdue: true,
                }],
            }],
        }
    }

    #[test]
    fn disabled_api_shows_nothing() {
        assert!(from_wire(wire(false, "999900****0001")).is_none());
    }

    #[test]
    fn counts_and_masked_number_survive() {
        let status = from_wire(wire(true, "999900****0001")).unwrap();
        assert_eq!((status.open(), status.overdue()), (2, 1));
        assert_eq!(status.operators[0].holds[0].customer, "999900****0001");
        assert!(!status.is_empty());
    }

    #[test]
    fn an_unmasked_number_is_never_kept() {
        let status = from_wire(wire(true, "9999000000000001")).unwrap();
        let shown = &status.operators[0].holds[0].customer;
        assert!(!shown.contains("9999000000000001") && !shown.chars().any(|c| c.is_ascii_digit()));
    }

    #[test]
    fn ages_read_plainly() {
        assert_eq!(age_text(59), "0 min");
        assert_eq!(age_text(3_660), "1 h 1 min");
        assert_eq!(age_text(97_000), "1 d 2 h");
    }
}
