//! Snapshot access (plan step B2, reduced to what prototype P0 needs).
//!
//! 1. verify the signature of `manifest.json` with the embedded public key,
//! 2. copy the referenced immutable snapshot to a local cache, verify size + SHA-256,
//! 3. open the LOCAL copy read-only (a file inside the synced folder is never held open).
//!
//! If anything is wrong (bad signature, checksum mismatch, snapshot not synced yet, folder
//! unreachable) the last good cached copy is kept and returned together with the reason.

use std::fs;
use std::path::{Path, PathBuf};

use minisign_verify::PublicKey;
use semver::Version;
use serde::{Deserialize, Serialize};

use crate::db::{read_counts, SnapshotCounts, SUPPORTED_SCHEMA};
use crate::error::{Error, IoContext, Result};
use crate::fsutil::{atomic_write, copy_hashed, sha256_file};
use crate::manifest::Manifest;
use crate::signing::read_verified;

/// Folder below the configured root in which everything of the app lives.
pub const SUBFOLDER: &str = "EU-Data-Explorer";

pub fn data_root(shared_root: &Path) -> PathBuf {
    shared_root.join(SUBFOLDER)
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(tag = "kind", content = "reason", rename_all = "snake_case")]
pub enum Source {
    /// The snapshot referenced by the current, verified manifest.
    Fresh,
    /// The last good local copy; the reason says why the shared folder could not be used.
    Cached(String),
}

#[derive(Debug, Clone, Serialize)]
pub struct LoadedSnapshot {
    pub seq: u64,
    pub snapshot: String,
    pub published_at: String,
    pub path: PathBuf,
    pub counts: SnapshotCounts,
    pub source: Source,
}

#[derive(Debug, Serialize, Deserialize)]
struct CurrentPointer {
    seq: u64,
    snapshot: String,
    sha256: String,
    size: u64,
    published_at: String,
}

pub struct Loader<'a> {
    pub public_key: &'a PublicKey,
    pub cache_dir: PathBuf,
    pub app_version: Version,
}

impl Loader<'_> {
    fn snapshots_dir(&self) -> PathBuf {
        self.cache_dir.join("snapshots")
    }

    fn pointer_path(&self) -> PathBuf {
        self.cache_dir.join("current.json")
    }

    /// Load the newest verified snapshot, falling back to the last good local copy.
    pub fn load(&self, shared_root: &Path) -> Result<LoadedSnapshot> {
        match self.load_remote(shared_root) {
            Ok(snapshot) => Ok(snapshot),
            Err(error) => match self.load_cached() {
                Ok(Some(mut cached)) => {
                    cached.source = Source::Cached(error.to_string());
                    Ok(cached)
                }
                _ => Err(error),
            },
        }
    }

    fn load_remote(&self, shared_root: &Path) -> Result<LoadedSnapshot> {
        if !shared_root.is_dir() {
            return Err(Error::FolderMissing(shared_root.to_path_buf()));
        }
        let dir = data_root(shared_root);
        let manifest_path = dir.join("manifest.json");
        if !manifest_path.is_file() {
            return Err(Error::NoManifest(manifest_path));
        }
        let bytes = read_verified(self.public_key, &manifest_path, "manifest.json")?;
        let manifest = Manifest::parse(&bytes)?;
        self.check_compatible(&manifest)?;

        let previous = self.read_pointer();
        if let Some(current) = &previous {
            if manifest.seq < current.seq {
                return Err(Error::Rollback {
                    offered: manifest.seq,
                    cached: current.seq,
                });
            }
        }

        let cached = self.snapshots_dir().join(&manifest.snapshot);
        let reusable = cached.is_file()
            && matches!(sha256_file(&cached), Ok((sha, size))
                if sha == manifest.sha256 && size == manifest.size);
        if !reusable {
            self.fetch(&dir, &manifest, &cached)?;
        }

        let counts = read_counts(&cached, manifest.schema_version)?;
        self.write_pointer(&manifest)?;
        self.prune(
            &manifest.snapshot,
            previous.as_ref().map(|p| p.snapshot.as_str()),
        );
        Ok(LoadedSnapshot {
            seq: manifest.seq,
            snapshot: manifest.snapshot,
            published_at: manifest.published_at,
            path: cached,
            counts,
            source: Source::Fresh,
        })
    }

    fn check_compatible(&self, manifest: &Manifest) -> Result<()> {
        if !SUPPORTED_SCHEMA.contains(&manifest.schema_version) {
            return Err(Error::UnsupportedSchema {
                found: manifest.schema_version,
                min: *SUPPORTED_SCHEMA.start(),
                max: *SUPPORTED_SCHEMA.end(),
            });
        }
        let required = Version::parse(&manifest.min_app_version)?;
        if required > self.app_version {
            return Err(Error::AppTooOld {
                required: required.to_string(),
                current: self.app_version.to_string(),
            });
        }
        Ok(())
    }
}

