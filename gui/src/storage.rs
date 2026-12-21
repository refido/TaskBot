use crate::{
    doodle::Backdrop,
    hold::label::HoldLabel,
    model::{Page, Theme},
};
use serde::{Deserialize, Serialize};
use std::{fs, path::PathBuf};
use zeroize::Zeroizing;

pub trait Vault {
    fn load(&self, origin: &str) -> Result<Option<Zeroizing<String>>, ()>;
    fn save(&self, origin: &str, token: &str) -> Result<(), ()>;
    fn forget(&self, origin: &str) -> Result<(), ()>;
}

pub struct NativeVault;

#[cfg(windows)]
mod windows {
    use super::{NativeVault, Vault};
    use std::{ptr, slice};
    use windows_sys::Win32::{
        Foundation::{ERROR_NOT_FOUND, GetLastError},
        Security::Credentials::{
            CRED_MAX_CREDENTIAL_BLOB_SIZE, CRED_PERSIST_LOCAL_MACHINE, CRED_TYPE_GENERIC,
            CREDENTIALW, CredDeleteW, CredFree, CredReadW, CredWriteW,
        },
    };
    use zeroize::{Zeroize, Zeroizing};

    fn target(origin: &str) -> Vec<u16> {
        format!("TaskBot GUI/v1/{origin}")
            .encode_utf16()
            .chain([0])
            .collect()
    }

    impl Vault for NativeVault {
        fn load(&self, origin: &str) -> Result<Option<Zeroizing<String>>, ()> {
            let target = target(origin);
            let mut result = ptr::null_mut();
            // SAFETY: target is NUL-terminated, and result is a valid output pointer.
            if unsafe { CredReadW(target.as_ptr(), CRED_TYPE_GENERIC, 0, &mut result) } == 0 {
                return if unsafe { GetLastError() } == ERROR_NOT_FOUND {
                    Ok(None)
                } else {
                    Err(())
                };
            }
            // SAFETY: successful CredReadW owns one allocation containing the struct and blob.
            // Copy validated UTF-8 to a zeroizing String, wipe the OS result, and free the block.
            unsafe {
                let credential = &*result;
                let blob = if credential.CredentialBlobSize == 0 {
                    &mut []
                } else {
                    slice::from_raw_parts_mut(
                        credential.CredentialBlob,
                        credential.CredentialBlobSize as usize,
                    )
                };
                let token = std::str::from_utf8(blob)
                    .map(|text| Some(Zeroizing::new(text.to_owned())))
                    .map_err(|_| ());
                blob.zeroize();
                CredFree(result.cast());
                token
            }
        }

        fn save(&self, origin: &str, token: &str) -> Result<(), ()> {
            if token.len() > CRED_MAX_CREDENTIAL_BLOB_SIZE as usize {
                return Err(());
            }
            let mut target = target(origin);
            let mut username = [84, 97, 115, 107, 66, 111, 116, 0];
            let mut blob = Zeroizing::new(token.as_bytes().to_vec());
            let credential = CREDENTIALW {
                Type: CRED_TYPE_GENERIC,
                TargetName: target.as_mut_ptr(),
                CredentialBlobSize: blob.len() as u32,
                CredentialBlob: blob.as_mut_ptr(),
                Persist: CRED_PERSIST_LOCAL_MACHINE,
                UserName: username.as_mut_ptr(),
                ..Default::default()
            };
            // SAFETY: all pointers in credential remain valid for the synchronous call.
            (unsafe { CredWriteW(&credential, 0) } != 0)
                .then_some(())
                .ok_or(())
        }

        fn forget(&self, origin: &str) -> Result<(), ()> {
            let target = target(origin);
            // SAFETY: target is NUL-terminated, and the flags are reserved and zero.
            if unsafe { CredDeleteW(target.as_ptr(), CRED_TYPE_GENERIC, 0) } != 0
                || unsafe { GetLastError() } == ERROR_NOT_FOUND
            {
                Ok(())
            } else {
                Err(())
            }
        }
    }
}

#[cfg(not(windows))]
impl Vault for NativeVault {
    fn load(&self, _: &str) -> Result<Option<Zeroizing<String>>, ()> {
        Err(())
    }
    fn save(&self, _: &str, _: &str) -> Result<(), ()> {
        Err(())
    }
    fn forget(&self, _: &str) -> Result<(), ()> {
        Err(())
    }
}

