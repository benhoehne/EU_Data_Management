//! The GitHub update channel against a local HTTP server that imitates GitHub's release
//! downloads: forged release list, swapped installer, oversized response, redirect to a
//! non-https address, and server errors, all through the real client code.

mod common;

use common::{Reply, Server, LATEST, LATEST_SIG, SETUP};
use explorer_core::error::Error;
use explorer_core::github::GithubChannel;
use explorer_core::http::HttpClient;
use explorer_core::release::{UpdateOffer, PLATFORM_WINDOWS};
use explorer_core::testkit::{keys, TestKeys};
use semver::Version;

fn http() -> HttpClient {
    HttpClient::new("explorer-core-tests").expect("client")
}

fn check(server: &Server, k: &TestKeys) -> Result<Option<UpdateOffer>, Error> {
    GithubChannel::new(&server.base).check(
        &http(),
        &k.public_key(),
        PLATFORM_WINDOWS,
        &Version::new(0, 0, 1),
    )
}

fn asset(version: &str) -> String {
    format!("/o/r/releases/download/v{version}/{SETUP}")
}

#[test]
fn newer_release_is_offered_downloaded_and_verified() {
    let server = Server::start();
    let k = keys();
    server.publish(&k, "0.0.2", b"genuine installer bytes");
    let offer = check(&server, &k).unwrap().expect("an offer");
    assert_eq!(
        (offer.version.as_str(), offer.source.as_str()),
        ("0.0.2", "github")
    );
    let dir = tempfile::tempdir().unwrap();
    let staged = GithubChannel::new(&server.base)
        .download(&http(), &offer, dir.path())
        .unwrap();
    assert_eq!(std::fs::read(staged).unwrap(), b"genuine installer bytes");
    assert_eq!(
        std::fs::read_dir(dir.path()).unwrap().count(),
        1,
        "no .part file may remain"
    );
}

#[test]
fn same_or_older_version_is_not_offered() {
    let server = Server::start();
    let k = keys();
    server.publish(&k, "0.0.1", b"x");
    assert!(check(&server, &k).unwrap().is_none());
}

#[test]
fn no_release_published_yet_is_not_an_error() {
    let server = Server::start();
    assert!(check(&server, &keys()).unwrap().is_none());
}

#[test]
fn release_list_signed_with_another_key_is_refused() {
    let server = Server::start();
    server.publish(&keys(), "9.9.9", b"evil");
    let err = check(&server, &keys()).unwrap_err();
    assert!(matches!(err, Error::Signature { .. }), "{err}");
    assert!(
        !err.is_unreachable(),
        "a bad signature must never fall back silently"
    );
}

#[test]
fn missing_signature_file_is_refused() {
    let server = Server::start();
    let k = keys();
    server.publish(&k, "0.0.2", b"x");
    server.set(LATEST_SIG, Reply::Status(404));
    let err = check(&server, &k).unwrap_err();
    assert!(
        matches!(err, Error::HttpStatus { status: 404, .. }),
        "{err}"
    );
}

#[test]
fn swapped_installer_is_refused_and_leaves_nothing_behind() {
    let server = Server::start();
    let k = keys();
    server.publish(&k, "0.0.2", b"genuine");
    let offer = check(&server, &k).unwrap().unwrap();
    // somebody with access to the GitHub account replaces the asset (same size, other content)
    server.set(&asset("0.0.2"), Reply::Ok(b"GENUINE".to_vec()));
    let dir = tempfile::tempdir().unwrap();
    let err = GithubChannel::new(&server.base)
        .download(&http(), &offer, dir.path())
        .unwrap_err();
    assert!(matches!(err, Error::ChecksumMismatch { .. }), "{err}");
    assert_eq!(std::fs::read_dir(dir.path()).unwrap().count(), 0);
}

#[test]
fn oversized_installer_is_refused() {
    let server = Server::start();
    let k = keys();
    server.publish(&k, "0.0.2", b"small");
    let offer = check(&server, &k).unwrap().unwrap();
    server.set(&asset("0.0.2"), Reply::Ok(vec![0u8; 5_000_000]));
    let dir = tempfile::tempdir().unwrap();
    let err = GithubChannel::new(&server.base)
        .download(&http(), &offer, dir.path())
        .unwrap_err();
    assert!(
        matches!(err, Error::SizeMismatch { .. } | Error::TooLarge { .. }),
        "{err}"
    );
    assert_eq!(std::fs::read_dir(dir.path()).unwrap().count(), 0);
}

#[test]
fn redirect_to_a_non_https_address_is_refused() {
    let server = Server::start();
    server.set(
        LATEST,
        Reply::Redirect("http://evil.example/latest.json".into()),
    );
    let err = check(&server, &keys()).unwrap_err();
    assert!(
        matches!(err, Error::UnsafeUrl { .. } | Error::Network(_)),
        "{err}"
    );
}

#[test]
fn server_trouble_counts_as_unreachable_so_a_fallback_may_be_used() {
    let server = Server::start();
    let k = keys();
    for status in [403u16, 429, 503] {
        server.set(LATEST, Reply::Status(status));
        let err = check(&server, &k).unwrap_err();
        assert!(err.is_unreachable(), "{status}: {err}");
    }
    let dead = GithubChannel::new("http://127.0.0.1:1/o/r/releases");
    let err = dead
        .check(
            &http(),
            &k.public_key(),
            PLATFORM_WINDOWS,
            &Version::new(0, 0, 1),
        )
        .unwrap_err();
    assert!(err.is_unreachable(), "{err}");
}

#[test]
fn plain_http_to_a_real_host_is_refused_before_any_request() {
    let channel = GithubChannel::new("http://github.com/o/r/releases");
    let err = channel
        .check(
            &http(),
            &keys().public_key(),
            PLATFORM_WINDOWS,
            &Version::new(0, 0, 1),
        )
        .unwrap_err();
    assert!(matches!(err, Error::UnsafeUrl { .. }), "{err}");
}
