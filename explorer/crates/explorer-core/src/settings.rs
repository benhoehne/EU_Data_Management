//! Per-user settings (shared folder root, user name). Stored as JSON in the platform's
//! per-user config directory (Windows `%APPDATA%`, macOS `~/Library/Application Support/`);
//! the caller passes the directory so this module stays UI- and OS-agnostic.

use std::fs;
use std::path::{Path, PathBuf};

use serde::{Deserialize, Serialize};

use crate::error::{Error, IoContext, Result};
use crate::fsutil::{atomic_write, sanitize_user};
use crate::snapshot::{data_root, SUBFOLDER};

const FILE_NAME: &str = "settings.json";

#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct Settings {
    /// Root of the OneDrive-linked library (set once per machine, D10). The app uses
    /// `<root>/EU-Data-Explorer/`.
    #[serde(default)]
    pub shared_root: Option<PathBuf>,
    /// Name used for `inbox/<user>/` and as changeset author.
    #[serde(default)]
    pub user_name: Option<String>,
}

impl Settings {
    pub fn load(config_dir: &Path) -> Settings {
        fs::read_to_string(config_dir.join(FILE_NAME))
            .ok()
            .and_then(|text| serde_json::from_str(&text).ok())
            .unwrap_or_default()
    }

    pub fn save(&self, config_dir: &Path) -> Result<()> {
        let json = serde_json::to_vec_pretty(self).map_err(|source| Error::Json {
            what: FILE_NAME.into(),
            source,
        })?;
        atomic_write(&config_dir.join(FILE_NAME), &json)
    }

    /// The configured user, or the operating-system user name reduced to short ASCII.
    pub fn effective_user(&self, os_user: Option<&str>) -> String {
        sanitize_user(
            self.user_name
                .as_deref()
                .filter(|n| !n.trim().is_empty())
                .or(os_user)
                .unwrap_or("user"),
        )
    }
}

/// What the settings dialog learns about a candidate folder.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct FolderCheck {
    pub exists: bool,
    pub has_subfolder: bool,
    pub has_manifest: bool,
}

pub fn check_folder(root: &Path) -> FolderCheck {
    let data = data_root(root);
    FolderCheck {
        exists: root.is_dir(),
        has_subfolder: data.is_dir(),
        has_manifest: data.join("manifest.json").is_file(),
    }
}

/// Create `<root>/EU-Data-Explorer/` (and `inbox/`) after the user confirmed the offer.
pub fn create_subfolder(root: &Path) -> Result<PathBuf> {
    if !root.is_dir() {
        return Err(Error::FolderMissing(root.to_path_buf()));
    }
    let data = data_root(root);
    fs::create_dir_all(data.join("inbox")).ctx(|| format!("create {}", data.display()))?;
    Ok(data)
}

pub fn subfolder_name() -> &'static str {
    SUBFOLDER
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn save_and_load_round_trip_and_defaults_on_garbage() {
        let dir = tempfile::tempdir().unwrap();
        assert_eq!(Settings::load(dir.path()), Settings::default());
        let s = Settings {
            shared_root: Some(PathBuf::from("C:/Users/x/Universität Beispiel")),
            user_name: Some("Max".into()),
        };
        s.save(dir.path()).unwrap();
        assert_eq!(Settings::load(dir.path()), s);
        fs::write(dir.path().join(FILE_NAME), b"{ broken").unwrap();
        assert_eq!(Settings::load(dir.path()), Settings::default());
    }

    #[test]
    fn effective_user_prefers_setting_then_os_then_default() {
        let mut s = Settings::default();
        assert_eq!(s.effective_user(Some("jdoe")), "jdoe");
        assert_eq!(s.effective_user(None), "user");
        s.user_name = Some("Jürgen".into());
        assert_eq!(s.effective_user(Some("jdoe")), "J_rgen");
        s.user_name = Some("  ".into());
        assert_eq!(s.effective_user(Some("jdoe")), "jdoe");
    }

    #[test]
    fn folder_check_and_create_subfolder_offer() {
        let dir = tempfile::tempdir().unwrap();
        let before = check_folder(dir.path());
        assert!(before.exists && !before.has_subfolder && !before.has_manifest);
        create_subfolder(dir.path()).unwrap();
        let after = check_folder(dir.path());
        assert!(after.has_subfolder && !after.has_manifest);
        assert!(dir.path().join("EU-Data-Explorer/inbox").is_dir());
        assert!(!check_folder(&dir.path().join("nope")).exists);
        assert!(create_subfolder(&dir.path().join("nope")).is_err());
    }
}
