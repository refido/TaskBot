//! Why a customer number stays hidden after Reveal, in one wording for every screen.
//! Access rules, reveal duration and the version check stay with each page's controller.
use eframe::egui::Ui;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Kind {
    Full,
    /// The API sent a number with a mask in it.
    Masked,
    /// Empty or malformed. The GUI cannot tell why, so it does not guess.
    Unavailable,
}

pub fn kind(number: &str) -> Kind {
    if number.len() == 16 && number.bytes().all(|digit| digit.is_ascii_digit()) {
        Kind::Full
    } else if number.contains(['*', '•']) {
        Kind::Masked
    } else {
        Kind::Unavailable
    }
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct Tally {
    pub full: usize,
    pub masked: usize,
    pub unavailable: usize,
}

impl Tally {
    pub fn of<'a>(numbers: impl Iterator<Item = &'a str>) -> Self {
        Self::of_kinds(numbers.map(kind))
    }

    pub fn of_kinds(kinds: impl Iterator<Item = Kind>) -> Self {
        let mut tally = Self::default();
        for kind in kinds {
            match kind {
                Kind::Full => tally.full += 1,
                Kind::Masked => tally.masked += 1,
                Kind::Unavailable => tally.unavailable += 1,
            }
        }
        tally
    }

    fn total(self) -> usize {
        self.full + self.masked + self.unavailable
    }
}

#[derive(Clone, Copy, Default)]
pub struct Page {
    pub masked: bool,
    pub tally: Tally,
}

impl Page {
    /// `None` when every number on the page can be shown, or when there is no row.
    pub fn explanation(self) -> Option<String> {
        let Tally {
            full,
            masked,
            unavailable,
        } = self.tally;
        let total = self.tally.total();
        if total == 0 {
            return None;
        }
        if self.masked {
            return Some(
                "Customer numbers stay hidden while Customer-number masking is on in Settings. \
                 Turn it off there, then refresh this page."
                    .into(),
            );
        }
        if full == total {
            return None;
        }
        let mut text = format!("{full} of {total} numbers on this page can be shown.");
        if masked > 0 {
            text += &format!(" {masked} came from the API already masked.");
        }
        if unavailable > 0 {
            text += &format!(
                " {unavailable} marked Unavailable: the API did not return a full 16-digit NIK. \
                 Check the customer's record."
            );
        }
        Some(text)
    }

    pub fn explain(self, ui: &mut Ui) {
        if let Some(text) = self.explanation() {
            ui.label(text);
        } else {
            // Keep the identity of the widgets below when the line appears.
            ui.skip_ahead_auto_ids(1);
        }
    }
}

/// The cell text. A number that is not a full NIK is never drawn, even after Reveal.
pub fn cell(number: &str, reveal: bool) -> &str {
    match (reveal, kind(number)) {
        (true, Kind::Full) => number,
        (true, Kind::Masked) => "Masked by the API",
        (true, Kind::Unavailable) => "Unavailable",
        (false, _) => "••••••••••••••••",
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_a_full_number_is_ever_drawn() {
        for (number, expected) in [
            ("9999000000000001", "9999000000000001"),
            ("999900****000001", "Masked by the API"),
            ("", "Unavailable"),
            ("999900000000000", "Unavailable"),
            ("99990000000000012", "Unavailable"),
            ("99990000000000x1", "Unavailable"),
            // Sixteen bytes, but not ASCII digits.
            ("٩٩٩٩٩٩٩٩", "Unavailable"),
        ] {
            assert_eq!(cell(number, true), expected);
            assert_eq!(cell(number, false), "••••••••••••••••");
        }
    }

    #[test]
    fn explanations_separate_masking_from_unusable_numbers() {
        let mixed = Tally::of(["9999000000000001", "999900****000001", ""].into_iter());
        let page = |masked, tally| Page { masked, tally }.explanation();
        assert!(page(true, mixed).unwrap().contains("Settings"));
        let text = page(false, mixed).unwrap();
        assert!(text.contains("1 of 3") && text.contains("already masked"));
        let none = page(false, Tally::of(["", "12"].into_iter())).unwrap();
        assert!(none.contains("0 of 2") && !none.contains("Settings"));
        assert!(page(false, Tally::of(["9999000000000001"].into_iter())).is_none());
        assert!(page(true, Tally::default()).is_none());
    }
}
