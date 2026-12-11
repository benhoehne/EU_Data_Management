//! Cross-language check for the GitHub channel: the Rust app must accept exactly the files that
//! `sync/scripts/make_release.py` writes (renamed installer, signed `latest.json`), served the
//! way GitHub serves release assets, and must refuse them under a different key.
//!
//! Skipped (with a message) when no Python with `portal_sync` is available; CI sets
//! `REQUIRE_PYTHON_PUBLISHER=1` so a skip there becomes a failure.

mod common;

use std::path::{Path, PathBuf};
use std::process::Command;

use common::{Reply, Server};
use explorer_core::github::GithubChannel;
use explorer_core::http::HttpClient;
use explorer_core::release::PLATFORM_WINDOWS;
use explorer_core::signing::parse_public_key;
use semver::Version;

fn repo_root() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR"))
        .ancestors()
        .nth(3)
        .expect("repo root")
        .to_path_buf()
}

fn python() -> PathBuf {
    if let Ok(path) = std::env::var("PYTHON") {
        return PathBuf::from(path);
    }
    let root = repo_root();
    [
        root.join(".venv/Scripts/python.exe"),
        root.join(".venv/bin/python"),
    ]
    .into_iter()
    .find(|p| p.is_file())
    .unwrap_or_else(|| PathBuf::from(if cfg!(windows) { "python" } else { "python3" }))
}

/// Create a key pair and a release with the real scripts; returns the public key text.
fn make_release(work: &Path, key_dir: &Path, installer: &Path, out: &Path) -> Option<String> {
    let sync = repo_root().join("sync");
    // 1. create the key through the fixture script (it generates one on first use)
    let fixture = Command::new(python())
        .current_dir(&sync)
        .arg(sync.join("scripts/p0_publish_fixture.py"))
        .arg(work.join("unused-shared"))
        .arg("--key-dir")
        .arg(key_dir)
        .output()
        .ok()?;
    if !fixture.status.success() {
        eprintln!("{}", String::from_utf8_lossy(&fixture.stderr));
        return None;
    }
    // 2. build the release files with the real release script
    let release = Command::new(python())
        .current_dir(&sync)
        .arg(sync.join("scripts/make_release.py"))
        .args(["--version", "0.0.2", "--windows"])
        .arg(installer)
        .arg("--key")
        .arg(key_dir.join("minisign.key"))
        .arg("--expect-public")
        .arg(key_dir.join("minisign.pub"))
        .arg("--out")
        .arg(out)
        .output()
        .ok()?;
    if !release.status.success() {
        eprintln!("{}", String::from_utf8_lossy(&release.stderr));
        return None;
    }
    std::fs::read_to_string(key_dir.join("minisign.pub")).ok()
}

#[test]
fn rust_accepts_what_make_release_produces() {
    let tmp = tempfile::tempdir().unwrap();
    // the CI build names the file with spaces; the release script must cope with that
    let installer = tmp.path().join("EU Data Explorer_0.0.2_x64-setup.exe");
    std::fs::write(&installer, b"MZ pretend installer bytes").unwrap();
    let out = tmp.path().join("release");
    let Some(public) = make_release(tmp.path(), &tmp.path().join("keys"), &installer, &out) else {
        assert!(
            std::env::var("REQUIRE_PYTHON_PUBLISHER").is_err(),
            "Python release script unavailable but REQUIRE_PYTHON_PUBLISHER is set"
        );
        eprintln!("SKIPPED: Python release script not available");
        return;
    };

    // serve the output directory like GitHub serves release assets
    let server = Server::start();
    for entry in std::fs::read_dir(&out).unwrap().flatten() {
        let name = entry.file_name().to_string_lossy().into_owned();
        let bytes = std::fs::read(entry.path()).unwrap();
        if name.starts_with("latest.json") {
            server.set(
                &format!("/o/r/releases/latest/download/{name}"),
                Reply::Ok(bytes),
            );
        } else {
            server.set(
                &format!("/o/r/releases/download/v0.0.2/{name}"),
                Reply::Ok(bytes),
            );
        }
    }

    let http = HttpClient::new("explorer-core-tests").unwrap();
    let channel = GithubChannel::new(&server.base);
    let pk = parse_public_key(&public).unwrap();
    let current = Version::new(0, 0, 1);
    let offer = channel
        .check(&http, &pk, PLATFORM_WINDOWS, &current)
        .unwrap()
        .expect("an offer");
    assert_eq!(offer.file, "EU-Data-Explorer_0.0.2_x64-setup.exe");
    let dest = tempfile::tempdir().unwrap();
    let staged = channel.download(&http, &offer, dest.path()).unwrap();
    assert_eq!(
        std::fs::read(staged).unwrap(),
        b"MZ pretend installer bytes"
    );

    // another key must not be accepted for the very same files
    let other = tmp.path().join("other-keys");
    let other_public = make_release(
        tmp.path(),
        &other,
        &installer,
        &tmp.path().join("other-release"),
    )
    .unwrap();
    let wrong = parse_public_key(&other_public).unwrap();
    assert!(channel
        .check(&http, &wrong, PLATFORM_WINDOWS, &current)
        .is_err());
}
