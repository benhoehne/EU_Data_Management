use std::fs;
use std::io::Write;
use std::path::Path;

use super::*;

const ID: &str = "de.example.app";

fn plist(id: &str, version: &str) -> String {
    format!(
        "<?xml version=\"1.0\"?><plist><dict><key>CFBundleIdentifier</key>\n<string>{id}</string>\
         <key>CFBundleShortVersionString</key><string>{version}</string></dict></plist>"
    )
}

enum Item {
    File(String, Vec<u8>, u32),
    Link(String, String),
    Hard(String, String),
}

fn raw_archive(items: &[Item]) -> Vec<u8> {
    let mut b = tar::Builder::new(Vec::new());
    for item in items {
        let mut h = tar::Header::new_gnu();
        match item {
            Item::File(path, data, mode) => {
                h.set_size(data.len() as u64);
                h.set_mode(*mode);
                h.set_entry_type(tar::EntryType::Regular);
                set_path_raw(&mut h, path);
                h.set_cksum();
                b.append(&h, &data[..]).unwrap();
            }
            Item::Link(path, target) | Item::Hard(path, target) => {
                h.set_size(0);
                h.set_mode(0o755);
                h.set_entry_type(if matches!(item, Item::Link(..)) {
                    tar::EntryType::Symlink
                } else {
                    tar::EntryType::Link
                });
                set_path_raw(&mut h, path);
                h.set_link_name(target).unwrap();
                h.set_cksum();
                b.append(&h, std::io::empty()).unwrap();
            }
        }
    }
    let tar_bytes = b.into_inner().unwrap();
    let mut gz = flate2::write::GzEncoder::new(Vec::new(), flate2::Compression::fast());
    gz.write_all(&tar_bytes).unwrap();
    gz.finish().unwrap()
}

/// Write the name field directly: `set_path` would refuse `..` and absolute paths.
fn set_path_raw(h: &mut tar::Header, path: &str) {
    let name = &mut h.as_old_mut().name;
    name.fill(0);
    name[..path.len()].copy_from_slice(path.as_bytes());
}

fn good_items(app: &str, id: &str, version: &str) -> Vec<Item> {
    vec![
        Item::File(
            format!("{app}/Contents/Info.plist"),
            plist(id, version).into_bytes(),
            0o644,
        ),
        Item::File(
            format!("{app}/Contents/MacOS/bin"),
            b"#!/bin/sh\n".to_vec(),
            0o755,
        ),
        Item::Link(format!("{app}/Contents/Current"), "MacOS".into()),
    ]
}

fn write_archive(dir: &Path, items: &[Item]) -> std::path::PathBuf {
    let p = dir.join("update.app.tar.gz");
    fs::write(&p, raw_archive(items)).unwrap();
    p
}

fn make_bundle(parent: &Path, marker: &str) -> std::path::PathBuf {
    let app = parent.join("Explorer.app");
    fs::create_dir_all(app.join("Contents")).unwrap();
    fs::write(app.join("Contents/marker"), marker).unwrap();
    app
}

fn extract(dir: &Path, items: &[Item], version: &str) -> Result<(PathBuf, PathBuf)> {
    let archive = write_archive(dir, items);
    let parent = dir.join("apps");
    fs::create_dir_all(&parent).unwrap();
    extract_and_validate(&archive, &parent, "Explorer", ID, version)
}

fn err(r: Result<impl std::fmt::Debug>) -> String {
    r.unwrap_err().to_string()
}

#[test]
fn good_archive_is_extracted_and_validated() {
    let tmp = tempfile::tempdir().unwrap();
    let items = good_items("EU Data Explorer.app", ID, "1.2.3");
    let (staging, app) = extract(tmp.path(), &items, "1.2.3").unwrap();
    assert!(app.join("Contents/Info.plist").is_file());
    assert!(staging
        .file_name()
        .unwrap()
        .to_string_lossy()
        .starts_with(".Explorer.update-"));
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        let mode = fs::metadata(app.join("Contents/MacOS/bin"))
            .unwrap()
            .permissions()
            .mode();
        assert_eq!(mode & 0o111, 0o111, "executable bit kept");
        assert!(fs::symlink_metadata(app.join("Contents/Current"))
            .unwrap()
            .is_symlink());
    }
}

