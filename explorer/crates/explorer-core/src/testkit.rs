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

// ------------------------------------------------------------------------ editing test data

/// Ids of the miniature editing snapshot (`mini_snapshot`). UUID-shaped constants.
pub mod ids {
    pub const P1: &str = "00000000-0000-4000-8000-0000000000a1";
    pub const P2: &str = "00000000-0000-4000-8000-0000000000a2";
    /// merged into `P2` (hidden)
    pub const P3: &str = "00000000-0000-4000-8000-0000000000a3";
    pub const P4: &str = "00000000-0000-4000-8000-0000000000a4";
    pub const J1: &str = "00000000-0000-4000-8000-0000000000b1";
    pub const F_PI: &str = "00000000-0000-4000-8000-0000000000f1";
    pub const F_NOTES: &str = "00000000-0000-4000-8000-0000000000f2";
    pub const F_PRIO: &str = "00000000-0000-4000-8000-0000000000f3";
    pub const F_AMOUNT: &str = "00000000-0000-4000-8000-0000000000f4";
    pub const F_OLD: &str = "00000000-0000-4000-8000-0000000000f5";
    pub const F_PORTAL: &str = "00000000-0000-4000-8000-0000000000f6";
    pub const F_PI_PROJECT: &str = "00000000-0000-4000-8000-0000000000f7";
    /// open `same_proposal` candidate P1 / P4
    pub const C_SAME: &str = "00000000-0000-4000-8000-0000000000c1";
    /// open `resubmission` candidate P1 / P2
    pub const C_RESUB: &str = "00000000-0000-4000-8000-0000000000c2";
    /// accepted candidate
    pub const C_DONE: &str = "00000000-0000-4000-8000-0000000000c3";
    /// open `proposal_project` candidate P4 / J1
    pub const C_PROJ: &str = "00000000-0000-4000-8000-0000000000c4";
    pub const M_ACTIVE: &str = "00000000-0000-4000-8000-0000000000d1";
    pub const M_UNDONE: &str = "00000000-0000-4000-8000-0000000000d2";
    pub const ORG: &str = "SYNTH_ORG";
}

