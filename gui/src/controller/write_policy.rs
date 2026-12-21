//! Conditional settings writes and exact batch replay.

use uuid::Uuid;
use zeroize::Zeroizing;

#[derive(Clone)]
pub struct SettingsBaseline(String);

impl SettingsBaseline {
    pub fn capture(etag: String) -> Self {
        Self(etag)
    }

    pub fn if_match(&self) -> &str {
        &self.0
    }
}

pub struct BatchSubmission {
    operator: String,
    idempotency_key: String,
    text: Zeroizing<String>,
}

impl BatchSubmission {
    // Confirming transfers the original buffer. Explicit reconciliation of an
    // ambiguous response can reuse this object, with the same target and bytes.
    pub fn confirm(operator: String, text: Zeroizing<String>) -> Self {
        Self {
            operator,
            idempotency_key: Uuid::new_v4().to_string(),
            text,
        }
    }

    pub fn operator(&self) -> &str {
        &self.operator
    }
    pub fn idempotency_key(&self) -> &str {
        &self.idempotency_key
    }
    pub fn into_text(self) -> Zeroizing<String> {
        self.text
    }
    pub fn text(&self) -> &str {
        &self.text
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn settings_edit_keeps_the_quoted_baseline_across_a_refresh() {
        let baseline = SettingsBaseline::capture("\"1\"".into());
        let refreshed = SettingsBaseline::capture("\"2\"".into());
        assert_eq!(baseline.if_match(), "\"1\"");
        assert_eq!(refreshed.if_match(), "\"2\"");
    }

    #[test]
    fn new_confirmation_has_a_new_key_for_the_original_input() {
        let first = BatchSubmission::confirm("operator_01".into(), Zeroizing::new(" a,b ".into()));
        let next = BatchSubmission::confirm("operator_01".into(), Zeroizing::new(" a,b ".into()));
        assert_ne!(first.idempotency_key(), next.idempotency_key());
        assert_eq!(first.operator(), "operator_01");
        assert_eq!(first.text(), " a,b ");
        assert!(Uuid::parse_str(first.idempotency_key()).is_ok());
    }
}
