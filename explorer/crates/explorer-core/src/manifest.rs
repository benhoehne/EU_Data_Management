//! `manifest.json` (prototype P0 format; the final contract is frozen in step A5).
//!
//! The manifest is the signed pointer to the current immutable snapshot. It is written LAST by
//! the publisher, so a reader sees either the old or the new state, never a mix.

use serde::{Deserialize, Serialize};

use crate::error::{Error, Result};
use crate::fsutil::require_safe_file_name;

pub const SUPPORTED_FORMAT_VERSION: u32 = 1;

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Counts {
    pub records: u64,
    #[serde(default)]
    pub field_values: u64,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Manifest {
    pub format_version: u32,
    pub seq: u64,
    /// File name below `snapshots/`.
    pub snapshot: String,
    pub sha256: String,
    pub size: u64,
    /// `PRAGMA user_version` of the snapshot (the contract schema version).
    pub schema_version: u32,
    /// Oldest app version that may open this snapshot (semver).
    pub min_app_version: String,
    pub published_at: String,
    #[serde(default)]
    pub previous_seq: Option<u64>,
    pub counts: Counts,
}

impl Manifest {
    /// Parse the (already signature-verified) manifest bytes and validate every field that is
    /// later used to build a path or to decide compatibility.
    pub fn parse(bytes: &[u8]) -> Result<Self> {
        let manifest: Manifest = serde_json::from_slice(bytes).map_err(|source| Error::Json {
            what: "manifest.json".into(),
            source,
        })?;
        if manifest.format_version != SUPPORTED_FORMAT_VERSION {
            return Err(Error::UnsupportedFormat {
                what: "manifest.json".into(),
                found: manifest.format_version,
            });
        }
        require_safe_file_name(&manifest.snapshot)?;
        let sha_ok = manifest.sha256.len() == 64
            && manifest
                .sha256
                .bytes()
                .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b));
        if !sha_ok {
            return Err(Error::Other(
                "manifest.json: sha256 must be 64 lower-case hex characters".into(),
            ));
        }
        semver::Version::parse(&manifest.min_app_version)?;
        Ok(manifest)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::testkit::sample;

    fn json(m: &Manifest) -> Vec<u8> {
        serde_json::to_vec(m).unwrap()
    }

    #[test]
    fn round_trip() {
        let m = sample(2, "explorer-2.sqlite3", &"a".repeat(64), 10);
        assert_eq!(Manifest::parse(&json(&m)).unwrap(), m);
    }

    #[test]
    fn path_traversal_in_snapshot_name_is_refused() {
        for bad in ["../x.sqlite3", "a/b.sqlite3", "a\\b.sqlite3", ".x", ""] {
            let m = sample(1, bad, &"a".repeat(64), 1);
            assert!(
                matches!(Manifest::parse(&json(&m)), Err(Error::UnsafeName(_))),
                "{bad}"
            );
        }
    }

    #[test]
    fn unknown_format_version_is_refused() {
        let mut m = sample(1, "explorer-1.sqlite3", &"a".repeat(64), 1);
        m.format_version = 2;
        assert!(matches!(
            Manifest::parse(&json(&m)),
            Err(Error::UnsupportedFormat { found: 2, .. })
        ));
    }

    #[test]
    fn bad_checksum_and_version_are_refused() {
        let m = sample(1, "explorer-1.sqlite3", "XYZ", 1);
        assert!(Manifest::parse(&json(&m)).is_err());
        let mut m = sample(1, "explorer-1.sqlite3", &"a".repeat(64), 1);
        m.min_app_version = "latest".into();
        assert!(Manifest::parse(&json(&m)).is_err());
        assert!(Manifest::parse(b"{not json").is_err());
    }
}
