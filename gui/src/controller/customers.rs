use super::{Clock, Controller};
use crate::{
    customer::{self, Action, PAGE_SIZE, Query, ResultPage, View},
    model::{Page, wib},
    read::Data,
};

impl Controller {
    pub(super) fn complete_customers(&mut self, data: ResultPage, clock: &Clock) {
        let browse = &mut self.model.customers;
        if browse.operator != data.operator {
            browse.operator.clone_from(&data.operator);
            browse.offset = 0;
            browse.reveal = false;
        }
        if !data.allows_reveal
            || !matches!(data.result, Ok(Some(_)))
            || matches!(&self.model.read, Some(Data::Customers(previous)) if previous.settings_version != data.settings_version)
        {
            browse.reveal = false;
        }
        if let Err(problem) = data.result {
            self.model.problem = Some(problem);
            self.model.stale = self.last_success_at.is_some();
        } else {
            self.succeeded(clock);
        }
        self.model.read = Some(Data::Customers(data));
    }

    pub(super) fn reset_customers(&mut self, clock: &Clock) {
        self.model.customers = customer::Browse::default();
        self.drafts.customer_day.clear();
        self.customer_pending = customer::is_customer_page(self.model.page);
        if self.model.page == Page::DailyList {
            let day = wib(clock.utc).date_naive();
            self.model.customers.day = Some(day);
            self.drafts.customer_day = day.to_string();
        }
    }

    pub(super) fn customer_query(&self) -> Option<Query> {
        if !self.customer_pending && !self.customers_refresh() {
            return None;
        }
        let browse = &self.model.customers;
        let view = match self.model.page {
            Page::QueuePreview => View::Queue {
                first_processing_day: browse.first_processing_day,
            },
            Page::DailyList => View::Daily {
                day: browse.day?,
                offset: browse.offset,
            },
            _ => return None,
        };
        Some(Query {
            operator: browse.operator.clone(),
            view,
        })
    }

    /// With privacy mode off, a page that has rows is read again like every other page, so
    /// that full numbers never stand beside old data. Otherwise the owner refreshes it.
    fn customers_refresh(&self) -> bool {
        !self.model.privacy.is_on()
            && !self.drafts.anomaly.active
            && !self.drafts.db2.active
            && matches!(&self.model.read, Some(Data::Customers(page))
                if matches!(page.result, Ok(Some(_))))
    }

    pub(super) fn customer_action(&mut self, action: Action, clock: &Clock) {
        if !self.model.unlocked || !customer::is_customer_page(self.model.page) {
            return;
        }
        let browse = &mut self.model.customers;
        let data = match &self.model.read {
            Some(Data::Customers(data)) => Some(data),
            _ => None,
        };
        let clear_rows = match action {
            Action::Reveal(reveal) => {
                browse.reveal = reveal
                    && !self.customer_pending
                    && self.in_flight.is_none()
                    && !self.model.stale
                    && data.is_some_and(|data| {
                        data.allows_reveal && matches!(data.result, Ok(Some(_)))
                    });
                return;
            }
            Action::Operator(id)
                if data.is_some_and(|data| {
                    data.operators.iter().any(|operator| operator.id == id)
                }) =>
            {
                browse.operator = Some(id);
                browse.offset = 0;
                true
            }
            Action::FirstDay(first) if self.model.page == Page::QueuePreview => {
                browse.first_processing_day = first;
                true
            }
            Action::ApplyDay | Action::StepDay(_) if self.model.page == Page::DailyList => {
                let day = match action {
                    Action::ApplyDay => self
                        .drafts
                        .customer_day
                        .parse::<chrono::NaiveDate>()
                        .ok()
                        .filter(|day| self.drafts.customer_day == day.to_string())
                        .filter(|day| (1..=9999).contains(&chrono::Datelike::year(day))),
                    Action::StepDay(true) => browse.day.and_then(|day| day.succ_opt()),
                    Action::StepDay(false) => browse.day.and_then(|day| day.pred_opt()),
                    _ => unreachable!(),
                };
                let Some(day) = day.filter(|day| (1..=9999).contains(&chrono::Datelike::year(day)))
                else {
                    self.model.local_notice = Some("Enter a date in YYYY-MM-DD format.");
                    return;
                };
                browse.day = Some(day);
                self.drafts.customer_day = day.to_string();
                browse.offset = 0;
                true
            }
            Action::Page(next) if self.model.page == Page::DailyList => {
                let offset = browse.offset;
                browse.offset = if next {
                    let next = offset.saturating_add(PAGE_SIZE);
                    if !data.is_some_and(
                        |data| matches!(&data.result, Ok(Some(rows)) if next < rows.total),
                    ) {
                        return;
                    }
                    next
                } else {
                    offset.saturating_sub(PAGE_SIZE)
                };
                true
            }
            Action::Refresh => false,
            _ => return,
        };
        browse.reveal = false;
        if clear_rows && let Some(Data::Customers(data)) = &mut self.model.read {
            data.result = Ok(None);
        }
        self.customer_pending = true;
        self.query_changed(false, clock);
        // A manual retry bypasses the background poll schedule.
        self.due = clock.elapsed;
    }
}