#[test]
fn wrong_bundle_id_or_version_is_rejected_and_staging_removed() {
    let tmp = tempfile::tempdir().unwrap();
    let e = err(extract(
        tmp.path(),
        &good_items("A.app", "de.other", "1.2.3"),
        "1.2.3",
    ));
    assert!(e.contains("different app"), "{e}");
    let e = err(extract(
        tmp.path(),
        &good_items("A.app", ID, "1.2.2"),
        "1.2.3",
    ));
    assert!(e.contains("different version"), "{e}");
    let left: Vec<_> = fs::read_dir(tmp.path().join("apps")).unwrap().collect();
    assert!(left.is_empty(), "staging dirs are cleaned up");
}

#[test]
fn two_apps_or_no_app_are_rejected() {
    let tmp = tempfile::tempdir().unwrap();
    let mut items = good_items("A.app", ID, "1.0.0");
    items.extend(good_items("B.app", ID, "1.0.0"));
    assert!(err(extract(tmp.path(), &items, "1.0.0")).contains("exactly one"));
    let items = vec![Item::File("readme.txt".into(), b"x".to_vec(), 0o644)];
    assert!(err(extract(tmp.path(), &items, "1.0.0")).contains("exactly one"));
}

#[test]
fn traversal_and_absolute_paths_are_rejected() {
    let tmp = tempfile::tempdir().unwrap();
    let items = vec![Item::File("../evil".into(), b"x".to_vec(), 0o644)];
    assert!(err(extract(tmp.path(), &items, "1.0.0")).contains("unsafe path"));
    let items = vec![Item::File("/tmp/evil".into(), b"x".to_vec(), 0o644)];
    assert!(err(extract(tmp.path(), &items, "1.0.0")).contains("unsafe path"));
    assert!(!tmp.path().join("evil").exists());
}

#[test]
fn links_pointing_outside_are_rejected() {
    let tmp = tempfile::tempdir().unwrap();
    for target in ["/etc", "../../..", "Contents/../../../x"] {
        let mut items = good_items("A.app", ID, "1.0.0");
        items.push(Item::Link("A.app/Contents/Out".into(), target.into()));
        let e = err(extract(tmp.path(), &items, "1.0.0"));
        assert!(e.contains("pointing outside"), "{target}: {e}");
    }
    let mut items = good_items("A.app", ID, "1.0.0");
    items.push(Item::Hard(
        "A.app/Contents/H".into(),
        "A.app/Contents/Info.plist".into(),
    ));
    assert!(err(extract(tmp.path(), &items, "1.0.0")).contains("unsupported entry"));
}

#[test]
fn garbage_archive_is_rejected() {
    let tmp = tempfile::tempdir().unwrap();
    let archive = tmp.path().join("x.tar.gz");
    fs::write(&archive, b"not an archive").unwrap();
    let e = err(extract_and_validate(
        &archive,
        tmp.path(),
        "Explorer",
        ID,
        "1.0.0",
    ));
    assert!(e.contains("not valid"), "{e}");
}

#[test]
fn bundle_is_found_from_exe_path() {
    let exe = Path::new("/Users/x/Applications/EU Data Explorer.app/Contents/MacOS/bin");
    assert_eq!(
        bundle_from_exe(exe).unwrap(),
        Path::new("/Users/x/Applications/EU Data Explorer.app")
    );
    assert!(bundle_from_exe(Path::new("/target/debug/bin")).is_err());
}

#[test]
fn swap_replaces_the_bundle() {
    let tmp = tempfile::tempdir().unwrap();
    let current = make_bundle(tmp.path(), "old");
    let items = good_items("Explorer.app", ID, "2.0.0");
    let (_, new_app) = extract(tmp.path(), &items, "2.0.0").unwrap();
    let old = swap_bundles(&current, &new_app, &|a, b| fs::rename(a, b)).unwrap();
    assert!(current.join("Contents/Info.plist").is_file());
    assert_eq!(
        fs::read_to_string(old.join("Contents/marker")).unwrap(),
        "old"
    );
    assert!(old
        .file_name()
        .unwrap()
        .to_string_lossy()
        .starts_with(".Explorer.old-"));
}

