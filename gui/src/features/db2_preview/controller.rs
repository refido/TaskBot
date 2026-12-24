//! The screen's state machine: actions in, at most one request out, responses applied.

use super::{
    Action, Area, Day, Entries, Failure, Kind, MAX_OFFSET, Manual, Outcome, PAGE_SIZE, Params,
    Request, Response, Screen, TIMED_OUT,
};
use crate::model::Problem;
use uuid::Uuid;

impl Screen {
    fn request(&mut self, kind: Kind) -> Option<Request> {
        self.ticket += 1;
        self.busy = true;
        self.problem = None;
        Some(Request {
            ticket: self.ticket,
            kind,
        })
    }

    /// Clear every list and pasted value without touching drafts or open comparison IDs.
    fn forget_rows(&mut self) {
        self.page = None;
        self.baseline = None;
        self.list_changed = false;
        self.reveal = false;
        self.allows_reveal = false;
        self.settings_version = None;
        self.manual = Manual::default();
    }

    /// First read: the inside area with the default inputs.
    pub fn start(&mut self) -> Option<Request> {
        if self.available == Some(false) {
            return None;
        }
        self.load()
    }

    /// Once per unlock the backend is asked whether it has the preview route.
    pub fn probe_wanted(&mut self) -> bool {
        let wanted = !self.probed && self.available.is_none();
        self.probed |= wanted;
        wanted
    }

    /// The answer of that check; a failed check (`None`) changes nothing.
    pub fn probe_done(&mut self, answer: Option<bool>) {
        match answer {
            Some(true) => self.available = Some(true),
            Some(false) => self.switch_off(),
            None => {}
        }
    }

    /// The route is off: forget everything shown and send nothing until the next unlock.
    fn switch_off(&mut self) {
        self.leave();
        self.days.clear();
        self.problem = None;
        self.available = Some(false);
        self.probed = true;
    }

    /// The background request ended without a reply.
    pub fn abandon(&mut self) {
        self.ticket += 1;
        self.busy = false;
        self.problem = Some(Problem::Response);
    }

    /// Lock: forget everything. The open comparisons are returned as (operator, ID) so the
    /// shell can discard them on the API: Lock ends a same-day comparison, as closing the
    /// terminal ends the CLI's (Parity Q16).
    pub fn lock(&mut self) -> Vec<(String, Uuid)> {
        let open = self
            .days
            .iter()
            .filter_map(|(operator, day)| match day {
                Day::Open { opened, .. } => Some((operator.clone(), opened.comparison_id)),
                _ => None,
            })
            .collect();
        let ticket = self.ticket + 1;
        *self = Self::default();
        self.ticket = ticket;
        open
    }

    /// Navigation away: clear rows and pasted values, and cancel what is in flight.
    pub fn leave(&mut self) {
        self.forget_rows();
        self.ticket += 1;
        self.busy = false;
        self.notice = None;
        self.active = false;
    }

    fn load(&mut self) -> Option<Request> {
        let params = match self.draft.params() {
            Ok(params) => params,
            Err(issues) => {
                self.issues = issues;
                return None;
            }
        };
        self.issues.clear();
        self.forget_rows();
        self.applied = Some(params.clone());
        self.offset = 0;
        self.request(Kind::Page {
            operator: self.operator.clone(),
            params,
            offset: 0,
            fresh: true,
        })
    }

    pub fn dispatch(&mut self, action: Action) -> Option<Request> {
        self.notice = None;
        if self.available == Some(false) {
            return None;
        }
        match action {
            Action::Show => {
                if self.available != Some(true) || self.active {
                    return None;
                }
                self.active = true;
                self.start()
            }
            Action::Hide => {
                self.leave();
                None
            }
            Action::Edited => {
                self.issues.clear();
                self.closing_issues.clear();
                None
            }
            Action::Reveal(reveal) => {
                self.reveal = reveal && self.allows_reveal && self.page.is_some() && !self.busy;
                None
            }
            Action::Paste(raw) => {
                match Entries::parse(&raw) {
                    Ok(entries) => {
                        self.manual.entries = entries;
                        self.manual.issue = None;
                    }
                    Err(issue) => {
                        self.manual.entries = Entries::default();
                        self.manual.issue = Some(issue);
                    }
                }
                None
            }
            Action::ClearManual => {
                self.manual = Manual::default();
                None
            }
            Action::RestartDay => {
                if let Some(operator) = &self.operator
                    && matches!(self.days.get(operator), Some(Day::Closed(_) | Day::Gone(_)))
                {
                    self.days.remove(operator);
                }
                None
            }
            _ if self.busy => None,
            Action::Load => self.load(),
            Action::Operator(id) => {
                if !self.operators.iter().any(|operator| operator.id == id) {
                    return None;
                }
                self.operator = Some(id);
                self.load()
            }
            Action::Page(next) => {
                let applied = self.applied.clone()?;
                let total = self.page.as_ref()?.total;
                let offset = if next {
                    let next = self.offset.saturating_add(PAGE_SIZE);
                    if next >= total || next > MAX_OFFSET {
                        return None;
                    }
                    next
                } else {
                    self.offset.saturating_sub(PAGE_SIZE)
                };
                self.page = None;
                self.reveal = false;
                self.offset = offset;
                self.request(Kind::Page {
                    operator: self.operator.clone(),
                    params: applied,
                    offset,
                    fresh: false,
                })
            }
            Action::Compare => {
                let operator = self.operator.clone()?;
                if self.manual.entries.is_empty() {
                    return None;
                }
                let params = self.compare_params()?;
                let numbers = std::mem::take(&mut self.manual.entries);
                self.manual.result = None;
                self.manual.issue = None;
                self.request(Kind::Manual {
                    operator,
                    params,
                    numbers,
                })
            }
            Action::OpenDay => {
                let operator = self.operator.clone()?;
                if !matches!(self.day(), Day::Idle) {
                    return None;
                }
                let params = self.compare_params()?;
                self.request(Kind::OpenDay { operator, params })
            }
            Action::CloseDay => {
                let operator = self.operator.clone()?;
                let Day::Open { opened, area } = self.day().clone() else {
                    return None;
                };
                let closing = if area == Area::Outside {
                    match self.closing.parse() {
                        Ok(outside) => Some(outside),
                        Err(issues) => {
                            self.closing_issues = issues;
                            return None;
                        }
                    }
                } else {
                    None
                };
                self.closing_issues.clear();
                self.request(Kind::CloseDay {
                    operator,
                    id: opened.comparison_id,
                    closing,
                })
            }
            Action::DiscardDay => {
                let operator = self.operator.clone()?;
                let Day::Open { opened, .. } = self.day().clone() else {
                    return None;
                };
                self.request(Kind::Discard {
                    operator,
                    id: opened.comparison_id,
                })
            }
        }
    }

