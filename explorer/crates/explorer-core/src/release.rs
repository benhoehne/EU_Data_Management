//! Signed release list (`latest.json`) and the shared-folder update channel (decision D7).
//!
//! `latest.json` is signed like the manifest (`latest.json.minisig`); every installer it names
//! carries its own SHA-256 and size. Only after both checks pass is anything executed.
//!
//! Two channels read the same signed format: the public GitHub Releases (`github.rs`, primary)
//! and `<root>/EU-Data-Explorer/releases/` in the shared folder (this file, fallback for
//! devices where GitHub is not reachable).
//!
//! Why not `tauri-plugin-updater`: it needs its own `latest.json` flavour, signs with a
//! Tauri-specific key flow and cannot read a OneDrive folder; keeping one verifier for both
//! channels is simpler and is what the tests cover.

pub mod swap;

use std::collections::BTreeMap;
use std::fs;
use std::path::{Path, PathBuf};

use minisign_verify::PublicKey;
use semver::Version;
use serde::{Deserialize, Serialize};

use crate::error::{Error, IoContext, Result};
use crate::fsutil::{copy_hashed, require_safe_file_name};
use crate::signing::{signature_path, verify_bytes};
use crate::snapshot::data_root;

pub const PLATFORM_WINDOWS: &str = "windows-x86_64";
pub const PLATFORM_MACOS: &str = "darwin-universal";

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct PlatformRelease {
    /// File name below `releases/`.
    pub file: String,
    pub sha256: String,
    pub size: u64,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct LatestRelease {
    pub format_version: u32,
    pub version: String,
    #[serde(default)]
    pub notes: String,
    pub pub_date: String,
    pub platforms: BTreeMap<String, PlatformRelease>,
}

/// The platform key of the running app.
pub fn current_platform() -> Option<&'static str> {
    if cfg!(target_os = "windows") {
        Some(PLATFORM_WINDOWS)
    } else if cfg!(target_os = "macos") {
        Some(PLATFORM_MACOS)
    } else {
        None
    }
}

pub fn releases_dir(shared_root: &Path) -> PathBuf {
    data_root(shared_root).join("releases")
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UpdateOffer {
    pub version: String,
    pub notes: String,
    pub pub_date: String,
    pub file: String,
    pub sha256: String,
    pub size: u64,
    /// Where the offer came from: `github` or `shared-folder`. Informational only: every offer
    /// is signature-verified regardless of its source.
    #[serde(default)]
    pub source: String,
}

/// Check `releases/latest.json` in the shared folder (secondary update channel). Returns
/// `Ok(None)` when no newer version is offered.
pub fn check_for_update(
    public_key: &PublicKey,
    shared_root: &Path,
    platform: &str,
    current: &Version,
) -> Result<Option<UpdateOffer>> {
    let path = releases_dir(shared_root).join("latest.json");
    if !path.is_file() {
        return Ok(None);
    }
    let bytes = fs::read(&path).ctx(|| format!("read {}", path.display()))?;
    let sig_path = signature_path(&path);
    if !sig_path.is_file() {
        return Err(Error::SignatureMissing {
            what: "latest.json".into(),
            path: sig_path,
        });
    }
    let signature = fs::read_to_string(&sig_path).ctx(|| format!("read {}", sig_path.display()))?;
    offer_from_signed(public_key, &bytes, &signature, platform, current)
}

/// Verify `latest.json` against its detached signature, then decide whether it offers a newer
/// version for `platform`. Shared by every update channel: where the bytes came from never
/// matters, only the signature does.
pub fn offer_from_signed(
    public_key: &PublicKey,
    json: &[u8],
    signature_text: &str,
    platform: &str,
    current: &Version,
) -> Result<Option<UpdateOffer>> {
    verify_bytes(public_key, json, signature_text, "latest.json")?;
    let latest: LatestRelease = serde_json::from_slice(json).map_err(|source| Error::Json {
        what: "latest.json".into(),
        source,
    })?;
    if latest.format_version != 1 {
        return Err(Error::UnsupportedFormat {
            what: "latest.json".into(),
            found: latest.format_version,
        });
    }
    let offered = Version::parse(&latest.version)?;
    if offered <= *current {
        return Ok(None);
    }
    let Some(entry) = latest.platforms.get(platform) else {
        return Ok(None);
    };
    require_safe_file_name(&entry.file)?;
    Ok(Some(UpdateOffer {
        version: latest.version,
        notes: latest.notes,
        pub_date: latest.pub_date,
        file: entry.file.clone(),
        sha256: entry.sha256.clone(),
        size: entry.size,
        source: "shared-folder".into(),
    }))
}

/// Copy the installer from the shared folder into `dest_dir` and verify size and SHA-256
/// before returning its path. On any mismatch the copy is deleted.
pub fn stage_installer(
    shared_root: &Path,
    offer: &UpdateOffer,
    dest_dir: &Path,
) -> Result<PathBuf> {
    require_safe_file_name(&offer.file)?;
    let source = releases_dir(shared_root).join(&offer.file);
    if !source.is_file() {
        return Err(Error::SnapshotNotSynced(offer.file.clone()));
    }
    fs::create_dir_all(dest_dir).ctx(|| format!("create {}", dest_dir.display()))?;
    let staged = dest_dir.join(&offer.file);
    let (sha, size) = copy_hashed(&source, &staged)?;
    if size != offer.size {
        let _ = fs::remove_file(&staged);
        return Err(Error::SizeMismatch {
            what: offer.file.clone(),
            expected: offer.size,
            actual: size,
        });
    }
    if sha != offer.sha256 {
        let _ = fs::remove_file(&staged);
        return Err(Error::ChecksumMismatch {
            what: offer.file.clone(),
            expected: offer.sha256.clone(),
            actual: sha,
        });
    }
    Ok(staged)
}

/// Command line of the Tauri NSIS setup for a silent per-user update that restarts the app:
/// `/S` silent (no UI, no admin: the setup is `currentUser`), `/UPDATE` keeps settings and
/// shortcuts, `/R` relaunches the app. Verified against the Tauri installer template
/// (`.onInit` parses `/P`, `/UPDATE`, `/NS`; `.onInstSuccess` honours `/R` when silent).
pub fn nsis_update_args() -> Vec<&'static str> {
    vec!["/S", "/UPDATE", "/R"]
}

#[cfg(test)]
mod tests;
