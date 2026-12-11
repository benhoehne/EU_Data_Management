//! `manifest.json` (`contracts/manifest.schema.json`, contract v1 frozen at gateway G3). Every
//! key is required (`previous_seq` may be `null`). The reader is deliberately LENIENT about
//! unknown keys (forward compatible): the publisher validates against the strict JSON schema, so
//! a later minor contract version can add keys without locking out apps that are already
//! installed. A breaking change bumps `format_version`, which is checked first so that an old
//! app answers "update the app" instead of a parse error.
//!
//! The manifest is the signed pointer to the current immutable snapshot. It is written LAST by
//! the publisher, so a reader sees either the old or the new state, never a mix.

use serde::{Deserialize, Serialize};

use crate::changeset::is_utc_timestamp;
use crate::error::{Error, Result};
use crate::fsutil::require_safe_file_name;

pub const SUPPORTED_FORMAT_VERSION: u32 = 1;

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Counts {
    /// Visible (not merged) proposals + projects.
    pub records: u64,
    /// Rows in `entity_field_values`.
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
    /// Required key, `null` for the first publication (`deserialize_with` makes serde demand it).
    #[serde(deserialize_with = "Option::deserialize")]
    pub previous_seq: Option<u64>,
    pub counts: Counts,
}

/// `^[A-Za-z0-9][A-Za-z0-9._-]{0,127}\.sqlite3$`
fn is_snapshot_name(name: &str) -> bool {
    let Some(stem) = name.strip_suffix(".sqlite3") else {
        return false;
    };
    let mut bytes = stem.bytes();
    stem.len() <= 128
        && bytes.next().is_some_and(|b| b.is_ascii_alphanumeric())
        && bytes.all(|b| b.is_ascii_alphanumeric() || matches!(b, b'.' | b'_' | b'-'))
}

impl Manifest {
    /// Parse the (already signature-verified) manifest bytes and validate every field that is
    /// later used to build a path or to decide compatibility.
    pub fn parse(bytes: &[u8]) -> Result<Self> {
        // Check the format version first: a newer format may have a different shape.
        if let Ok(probe) = serde_json::from_slice::<serde_json::Value>(bytes) {
            if let Some(found) = probe.get("format_version").and_then(|v| v.as_u64()) {
                if found != u64::from(SUPPORTED_FORMAT_VERSION) {
                    return Err(Error::UnsupportedFormat {
                        what: "manifest.json".into(),
                        found: u32::try_from(found).unwrap_or(u32::MAX),
                    });
                }
            }
        }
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
        if manifest.seq == 0 || manifest.size == 0 || manifest.schema_version == 0 {
            return Err(Error::Other(
                "manifest.json: seq, size and schema_version must be at least 1".into(),
            ));
        }
        if manifest.previous_seq == Some(0) {
            return Err(Error::Other(
                "manifest.json: previous_seq must be at least 1".into(),
            ));
        }
        require_safe_file_name(&manifest.snapshot)?;
        if !is_snapshot_name(&manifest.snapshot) {
            return Err(Error::Other(
                "manifest.json: snapshot must look like <name>.sqlite3".into(),
            ));
        }
        if !is_utc_timestamp(&manifest.published_at) {
            return Err(Error::Other(
                "manifest.json: published_at must be an ISO-8601 UTC timestamp ending in Z".into(),
            ));
        }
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

    const SAMPLE: &str = include_str!("../../../../contracts/examples/manifest.sample.json");

    #[test]
    fn contract_example_parses_and_round_trips_losslessly() {
        let m = Manifest::parse(SAMPLE.as_bytes()).unwrap();
        assert_eq!(m.previous_seq, Some(7));
        let again: serde_json::Value = serde_json::to_value(&m).unwrap();
        let original: serde_json::Value = serde_json::from_str(SAMPLE).unwrap();
        assert_eq!(again, original);
    }

    #[test]
    fn first_publication_has_null_previous_seq() {
        let mut value: serde_json::Value = serde_json::from_str(SAMPLE).unwrap();
        value["previous_seq"] = serde_json::Value::Null;
        value["seq"] = 1.into();
        let m = Manifest::parse(value.to_string().as_bytes()).unwrap();
        assert_eq!(m.previous_seq, None);
    }

    #[test]
    fn schema_violations_are_refused() {
        let bad = |mutate: &dyn Fn(&mut serde_json::Value)| {
            let mut value: serde_json::Value = serde_json::from_str(SAMPLE).unwrap();
            mutate(&mut value);
            Manifest::parse(value.to_string().as_bytes()).is_err()
        };
        for key in ["previous_seq", "counts", "min_app_version", "published_at"] {
            assert!(
                bad(&|v| {
                    v.as_object_mut().unwrap().remove(key);
                }),
                "{key}"
            );
        }
        assert!(bad(&|v| {
            v["counts"].as_object_mut().unwrap().remove("field_values");
        }));
        assert!(bad(&|v| v["seq"] = 0.into()));
        assert!(bad(&|v| v["size"] = 0.into()));
        assert!(bad(&|v| v["schema_version"] = 0.into()));
        assert!(bad(&|v| v["previous_seq"] = 0.into()));
        assert!(bad(&|v| v["snapshot"] = "explorer-8.db".into()));
        assert!(bad(&|v| v["published_at"] = "2026-03-15 10:00:00".into()));
        assert!(bad(&|v| v["sha256"] = "A".repeat(64).into()));
    }

    #[test]
    fn unknown_keys_are_ignored_forward_compatible_reader() {
        let mut value: serde_json::Value = serde_json::from_str(SAMPLE).unwrap();
        value["extra"] = 1.into();
        value["counts"]["extra"] = 1.into();
        assert!(Manifest::parse(value.to_string().as_bytes()).is_ok());
    }

    #[test]
    fn newer_format_with_a_different_shape_reports_unsupported_format() {
        let doc = br#"{"format_version": 2, "pointer": "somewhere"}"#;
        assert!(matches!(
            Manifest::parse(doc),
            Err(Error::UnsupportedFormat { found: 2, .. })
        ));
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