    fn compare_params(&mut self) -> Option<Params> {
        match self.draft.params() {
            Ok(params) => {
                self.issues.clear();
                Some(params)
            }
            Err(issues) => {
                self.issues = issues;
                None
            }
        }
    }

    pub fn complete(&mut self, response: Response) {
        if response.ticket != self.ticket {
            return; // Locked, left or superseded while the request was in flight.
        }
        self.busy = false;
        match response.outcome.failure() {
            Some(Failure::SwitchOff) => return self.switch_off(),
            Some(Failure::TimedOut) => {
                if matches!(response.outcome, Outcome::Page(_)) {
                    self.page = None;
                }
                self.notice = Some(TIMED_OUT);
                return;
            }
            _ => {}
        }
        let operator = response.operator;
        match response.outcome {
            Outcome::Page(Ok(result)) => {
                self.operators = result.operators;
                if self.operator != result.operator {
                    self.operator = result.operator;
                }
                self.numbers = result.numbers;
                self.settings_version = Some(result.settings_version);
                self.allows_reveal = result.allows_reveal && result.page.is_some();
                self.reveal = false;
                if let Some(page) = &result.page {
                    let current = (page.token.clone(), page.total, page.eligible);
                    match &self.baseline {
                        Some(previous) if !response.fresh => {
                            if *previous != current {
                                self.list_changed = true;
                            }
                        }
                        _ => self.list_changed = false,
                    }
                    self.baseline = Some(current);
                }
                self.page = result.page;
            }
            Outcome::Page(Err(failure)) => {
                self.page = None;
                self.problem = Some(failure.problem());
            }
            Outcome::Manual(Ok(result)) => self.manual.result = Some(result),
            Outcome::Manual(Err(failure)) => {
                self.manual.issue = Some(match failure {
                    Failure::Invalid => "The API refused the list. Paste it again.",
                    _ => "The comparison did not finish. Paste the list again.",
                });
                if !matches!(failure, Failure::Invalid) {
                    self.problem = Some(failure.problem());
                }
            }
            Outcome::Opened(Ok(opened)) => {
                if let (Some(operator), Some(area)) = (operator, response.area) {
                    self.days.insert(operator, Day::Open { opened, area });
                }
            }
            Outcome::Opened(Err(failure)) => {
                self.notice = Some(match failure {
                    Failure::ComparisonOpen => {
                        "This operator already has an open comparison on the API. It ends at the end of the WIB day or after 12 hours."
                    }
                    Failure::Invalid => "Check the outside sales inputs.",
                    _ => "The comparison could not be opened.",
                });
                if matches!(failure, Failure::Problem(_)) {
                    self.problem = Some(failure.problem());
                }
            }
            Outcome::Closed(result) => {
                let Some(operator) = operator else { return };
                match result {
                    Ok(result) => {
                        self.days.insert(operator, Day::Closed(result));
                    }
                    Err(Failure::WibDayChanged) => {
                        self.days.insert(
                            operator,
                            Day::Gone("The WIB date changed. Start a new same-day comparison."),
                        );
                    }
                    Err(Failure::ComparisonGone) => {
                        self.days.insert(
                            operator,
                            Day::Gone(
                                "The comparison is no longer open (expired or the API restarted). Start again.",
                            ),
                        );
                    }
                    Err(Failure::Invalid) => {
                        self.notice = Some("Check the closing sales inputs.");
                    }
                    Err(failure) => self.problem = Some(failure.problem()),
                }
            }
            Outcome::Discarded(result) => {
                let Some(operator) = operator else { return };
                match result {
                    Ok(()) | Err(Failure::ComparisonGone) => {
                        self.days.remove(&operator);
                    }
                    Err(failure) => self.problem = Some(failure.problem()),
                }
            }
        }
    }
}

impl Failure {
    pub fn problem(self) -> Problem {
        match self {
            Self::Problem(problem) => problem,
            _ => Problem::Response,
        }
    }
}
