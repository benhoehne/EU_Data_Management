//! Error type shared by all `explorer-core` modules.

use std::path::PathBuf;

use thiserror::Error;

pub type Result<T> = std::result::Result<T, Error>;

#[derive(Debug, Error)]
pub enum Error {
    #[error("{context}: {source}")]
    Io {
        context: String,
        #[source]
        source: std::io::Error,
    },
    #[error("invalid JSON in {what}: {source}")]
    Json {
        what: String,
        #[source]
        source: serde_json::Error,
    },
    #[error("signature of {what} is invalid: {reason}")]
    Signature { what: String, reason: String },
    #[error("{what} has no signature file ({path})")]
    SignatureMissing { what: String, path: PathBuf },
    #[error("checksum mismatch for {what}: expected {expected}, got {actual}")]
    ChecksumMismatch {
        what: String,
        expected: String,
        actual: String,
    },
    #[error("size mismatch for {what}: expected {expected} bytes, got {actual}")]
    SizeMismatch {
        what: String,
        expected: u64,
        actual: u64,
    },
    #[error("unsupported format version {found} in {what}; please update the app")]
    UnsupportedFormat { what: String, found: u32 },
    #[error(
        "snapshot schema version {found} is not supported (supported: {min}..={max}); \
         please update the app"
    )]
    UnsupportedSchema { found: u32, min: u32, max: u32 },
    #[error(
        "this snapshot needs app version {required} or newer (running {current}); \
         please update the app"
    )]
    AppTooOld { required: String, current: String },
    #[error(
        "the shared folder offers snapshot {offered}, but snapshot {cached} was already seen \
         (older manifest replayed or publisher reset) - keeping the newer local copy"
    )]
    Rollback { offered: u64, cached: u64 },
    #[error("the shared folder is not configured")]
    NotConfigured,
    #[error("shared folder not found: {0}")]
    FolderMissing(PathBuf),
    #[error("nothing published yet: {0} does not exist")]
    NoManifest(PathBuf),
    #[error("snapshot {0} has not arrived yet (still syncing) - update arriving")]
    SnapshotNotSynced(String),
    #[error("unsafe file name: {0:?}")]
    UnsafeName(String),
    /// The server could not be reached (DNS, connection, TLS, proxy, timeout).
    #[error("network error: {0}")]
    Network(String),
    /// The server answered, but not with success.
    #[error("{what}: server answered HTTP {status}")]
    HttpStatus { what: String, status: u16 },
    #[error("{what} is larger than the allowed {limit} bytes")]
    TooLarge { what: String, limit: u64 },
    #[error("refusing to use the URL {url}: {reason}")]
    UnsafeUrl { url: String, reason: String },
    #[error("database error: {0}")]
    Sqlite(#[from] rusqlite::Error),
    #[error("invalid version: {0}")]
    Version(#[from] semver::Error),
    /// Invalid or unknown filter, sort or column parameter of a query.
    #[error("{0}")]
    Filter(String),
    /// An edit, match decision or queue operation that the contract or the snapshot forbids.
    #[error("{0}")]
    Edit(String),
    #[error("{0}")]
    Other(String),
}

impl Error {
    /// True when the source was merely not reachable right now (no connection, proxy needs a
    /// login, rate limit, server outage). Such errors may fall back to another update source;
    /// verification errors (signature, checksum) never do.
    pub fn is_unreachable(&self) -> bool {
        match self {
            Error::Network(_) => true,
            Error::HttpStatus { status, .. } => matches!(*status, 403 | 407 | 429 | 500..=599),
            _ => false,
        }
    }
}

/// Attach a human readable context to an `io::Result`.
pub(crate) trait IoContext<T> {
    fn ctx(self, context: impl FnOnce() -> String) -> Result<T>;
}

impl<T> IoContext<T> for std::io::Result<T> {
    fn ctx(self, context: impl FnOnce() -> String) -> Result<T> {
        self.map_err(|source| Error::Io {
            context: context(),
            source,
        })
    }
}
