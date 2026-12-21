mod app;
mod backend;
#[cfg(all(feature = "bench", windows))]
mod bench;
mod client;
mod controller;
#[cfg(test)]
mod drift;
mod features;
#[cfg(any(test, feature = "fixture"))]
mod fixture;
mod model;
mod read;
#[cfg(test)]
mod read_tests;
mod read_transport;
mod storage;
#[cfg(any(test, feature = "fixture", all(feature = "bench", windows)))]
mod synthetic;
mod transport;
mod ui;
#[cfg(test)]
mod usability_tests;
mod wire;
#[cfg(test)]
mod write_tests;
mod write_transport;

// Screens and shared pieces keep short paths: `crate::search` is `features::search`.
use features::{
    batches, customer, dashboard, db2_preview, dedupe, diagnostics, edit, help, hold, operators,
    recovery, run_queue, runs, search, settings, setup, standalone_runs,
};
use ui::{
    brand,
    components::{action, calendar, glossary, number_visibility, page, pagination, status, table},
    doodle, navigation, shell, theme,
};

pub fn run() -> eframe::Result {
    app::run()
}

#[cfg(feature = "fixture")]
pub fn run_fixture() -> Result<(), Box<dyn std::error::Error>> {
    fixture::run()
}
