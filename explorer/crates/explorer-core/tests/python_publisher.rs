//! Cross-language check: the Rust verifier must accept exactly what the Python publisher
//! (`sync/scripts/p0_publish_fixture.py`) writes, and refuse it when the key is wrong.
//!
//! Skipped (with a message) when no Python interpreter with `portal_sync` installed is found;
//! CI installs it explicitly and sets `REQUIRE_PYTHON_PUBLISHER=1` so a skip becomes a failure.

use std::path::{Path, PathBuf};
use std::process::Command;

use explorer_core::signing::parse_public_key;
use explorer_core::snapshot::{Loader, Source};
use semver::Version;

fn repo_root() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR"))
        .ancestors()
        .nth(3)
        .expect("repo root")
        .to_path_buf()
}

fn python() -> Option<PathBuf> {
    if let Ok(path) = std::env::var("PYTHON") {
        return Some(PathBuf::from(path));
    }
    let root = repo_root();
    [
        root.join(".venv/Scripts/python.exe"),
        root.join(".venv/bin/python"),
    ]
    .into_iter()
    .find(|p| p.is_file())
    .or_else(|| {
        Some(PathBuf::from(if cfg!(windows) {
            "python"
        } else {
            "python3"
        }))
    })
}

fn publish(target: &Path, key_dir: &Path, seq: u32) -> Option<String> {
    let python = python()?;
    let script = repo_root().join("sync/scripts/p0_publish_fixture.py");
    let output = Command::new(python)
        .current_dir(repo_root().join("sync"))
        .arg(script)
        .arg(target)
        .args(["--seq", &seq.to_string(), "--key-dir"])
        .arg(key_dir)
        .output()
        .ok()?;
    if !output.status.success() {
        eprintln!("{}", String::from_utf8_lossy(&output.stderr));
        return None;
    }
    let stdout = String::from_utf8_lossy(&output.stdout);
    stdout
        .lines()
        .find_map(|l| {
            l.split("): ")
                .nth(1)
                .filter(|_| l.starts_with("public key"))
        })
        .map(str::to_string)
}

#[test]
fn rust_verifies_what_python_publishes() {
    let tmp = tempfile::tempdir().unwrap();
    let shared = tmp.path().join("shared");
    let keys = tmp.path().join("keys");
    let Some(public) = publish(&shared, &keys, 1) else {
        assert!(
            std::env::var("REQUIRE_PYTHON_PUBLISHER").is_err(),
            "Python publisher unavailable but REQUIRE_PYTHON_PUBLISHER is set"
        );
        eprintln!("SKIPPED: Python publisher not available");
        return;
    };
    let pk = parse_public_key(&public).unwrap();
    let loader = Loader {
        public_key: &pk,
        cache_dir: tmp.path().join("cache"),
        app_version: Version::new(0, 0, 1),
    };
    let loaded = loader.load(&shared).unwrap();
    assert_eq!(loaded.source, Source::Fresh);
    assert_eq!(loaded.seq, 1);
    assert_eq!(loaded.counts.proposals, 5);
    assert_eq!(loaded.counts.projects, 3);

    // a second publish with the same key advances the sequence
    publish(&shared, &keys, 2).unwrap();
    assert_eq!(loader.load(&shared).unwrap().seq, 2);

    // the same files, verified with a different public key, must be refused
    let other_keys = tmp.path().join("other-keys");
    let other_public = publish(&tmp.path().join("other-shared"), &other_keys, 1).unwrap();
    let other = parse_public_key(&other_public).unwrap();
    let wrong = Loader {
        public_key: &other,
        cache_dir: tmp.path().join("cache-wrong"),
        app_version: Version::new(0, 0, 1),
    };
    assert!(wrong.load(&shared).is_err());
}
