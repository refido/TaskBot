//! What must stay in view: the action of a row, every page in the rail, the state of a page
//! that waits, and the way to a next page only when there is one.
use eframe::egui::{self, accesskit::Role};
use egui_kittest::{
    Harness,
    kittest::{NodeT, Queryable},
};

use crate::{
    controller::{BrowseIntent as Browse, Controller, Intent},
    dedupe,
    fixture::{self, DedupeScenario, Scenario},
    model::{Page, RunStatus},
    pagination,
    read::PAGE_SIZE,
    usability_tests::{at, open, read, window},
};

const SMALLEST: (f32, f32) = (720., 520.);
const DEFAULT: (f32, f32) = (1100., 760.);
/// From the edge of a card to what it holds.
const CARD_MARGIN: f32 = 16.;
/// From the right edge of the window to a card, with the scroll bar of the page.
const PAGE_MARGIN: f32 = 26.;

fn drawn(controller: Controller, size: (f32, f32)) -> Harness<'static, Controller> {
    let mut h = window(controller, size);
    h.run();
    h
}

/// egui writes a warning over two widgets with one ID. It is paint only, not a label.
fn id_warnings(h: &Harness<'_, Controller>) -> Vec<String> {
    fn texts(shape: &egui::Shape, found: &mut Vec<String>) {
        match shape {
            egui::Shape::Vec(shapes) => shapes.iter().for_each(|shape| texts(shape, found)),
            egui::Shape::Text(text) if text.galley.text().contains("use of") => {
                found.push(text.galley.text().to_owned());
            }
            _ => {}
        }
    }
    let mut found = Vec::new();
    for clipped in &h.output().shapes {
        texts(&clipped.shape, &mut found);
    }
    found
}

