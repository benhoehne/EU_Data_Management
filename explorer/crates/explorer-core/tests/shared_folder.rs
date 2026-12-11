//! D10/D16: the real operator path has a non-ASCII character (`Universität`), spaces and about
//! 150 characters before the app's own sub-paths. These tests use a synthetic path of the same
//! shape and a total length above 260 characters (the classic Windows MAX_PATH limit).

use std::fs;
use std::path::PathBuf;

use explorer_core::changeset::{write_to_inbox, Changeset, EntityType, Operation};
use explorer_core::snapshot::{data_root, Loader, Source};
use explorer_core::testkit::{keys, publish};
use semver::Version;

/// `<tmp>\Universität Beispiel Team Library - General\02-External\...\01-Coordination_Portal_Example`
fn operator_shaped_root(base: &std::path::Path) -> PathBuf {
    let mut root = base.to_path_buf();
    for part in [
        "Universität Beispiel Team Library - General",
        "02-External",
        "6-2-Sharing Area",
        "04-Advice",
        "06-Funding",
        "01-Coordination_Portal_Example",
        // padding so that root + app sub-paths exceed 260 characters
        "Zusätzlicher Ordner mit langem Namen zur Prüfung der Pfadlänge Nummer 1",
        "Zusätzlicher Ordner mit langem Namen zur Prüfung der Pfadlänge Nummer 2",
    ] {
        root.push(part);
    }
    fs::create_dir_all(&root).expect("create long root (needs long-path support)");
    root
}

fn loader<'a>(public_key: &'a minisign_verify::PublicKey, cache: PathBuf) -> Loader<'a> {
    Loader {
        public_key,
        cache_dir: cache,
        app_version: Version::new(0, 0, 1),
    }
}

#[test]
fn snapshot_and_changeset_work_on_a_unicode_path_longer_than_260_characters() {
    let tmp = tempfile::tempdir().unwrap();
    let root = operator_shaped_root(tmp.path());
    let k = keys();
    let manifest = publish(&root, &k, 1, 4);

    let deepest_file = data_root(&root).join("snapshots").join(&manifest.snapshot);
    let length = deepest_file.to_string_lossy().chars().count();
    assert!(
        length > 260,
        "synthetic path must exceed MAX_PATH, is {length}"
    );

    let pk = k.public_key();
    let loaded = loader(&pk, tmp.path().join("cache")).load(&root).unwrap();
    assert_eq!(loaded.counts.proposals, 4);
    assert_eq!(loaded.source, Source::Fresh);

    let changeset = Changeset::new(
        "tester",
        "0.0.1",
        loaded.seq,
        vec![Operation::SetValue {
            entity_type: EntityType::Proposal,
            entity_id: "00000000-0000-4000-8000-000000000001".into(),
            field_id: "00000000-0000-4000-8000-000000000002".into(),
            base_value_version: 0,
            value: serde_json::json!("Müller"),
        }],
    );
    let written = write_to_inbox(&root, "tester", &changeset).unwrap();
    assert!(written.is_file());
    assert!(written.to_string_lossy().chars().count() > 260);
}

#[test]
fn app_only_writes_below_inbox() {
    let tmp = tempfile::tempdir().unwrap();
    let root = tmp.path().join("shared");
    fs::create_dir_all(&root).unwrap();
    let k = keys();
    publish(&root, &k, 1, 1);
    let before = tree(&root);

    let pk = k.public_key();
    loader(&pk, tmp.path().join("cache")).load(&root).unwrap();
    assert_eq!(
        tree(&root),
        before,
        "loading must not write into the shared folder"
    );

    let cs = Changeset::new(
        "u",
        "0.0.1",
        1,
        vec![Operation::ArchiveField {
            field_id: "00000000-0000-4000-8000-000000000002".into(),
        }],
    );
    write_to_inbox(&root, "u", &cs).unwrap();
    let after = tree(&root);
    let added: Vec<_> = after.difference(&before).collect();
    assert_eq!(added.len(), 3, "inbox, inbox/u and one file: {added:?}");
    assert!(
        added
            .iter()
            .all(|p| *p == "EU-Data-Explorer/inbox" || p.starts_with("EU-Data-Explorer/inbox/")),
        "{added:?}"
    );
    assert!(before.is_subset(&after), "nothing outside inbox may change");
}

fn tree(root: &std::path::Path) -> std::collections::BTreeSet<String> {
    fn walk(
        dir: &std::path::Path,
        base: &std::path::Path,
        out: &mut std::collections::BTreeSet<String>,
    ) {
        for entry in fs::read_dir(dir).unwrap().flatten() {
            let path = entry.path();
            let rel = path
                .strip_prefix(base)
                .unwrap()
                .to_string_lossy()
                .replace('\\', "/");
            out.insert(rel);
            if path.is_dir() {
                walk(&path, base, out);
            }
        }
    }
    let mut out = std::collections::BTreeSet::new();
    walk(root, root, &mut out);
    out
}
