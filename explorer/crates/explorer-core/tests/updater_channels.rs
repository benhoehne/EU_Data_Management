//! Update orchestration: GitHub first, shared folder only when GitHub is unreachable, and a
//! verification failure is never hidden by the other channel.

mod common;

use std::fs;
use std::path::Path;

use common::{Reply, Server, LATEST};
use explorer_core::error::Error;
use explorer_core::fsutil::sha256_bytes;
use explorer_core::github::GithubChannel;
use explorer_core::http::HttpClient;
use explorer_core::release::{
    releases_dir, LatestRelease, PlatformRelease, UpdateOffer, PLATFORM_WINDOWS,
};
use explorer_core::signing::signature_path;
use explorer_core::testkit::{keys, TestKeys};
use explorer_core::updater::Updater;
use semver::Version;

fn http() -> HttpClient {
    HttpClient::new("explorer-core-tests").expect("client")
}

/// Write a signed release list + installer into `<root>/EU-Data-Explorer/releases/`.
fn shared_release(root: &Path, k: &TestKeys, version: &str, installer: &[u8]) {
    let dir = releases_dir(root);
    fs::create_dir_all(&dir).unwrap();
    let file = "EU-Data-Explorer_shared_x64-setup.exe";
    fs::write(dir.join(file), installer).unwrap();
    let mut platforms = std::collections::BTreeMap::new();
    platforms.insert(
        PLATFORM_WINDOWS.to_string(),
        PlatformRelease {
            file: file.to_string(),
            sha256: sha256_bytes(installer),
            size: installer.len() as u64,
        },
    );
    let latest = LatestRelease {
        format_version: 1,
        version: version.to_string(),
        notes: String::new(),
        pub_date: "2026-12-10T10:00:00Z".into(),
        platforms,
    };
    let json = serde_json::to_vec(&latest).unwrap();
    let path = dir.join("latest.json");
    fs::write(&path, &json).unwrap();
    fs::write(signature_path(&path), k.sign(&json)).unwrap();
}

struct Fixture {
    server: Server,
    github: GithubChannel,
    http: HttpClient,
    k: TestKeys,
    shared: tempfile::TempDir,
    current: Version,
}

impl Fixture {
    fn new() -> Self {
        let server = Server::start();
        let github = GithubChannel::new(&server.base);
        Fixture {
            server,
            github,
            http: http(),
            k: keys(),
            shared: tempfile::tempdir().unwrap(),
            current: Version::new(0, 0, 1),
        }
    }

    fn updater<'a>(&'a self, pk: &'a minisign_verify::PublicKey, with_shared: bool) -> Updater<'a> {
        Updater {
            public_key: pk,
            http: &self.http,
            github: &self.github,
            shared_root: with_shared.then(|| self.shared.path()),
            platform: PLATFORM_WINDOWS,
            current: &self.current,
        }
    }
}

#[test]
fn github_is_used_when_reachable_even_if_the_shared_folder_has_a_release() {
    let f = Fixture::new();
    f.server.publish(&f.k, "0.0.2", b"from github");
    shared_release(f.shared.path(), &f.k, "0.0.3", b"from shared folder");
    let pk = f.k.public_key();
    let check = f.updater(&pk, true).check().unwrap();
    let offer = check.offer.unwrap();
    assert_eq!(
        (offer.source.as_str(), offer.version.as_str()),
        ("github", "0.0.2")
    );
    assert!(check.github_unreachable.is_none());
}

#[test]
fn shared_folder_is_used_only_when_github_is_unreachable() {
    let f = Fixture::new();
    shared_release(f.shared.path(), &f.k, "0.0.2", b"from shared folder");
    f.server.set(LATEST, Reply::Status(503));
    let pk = f.k.public_key();
    let check = f.updater(&pk, true).check().unwrap();
    assert_eq!(check.offer.as_ref().unwrap().source, "shared-folder");
    assert!(check.github_unreachable.unwrap().contains("503"));
}

#[test]
fn unreachable_github_without_a_shared_folder_reports_the_network_problem() {
    let f = Fixture::new();
    f.server.set(LATEST, Reply::Status(429));
    let pk = f.k.public_key();
    let err = f.updater(&pk, false).check().unwrap_err();
    assert!(err.is_unreachable(), "{err}");
}

#[test]
fn bad_signature_on_github_is_not_hidden_by_a_good_shared_folder() {
    let f = Fixture::new();
    f.server.publish(&keys(), "9.9.9", b"forged"); // signed by an attacker
    shared_release(f.shared.path(), &f.k, "0.0.2", b"genuine");
    let pk = f.k.public_key();
    let err = f.updater(&pk, true).check().unwrap_err();
    assert!(matches!(err, Error::Signature { .. }), "{err}");
}

#[test]
fn staging_downloads_from_the_channel_the_offer_came_from() {
    let f = Fixture::new();
    f.server.publish(&f.k, "0.0.2", b"github bytes");
    let pk = f.k.public_key();
    let u = f.updater(&pk, false);
    let offer = u.check().unwrap().offer.unwrap();
    let dest = tempfile::tempdir().unwrap();
    let staged = u.stage(&offer, dest.path()).unwrap();
    assert_eq!(fs::read(staged).unwrap(), b"github bytes");

    let g = Fixture::new();
    shared_release(g.shared.path(), &g.k, "0.0.2", b"shared bytes");
    g.server.set(LATEST, Reply::Status(503));
    let pk = g.k.public_key();
    let u = g.updater(&pk, true);
    let offer = u.check().unwrap().offer.unwrap();
    let staged = u.stage(&offer, dest.path()).unwrap();
    assert_eq!(fs::read(staged).unwrap(), b"shared bytes");
}

#[test]
fn a_tampered_request_from_the_webview_is_refused() {
    let f = Fixture::new();
    f.server.publish(&f.k, "0.0.2", b"genuine");
    let pk = f.k.public_key();
    let u = f.updater(&pk, false);
    let mut offer: UpdateOffer = u.check().unwrap().offer.unwrap();
    offer.sha256 = sha256_bytes(b"something else");
    let dest = tempfile::tempdir().unwrap();
    assert!(u.stage(&offer, dest.path()).is_err());
    assert_eq!(fs::read_dir(dest.path()).unwrap().count(), 0);
}
