//! macOS self-update: replace the running `.app` bundle by a verified one.
//!
//! The staged `.app.tar.gz` has already passed signature, SHA-256 and size checks. This module
//! then (1) checks that the running bundle can be replaced, (2) unpacks the archive next to
//! the bundle (same volume, so a rename is atomic), (3) validates the unpacked bundle, (4) swaps
//! by two renames with rollback and (5) cleans up leftovers. Everything except the quarantine
//! removal is platform-independent so the tests run anywhere.

use std::fs;
use std::io::Read;
use std::path::{Component, Path, PathBuf};

use crate::error::{Error, IoContext, Result};

/// Upper bound for the unpacked size; the real bundle is far below.
const MAX_UNPACKED_BYTES: u64 = 2 * 1024 * 1024 * 1024;

fn fail<T>(message: impl Into<String>) -> Result<T> {
    Err(Error::Other(message.into()))
}

/// `…/X.app/Contents/MacOS/bin` → `…/X.app`.
pub fn bundle_from_exe(exe: &Path) -> Result<PathBuf> {
    let bundle = exe
        .parent()
        .and_then(Path::parent)
        .and_then(Path::parent)
        .filter(|b| b.extension().is_some_and(|e| e == "app"));
    match bundle {
        Some(b) if exe.parent().is_some_and(|p| p.ends_with("Contents/MacOS")) => {
            Ok(b.to_path_buf())
        }
        _ => fail("the app is not running from an .app bundle, so it cannot update itself"),
    }
}

fn bundle_stem(bundle: &Path) -> String {
    bundle
        .file_stem()
        .map(|s| s.to_string_lossy().into_owned())
        .unwrap_or_else(|| "app".into())
}

fn is_writable_dir(dir: &Path) -> bool {
    let probe = dir.join(format!(".update-probe-{}", uuid::Uuid::now_v7()));
    match fs::File::create(&probe) {
        Ok(_) => {
            let _ = fs::remove_file(&probe);
            true
        }
        Err(_) => false,
    }
}

/// Refuse (with an actionable message) when the bundle cannot be replaced in place: translocated
/// by Gatekeeper, run from a mounted disk image, or in a folder the user cannot write to.
pub fn check_replaceable(bundle: &Path) -> Result<()> {
    let text = bundle.to_string_lossy();
    let parent = bundle.parent().unwrap_or(Path::new("/"));
    if text.contains("/AppTranslocation/") {
        return fail("Move EU Data Explorer to Applications first (it is running from a temporary Gatekeeper location), then start it from there and update again.");
    }
    if !is_writable_dir(parent) {
        if text.starts_with("/Volumes/") {
            return fail("Move EU Data Explorer to Applications first (it is running from a disk image or external volume), then start it from there and update again.");
        }
        return fail(format!(
            "The folder {} is not writable for your account. Move EU Data Explorer to ~/Applications (or another folder you own) and update again.",
            parent.display()
        ));
    }
    Ok(())
}

/// Lexically resolve `target` relative to `base` (both relative to the archive root) and report
/// whether it stays inside the root. Absolute targets never do.
fn stays_inside(base: &Path, target: &Path) -> bool {
    if target.is_absolute() {
        return false;
    }
    let mut depth: i64 = 0;
    for c in base.components() {
        if matches!(c, Component::Normal(_)) {
            depth += 1;
        }
    }
    for c in target.components() {
        match c {
            Component::Normal(_) => depth += 1,
            Component::CurDir => {}
            Component::ParentDir => {
                depth -= 1;
                if depth < 0 {
                    return false;
                }
            }
            _ => return false,
        }
    }
    true
}

