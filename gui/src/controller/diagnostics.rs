//! When the shell reads the logging levels (LG1): once per unlock, on Settings.
use std::sync::Arc;

use zeroize::Zeroizing;

use super::Controller;
use crate::{diagnostics::Reading, model::Page};

impl Controller {
    /// The session and token for one probe, the first time Settings is open.
    pub fn diagnostics_probe_wanted(&mut self) -> Option<(u64, Arc<Zeroizing<String>>)> {
        if self.model.page != Page::Settings || self.diagnostics_asked.is_some() {
            return None;
        }
        let token = Arc::clone(self.token.as_ref()?);
        self.diagnostics_asked = Some(self.session);
        Some((self.session, token))
    }

    /// Apply the answer to the probe of this unlock. Navigation raises the session,
    /// so the answer is matched to the session the probe was started in.
    pub fn diagnostics_probe_done(&mut self, session: u64, reading: Reading) {
        if self.diagnostics_asked == Some(session) {
            self.model.diagnostics = reading;
        }
    }
}
