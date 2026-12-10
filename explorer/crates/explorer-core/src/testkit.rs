//! Helpers for tests (unit tests and integration tests; enabled by the `testkit` feature).
//!
//! `TestKeys` signs with the reference `minisign` crate, so every test checks the app's
//! verifier (`minisign-verify`) against an independent signer. `publish` imitates the
//! operator tool: snapshot first, signed manifest LAST.

use std::fs;
use std::io::Cursor;
use std::path::Path;

use minisign::{KeyAlgorithm, KeyPair, SecretKey};
use rusqlite::Connection;

use crate::fsutil::sha256_bytes;
use crate::manifest::{Counts, Manifest, SUPPORTED_FORMAT_VERSION};
use crate::signing::{parse_public_key, signature_path};
use crate::snapshot::data_root;

pub struct TestKeys {
    pub public_base64: String,
    secret: SecretKey,
}

pub fn keys() -> TestKeys {
    // Ed25519 like `minisign -G` / `tauri signer generate`; the crate default is SLH-DSA.
    let pair =
        KeyPair::generate_unencrypted_keypair(KeyAlgorithm::Ed25519).expect("generate test key");
    TestKeys {
        public_base64: pair.pk.to_base64(),
        secret: pair.sk,
    }
}

impl TestKeys {
    /// Detached minisign signature file content (pre-hashed, like `minisign -S`).
    pub fn sign(&self, data: &[u8]) -> String {
        minisign::sign(
            None,
            &self.secret,
            Cursor::new(data),
            Some("trusted comment: test"),
            Some("untrusted comment: test"),
        )
        .expect("sign")
        .into_string()
    }

    pub fn public_key(&self) -> minisign_verify::PublicKey {
        parse_public_key(&self.public_base64).expect("parse public key")
    }
}

pub fn sample(seq: u64, snapshot: &str, sha256: &str, size: u64) -> Manifest {
    Manifest {
        format_version: SUPPORTED_FORMAT_VERSION,
        seq,
        snapshot: snapshot.to_string(),
        sha256: sha256.to_string(),
        size,
        schema_version: 1,
        min_app_version: "0.0.1".into(),
        published_at: "2026-12-10T10:00:00Z".into(),
        previous_seq: seq.checked_sub(1).filter(|s| *s > 0),
        counts: Counts {
            records: 3,
            field_values: 0,
        },
    }
}

/// Create a tiny snapshot database at `path` and return its bytes.
///
/// SQLite itself cannot open paths longer than MAX_PATH (260) on Windows, while `std::fs` can
/// (it adds the `\\?\` prefix). The database is therefore built at a short temporary path and
/// copied with `std::fs`, exactly like the operator tool publishes into the shared folder.
pub fn make_db(path: &Path, proposals: u32, projects: u32, user_version: u32) -> Vec<u8> {
    let scratch =
        std::env::temp_dir().join(format!("explorer-core-{}.sqlite3", uuid::Uuid::now_v7()));
    build_db(&scratch, proposals, projects, user_version);
    fs::copy(&scratch, path).expect("copy db to target (long path?)");
    let bytes = fs::read(path).expect("read db");
    let _ = fs::remove_file(&scratch);
    bytes
}

fn build_db(path: &Path, proposals: u32, projects: u32, user_version: u32) {
    {
        let c = Connection::open(path).expect("create db");
        c.execute_batch(
            "CREATE TABLE proposals(id TEXT PRIMARY KEY, title TEXT);
             CREATE TABLE projects(id TEXT PRIMARY KEY, title TEXT);",
        )
        .expect("schema");
        for i in 0..proposals {
            c.execute("INSERT INTO proposals VALUES (?1, 'p')", [format!("p{i}")])
                .expect("insert");
        }
        for i in 0..projects {
            c.execute("INSERT INTO projects VALUES (?1, 'p')", [format!("j{i}")])
                .expect("insert");
        }
        c.pragma_update(None, "user_version", user_version)
            .expect("user_version");
    }
}

pub fn write_manifest(root: &Path, keys: &TestKeys, manifest: &Manifest) {
    let path = data_root(root).join("manifest.json");
    let json = serde_json::to_vec(manifest).expect("serialize manifest");
    fs::write(&path, &json).expect("write manifest");
    fs::write(signature_path(&path), keys.sign(&json)).expect("write signature");
}

/// Publish snapshot `seq` (with `proposals` proposals and 2 projects) below `root`.
pub fn publish(root: &Path, keys: &TestKeys, seq: u64, proposals: u32) -> Manifest {
    let dir = data_root(root);
    fs::create_dir_all(dir.join("snapshots")).expect("create snapshots dir");
    let name = format!("explorer-{seq}.sqlite3");
    let bytes = make_db(&dir.join("snapshots").join(&name), proposals, 2, 1);
    let manifest = sample(seq, &name, &sha256_bytes(&bytes), bytes.len() as u64);
    write_manifest(root, keys, &manifest);
    manifest
}
