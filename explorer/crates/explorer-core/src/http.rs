//! Small blocking HTTPS client for the update channel (GitHub Releases).
//!
//! Design points:
//! * Only `https://` URLs are followed (plain `http://` only to the loopback address, which the
//!   tests use). A redirect to anything else is refused.
//! * Hard size limits: metadata is capped, installers are capped at the size announced in the
//!   *signed* `latest.json`, so a hostile server cannot make the app download without bound.
//! * TLS uses the operating system's certificate store (`native-tls`: SChannel on Windows,
//!   Security.framework on macOS) and the system proxy, which is what managed devices need.
//! * What is downloaded is never trusted because of where it came from: callers verify the
//!   minisign signature and the SHA-256 afterwards.
//!
//! The client is blocking: call it from a worker thread, never from an async task.

use std::fs::{self, File};
use std::io::{Read, Write};
use std::path::Path;
use std::time::Duration;

use reqwest::blocking::Client;
use reqwest::redirect::Policy;
use reqwest::Url;
use sha2::{Digest, Sha256};

use crate::error::{Error, IoContext, Result};
use crate::fsutil::hex;

const CHUNK: usize = 64 * 1024;
const MAX_REDIRECTS: usize = 5;
const CONNECT_TIMEOUT: Duration = Duration::from_secs(10);
const META_TIMEOUT: Duration = Duration::from_secs(30);
const DOWNLOAD_TIMEOUT: Duration = Duration::from_secs(15 * 60);

fn is_acceptable(url: &Url) -> bool {
    match url.scheme() {
        "https" => true,
        "http" => matches!(url.host_str(), Some("127.0.0.1" | "localhost" | "[::1]")),
        _ => false,
    }
}

/// Parse a URL and refuse everything but https (or loopback http).
pub fn validate_url(url: &str) -> Result<Url> {
    let parsed = Url::parse(url).map_err(|e| Error::UnsafeUrl {
        url: url.to_string(),
        reason: e.to_string(),
    })?;
    if !is_acceptable(&parsed) {
        return Err(Error::UnsafeUrl {
            url: url.to_string(),
            reason: "only https:// addresses are allowed".into(),
        });
    }
    Ok(parsed)
}

fn network_error(error: &reqwest::Error, what: &str) -> Error {
    if error.is_redirect() {
        return Error::UnsafeUrl {
            url: what.to_string(),
            reason: error.to_string(),
        };
    }
    // `reqwest` errors name the URL and the cause chain; both are safe to show.
    let mut message = error.to_string();
    let mut source = std::error::Error::source(error);
    while let Some(cause) = source {
        message.push_str(": ");
        message.push_str(&cause.to_string());
        source = cause.source();
    }
    Error::Network(format!("{what}: {message}"))
}

pub struct HttpClient {
    client: Client,
}

impl HttpClient {
    pub fn new(user_agent: &str) -> Result<Self> {
        let policy = Policy::custom(|attempt| {
            if attempt.previous().len() >= MAX_REDIRECTS {
                attempt.error("too many redirects")
            } else if is_acceptable(attempt.url()) {
                attempt.follow()
            } else {
                attempt.error("redirect to a non-https address refused")
            }
        });
        let client = Client::builder()
            .user_agent(user_agent)
            .connect_timeout(CONNECT_TIMEOUT)
            .redirect(policy)
            .build()
            .map_err(|e| network_error(&e, "http client"))?;
        Ok(Self { client })
    }

    fn start(
        &self,
        url: &str,
        what: &str,
        timeout: Duration,
    ) -> Result<reqwest::blocking::Response> {
        let url = validate_url(url)?;
        let response = self
            .client
            .get(url)
            .timeout(timeout)
            .send()
            .map_err(|e| network_error(&e, what))?;
        let status = response.status();
        if !status.is_success() {
            return Err(Error::HttpStatus {
                what: what.to_string(),
                status: status.as_u16(),
            });
        }
        Ok(response)
    }

    /// GET a small document (at most `max` bytes).
    pub fn get_bytes(&self, url: &str, what: &str, max: u64) -> Result<Vec<u8>> {
        let response = self.start(url, what, META_TIMEOUT)?;
        if response.content_length().is_some_and(|len| len > max) {
            return Err(Error::TooLarge {
                what: what.to_string(),
                limit: max,
            });
        }
        let mut body = Vec::new();
        response
            .take(max + 1)
            .read_to_end(&mut body)
            .map_err(|e| Error::Network(format!("{what}: {e}")))?;
        if body.len() as u64 > max {
            return Err(Error::TooLarge {
                what: what.to_string(),
                limit: max,
            });
        }
        Ok(body)
    }

    /// Download to `dest`, never writing more than `expected_size` bytes. Returns the SHA-256 and
    /// the number of bytes written; the file is removed again on any error. The caller compares
    /// the hash with the signed value.
    pub fn download(
        &self,
        url: &str,
        what: &str,
        dest: &Path,
        expected_size: u64,
    ) -> Result<(String, u64)> {
        let response = self.start(url, what, DOWNLOAD_TIMEOUT)?;
        if let Some(announced) = response.content_length() {
            if announced != expected_size {
                return Err(Error::SizeMismatch {
                    what: what.to_string(),
                    expected: expected_size,
                    actual: announced,
                });
            }
        }
        let result = pump(response, what, dest, expected_size);
        if result.is_err() {
            let _ = fs::remove_file(dest);
        }
        result
    }
}

fn pump(
    mut response: reqwest::blocking::Response,
    what: &str,
    dest: &Path,
    limit: u64,
) -> Result<(String, u64)> {
    let mut file = File::create(dest).ctx(|| format!("create {}", dest.display()))?;
    let mut hasher = Sha256::new();
    let mut buffer = vec![0u8; CHUNK];
    let mut size = 0u64;
    loop {
        let read = response
            .read(&mut buffer)
            .map_err(|e| Error::Network(format!("{what}: download interrupted: {e}")))?;
        if read == 0 {
            break;
        }
        size += read as u64;
        if size > limit {
            return Err(Error::TooLarge {
                what: what.to_string(),
                limit,
            });
        }
        hasher.update(&buffer[..read]);
        file.write_all(&buffer[..read])
            .ctx(|| format!("write {}", dest.display()))?;
    }
    file.sync_all()
        .ctx(|| format!("flush {}", dest.display()))?;
    Ok((hex(&hasher.finalize()), size))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_https_and_loopback_are_acceptable() {
        assert!(validate_url("https://github.com/x/y").is_ok());
        assert!(validate_url("http://127.0.0.1:8080/x").is_ok());
        assert!(validate_url("http://localhost/x").is_ok());
        for bad in [
            "http://github.com/x",
            "ftp://github.com/x",
            "file:///C:/x",
            "http://127.0.0.1.evil.example/x",
            "not a url",
        ] {
            assert!(validate_url(bad).is_err(), "{bad}");
        }
    }
}
