//! The four wait times in the settings form (DEC-107). The API gives each default, suggestion
//! and maximum. A value that it would not take is saved as the default, and the form says so
//! before the owner saves.
use eframe::egui::{self, RichText, Ui};

use crate::{
    form,
    read::{Wait, WaitTime, Waits},
    status::{Tone, sentence},
};

#[derive(Clone, PartialEq)]
pub struct WaitDraft {
    pub wait: Wait,
    /// What the owner typed. It is never changed for them, so a slip stays visible.
    pub text: String,
}

impl WaitDraft {
    pub fn of(waits: &Waits) -> Vec<Self> {
        let Waits::Known(waits) = waits else {
            return Vec::new();
        };
        waits
            .iter()
            .map(|wait| Self {
                wait: wait.clone(),
                text: wait.seconds.to_string(),
            })
            .collect()
    }

    /// The number that is sent. Any other text is sent as `null`, never as it was typed.
    pub fn number(&self) -> Option<f64> {
        let text = self.text.trim();
        let plain = text.bytes().all(|byte| matches!(byte, b'0'..=b'9' | b'.'));
        let number = text.parse::<f64>().ok()?;
        (plain && number.is_finite()).then_some(number)
    }

    pub fn allowed(&self) -> bool {
        self.number()
            .is_some_and(|number| (self.wait.default..=self.wait.longest).contains(&number))
    }

    /// What the API will save, in the words of the review.
    pub fn outcome(&self) -> String {
        match self.number() {
            Some(number) if self.allowed() => seconds(number),
            _ => format!(
                "{} (the default, because the value typed is not allowed)",
                seconds(self.wait.default)
            ),
        }
    }
}

pub(crate) fn seconds(value: f64) -> String {
    format!("{value} s")
}

/// The advice for a slow connection or a slow shop.
pub(crate) fn when_slow(wait: &Wait) -> String {
    format!("{} to {}", wait.slow[0], seconds(wait.slow[1]))
}

fn purpose(time: WaitTime) -> &'static str {
    match time {
        WaitTime::PuzzleResult => {
            "For the puzzle to disappear after the slider is released, on every attempt."
        }
        WaitTime::PuzzlePicture => {
            "For each of the first two puzzle pictures after the sale click."
        }
        WaitTime::SaleResult => "For the return-home button after the puzzle.",
        WaitTime::LoginStock => "For the stock figure after the first login of a run.",
    }
}

pub(crate) fn show(ui: &mut Ui, waits: &mut [WaitDraft]) {
    if waits.is_empty() {
        return;
    }
    ui.add_space(8.);
    crate::theme::strong(ui, "Wait times");
    ui.label(
        "How long TaskBot waits for the shop before it gives up. It goes on as soon as the shop \
         answers. A longer wait does not prove that no sale happened. A change applies to runs \
         that start later.",
    );
    for draft in waits {
        ui.scope(|ui| {
            ui.spacing_mut().item_spacing.y = 4.;
            row(ui, draft);
        });
    }
}

fn row(ui: &mut Ui, draft: &mut WaitDraft) {
    form::row(ui, draft.wait.time.label(), |ui, label| {
        ui.horizontal(|ui| {
            ui.add(
                egui::TextEdit::singleline(&mut draft.text)
                    .char_limit(16)
                    .desired_width(64.),
            )
            .labelled_by(label.id);
            ui.label("seconds");
        });
    });
    let wait = &draft.wait;
    let (default, longest) = (wait.default, wait.longest);
    if !draft.allowed() {
        sentence(
            ui,
            Tone::Warning,
            format!(
                "Enter a number from {default} to {longest}, with a point for decimals. \
                 Otherwise the default of {} is saved.",
                seconds(default)
            ),
        );
    }
    ui.label(RichText::new(purpose(wait.time)).weak());
    ui.label(
        RichText::new(format!(
            "Default {}. Suggested for a slow connection or shop: {}. At most {}.",
            seconds(default),
            when_slow(wait),
            seconds(longest)
        ))
        .weak(),
    );
}

#[cfg(test)]
mod tests {
    use super::*;

    fn draft(text: &str) -> WaitDraft {
        WaitDraft {
            wait: Wait {
                time: WaitTime::PuzzleResult,
                seconds: 3.5,
                default: 3.5,
                slow: [6., 8.],
                longest: 10.,
            },
            text: text.into(),
        }
    }

    #[test]
    fn only_a_plain_number_within_the_range_is_allowed() {
        for (text, number) in [("3.5", 3.5), (" 7.25 ", 7.25), ("10", 10.), ("6.", 6.)] {
            let draft = draft(text);
            assert_eq!(draft.number(), Some(number), "{text}");
            assert!(draft.allowed(), "{text}");
            assert_eq!(draft.outcome(), format!("{number} s"));
        }
        for (text, number) in [
            ("3.49", Some(3.49)),
            ("10.01", Some(10.01)),
            ("0", Some(0.)),
            ("", None),
            (".", None),
            ("7,5", None),
            ("-7", None),
            ("+7", None),
            ("1e1", None),
            ("7 s", None),
            ("1.2.3", None),
            ("nan", None),
            ("inf", None),
            ("\u{667}", None),
        ] {
            let draft = draft(text);
            assert_eq!(draft.number(), number, "{text}");
            assert!(!draft.allowed(), "{text}");
            assert!(draft.outcome().starts_with("3.5 s (the default"), "{text}");
        }
        assert_eq!(draft(&"9".repeat(400)).number(), None);
    }
}
