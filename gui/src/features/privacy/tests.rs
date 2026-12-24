//! The mode by itself, with a clock and the answers of the API.
use std::time::Duration;

use crate::model::Problem;

use super::{Answer, Gate, Privacy, Status, Why};

fn s(seconds: u64) -> Duration {
    Duration::from_secs(seconds)
}

fn open(version: u64) -> Result<Answer, Problem> {
    Ok(Answer {
        version,
        masked: false,
    })
}

fn masked(version: u64) -> Result<Answer, Problem> {
    Ok(Answer {
        version,
        masked: true,
    })
}

/// Turned off at 0 and answered at once.
fn off(reply: Result<Answer, Problem>) -> Privacy {
    let mut privacy = Privacy::default();
    privacy.turn_off();
    let ticket = privacy.take_check(s(0)).unwrap();
    privacy.answered(ticket, reply, s(0));
    privacy
}

#[test]
fn it_starts_on_and_leaves_each_page_its_own_reveal() {
    let mut privacy = Privacy::default();
    assert!(privacy.is_on());
    assert_eq!(privacy.status(), Status::On);
    assert_eq!(privacy.gate(Some(1), true), Gate::Manual);
    assert!(privacy.gate(Some(1), true).reveals(true));
    assert!(!privacy.gate(Some(1), true).reveals(false));
    assert_eq!(privacy.take_check(s(0)), None, "nothing to ask while on");
}

#[test]
fn nothing_shows_before_the_api_has_said_that_masking_is_off() {
    let mut privacy = Privacy::default();
    privacy.turn_off();
    assert!(!privacy.is_on());
    assert_eq!(privacy.gate(Some(7), true), Gate::Hidden(Why::Checking));
    let ticket = privacy.take_check(s(0)).unwrap();
    assert_eq!(privacy.take_check(s(0)), None, "one check at a time");
    assert_eq!(privacy.gate(Some(7), true), Gate::Hidden(Why::Checking));
    privacy.answered(ticket, open(7), s(1));
    assert_eq!(privacy.status(), Status::Showing);
    assert_eq!(privacy.gate(Some(7), true), Gate::Shown);
}

#[test]
fn masking_in_the_api_or_a_failed_check_keeps_numbers_hidden() {
    let privacy = off(masked(7));
    assert_eq!(privacy.status(), Status::Masked);
    assert!(!privacy.allows());
    assert_eq!(privacy.gate(Some(7), true), Gate::Hidden(Why::Masked));
    let privacy = off(Err(Problem::TimedOut));
    assert_eq!(privacy.status(), Status::Failed);
    assert_eq!(privacy.gate(Some(7), true), Gate::Hidden(Why::Failed));
}

#[test]
fn a_page_must_be_current_and_read_under_the_same_settings() {
    let privacy = off(open(7));
    assert_eq!(privacy.gate(Some(6), true), Gate::Hidden(Why::Outdated));
    assert_eq!(privacy.gate(Some(8), true), Gate::Hidden(Why::Outdated));
    assert_eq!(privacy.gate(None, true), Gate::Hidden(Why::NotRead));
    assert_eq!(privacy.gate(Some(7), false), Gate::Hidden(Why::Stale));
}

#[test]
fn the_check_repeats_and_one_failure_hides_the_numbers_at_once() {
    let mut privacy = off(open(7));
    assert_eq!(privacy.wake(), Some(s(10)));
    assert_eq!(privacy.take_check(s(9)), None);
    let ticket = privacy.take_check(s(10)).unwrap();
    assert!(privacy.allows(), "the last answer still counts");
    privacy.answered(ticket, Err(Problem::Unreachable), s(11));
    assert_eq!(privacy.status(), Status::Failed);
    assert_eq!(privacy.take_check(s(20)), None);
    let ticket = privacy.take_check(s(21)).unwrap();
    privacy.answered(ticket, open(7), s(21));
    assert!(privacy.allows());
}

#[test]
fn an_answer_ends_by_itself_when_the_next_one_does_not_come() {
    let mut privacy = off(open(7));
    let ticket = privacy.take_check(s(10)).unwrap();
    assert_eq!(privacy.wake(), Some(s(20)));
    privacy.tick(s(19));
    assert!(privacy.allows());
    privacy.tick(s(20));
    assert_eq!(privacy.status(), Status::Checking);
    // The slow answer still counts, but only from the moment its question was sent.
    privacy.answered(ticket, open(7), s(25));
    assert!(privacy.allows());
    privacy.tick(s(30));
    assert!(!privacy.allows());
}

#[test]
fn an_answer_that_took_longer_than_it_counts_shows_nothing() {
    let mut privacy = Privacy::default();
    privacy.turn_off();
    let ticket = privacy.take_check(s(0)).unwrap();
    privacy.answered(ticket, open(7), s(20));
    assert_eq!(privacy.status(), Status::Checking);
}

#[test]
fn turning_it_on_drops_the_answer_that_is_on_its_way() {
    let mut privacy = off(open(7));
    let late = privacy.take_check(s(10)).unwrap();
    privacy.turn_on();
    assert_eq!(privacy.status(), Status::On);
    assert_eq!(privacy.wake(), None);
    privacy.answered(late, open(7), s(11));
    assert_eq!(privacy.status(), Status::On);
    privacy.turn_off();
    assert_eq!(privacy.status(), Status::Checking, "the old grant is gone");
    let current = privacy.take_check(s(12)).unwrap();
    privacy.answered(late, open(7), s(12));
    assert_eq!(privacy.status(), Status::Checking, "a late answer");
    privacy.answered(current, open(7), s(12));
    privacy.answered(current, masked(7), s(13));
    assert!(privacy.allows(), "one answer for each question");
}

#[test]
fn a_newer_settings_version_hides_the_numbers_and_asks_again_once() {
    let mut privacy = off(open(7));
    privacy.saw(7);
    privacy.saw(6);
    assert!(privacy.allows());
    privacy.saw(8);
    assert_eq!(privacy.status(), Status::Checking);
    let ticket = privacy.take_check(s(1)).unwrap();
    privacy.saw(8);
    assert!(privacy.awaits(ticket), "a second page does not restart it");
    privacy.answered(ticket, open(8), s(1));
    assert_eq!(privacy.gate(Some(8), true), Gate::Shown);
    assert_eq!(privacy.gate(Some(7), true), Gate::Hidden(Why::Outdated));
}

#[test]
fn a_saved_setting_makes_the_check_in_flight_worthless() {
    let mut privacy = off(open(7));
    let before = privacy.take_check(s(10)).unwrap();
    privacy.ask_again();
    privacy.answered(before, open(7), s(11));
    assert_eq!(privacy.status(), Status::Checking);
    let after = privacy.take_check(s(11)).unwrap();
    privacy.answered(after, masked(8), s(11));
    assert_eq!(privacy.status(), Status::Masked);
}

#[test]
fn a_window_that_cannot_be_watched_closes_every_reveal_for_good() {
    let mut privacy = off(open(7));
    privacy.window_unwatched();
    assert_eq!(privacy.status(), Status::Unwatched);
    privacy.turn_off();
    assert!(privacy.is_on() && !privacy.allows());
    assert_eq!(privacy.take_check(s(30)), None);
    let gate = privacy.gate(Some(7), true);
    assert_eq!(gate, Gate::Hidden(Why::Unwatched));
    assert!(!gate.reveals(true), "also the page's own reveal");
}
