//! Builds the deterministic contract fixture (`contracts/fixtures/build_fixture_db.py`) with
//! the Python tooling, for the parity tests. A missing interpreter skips the test unless
//! `REQUIRE_PYTHON_PUBLISHER` is set (CI sets it), like the other Python cross-checks.

#![allow(dead_code)]

use std::path::{Path, PathBuf};
use std::process::Command;

pub const ORG: &str = "SYNTH_ORG";
pub const TZ: &str = "Europe/Brussels";

pub fn repo_root() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR"))
        .ancestors()
        .nth(3)
        .expect("repo root")
        .to_path_buf()
}

pub fn python() -> PathBuf {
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

/// Build the fixture into `dir` and return its path, or `None` (after the skip policy) when the
/// Python side is not available.
pub fn build(dir: &Path) -> Option<PathBuf> {
    let root = repo_root();
    let target = dir.join("fixture.sqlite3");
    let output = Command::new(python())
        // `portal_sync` must come from THIS checkout, not from an editable install elsewhere.
        .env("PYTHONPATH", root.join("sync/src"))
        .arg(root.join("contracts/fixtures/build_fixture_db.py"))
        .arg(&target)
        .arg("--force")
        .output();
    match output {
        Ok(out) if out.status.success() => Some(target),
        other => {
            assert!(
                std::env::var("REQUIRE_PYTHON_PUBLISHER").is_err(),
                "fixture build failed but REQUIRE_PYTHON_PUBLISHER is set: {other:?}"
            );
            eprintln!("SKIPPED: fixture could not be built: {other:?}");
            None
        }
    }
}
