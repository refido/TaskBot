//! The owner's label for the Rekap hold skip reason (Test migration Q14, DEC-063).
//!
//! The batch skip reason `rekap_hold` is shown with a label the owner picks in Settings:
//! one of four suggestions, or their own text. The text is plain: trimmed, not empty, at
//! most [`MAX_CHARS`] characters, with no control, bidirectional-override, zero-width or
//! markup (`<`, `>`) characters. The choice is stored with the other preferences and only
//! when it differs from the default, so a default install keeps its preference file.
use eframe::egui;
use serde::{Deserialize, Deserializer, Serialize, Serializer};

pub const DEFAULT: &str = "Held for Rekap check";
pub const SUGGESTIONS: [&str; 4] = [
    DEFAULT,
    "On hold: unverified sale",
    "Awaiting Rekap verification",
    "Ditahan: menunggu cek Rekap",
];
pub const MAX_CHARS: usize = 60;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Problem {
    Empty,
    TooLong,
    NotPlainText,
}

impl Problem {
    pub fn label(self) -> &'static str {
        match self {
            Self::Empty => "Enter a label.",
            Self::TooLong => "Use at most 60 characters.",
            Self::NotPlainText => "Use plain text: no line breaks, tags or hidden characters.",
        }
    }
}

/// Characters a plain label may not contain: controls (Cc), line and paragraph separators
/// (Zl, Zp), format characters (Cf) such as the soft hyphen, the Arabic letter mark, zero-width
/// and bidirectional controls, the BOM, interlinear annotation and tag characters, and the
/// markup characters `<` and `>`.
fn hidden(c: char) -> bool {
    c.is_control()
        || matches!(c, '<' | '>')
        || matches!(
            c,
            '\u{00AD}'
                | '\u{061C}'
                | '\u{06DD}'
                | '\u{070F}'
                | '\u{0890}'..='\u{0891}'
                | '\u{08E2}'
                | '\u{180E}'
                | '\u{200B}'..='\u{200F}'
                | '\u{2028}'..='\u{202E}'
                | '\u{2060}'..='\u{206F}'
                | '\u{FEFF}'
                | '\u{FFF9}'..='\u{FFFB}'
                | '\u{110BD}'
                | '\u{110CD}'
                | '\u{13430}'..='\u{1343F}'
                | '\u{1BCA0}'..='\u{1BCA3}'
                | '\u{1D173}'..='\u{1D17A}'
                | '\u{E0001}'
                | '\u{E0020}'..='\u{E007F}'
        )
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct HoldLabel(String);

impl Default for HoldLabel {
    fn default() -> Self {
        Self(DEFAULT.into())
    }
}

impl HoldLabel {
    pub fn parse(text: &str) -> Result<Self, Problem> {
        let text = text.trim();
        if text.is_empty() {
            return Err(Problem::Empty);
        }
        if text.chars().any(hidden) {
            return Err(Problem::NotPlainText);
        }
        if text.chars().count() > MAX_CHARS {
            return Err(Problem::TooLong);
        }
        Ok(Self(text.into()))
    }

    pub fn as_str(&self) -> &str {
        &self.0
    }

    pub fn is_default(&self) -> bool {
        self.0 == DEFAULT
    }

    pub fn is_suggestion(&self) -> bool {
        SUGGESTIONS.contains(&self.0.as_str())
    }

    /// The text to show for a skip-reason label produced by the read layer. The read layer
    /// labels `rekap_hold` with [`DEFAULT`]; every other label passes through.
    pub fn apply<'a>(&'a self, label: &'a str) -> &'a str {
        if label == DEFAULT { &self.0 } else { label }
    }
}

impl Serialize for HoldLabel {
    fn serialize<S: Serializer>(&self, serializer: S) -> Result<S::Ok, S::Error> {
        serializer.serialize_str(&self.0)
    }
}

impl<'de> Deserialize<'de> for HoldLabel {
    /// A stored value that is no longer valid (for example edited by hand) falls back to the
    /// default instead of discarding the whole preference file.
    fn deserialize<D: Deserializer<'de>>(deserializer: D) -> Result<Self, D::Error> {
        let text = String::deserialize(deserializer)?;
        Ok(Self::parse(&text).unwrap_or_default())
    }
}