/// Build a small contract-shaped snapshot (only the tables and columns the editing layer
/// reads) at `path` and return the writable connection, so a test can change it to simulate a
/// newer snapshot. Synthetic data only.
pub fn mini_snapshot(path: &Path) -> Connection {
    use ids::*;
    let _ = fs::remove_file(path);
    let c = Connection::open(path).expect("create db");
    c.execute_batch(
        "CREATE TABLE proposals(id TEXT PRIMARY KEY, organisation_key TEXT, source_number TEXT,
            acronym TEXT, title TEXT, status_code TEXT, call_identifier TEXT, merged_into TEXT,
            source_hash TEXT);
         CREATE TABLE projects(id TEXT PRIMARY KEY, organisation_key TEXT, source_number TEXT,
            acronym TEXT, title TEXT, status_code TEXT, call_identifier TEXT, merged_into TEXT,
            source_hash TEXT);
         CREATE TABLE field_definitions(id TEXT PRIMARY KEY, entity_type TEXT, key TEXT,
            label TEXT, type TEXT, is_match_key INTEGER, choices_json TEXT, owner TEXT,
            created_by TEXT, created_at TEXT, archived_at TEXT);
         CREATE TABLE entity_field_values(entity_type TEXT, entity_id TEXT, field_id TEXT,
            value TEXT, value_version INTEGER, updated_by TEXT, updated_at TEXT,
            PRIMARY KEY(entity_type, entity_id, field_id));
         CREATE TABLE match_candidates(id TEXT PRIMARY KEY, kind TEXT, left_id TEXT,
            right_id TEXT, score REAL, evidence_json TEXT, status TEXT, created_at TEXT,
            decided_by TEXT, decided_at TEXT, decision_changeset_id TEXT);
         CREATE TABLE merge_log(id TEXT PRIMARY KEY, entity_type TEXT, survivor_id TEXT,
            merged_id TEXT, candidate_id TEXT, merged_by TEXT, merged_at TEXT, undone_at TEXT,
            undone_by TEXT, detail_json TEXT);
         CREATE TABLE applied_changesets(changeset_id TEXT PRIMARY KEY, status TEXT, reason TEXT,
            applied_at TEXT, author TEXT, results_json TEXT, app_version TEXT,
            base_snapshot_seq INTEGER);",
    )
    .expect("schema");
    let proposals = [
        (P1, "SYN-1", "ALPHA", "Alpha study", None),
        (P2, "SYN-2", "BETA", "Beta draft", None),
        (P3, "SYN-3", "BETA2", "Beta draft renamed", Some(P2)),
        (P4, "SYN-4", "GAMMA", "Gamma network", None),
    ];
    for (id, number, acronym, title, merged) in proposals {
        c.execute(
            "INSERT INTO proposals VALUES (?1, ?2, ?3, ?4, ?5, 'Submitted', 'CALL-1', ?6, 'h')",
            rusqlite::params![id, ORG, number, acronym, title, merged],
        )
        .expect("proposal");
    }
    c.execute(
        "INSERT INTO projects VALUES (?1, ?2, 'SYN-9', 'DELTA', 'Delta project', 'Ongoing', \
         'CALL-1', NULL, 'h')",
        rusqlite::params![J1, ORG],
    )
    .expect("project");
    let fields = [
        (
            F_PI, "proposal", "pi", "PI", "text", 1, None, "user", "system", None,
        ),
        (
            F_NOTES, "proposal", "notes", "Notes", "text", 0, None, "user", "alice", None,
        ),
        (
            F_PRIO,
            "proposal",
            "priority",
            "Priority",
            "choice",
            0,
            Some(r#"["low","medium","high"]"#),
            "user",
            "alice",
            None,
        ),
        (
            F_AMOUNT, "proposal", "amount", "Amount", "number", 0, None, "user", "alice", None,
        ),
        (
            F_OLD,
            "proposal",
            "legacy",
            "Legacy",
            "text",
            0,
            None,
            "user",
            "alice",
            Some("2026-03-15T08:00:00Z"),
        ),
        (
            F_PORTAL,
            "proposal",
            "portalish",
            "Portalish",
            "text",
            0,
            None,
            "portal",
            "system",
            None,
        ),
        (
            F_PI_PROJECT,
            "project",
            "pi",
            "PI",
            "text",
            1,
            None,
            "user",
            "system",
            None,
        ),
    ];
    for (id, etype, key, label, ftype, mk, choices, owner, by, archived) in fields {
        c.execute(
            "INSERT INTO field_definitions VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, \
             '2026-03-01T08:00:00Z', ?10)",
            rusqlite::params![id, etype, key, label, ftype, mk, choices, owner, by, archived],
        )
        .expect("field");
    }
    let values = [
        ("proposal", P1, F_PI, "Mustermann, Erika", 2, "bob"),
        ("proposal", P2, F_PI, "Prof. Dr. Max Beispiel", 1, "alice"),
        ("proposal", P3, F_PI, "Beispiel, Max", 1, "alice"),
        ("proposal", P1, F_NOTES, "kick-off done", 1, "alice"),
        ("proposal", P1, F_AMOUNT, "9", 1, "alice"),
    ];
    for (etype, id, field, value, version, by) in values {
        c.execute(
            "INSERT INTO entity_field_values VALUES (?1, ?2, ?3, ?4, ?5, ?6, '2026-03-08T08:00:00Z')",
            rusqlite::params![etype, id, field, value, version, by],
        )
        .expect("value");
    }
    let candidates = [
        (
            C_SAME,
            "same_proposal",
            P1,
            P4,
            0.8,
            "open",
            None,
            r#"{"call_equal":true,"title_similarity":0.91}"#,
        ),
        (
            C_RESUB,
            "resubmission",
            P1,
            P2,
            0.6,
            "open",
            None,
            r#"{"pi_equal":true}"#,
        ),
        (
            C_DONE,
            "duplicate",
            P2,
            P3,
            0.9,
            "accepted",
            Some("alice"),
            r#"{"pi_equal":true}"#,
        ),
        (
            C_PROJ,
            "proposal_project",
            P4,
            J1,
            0.7,
            "open",
            None,
            r#"{"number_equal":false}"#,
        ),
    ];
    for (id, kind, left, right, score, status, by, evidence) in candidates {
        c.execute(
            "INSERT INTO match_candidates VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, \
             '2026-03-01T08:00:00Z', ?8, NULL, NULL)",
            rusqlite::params![id, kind, left, right, score, evidence, status, by],
        )
        .expect("candidate");
    }
    c.execute(
        "INSERT INTO merge_log VALUES (?1, 'proposal', ?2, ?3, ?4, 'alice', \
         '2026-03-15T08:00:00Z', NULL, NULL, NULL)",
        rusqlite::params![M_ACTIVE, P2, P3, C_DONE],
    )
    .expect("merge");
    c.execute(
        "INSERT INTO merge_log VALUES (?1, 'proposal', ?2, ?3, NULL, 'bob', \
         '2026-03-01T08:00:00Z', '2026-03-02T08:00:00Z', 'alice', NULL)",
        rusqlite::params![M_UNDONE, P1, P4],
    )
    .expect("merge");
    c
}
