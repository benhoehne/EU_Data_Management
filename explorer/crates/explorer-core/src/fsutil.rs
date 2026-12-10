//! Small file helpers: checksums, atomic writes, safe names.
//!
//! Shared-folder paths are Unicode, contain spaces and can exceed 260 characters (D16). The
//! Rust standard library adds the `\\?\` prefix on Windows by itself, so no extra handling
//! is needed here; `tests/shared_folder.rs` proves it with a synthetic path > 260 characters.

use std::fs::{self, File};
use std::io::{Read, Write};
use std::path::{Path, PathBuf};

use sha2::{Digest, Sha256};

use crate::error::{Error, IoContext, Result};

const CHUNK: usize = 64 * 1024;

/// Lower-case hex SHA-256 and size of a file.
pub fn sha256_file(path: &Path) -> Result<(String, u64)> {
    let mut file = File::open(path).ctx(|| format!("open {}", path.display()))?;
    let mut hasher = Sha256::new();
    let mut buffer = vec![0u8; CHUNK];
    let mut size = 0u64;
    loop {
        let read = file
            .read(&mut buffer)
            .ctx(|| format!("read {}", path.display()))?;
        if read == 0 {
            break;
        }
        hasher.update(&buffer[..read]);
        size += read as u64;
    }
    Ok((hex(&hasher.finalize()), size))
}

/// Copy `src` to `dst` (overwriting) while hashing; the data is flushed to disk.
/// Returns the SHA-256 and size of what was written.
pub fn copy_hashed(src: &Path, dst: &Path) -> Result<(String, u64)> {
    let mut input = File::open(src).ctx(|| format!("open {}", src.display()))?;
    let mut output = File::create(dst).ctx(|| format!("create {}", dst.display()))?;
    let mut hasher = Sha256::new();
    let mut buffer = vec![0u8; CHUNK];
    let mut size = 0u64;
    loop {
        let read = input
            .read(&mut buffer)
            .ctx(|| format!("read {}", src.display()))?;
        if read == 0 {
            break;
        }
        hasher.update(&buffer[..read]);
        output
            .write_all(&buffer[..read])
            .ctx(|| format!("write {}", dst.display()))?;
        size += read as u64;
    }
    output
        .sync_all()
        .ctx(|| format!("flush {}", dst.display()))?;
    Ok((hex(&hasher.finalize()), size))
}

pub fn sha256_bytes(bytes: &[u8]) -> String {
    hex(&Sha256::digest(bytes))
}

pub(crate) fn hex(bytes: &[u8]) -> String {
    use std::fmt::Write as _;
    bytes
        .iter()
        .fold(String::with_capacity(bytes.len() * 2), |mut out, b| {
            let _ = write!(out, "{b:02x}");
            out
        })
}

/// Write a file atomically: temp file in the same directory, flush, rename.
/// Readers (and OneDrive) see either no file or the complete file under its final name.
pub fn atomic_write(path: &Path, bytes: &[u8]) -> Result<()> {
    let parent = path
        .parent()
        .ok_or_else(|| Error::Other(format!("no parent directory for {}", path.display())))?;
    fs::create_dir_all(parent).ctx(|| format!("create {}", parent.display()))?;
    let name = path
        .file_name()
        .ok_or_else(|| Error::Other(format!("no file name in {}", path.display())))?
        .to_string_lossy();
    let temp: PathBuf = parent.join(format!(".{name}.tmp"));
    {
        let mut file = File::create(&temp).ctx(|| format!("create {}", temp.display()))?;
        file.write_all(bytes)
            .ctx(|| format!("write {}", temp.display()))?;
        file.sync_all()
            .ctx(|| format!("flush {}", temp.display()))?;
    }
    fs::rename(&temp, path).ctx(|| format!("rename {} -> {}", temp.display(), path.display()))
}

/// Names written by tools into the shared folder stay short ASCII (D16).
pub fn is_safe_file_name(name: &str) -> bool {
    !name.is_empty()
        && name.len() <= 100
        && !name.starts_with('.')
        && name
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'.' | b'_' | b'-'))
}

pub fn require_safe_file_name(name: &str) -> Result<()> {
    if is_safe_file_name(name) {
        Ok(())
    } else {
        Err(Error::UnsafeName(name.to_string()))
    }
}

/// Reduce a user name to a short ASCII folder name for `inbox/<user>/`.
pub fn sanitize_user(name: &str) -> String {
    let cleaned: String = name
        .chars()
        .map(|c| {
            if c.is_ascii_alphanumeric() || c == '-' || c == '_' {
                c
            } else {
                '_'
            }
        })
        .take(40)
        .collect();
    let trimmed = cleaned.trim_matches('_');
    if trimmed.is_empty() {
        "user".to_string()
    } else {
        trimmed.to_string()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn safe_names() {
        assert!(is_safe_file_name("explorer-12.sqlite3"));
        assert!(!is_safe_file_name("../evil.sqlite3"));
        assert!(!is_safe_file_name("a/b"));
        assert!(!is_safe_file_name("a\\b"));
        assert!(!is_safe_file_name(".hidden"));
        assert!(!is_safe_file_name(""));
        assert!(!is_safe_file_name("Universität.db"));
    }

    #[test]
    fn user_names_become_short_ascii() {
        assert_eq!(sanitize_user("Jürgen Müller"), "J_rgen_M_ller");
        assert_eq!(sanitize_user("  "), "user");
        assert_eq!(sanitize_user("ab"), "ab");
        assert_eq!(sanitize_user(&"x".repeat(100)).len(), 40);
    }

    #[test]
    fn sha256_of_known_input() {
        assert_eq!(
            sha256_bytes(b"abc"),
            "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
        );
    }

    #[test]
    fn atomic_write_replaces_and_leaves_no_temp() {
        let dir = tempfile::tempdir().unwrap();
        let target = dir.path().join("a.json");
        atomic_write(&target, b"one").unwrap();
        atomic_write(&target, b"two").unwrap();
        assert_eq!(fs::read(&target).unwrap(), b"two");
        let names: Vec<_> = fs::read_dir(dir.path())
            .unwrap()
            .map(|e| e.unwrap().file_name().to_string_lossy().into_owned())
            .collect();
        assert_eq!(names, vec!["a.json".to_string()]);
    }
}