#[test]
fn failed_swap_rolls_back() {
    let tmp = tempfile::tempdir().unwrap();
    let current = make_bundle(tmp.path(), "old");
    let items = good_items("Explorer.app", ID, "2.0.0");
    let (_, new_app) = extract(tmp.path(), &items, "2.0.0").unwrap();
    let calls = std::cell::Cell::new(0);
    let e = err(swap_bundles(&current, &new_app, &|a, b| {
        calls.set(calls.get() + 1);
        if calls.get() == 2 {
            Err(std::io::Error::other("injected"))
        } else {
            fs::rename(a, b)
        }
    }));
    assert!(e.contains("old version was kept"), "{e}");
    assert_eq!(
        fs::read_to_string(current.join("Contents/marker")).unwrap(),
        "old"
    );
    assert_eq!(calls.get(), 3);
}

#[test]
fn install_archive_end_to_end_and_cleanup() {
    let tmp = tempfile::tempdir().unwrap();
    let apps = tmp.path().join("apps");
    fs::create_dir_all(&apps).unwrap();
    let current = make_bundle(&apps, "old");
    let archive = write_archive(tmp.path(), &good_items("Explorer.app", ID, "2.0.0"));
    let old = install_archive(&archive, &current, ID, "2.0.0").unwrap();
    assert!(old.exists() && !archive.exists());
    assert!(check_bundle(&current, ID, "2.0.0").is_ok());
    fs::create_dir(apps.join(".Explorer.update-abc")).unwrap();
    fs::create_dir(apps.join("Other.app")).unwrap();
    assert_eq!(cleanup_leftovers(&current), 2);
    assert!(current.exists() && apps.join("Other.app").exists() && !old.exists());
}

#[test]
fn install_with_bad_archive_keeps_the_old_app() {
    let tmp = tempfile::tempdir().unwrap();
    let apps = tmp.path().join("apps");
    fs::create_dir_all(&apps).unwrap();
    let current = make_bundle(&apps, "old");
    let archive = write_archive(tmp.path(), &good_items("Explorer.app", "de.other", "2.0.0"));
    assert!(install_archive(&archive, &current, ID, "2.0.0").is_err());
    assert_eq!(
        fs::read_to_string(current.join("Contents/marker")).unwrap(),
        "old"
    );
    assert_eq!(fs::read_dir(&apps).unwrap().count(), 1);
}

#[test]
fn translocated_bundle_is_refused() {
    let e = err(check_replaceable(Path::new(
        "/private/var/folders/ab/T/AppTranslocation/1234-ABCD/d/Explorer.app",
    )));
    assert!(
        e.contains("Move EU Data Explorer to Applications first"),
        "{e}"
    );
}

#[cfg(unix)]
#[test]
fn unwritable_parent_is_refused() {
    use std::os::unix::fs::PermissionsExt;
    let tmp = tempfile::tempdir().unwrap();
    let ro = tmp.path().join("ro");
    fs::create_dir(&ro).unwrap();
    let app = make_bundle(&ro, "x");
    assert!(check_replaceable(&app).is_ok());
    fs::set_permissions(&ro, fs::Permissions::from_mode(0o555)).unwrap();
    if fs::File::create(ro.join("p")).is_ok() {
        // running as root: permissions do not apply
        return;
    }
    let e = err(check_replaceable(&app));
    assert!(e.contains("not writable"), "{e}");
    fs::set_permissions(&ro, fs::Permissions::from_mode(0o755)).unwrap();
}

#[test]
fn plist_values_are_read() {
    let xml = plist("a.b", "9.9.9");
    assert_eq!(plist_string(&xml, "CFBundleIdentifier").unwrap(), "a.b");
    assert_eq!(plist_string(&xml, "Missing"), None);
}