#[derive(Default, Serialize, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct Preferences {
    pub origin: String,
    pub theme: Theme,
    pub page: Page,
}

pub struct PreferenceFile(Option<PathBuf>);

impl PreferenceFile {
    #[cfg(test)]
    pub fn at(path: PathBuf) -> Self {
        Self(Some(path))
    }

    pub fn current_user() -> Self {
        Self(std::env::var_os("APPDATA").map(|dir| {
            PathBuf::from(dir)
                .join("TaskBot GUI")
                .join("preferences.json")
        }))
    }

    pub fn load(&self) -> Preferences {
        self.0
            .as_ref()
            .and_then(|path| fs::read(path).ok())
            .and_then(|text| serde_json::from_slice(&text).ok())
            .unwrap_or_default()
    }

    pub fn save(&self, preferences: &Preferences) -> std::io::Result<()> {
        let Some(dest) = &self.0 else {
            return Ok(());
        };
        write_atomic(dest, &serde_json::to_vec_pretty(preferences)?)
    }

    /// The Rekap hold label (Test migration Q14) lives in its own file next to the other
    /// preferences, so the origin, theme and page file keeps its exact shape.
    fn hold_label_path(&self) -> Option<PathBuf> {
        self.0
            .as_ref()
            .map(|path| path.with_file_name("hold-label.json"))
    }

    pub fn load_hold_label(&self) -> HoldLabel {
        self.hold_label_path()
            .and_then(|path| fs::read(path).ok())
            .and_then(|text| serde_json::from_slice::<StoredHoldLabel>(&text).ok())
            .map(|stored| stored.hold_label)
            .unwrap_or_default()
    }

    /// The background level has its own file for the same reason as the hold label.
    fn backdrop_path(&self) -> Option<PathBuf> {
        self.0
            .as_ref()
            .map(|path| path.with_file_name("background.json"))
    }

    pub fn load_backdrop(&self) -> Backdrop {
        self.backdrop_path()
            .and_then(|path| fs::read(path).ok())
            .and_then(|text| serde_json::from_slice(&text).ok())
            .unwrap_or_default()
    }

    pub fn save_backdrop(&self, level: Backdrop) -> std::io::Result<()> {
        match self.backdrop_path() {
            Some(dest) => write_atomic(&dest, &serde_json::to_vec_pretty(&level)?),
            None => Ok(()),
        }
    }

    /// The default label removes the file, so a default install writes nothing extra.
    pub fn save_hold_label(&self, label: &HoldLabel) -> std::io::Result<()> {
        let Some(dest) = self.hold_label_path() else {
            return Ok(());
        };
        if label.is_default() {
            return match fs::remove_file(dest) {
                Err(error) if error.kind() == std::io::ErrorKind::NotFound => Ok(()),
                result => result,
            };
        }
        let stored = StoredHoldLabel {
            hold_label: label.clone(),
        };
        write_atomic(&dest, &serde_json::to_vec_pretty(&stored)?)
    }
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct StoredHoldLabel {
    hold_label: HoldLabel,
}

fn write_atomic(dest: &std::path::Path, bytes: &[u8]) -> std::io::Result<()> {
    use std::io::Write;
    fs::create_dir_all(dest.parent().expect("preference directory"))?;
    let pending = dest.with_extension(format!("{}.tmp", uuid::Uuid::new_v4()));
    let result = (|| {
        let mut file = fs::OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(&pending)?;
        file.write_all(bytes)?;
        drop(file);
        fs::rename(&pending, dest)
    })();
    if result.is_err() {
        let _ = fs::remove_file(pending);
    }
    result
}

/// A per-origin marker stores only the fact that a live submission needs reconciliation.
pub struct QueueJournal(PathBuf);

impl QueueJournal {
    pub fn for_origin(origin: &crate::client::Origin) -> Option<Self> {
        let directory = crate::backend::local_folder()?.join("pending-runs");
        let name = origin
            .canonical()
            .bytes()
            .map(|byte| format!("{byte:02x}"))
            .collect::<String>();
        Some(Self(directory.join(name)))
    }

    pub fn pending(&self) -> bool {
        self.0.try_exists().unwrap_or(true)
    }

