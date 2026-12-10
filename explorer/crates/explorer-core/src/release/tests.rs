use std::collections::BTreeMap;
use std::fs;
use std::path::Path;

use semver::Version;

use super::*;
use crate::fsutil::sha256_bytes;
use crate::signing::signature_path;
use crate::testkit::{keys, TestKeys};

fn write_latest(root: &Path, k: &TestKeys, version: &str, file: &str, data: &[u8]) {
    let dir = releases_dir(root);
    fs::create_dir_all(&dir).unwrap();
    fs::write(dir.join(file), data).unwrap();
    let mut platforms = BTreeMap::new();
    platforms.insert(
        PLATFORM_WINDOWS.to_string(),
        PlatformRelease {
            file: file.to_string(),
            sha256: sha256_bytes(data),
            size: data.len() as u64,
        },
    );
    let latest = LatestRelease {
        format_version: 1,
        version: version.to_string(),
        notes: "n".into(),
        pub_date: "2026-12-10T10:00:00Z".into(),
        platforms,
    };
    let json = serde_json::to_vec(&latest).unwrap();
    let path = dir.join("latest.json");
    fs::write(&path, &json).unwrap();
    fs::write(signature_path(&path), k.sign(&json)).unwrap();
}

fn offer_for(root: &Path, k: &TestKeys, current: Version) -> Result<Option<UpdateOffer>> {
    check_for_update(&k.public_key(), root, PLATFORM_WINDOWS, &current)
}

#[test]
fn newer_signed_release_is_offered_and_staged() {
    let tmp = tempfile::tempdir().unwrap();
    let k = keys();
    write_latest(
        tmp.path(),
        &k,
        "0.0.2",
        "setup-0.0.2.exe",
        b"installer-bytes",
    );
    let offer = offer_for(tmp.path(), &k, Version::new(0, 0, 1))
        .unwrap()
        .expect("offer");
    assert_eq!(offer.version, "0.0.2");
    let staged = stage_installer(tmp.path(), &offer, &tmp.path().join("stage")).unwrap();
    assert_eq!(fs::read(staged).unwrap(), b"installer-bytes");
}

#[test]
fn same_or_older_version_is_no_update() {
    let tmp = tempfile::tempdir().unwrap();
    let k = keys();
    write_latest(tmp.path(), &k, "0.0.2", "setup.exe", b"x");
    for current in [Version::new(0, 0, 2), Version::new(1, 0, 0)] {
        assert!(offer_for(tmp.path(), &k, current).unwrap().is_none());
    }
    let other_platform = check_for_update(
        &k.public_key(),
        tmp.path(),
        PLATFORM_MACOS,
        &Version::new(0, 0, 1),
    );
    assert!(other_platform.unwrap().is_none());
}

#[test]
fn forged_release_list_is_refused() {
    let tmp = tempfile::tempdir().unwrap();
    let attacker = keys();
    write_latest(tmp.path(), &attacker, "9.9.9", "evil.exe", b"evil");
    let real = keys();
    let err = offer_for(tmp.path(), &real, Version::new(0, 0, 1)).unwrap_err();
    assert!(matches!(err, Error::Signature { .. }), "{err}");
}

#[test]
fn swapped_installer_is_refused_and_deleted() {
    let tmp = tempfile::tempdir().unwrap();
    let k = keys();
    write_latest(tmp.path(), &k, "0.0.2", "setup.exe", b"genuine");
    let offer = offer_for(tmp.path(), &k, Version::new(0, 0, 1))
        .unwrap()
        .unwrap();
    // somebody replaces the installer in the shared folder (same size, other content)
    fs::write(releases_dir(tmp.path()).join("setup.exe"), b"GENUINE").unwrap();
    let stage = tmp.path().join("stage");
    let err = stage_installer(tmp.path(), &offer, &stage).unwrap_err();
    assert!(matches!(err, Error::ChecksumMismatch { .. }), "{err}");
    assert!(!stage.join("setup.exe").exists());
}

#[test]
fn installer_names_with_paths_are_refused() {
    let tmp = tempfile::tempdir().unwrap();
    let offer = UpdateOffer {
        version: "0.0.2".into(),
        notes: String::new(),
        pub_date: String::new(),
        file: "..\\..\\evil.exe".into(),
        sha256: "0".repeat(64),
        size: 1,
        source: String::new(),
    };
    let result = stage_installer(tmp.path(), &offer, &tmp.path().join("s"));
    assert!(matches!(result, Err(Error::UnsafeName(_))));
}

#[test]
fn no_release_folder_means_no_update() {
    let tmp = tempfile::tempdir().unwrap();
    let k = keys();
    assert!(offer_for(tmp.path(), &k, Version::new(0, 0, 1))
        .unwrap()
        .is_none());
}

#[test]
fn nsis_arguments_are_silent_update_and_restart() {
    assert_eq!(nsis_update_args(), vec!["/S", "/UPDATE", "/R"]);
}
