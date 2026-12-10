//! Minisign verification (Ed25519). The shared folder is untrusted (plan §2): everything the
//! app reads from it - manifest, release list - must carry a valid signature of the operator.
//!
//! Signatures are verified against the public key embedded in the app. Legacy (non
//! pre-hashed) signatures are refused: `minisign` >= 0.6 signs pre-hashed by default.

use std::path::{Path, PathBuf};

use minisign_verify::{PublicKey, Signature};

use crate::error::{Error, IoContext, Result};

/// Public key embedded in the app. Accepts the base64 line of a `minisign.pub` file, or the
/// complete two-line file content.
pub fn parse_public_key(text: &str) -> Result<PublicKey> {
    let line = text
        .lines()
        .map(str::trim)
        .find(|l| !l.is_empty() && !l.starts_with("untrusted comment:"))
        .ok_or_else(|| Error::Other("empty public key".into()))?;
    PublicKey::from_base64(line).map_err(|e| Error::Other(format!("invalid public key: {e}")))
}

/// Path of the detached signature for `file` (`manifest.json` -> `manifest.json.minisig`).
pub fn signature_path(file: &Path) -> PathBuf {
    let mut name = file.as_os_str().to_owned();
    name.push(".minisig");
    PathBuf::from(name)
}

/// Verify `content` against a detached signature text. `what` names the object in errors.
pub fn verify_bytes(
    public_key: &PublicKey,
    content: &[u8],
    signature_text: &str,
    what: &str,
) -> Result<()> {
    let signature = Signature::decode(signature_text).map_err(|e| Error::Signature {
        what: what.to_string(),
        reason: format!("unreadable signature: {e}"),
    })?;
    public_key
        .verify(content, &signature, false)
        .map_err(|e| Error::Signature {
            what: what.to_string(),
            reason: e.to_string(),
        })
}

/// Read `file` and `file.minisig` and verify; returns the verified bytes (so the caller parses
/// exactly the bytes that were verified, with no time-of-check/time-of-use gap).
pub fn read_verified(public_key: &PublicKey, file: &Path, what: &str) -> Result<Vec<u8>> {
    let content = std::fs::read(file).ctx(|| format!("read {}", file.display()))?;
    let sig_path = signature_path(file);
    if !sig_path.is_file() {
        return Err(Error::SignatureMissing {
            what: what.to_string(),
            path: sig_path,
        });
    }
    let signature_text =
        std::fs::read_to_string(&sig_path).ctx(|| format!("read {}", sig_path.display()))?;
    verify_bytes(public_key, &content, &signature_text, what)?;
    Ok(content)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::testkit::keys;

    #[test]
    fn valid_signature_is_accepted() {
        let k = keys();
        let sig = k.sign(b"hello");
        verify_bytes(&k.public_key(), b"hello", &sig, "x").unwrap();
    }

    #[test]
    fn tampered_content_is_refused() {
        let k = keys();
        let sig = k.sign(b"hello");
        let err = verify_bytes(&k.public_key(), b"hellO", &sig, "manifest").unwrap_err();
        assert!(matches!(err, Error::Signature { .. }), "{err}");
    }

    #[test]
    fn signature_of_another_key_is_refused() {
        let signer = keys();
        let other = keys();
        let sig = signer.sign(b"hello");
        assert!(verify_bytes(&other.public_key(), b"hello", &sig, "x").is_err());
    }

    #[test]
    fn garbage_signature_is_refused() {
        let k = keys();
        assert!(verify_bytes(&k.public_key(), b"hello", "not a signature", "x").is_err());
    }

    #[test]
    fn missing_signature_file_is_reported() {
        let k = keys();
        let dir = tempfile::tempdir().unwrap();
        let file = dir.path().join("manifest.json");
        std::fs::write(&file, b"{}").unwrap();
        let err = read_verified(&k.public_key(), &file, "manifest").unwrap_err();
        assert!(matches!(err, Error::SignatureMissing { .. }), "{err}");
    }

    #[test]
    fn read_verified_returns_the_verified_bytes() {
        let k = keys();
        let dir = tempfile::tempdir().unwrap();
        let file = dir.path().join("manifest.json");
        std::fs::write(&file, b"{\"a\":1}").unwrap();
        std::fs::write(signature_path(&file), k.sign(b"{\"a\":1}")).unwrap();
        assert_eq!(
            read_verified(&k.public_key(), &file, "manifest").unwrap(),
            b"{\"a\":1}"
        );
    }

    #[test]
    fn public_key_file_with_comment_line_is_accepted() {
        let k = keys();
        let text = format!(
            "untrusted comment: minisign public key\n{}\n",
            k.public_base64
        );
        parse_public_key(&text).unwrap();
        assert!(parse_public_key("").is_err());
        assert!(parse_public_key("short").is_err());
    }

    #[test]
    fn signature_path_appends_extension() {
        assert_eq!(
            signature_path(Path::new("a/manifest.json")),
            PathBuf::from("a/manifest.json.minisig")
        );
    }
}
