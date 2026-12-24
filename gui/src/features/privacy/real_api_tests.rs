//! Privacy mode against the real API and database. `tests/contract/test_gui_privacy_postgres.py`
//! serves the API with one batch of synthetic numbers and starts this test. The pages are drawn
//! in egui's headless test window.

use egui_kittest::kittest::Queryable;

use super::Status;
use crate::{
    client::Api,
    controller::{BrowseIntent as Browse, Controller, Intent, write_policy::SettingsBaseline},
    model::Page,
    read::Data,
    usability_tests::{at, exposed, read, window},
    wire::SettingsPatch,
};

async fn check(api: &Api, controller: &mut Controller, seconds: u64) -> Status {
    let (ticket, token) = controller.privacy_take_check(&at(seconds)).unwrap();
    let reply = super::check(api, &token).await;
    controller.privacy_reply(ticket, Some(reply), &at(seconds));
    controller.model.privacy.status()
}

async fn patch(api: &Api, token: &str, patch: SettingsPatch) {
    let (_, etag) = api.settings(token).await.ok().unwrap();
    api.patch_settings(token, &SettingsBaseline::capture(etag), &patch)
        .await
        .ok()
        .unwrap();
}

fn masking(on: bool) -> SettingsPatch {
    SettingsPatch {
        mask_nik: Some(on),
        ..Default::default()
    }
}

/// How many full numbers the page keeps in memory. `None`: it asked for none.
fn kept(controller: &Controller) -> Option<usize> {
    let Some(Data::Batch(detail)) = &controller.model.read else {
        panic!("the batch stays open")
    };
    let numbers = detail.numbers.as_ref()?;
    Some(numbers.values.iter().flatten().count())
}

#[tokio::test]
#[ignore = "Requires the isolated API of test_gui_privacy_postgres.py"]
async fn the_mode_shows_only_what_the_real_api_allows() {
    let origin = std::env::var("TASKBOT_GUI_REHEARSAL_ORIGIN").expect("the rehearsal's API");
    let port: u16 = origin
        .strip_prefix("http://127.0.0.1:")
        .and_then(|port| port.parse().ok())
        .expect("a literal loopback origin");
    assert!(port != 0 && port != 8765, "never the live API");
    let token = std::env::var("TASKBOT_GUI_REHEARSAL_TOKEN").expect("the synthetic token");
    let api = Api::new(&origin).unwrap();
    let mut controller = Controller::default();
    controller.drafts.token.push_str(&token);
    controller.dispatch(Intent::Unlock, &at(0));
    controller.dispatch(Intent::Navigate(Page::Batches), &at(0));
    read(&api, &mut controller, 0).await;
    let Some(Data::Batches(rows)) = &controller.model.read else {
        panic!("the list must be loaded")
    };
    let batch = Intent::Browse(Browse::Batch(rows[0].id));
    controller.dispatch(batch, &at(0));

    // The API masks numbers unless its settings say otherwise.
    controller.dispatch(Intent::Privacy(false), &at(0));
    assert_eq!(check(&api, &mut controller, 0).await, Status::Masked);
    read(&api, &mut controller, 0).await;
    assert_eq!(kept(&controller), None);
    let mut h = window(controller, (1400., 2400.));
    h.run();
    assert!(!exposed(&h));
    h.get_by_label_contains("Customer-number masking is on in Settings");

    patch(&api, &token, masking(false)).await;
    assert_eq!(check(&api, h.state_mut(), 10).await, Status::Showing);
    read(&api, h.state_mut(), 10).await;
    h.run();
    assert_eq!(kept(h.state()), Some(2));
    assert!(exposed(&h));

    // Any other setting makes a new version, and the rows on screen belong to the old one.
    let other = SettingsPatch {
        headless: Some(false),
        ..Default::default()
    };
    patch(&api, &token, other).await;
    assert_eq!(check(&api, h.state_mut(), 20).await, Status::Showing);
    h.run();
    assert!(!exposed(&h));
    read(&api, h.state_mut(), 20).await;
    h.run();
    assert!(exposed(&h));

    // The owner's switch changes nothing in the API.
    let (before, _) = api.settings(&token).await.ok().unwrap();
    h.state_mut().dispatch(Intent::Privacy(true), &at(21));
    read(&api, h.state_mut(), 30).await;
    h.run();
    assert_eq!(kept(h.state()), None);
    assert!(!exposed(&h));
    let (after, _) = api.settings(&token).await.ok().unwrap();
    assert_eq!(before.version, after.version);
    assert!(!after.mask_nik);

    // Masking that comes back on wins over rows that were read a moment ago.
    h.state_mut().dispatch(Intent::Privacy(false), &at(31));
    assert_eq!(check(&api, h.state_mut(), 31).await, Status::Showing);
    read(&api, h.state_mut(), 40).await;
    h.run();
    assert!(exposed(&h));
    patch(&api, &token, masking(true)).await;
    assert_eq!(check(&api, h.state_mut(), 41).await, Status::Masked);
    h.run();
    assert_eq!(kept(h.state()), None);
    assert!(!exposed(&h));
}