/// Unpack `archive` (`.app.tar.gz`) into a fresh hidden directory inside `parent`, validate it and
/// return `(staging_dir, new_bundle)`. On any error the staging directory is removed.
pub fn extract_and_validate(
    archive: &Path,
    parent: &Path,
    stem: &str,
    bundle_id: &str,
    version: &str,
) -> Result<(PathBuf, PathBuf)> {
    let staging = parent.join(format!(".{stem}.update-{}", uuid::Uuid::now_v7()));
    fs::create_dir(&staging).ctx(|| format!("create {}", staging.display()))?;
    match unpack_checked(archive, &staging).and_then(|app| {
        check_bundle(&app, bundle_id, version)?;
        Ok(app)
    }) {
        Ok(app) => Ok((staging, app)),
        Err(e) => {
            let _ = fs::remove_dir_all(&staging);
            Err(e)
        }
    }
}

fn unpack_checked(archive: &Path, dest: &Path) -> Result<PathBuf> {
    let open = || -> Result<tar::Archive<flate2::read::GzDecoder<fs::File>>> {
        let f = fs::File::open(archive).ctx(|| format!("open {}", archive.display()))?;
        Ok(tar::Archive::new(flate2::read::GzDecoder::new(f)))
    };
    let bad = |e: std::io::Error| Error::Other(format!("the update archive is not valid: {e}"));

    // Pass 1: look at every entry before anything is written.
    let mut top: Option<String> = None;
    let mut total: u64 = 0;
    let mut tar = open()?;
    for entry in tar.entries().map_err(bad)? {
        let entry = entry.map_err(bad)?;
        let path = entry.path().map_err(bad)?.into_owned();
        let mut comps = Vec::new();
        for c in path.components() {
            match c {
                Component::Normal(n) => comps.push(n.to_string_lossy().into_owned()),
                Component::CurDir => {}
                _ => {
                    return fail(format!(
                        "the update archive has an unsafe path: {}",
                        path.display()
                    ))
                }
            }
        }
        let Some(first) = comps.first() else {
            continue;
        };
        match &top {
            None => top = Some(first.clone()),
            Some(t) if t == first => {}
            Some(_) => return fail("the update archive must contain exactly one .app"),
        }
        let kind = entry.header().entry_type();
        if kind.is_symlink() {
            let target = entry.link_name().map_err(bad)?.ok_or_else(|| {
                Error::Other("symlink without target in the update archive".into())
            })?;
            // Relative to the .app directory: a link may not leave the bundle.
            let rel: PathBuf = comps.iter().skip(1).collect();
            if !stays_inside(rel.parent().unwrap_or(Path::new("")), &target) {
                return fail(format!(
                    "the update archive has a link pointing outside the app: {}",
                    path.display()
                ));
            }
        } else if !(kind.is_file() || kind.is_dir()) {
            return fail(format!(
                "the update archive has an unsupported entry type: {}",
                path.display()
            ));
        }
        total = total.saturating_add(entry.size());
        if total > MAX_UNPACKED_BYTES {
            return fail("the update archive is unreasonably large");
        }
    }
    let Some(top) = top else {
        return fail("the update archive is empty");
    };
    if !top.ends_with(".app") || top.starts_with('.') {
        return fail("the update archive must contain exactly one .app");
    }

    // Pass 2: unpack. `unpack_in` additionally refuses to write outside `dest`.
    let mut tar = open()?;
    tar.set_preserve_permissions(true);
    tar.set_unpack_xattrs(false);
    for entry in tar.entries().map_err(bad)? {
        let mut entry = entry.map_err(bad)?;
        if !entry.unpack_in(dest).map_err(bad)? {
            return fail("the update archive tried to write outside its folder");
        }
    }
    Ok(dest.join(top))
}

/// Read a string value of an XML `Info.plist` (`<key>K</key><string>V</string>`).
pub fn plist_string(xml: &str, key: &str) -> Option<String> {
    let marker = format!("<key>{key}</key>");
    let rest = xml[xml.find(&marker)? + marker.len()..].trim_start();
    let rest = rest.strip_prefix("<string>")?;
    Some(rest[..rest.find("</string>")?].trim().to_string())
}

