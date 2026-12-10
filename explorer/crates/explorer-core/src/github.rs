//! Update channel: the public GitHub Releases of the repository (decision D7, revised
//! 2026-12-10: primary channel; the shared folder stays as fallback).
//!
//! Layout of a release (tag `v<version>`), all assets with short ASCII names:
//!
//! ```text
//! latest.json            signed list: version, notes, per-platform file + sha256 + size
//! latest.json.minisig    detached minisign signature of latest.json (operator key, local)
//! EU-Data-Explorer_<version>_x64-setup.exe     Windows NSIS setup
//! EU-Data-Explorer_<version>_universal.app.tar.gz   macOS bundle (later)
//! ```
//!
//! The app reads `…/releases/latest/download/latest.json`; GitHub redirects that to the newest
//! non-draft, non-prerelease release. It uses plain download URLs, **not** `api.github.com`,
//! because the API is rate limited per IP address (many users behind one university proxy would
//! hit it) while release downloads are not.
//!
//! Trust: GitHub (and the account behind it) is *not* trusted. `latest.json` must carry a valid
//! signature of the operator's key (not stored on GitHub or in CI), and the installer must match
//! the size and SHA-256 named inside the signed file.

use std::fs;
use std::path::{Path, PathBuf};

use minisign_verify::PublicKey;
use semver::Version;

use crate::error::{Error, IoContext, Result};
use crate::fsutil::require_safe_file_name;
use crate::http::HttpClient;
use crate::release::{offer_from_signed, UpdateOffer};

/// `https://github.com/<owner>/<repo>/releases` of the public repository.
pub const DEFAULT_RELEASES_URL: &str = "https://github.com/benhoehne/EU_Data_Management/releases";

const MAX_LATEST_JSON: u64 = 64 * 1024;
const MAX_SIGNATURE: u64 = 8 * 1024;

pub struct GithubChannel {
    releases_url: String,
}

impl GithubChannel {
    pub fn new(releases_url: &str) -> Self {
        Self {
            releases_url: releases_url.trim_end_matches('/').to_string(),
        }
    }

    pub fn official() -> Self {
        Self::new(DEFAULT_RELEASES_URL)
    }

    fn latest_url(&self, file: &str) -> String {
        format!("{}/latest/download/{file}", self.releases_url)
    }

    fn asset_url(&self, version: &str, file: &str) -> String {
        format!("{}/download/v{version}/{file}", self.releases_url)
    }

    /// Fetch and verify `latest.json`. `Ok(None)`: no release published yet or nothing newer.
    pub fn check(
        &self,
        http: &HttpClient,
        public_key: &PublicKey,
        platform: &str,
        current: &Version,
    ) -> Result<Option<UpdateOffer>> {
        let json = match http.get_bytes(
            &self.latest_url("latest.json"),
            "latest.json",
            MAX_LATEST_JSON,
        ) {
            Ok(bytes) => bytes,
            // The repository has no release (yet): not an error, simply nothing to offer.
            Err(Error::HttpStatus { status: 404, .. }) => return Ok(None),
            Err(other) => return Err(other),
        };
        let signature = http.get_bytes(
            &self.latest_url("latest.json.minisig"),
            "latest.json.minisig",
            MAX_SIGNATURE,
        )?;
        let signature = String::from_utf8(signature).map_err(|_| Error::Signature {
            what: "latest.json".into(),
            reason: "the signature file is not text".into(),
        })?;
        let mut offer = offer_from_signed(public_key, &json, &signature, platform, current)?;
        if let Some(offer) = offer.as_mut() {
            offer.source = "github".into();
        }
        Ok(offer)
    }

    /// Download the installer named by the (already verified) offer into `dest_dir`, checking
    /// size and SHA-256 against the signed values. The partial file never keeps its final name.
    pub fn download(
        &self,
        http: &HttpClient,
        offer: &UpdateOffer,
        dest_dir: &Path,
    ) -> Result<PathBuf> {
        require_safe_file_name(&offer.file)?;
        Version::parse(&offer.version)?;
        fs::create_dir_all(dest_dir).ctx(|| format!("create {}", dest_dir.display()))?;
        let partial = dest_dir.join(format!(".{}.part", offer.file));
        let staged = dest_dir.join(&offer.file);
        let (sha, size) = http.download(
            &self.asset_url(&offer.version, &offer.file),
            &offer.file,
            &partial,
            offer.size,
        )?;
        if size != offer.size {
            let _ = fs::remove_file(&partial);
            return Err(Error::SizeMismatch {
                what: offer.file.clone(),
                expected: offer.size,
                actual: size,
            });
        }
        if sha != offer.sha256 {
            let _ = fs::remove_file(&partial);
            return Err(Error::ChecksumMismatch {
                what: offer.file.clone(),
                expected: offer.sha256.clone(),
                actual: sha,
            });
        }
        fs::rename(&partial, &staged)
            .ctx(|| format!("rename {} -> {}", partial.display(), staged.display()))?;
        Ok(staged)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn urls_use_release_downloads_not_the_api() {
        let c = GithubChannel::new("https://github.com/o/r/releases/");
        assert_eq!(
            c.latest_url("latest.json"),
            "https://github.com/o/r/releases/latest/download/latest.json"
        );
        assert_eq!(
            c.asset_url("0.0.2", "setup.exe"),
            "https://github.com/o/r/releases/download/v0.0.2/setup.exe"
        );
        assert!(!c.latest_url("x").contains("api.github.com"));
    }
}
