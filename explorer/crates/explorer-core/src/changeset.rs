//! Changesets: the only thing the app writes into the shared folder, and only below
//! `inbox/<user>/` (rule 6 of the plan).
//!
//! P0 format: the final contract is frozen in step A5 (`contracts/changeset.schema.json`).

use std::path::{Path, PathBuf};

use chrono::{SecondsFormat, Utc};
use serde::{Deserialize, Serialize};
use uuid::Uuid;

use crate::error::{Error, Result};
use crate::fsutil::{atomic_write, sanitize_user};
use crate::snapshot::data_root;

pub const FORMAT_VERSION: u32 = 1;

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "op", rename_all = "snake_case")]
pub enum Operation {
    SetValue {
        entity_type: String,
        entity_id: String,
        field_id: String,
        base_value_version: u64,
        value: serde_json::Value,
    },
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Changeset {
    /// UUIDv7: time-ordered, unique; makes ingest idempotent.
    pub changeset_id: String,
    pub format_version: u32,
    pub author: String,
    pub created_at: String,
    pub app_version: String,
    pub base_snapshot_seq: u64,
    pub operations: Vec<Operation>,
}

impl Changeset {
    pub fn new(
        author: &str,
        app_version: &str,
        base_snapshot_seq: u64,
        operations: Vec<Operation>,
    ) -> Self {
        Self {
            changeset_id: Uuid::now_v7().to_string(),
            format_version: FORMAT_VERSION,
            author: author.to_string(),
            created_at: Utc::now().to_rfc3339_opts(SecondsFormat::Secs, true),
            app_version: app_version.to_string(),
            base_snapshot_seq,
            operations,
        }
    }
}

/// `<root>/EU-Data-Explorer/inbox/<user>`; the user name is reduced to short ASCII.
pub fn inbox_dir(shared_root: &Path, user: &str) -> PathBuf {
    data_root(shared_root)
        .join("inbox")
        .join(sanitize_user(user))
}

/// Write the changeset atomically (temp file + rename) and return its path. The file name is
/// the changeset id, so a retry after a lost response cannot create a second logical change.
pub fn write_to_inbox(shared_root: &Path, user: &str, changeset: &Changeset) -> Result<PathBuf> {
    if !shared_root.is_dir() {
        return Err(Error::FolderMissing(shared_root.to_path_buf()));
    }
    let json = serde_json::to_vec_pretty(changeset).map_err(|source| Error::Json {
        what: "changeset".into(),
        source,
    })?;
    let path = inbox_dir(shared_root, user).join(format!("{}.json", changeset.changeset_id));
    atomic_write(&path, &json)?;
    Ok(path)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn sample() -> Changeset {
        Changeset::new(
            "tester",
            "0.0.1",
            3,
            vec![Operation::SetValue {
                entity_type: "proposals".into(),
                entity_id: "00000000-0000-0000-0000-000000000001".into(),
                field_id: "pi".into(),
                base_value_version: 0,
                value: serde_json::json!("Prof. Dr. Müller"),
            }],
        )
    }

    #[test]
    fn written_below_inbox_user_and_round_trips() {
        let tmp = tempfile::tempdir().unwrap();
        let cs = sample();
        let path = write_to_inbox(tmp.path(), "Jürgen Müller", &cs).unwrap();
        assert!(path.starts_with(tmp.path().join("EU-Data-Explorer").join("inbox")));
        assert_eq!(path.parent().unwrap().file_name().unwrap(), "J_rgen_M_ller");
        let back: Changeset = serde_json::from_slice(&std::fs::read(&path).unwrap()).unwrap();
        assert_eq!(back, cs);
        assert!(path
            .file_name()
            .unwrap()
            .to_string_lossy()
            .ends_with(".json"));
    }

    #[test]
    fn no_temp_file_is_left_behind() {
        let tmp = tempfile::tempdir().unwrap();
        let path = write_to_inbox(tmp.path(), "u", &sample()).unwrap();
        let names: Vec<_> = std::fs::read_dir(path.parent().unwrap())
            .unwrap()
            .map(|e| e.unwrap().file_name().to_string_lossy().into_owned())
            .collect();
        assert_eq!(names.len(), 1, "{names:?}");
    }

    #[test]
    fn user_name_cannot_escape_the_inbox() {
        let tmp = tempfile::tempdir().unwrap();
        let path = write_to_inbox(tmp.path(), "..\\..\\evil", &sample()).unwrap();
        assert!(path.starts_with(tmp.path().join("EU-Data-Explorer").join("inbox")));
    }

    #[test]
    fn ids_are_unique_uuid_v7() {
        let a = sample();
        let b = sample();
        assert_ne!(a.changeset_id, b.changeset_id);
        let id = Uuid::parse_str(&a.changeset_id).unwrap();
        assert_eq!(id.get_version_num(), 7);
    }

    #[test]
    fn missing_shared_folder_is_an_error_not_a_created_folder() {
        let tmp = tempfile::tempdir().unwrap();
        let gone = tmp.path().join("gone");
        assert!(write_to_inbox(&gone, "u", &sample()).is_err());
        assert!(!gone.exists());
    }
}