/// The unpacked bundle must be *our* app (bundle id) in exactly the version that was offered.
pub fn check_bundle(app: &Path, bundle_id: &str, version: &str) -> Result<()> {
    let plist = app.join("Contents/Info.plist");
    let mut xml = String::new();
    fs::File::open(&plist)
        .and_then(|mut f| f.read_to_string(&mut xml))
        .map_err(|_| {
            Error::Other("the update bundle has no readable Contents/Info.plist".into())
        })?;
    if plist_string(&xml, "CFBundleIdentifier").as_deref() != Some(bundle_id) {
        return fail("the update bundle belongs to a different app (bundle identifier)");
    }
    if plist_string(&xml, "CFBundleShortVersionString").as_deref() != Some(version) {
        return fail("the update bundle has a different version than the one offered");
    }
    Ok(())
}

/// Remove `com.apple.quarantine` recursively. Best effort: the archive was downloaded by the app
/// itself and normally carries none.
pub fn strip_quarantine(path: &Path) {
    #[cfg(target_os = "macos")]
    {
        let _ = std::process::Command::new("/usr/bin/xattr")
            .args(["-dr", "com.apple.quarantine"])
            .arg(path)
            .output();
    }
    #[cfg(not(target_os = "macos"))]
    let _ = path;
}

/// Swap `current` for `new` with two renames. Returns the path the old bundle now has. If the
/// second rename fails the old bundle is moved back and the error is returned.
pub fn swap_bundles(
    current: &Path,
    new: &Path,
    rename: &dyn Fn(&Path, &Path) -> std::io::Result<()>,
) -> Result<PathBuf> {
    let parent = current.parent().unwrap_or(Path::new("/"));
    let old = parent.join(format!(
        ".{}.old-{}",
        bundle_stem(current),
        uuid::Uuid::now_v7()
    ));
    rename(current, &old).ctx(|| format!("move the old app aside ({})", current.display()))?;
    if let Err(source) = rename(new, current) {
        let restored = rename(&old, current);
        let note = match restored {
            Ok(()) => "the old version was kept".to_string(),
            Err(e) => format!(
                "restoring the old version also failed ({e}); it is at {}",
                old.display()
            ),
        };
        return fail(format!(
            "could not put the new app in place: {source}; {note}"
        ));
    }
    Ok(old)
}

/// Full install: extract, validate, strip quarantine, swap. Returns the moved-aside old bundle.
pub fn install_archive(
    archive: &Path,
    bundle: &Path,
    bundle_id: &str,
    version: &str,
) -> Result<PathBuf> {
    check_replaceable(bundle)?;
    let parent = bundle.parent().unwrap_or(Path::new("/"));
    let (staging, new_app) =
        extract_and_validate(archive, parent, &bundle_stem(bundle), bundle_id, version)?;
    strip_quarantine(&new_app);
    let result = swap_bundles(bundle, &new_app, &|a, b| fs::rename(a, b));
    let _ = fs::remove_dir_all(&staging);
    let old = result?;
    let _ = fs::remove_file(archive);
    Ok(old)
}

/// Delete hidden `.old-*` / `.update-*` siblings of the running bundle left by earlier updates.
/// Best effort; returns how many were removed.
pub fn cleanup_leftovers(bundle: &Path) -> usize {
    let (Some(parent), stem) = (bundle.parent(), bundle_stem(bundle)) else {
        return 0;
    };
    let prefixes = [format!(".{stem}.old-"), format!(".{stem}.update-")];
    let Ok(read) = fs::read_dir(parent) else {
        return 0;
    };
    let mut removed = 0;
    for entry in read.flatten() {
        let name = entry.file_name().to_string_lossy().into_owned();
        if prefixes.iter().any(|p| name.starts_with(p.as_str()))
            && fs::remove_dir_all(entry.path()).is_ok()
        {
            removed += 1;
        }
    }
    removed
}

#[cfg(test)]
mod tests;