impl Loader<'_> {
    /// Copy the snapshot into the cache. The cache only ever receives complete, verified files:
    /// a mismatch deletes the partial file and leaves the previous cache untouched.
    fn fetch(&self, remote_dir: &Path, manifest: &Manifest, dest: &Path) -> Result<()> {
        let source = remote_dir.join("snapshots").join(&manifest.snapshot);
        if !source.is_file() {
            return Err(Error::SnapshotNotSynced(manifest.snapshot.clone()));
        }
        let snapshots = self.snapshots_dir();
        fs::create_dir_all(&snapshots).ctx(|| format!("create {}", snapshots.display()))?;
        let partial = snapshots.join(format!(".{}.part", manifest.snapshot));
        let (sha, size) = match copy_hashed(&source, &partial) {
            Ok(result) => result,
            Err(error) => {
                let _ = fs::remove_file(&partial);
                return Err(error);
            }
        };
        if size != manifest.size {
            let _ = fs::remove_file(&partial);
            return Err(Error::SizeMismatch {
                what: manifest.snapshot.clone(),
                expected: manifest.size,
                actual: size,
            });
        }
        if sha != manifest.sha256 {
            let _ = fs::remove_file(&partial);
            return Err(Error::ChecksumMismatch {
                what: manifest.snapshot.clone(),
                expected: manifest.sha256.clone(),
                actual: sha,
            });
        }
        fs::rename(&partial, dest)
            .ctx(|| format!("rename {} -> {}", partial.display(), dest.display()))
    }

    fn read_pointer(&self) -> Option<CurrentPointer> {
        let text = fs::read_to_string(self.pointer_path()).ok()?;
        serde_json::from_str(&text).ok()
    }

    fn write_pointer(&self, manifest: &Manifest) -> Result<()> {
        let pointer = CurrentPointer {
            seq: manifest.seq,
            snapshot: manifest.snapshot.clone(),
            sha256: manifest.sha256.clone(),
            size: manifest.size,
            published_at: manifest.published_at.clone(),
        };
        let json = serde_json::to_vec_pretty(&pointer).map_err(|source| Error::Json {
            what: "current.json".into(),
            source,
        })?;
        atomic_write(&self.pointer_path(), &json)
    }

    /// Keep the new snapshot and the one before it; delete older cache files.
    fn prune(&self, keep_new: &str, keep_previous: Option<&str>) {
        let Ok(entries) = fs::read_dir(self.snapshots_dir()) else {
            return;
        };
        for entry in entries.flatten() {
            let name = entry.file_name().to_string_lossy().into_owned();
            let keep = name == keep_new || Some(name.as_str()) == keep_previous;
            if !keep && !name.starts_with('.') {
                let _ = fs::remove_file(entry.path());
            }
        }
    }

    /// The last good local copy, re-verified against its recorded checksum.
    pub fn load_cached(&self) -> Result<Option<LoadedSnapshot>> {
        let Some(pointer) = self.read_pointer() else {
            return Ok(None);
        };
        let path = self.snapshots_dir().join(&pointer.snapshot);
        if !path.is_file() {
            return Ok(None);
        }
        let (sha, size) = sha256_file(&path)?;
        if sha != pointer.sha256 || size != pointer.size {
            return Ok(None);
        }
        let counts = read_counts(&path, *SUPPORTED_SCHEMA.start())?;
        Ok(Some(LoadedSnapshot {
            seq: pointer.seq,
            snapshot: pointer.snapshot,
            published_at: pointer.published_at,
            path,
            counts,
            source: Source::Fresh,
        }))
    }
}