/// A row of a table: its ID button, and the action that this row must have beside it.
type Row = (String, Option<&'static str>);

/// The rows of a table can be wider than the window, but not up to what the owner clicks.
/// Each row is checked by itself, so a button of another row or another action does not stand
/// in for one that is missing. Both edges must lie inside the card.
fn assert_in_view(h: &Harness<'_, Controller>, title: &str, rows: &[Row], width: f32) {
    let left = h.get_by_label(title).rect().left() + CARD_MARGIN;
    let right = width - PAGE_MARGIN - CARD_MARGIN;
    let inside = |name: &str, rect: egui::Rect| {
        assert!(
            rect.left() >= left && rect.right() <= right,
            "{name} at {width} is not between {left} and {right}: {rect:?}"
        );
    };
    for (id, action) in rows {
        let line = h.get_by_role_and_label(Role::Button, id).rect();
        inside(id, line);
        let Some(action) = action else { continue };
        let button = h
            .query_all_by_role_and_label(Role::Button, action)
            .map(|button| button.rect())
            .find(|rect| rect.y_range().contains(line.center().y))
            .unwrap_or_else(|| panic!("{action} of {id} is missing at {width}"));
        inside(action, button);
    }
}

fn assert_has_each(rows: &[Row], actions: &[&str]) {
    for action in actions {
        let found = rows.iter().any(|(_, own)| own.as_ref() == Some(action));
        assert!(found, "no row of this scenario has {action}");
    }
}

#[tokio::test]
async fn the_id_and_action_of_each_batch_are_in_view_at_every_size() {
    for size in [SMALLEST, DEFAULT] {
        // Batches to run, and finished ones, which offer their details instead.
        let (_, controller) = open(Scenario::ReadOnly, Page::Batches).await;
        let Some(crate::read::Data::Batches(batches)) = &controller.model.read else {
            panic!("the list must be loaded");
        };
        let rows: Vec<Row> = batches
            .iter()
            .map(|batch| {
                let action = if batch.runnable() {
                    "Run batch…"
                } else {
                    "Details"
                };
                (batch.id.to_string(), Some(action))
            })
            .collect();
        assert_has_each(&rows, &["Run batch…", "Details"]);
        assert_in_view(&drawn(controller, size), "Customer batches", &rows, size.0);
    }
}

#[tokio::test]
async fn the_id_of_each_run_and_the_cancel_of_a_queued_one_are_in_view_at_every_size() {
    // The smallest window draws the later rows only once the table is scrolled down.
    for (size, visible) in [(SMALLEST, 5), (DEFAULT, 8)] {
        let (_, controller) = open(Scenario::Populated, Page::Runs).await;
        let Some(crate::read::Data::Runs(runs)) = &controller.model.read else {
            panic!("the list must be loaded");
        };
        let rows: Vec<Row> = runs[..visible]
            .iter()
            .map(|run| {
                let queued = matches!(run.status, RunStatus::Queued);
                (run.id.to_string(), queued.then_some("Cancel…"))
            })
            .collect();
        assert_has_each(&rows, &["Cancel…"]);
        assert_in_view(&drawn(controller, size), "Run queue", &rows, size.0);
    }
}

#[tokio::test]
async fn every_page_fits_the_rail_of_the_smallest_window() {
    let (_, controller) = open(Scenario::Populated, Page::Dashboard).await;
    let h = drawn(controller, SMALLEST);
    for page in Page::ALL {
        let row = h
            .query_all_by_label(page.label())
            .map(|node| node.rect())
            .find(|rect| rect.right() < 60.)
            .unwrap_or_else(|| panic!("{} is not in the rail", page.label()));
        assert!(row.bottom() <= SMALLEST.1, "{}: {row:?}", page.label());
        assert!(row.height() >= 26., "{}: {row:?}", page.label());
    }
}

#[test]
fn a_page_without_an_answer_says_that_it_loads_and_shows_no_empty_result() {
    for size in [SMALLEST, DEFAULT] {
        for (page, words) in [
            (Page::Operators, "Loading…"),
            (Page::Batches, "Loading…"),
            (Page::Runs, "Loading…"),
            (Page::Settings, "Loading…"),
            (Page::QueuePreview, "Loading customer view…"),
            (Page::DailyList, "Loading customer view…"),
        ] {
            let mut controller = Controller::default();
            controller.drafts.token.push_str(fixture::TOKEN);
            controller.dispatch(Intent::Unlock, &at(0));
            controller.dispatch(Intent::Navigate(page), &at(0));
            let h = drawn(controller, size);
            let loading = h.get_by_label(words).rect();
            assert!(loading.bottom() < size.1, "{}: {loading:?}", page.label());
            assert_eq!(h.query_all_by_label_contains("No ").count(), 0);
            assert!(h.query_by_label("Next page").is_none());
        }
    }
}

#[tokio::test]
async fn open_comparisons_of_several_pairs_do_not_share_an_id() {
    let scenario = Scenario::Deduplication(DedupeScenario::Succeeded);
    let (api, mut controller) = open(scenario, Page::Deduplication).await;
    controller.dispatch(Intent::Dedupe(dedupe::Action::Load), &at(0));
    read(&api, &mut controller, 0).await;
    let h = drawn(controller, (1100., 1600.));
    assert!(h.query_all_by_label("Quota").count() > 1, "two comparisons");
    assert_eq!(id_warnings(&h), Vec::<String>::new());
}

#[test]
fn next_page_needs_one_row_more_than_the_page_shows() {
    for (count, more) in [(0, false), (PAGE_SIZE, false), (PAGE_SIZE + 1, true)] {
        let mut h = Harness::new_ui(|ui| pagination::show(ui, 0, count, &mut Vec::new()));
        h.run();
        let next = h.get_by_role_and_label(Role::Button, "Next page");
        assert_eq!(!next.accesskit_node().is_disabled(), more, "{count} rows");
    }
}

#[tokio::test]
async fn the_last_batch_items_are_a_page_of_their_own_and_no_page_follows() {
    let (api, mut controller) = open(Scenario::ReadOnly, Page::Batches).await;
    let Some(crate::read::Data::Batches(rows)) = &controller.model.read else {
        panic!("the list must be loaded");
    };
    let id = rows[0].id;
    controller.dispatch(Intent::Browse(Browse::Batch(id)), &at(1));
    read(&api, &mut controller, 1).await;
    let mut positions = Vec::new();
    for (step, last) in [(1, false), (2, true)] {
        let Some(crate::read::Data::Batch(detail)) = &controller.model.read else {
            panic!("the batch must be loaded");
        };
        let rows = crate::read::page(&detail.items);
        positions.extend(rows.iter().map(|row| row.position));
        let mut h = drawn(controller, (1100., 3000.));
        let next = h.get_by_role_and_label(Role::Button, "Next page");
        assert_eq!(next.accesskit_node().is_disabled(), last);
        controller = std::mem::take(h.state_mut());
        if !last {
            controller.dispatch(Intent::Browse(Browse::Page(true)), &at(step + 1));
            read(&api, &mut controller, step + 1).await;
        }
    }
    // Every item once: the extra row of the first page is the first row of the second.
    assert_eq!(positions, (1..=60).collect::<Vec<_>>());
}