    pub fn mark(&self, replay: bool) -> std::io::Result<()> {
        fs::create_dir_all(self.0.parent().expect("run journal directory"))?;
        let mut options = fs::OpenOptions::new();
        options.write(true);
        if replay {
            options.create(true).truncate(false);
        } else {
            options.create_new(true);
        }
        options.open(&self.0)?.sync_all()
    }

    pub fn clear(&self) -> std::io::Result<()> {
        match fs::remove_file(&self.0) {
            Err(error) if error.kind() == std::io::ErrorKind::NotFound => Ok(()),
            result => result,
        }
    }
}

#[cfg(test)]
pub mod tests {
    use super::*;
    use std::{cell::RefCell, collections::HashMap};

    #[derive(Default)]
    pub struct FakeVault(RefCell<HashMap<String, Zeroizing<String>>>);

    impl Vault for FakeVault {
        fn load(&self, origin: &str) -> Result<Option<Zeroizing<String>>, ()> {
            Ok(self.0.borrow().get(origin).cloned())
        }
        fn save(&self, origin: &str, token: &str) -> Result<(), ()> {
            self.0
                .borrow_mut()
                .insert(origin.into(), Zeroizing::new(token.into()));
            Ok(())
        }
        fn forget(&self, origin: &str) -> Result<(), ()> {
            self.0.borrow_mut().remove(origin);
            Ok(())
        }
    }

    #[test]
    fn queue_marker_survives_reopen_without_retaining_submission_bytes() {
        let folder = std::env::temp_dir().join(format!("taskbot-queue-{}", uuid::Uuid::new_v4()));
        let path = folder.join("origin-key");
        let marker = QueueJournal(path.clone());
        assert!(!marker.pending());
        marker.mark(false).unwrap();
        assert!(QueueJournal(path.clone()).pending());
        assert!(marker.mark(false).is_err());
        marker.mark(true).unwrap();
        assert_eq!(fs::metadata(path).unwrap().len(), 0);
        marker.clear().unwrap();
        assert!(!marker.pending());
        fs::remove_dir(folder).unwrap();
    }

    #[test]
    fn preferences_round_trip_only_origin_theme_and_nav() {
        let folder = std::env::temp_dir().join(format!("taskbot-prefs-{}", uuid::Uuid::new_v4()));
        let file = PreferenceFile(Some(folder.join("preferences.json")));
        let mut prefs = Preferences {
            origin: "http://127.0.0.1:9100".into(),
            theme: Theme::Dark,
            page: Page::Runs,
        };
        file.save(&prefs).unwrap();
        prefs.page = Page::Settings;
        file.save(&prefs).unwrap();
        let loaded = file.load();
        assert!(loaded.theme == Theme::Dark && loaded.page == Page::Settings);
        let json: serde_json::Value =
            serde_json::from_slice(&fs::read(file.0.unwrap()).unwrap()).unwrap();
        assert_eq!(json.as_object().unwrap().len(), 3);
        fs::remove_dir_all(folder).unwrap();
    }

    #[test]
    fn background_level_round_trips_outside_the_main_preferences() {
        let folder = std::env::temp_dir().join(format!("taskbot-bg-{}", uuid::Uuid::new_v4()));
        let file = PreferenceFile(Some(folder.join("preferences.json")));
        assert!(file.load_backdrop() == Backdrop::Standard);
        for level in Backdrop::ALL {
            file.save_backdrop(level).unwrap();
            assert!(file.load_backdrop() == level);
        }
        fs::write(folder.join("background.json"), "\"loud\"").unwrap();
        assert!(file.load_backdrop() == Backdrop::Standard);
        assert!(!folder.join("preferences.json").exists());
        fs::remove_dir_all(folder).unwrap();
    }

    #[test]
    #[ignore = "Opt in to a uniquely scoped synthetic Windows Credential Manager round-trip"]
    #[cfg(windows)]
    fn native_credential_round_trip() {
        let id = format!("test/{}", uuid::Uuid::new_v4());
        let vault = NativeVault;
        vault.save(&id, crate::fixture::TOKEN).unwrap();
        let loaded = vault.load(&id);
        let deleted = vault.forget(&id);
        deleted.unwrap();
        assert!(
            loaded
                .unwrap()
                .is_some_and(|value| value.as_str() == crate::fixture::TOKEN)
        );
        assert!(vault.load(&id).unwrap().is_none());
    }
}
