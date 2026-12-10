//! Update orchestration: which channel is asked, and what a failure means.
//!
//! * **GitHub Releases is primary** (public repository, decision D7 revised 2026-12-10).
//! * The **shared folder is the fallback**, used only when GitHub is *unreachable* (no
//!   connection, proxy login page, rate limit, server outage; see `Error::is_unreachable`).
//! * A *verification* failure (bad signature, malformed list, wrong checksum) is never papered
//!   over by the other channel: it is reported, because it may mean tampering.
//!
//! Every offer, whatever its source, comes from a minisign-verified `latest.json`.

use std::path::{Path, PathBuf};

use minisign_verify::PublicKey;
use semver::Version;
use serde::Serialize;

use crate::error::{Error, Result};
use crate::github::GithubChannel;
use crate::http::HttpClient;
use crate::release::{self, UpdateOffer};

#[derive(Debug, Clone, Serialize)]
pub struct UpdateCheck {
    /// `None`: up to date (or nothing published for this platform).
    pub offer: Option<UpdateOffer>,
    /// Set when GitHub could not be reached and the shared folder was used instead.
    pub github_unreachable: Option<String>,
}

pub struct Updater<'a> {
    pub public_key: &'a PublicKey,
    pub http: &'a HttpClient,
    pub github: &'a GithubChannel,
    /// Configured shared-folder root, if any (the fallback channel).
    pub shared_root: Option<&'a Path>,
    pub platform: &'a str,
    pub current: &'a Version,
}

impl Updater<'_> {
    pub fn check(&self) -> Result<UpdateCheck> {
        match self
            .github
            .check(self.http, self.public_key, self.platform, self.current)
        {
            Ok(offer) => Ok(UpdateCheck {
                offer,
                github_unreachable: None,
            }),
            Err(error) if error.is_unreachable() => self.check_shared(error),
            Err(error) => Err(error),
        }
    }

    fn check_shared(&self, github_error: Error) -> Result<UpdateCheck> {
        let reason = github_error.to_string();
        let Some(root) = self.shared_root else {
            return Err(github_error);
        };
        let offer = release::check_for_update(self.public_key, root, self.platform, self.current)?;
        Ok(UpdateCheck {
            offer,
            github_unreachable: Some(reason),
        })
    }

    /// Re-run the check, insist that it still offers exactly what the caller (the webview) says,
    /// and stage that verified installer. Nothing the caller sends is trusted.
    pub fn stage(&self, requested: &UpdateOffer, dest_dir: &Path) -> Result<PathBuf> {
        let check = self.check()?;
        let verified = check.offer.ok_or_else(|| {
            Error::Other("no update is offered any more; please check again".into())
        })?;
        if verified.file != requested.file
            || verified.sha256 != requested.sha256
            || verified.version != requested.version
        {
            return Err(Error::Other(
                "the offered update changed; please check for updates again".into(),
            ));
        }
        match verified.source.as_str() {
            "github" => self.github.download(self.http, &verified, dest_dir),
            _ => match self.shared_root {
                Some(root) => release::stage_installer(root, &verified, dest_dir),
                None => Err(Error::NotConfigured),
            },
        }
    }
}
