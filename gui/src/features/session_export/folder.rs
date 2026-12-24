//! Where the exports are on this PC. The API never sends a path, so the GUI makes it from
//! the name of an export, and only from a name of the exact form that TaskBot gives.

use std::path::{Path, PathBuf};

/// The owner can open this place in Explorer. It is the same for every Windows user.
pub const SHOWN: &str = r"%LOCALAPPDATA%\TaskBot\session-exports";

/// The operator's folder and the export's folder in it.
pub fn parts(name: &str) -> Option<(&str, &str)> {
    let (operator, made) = name.split_once('.')?;
    let digits =
        |text: &str, count| text.len() == count && text.bytes().all(|b| b.is_ascii_digit());
    let (day, time) = made.split_once('-')?;
    (crate::controller::valid_operator_id(operator) && digits(day, 8) && digits(time, 6))
        .then_some((operator, made))
}

/// The folder of an export, when it is there and no link leads to it.
pub fn find(root: &Path, name: &str) -> Option<PathBuf> {
    let (operator, made) = parts(name)?;
    real(root, &["TaskBot", "session-exports", operator, made])
}

/// A folder below `root`, when it is there and no link leads to it.
pub fn real(root: &Path, parts: &[&str]) -> Option<PathBuf> {
    let mut folder = root.to_path_buf();
    for part in parts {
        folder.push(part);
        if !crate::backend::session::plain(&folder) {
            return None;
        }
    }
    Some(folder)
}

/// Show the export in Explorer.
pub fn open(name: &str) -> bool {
    show(|root| find(root, name))
}

/// Show a private folder of TaskBot in Explorer.
pub fn show(find: impl FnOnce(&Path) -> Option<PathBuf>) -> bool {
    let root = std::env::var_os("LOCALAPPDATA").map(PathBuf::from);
    let folder = root.and_then(|root| find(&root));
    #[cfg(windows)]
    let program = std::env::var_os("SystemRoot")
        .map(PathBuf::from)
        .filter(|path| path.is_absolute())
        .map(|root| root.join("explorer.exe"));
    #[cfg(not(windows))]
    let program = Some(PathBuf::from("xdg-open"));
    folder.zip(program).is_some_and(|(folder, program)| {
        std::process::Command::new(program)
            .arg(folder)
            .spawn()
            .is_ok()
    })
}
