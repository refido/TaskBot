//! Where the captures are on this PC. The GUI makes the path from the name of a capture, and
//! only from a name of the exact form that TaskBot gives.

use std::path::{Path, PathBuf};

use crate::session_export::folder;

/// The owner can open this place in Explorer. The command line stores its captures here too.
pub const SHOWN: &str = r"%LOCALAPPDATA%\TaskBot\rekap-capture";

/// Whether this is a name like `20261224_101500_000001`.
pub fn valid(name: &str) -> bool {
    let parts: Vec<_> = name.split('_').map(str::as_bytes).collect();
    parts.iter().map(|part| part.len()).eq([8, 6, 6])
        && parts.concat().iter().all(u8::is_ascii_digit)
}

/// The folder of a capture, when it is there and no link leads to it.
pub fn find(root: &Path, name: &str) -> Option<PathBuf> {
    valid(name).then(|| folder::real(root, &["TaskBot", "rekap-capture", name]))?
}

/// Show the capture in Explorer.
pub fn open(name: &str) -> bool {
    folder::show(|root| find(root, name))
}