/// The Settings widget: the four suggestions, or the owner's own text.
pub fn show(
    ui: &mut egui::Ui,
    current: &HoldLabel,
    draft: &mut String,
    problem: &mut Option<Problem>,
    chosen: &mut Option<HoldLabel>,
) {
    crate::theme::title(ui, "Rekap hold label", 16.);
    crate::theme::hint(
        ui,
        "How the GUI names the skip reason for a sale held for Rekap verification.",
    );
    crate::form::show(ui, |ui| {
        crate::form::row(ui, "Suggested label", |ui, label| {
            egui::ComboBox::from_id_salt("suggested-hold-label")
                .selected_text(if current.is_suggestion() {
                    current.as_str()
                } else {
                    "Custom"
                })
                .show_ui(ui, |ui| {
                    for suggestion in SUGGESTIONS {
                        if ui
                            .selectable_label(current.as_str() == suggestion, suggestion)
                            .clicked()
                        {
                            *problem = None;
                            draft.clear();
                            *chosen = HoldLabel::parse(suggestion).ok();
                        }
                    }
                })
                .response
                .labelled_by(label.id);
        });
        crate::form::row(ui, "Your own label", |ui, label| {
            ui.add(
                egui::TextEdit::singleline(draft)
                    .char_limit(MAX_CHARS * 2)
                    .desired_width((ui.available_width() - 130.).clamp(120., 260.)),
            )
            .labelled_by(label.id);
            if ui.button("Use own label").clicked() {
                match HoldLabel::parse(draft) {
                    Ok(label) => {
                        *problem = None;
                        *chosen = Some(label);
                    }
                    Err(error) => *problem = Some(error),
                }
            }
        });
    });
    if let Some(error) = problem {
        crate::status::sentence(ui, crate::status::Tone::Failed, error.label());
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn default_and_suggestions() {
        assert_eq!(HoldLabel::default().as_str(), "Held for Rekap check");
        assert!(HoldLabel::default().is_default());
        assert_eq!(
            SUGGESTIONS,
            [
                "Held for Rekap check",
                "On hold: unverified sale",
                "Awaiting Rekap verification",
                "Ditahan: menunggu cek Rekap"
            ]
        );
        for suggestion in SUGGESTIONS {
            assert!(HoldLabel::parse(suggestion).unwrap().is_suggestion());
        }
    }

    #[test]
    fn own_text_is_trimmed_non_empty_short_and_plain() {
        assert_eq!(
            HoldLabel::parse("  Tunggu cek  ").unwrap().as_str(),
            "Tunggu cek"
        );
        assert_eq!(HoldLabel::parse(""), Err(Problem::Empty));
        assert_eq!(HoldLabel::parse(" \t "), Err(Problem::Empty));
        assert!(HoldLabel::parse(&"x".repeat(60)).is_ok());
        assert_eq!(HoldLabel::parse(&"x".repeat(61)), Err(Problem::TooLong));
        // Characters, not bytes: 60 two-byte characters are allowed.
        assert!(HoldLabel::parse(&"é".repeat(60)).is_ok());
        for bad in [
            "a\nb",
            "a\tb",
            "a\u{0}b",
            "<b>x</b>",
            "x > y",
            "a\u{202E}b",
            "a\u{200B}b",
            "\u{FEFF}a",
            "a\u{2028}b",
            "a\u{2029}b",
            "a\u{061C}b",
            "a\u{00AD}b",
            "a\u{2060}b",
            "a\u{180E}b",
            "a\u{E0041}b",
            "a\u{FFF9}b",
            "a\u{85}b",
        ] {
            assert_eq!(HoldLabel::parse(bad), Err(Problem::NotPlainText), "{bad:?}");
        }
        assert!(
            !HoldLabel::parse("Ditahan: menunggu cek Rekap")
                .unwrap()
                .is_default()
        );
    }

    #[test]
    fn apply_replaces_only_the_hold_label() {
        let own = HoldLabel::parse("Tunggu cek").unwrap();
        assert_eq!(own.apply(DEFAULT), "Tunggu cek");
        assert_eq!(own.apply("Already queued"), "Already queued");
        assert_eq!(HoldLabel::default().apply(DEFAULT), DEFAULT);
    }

    #[test]
    fn stored_value_round_trips_and_a_bad_stored_value_falls_back() {
        let own = HoldLabel::parse("Tunggu cek").unwrap();
        let json = serde_json::to_string(&own).unwrap();
        assert_eq!(json, "\"Tunggu cek\"");
        assert_eq!(serde_json::from_str::<HoldLabel>(&json).unwrap(), own);
        for bad in ["\"\"", "\"<script>\"", &format!("\"{}\"", "x".repeat(200))] {
            assert_eq!(
                serde_json::from_str::<HoldLabel>(bad).unwrap(),
                HoldLabel::default()
            );
        }
    }
}
