"""Minimal minisign implementation (Ed25519, pre-hashed) on top of ``cryptography``.

The operator signs ``manifest.json`` and ``releases/latest.json`` with this module; the Rust app
verifies with ``minisign-verify``. Compatibility is proven both ways in the tests (reference
``minisign`` CLI and the Rust verifier).

Format (https://jedisct1.github.io/minisign/):

* public key file:  ``untrusted comment: ...`` + base64(``Ed`` + keynum[8] + pk[32])
* secret key file:  ``untrusted comment: ...`` + base64(``Ed`` + kdf_alg[2] + ``B2`` + salt[32]
  + opslimit[8] + memlimit[8] + keynum[8] + sk[64] + checksum[32])  (kdf_alg 0 = unencrypted)
* signature file:   ``untrusted comment: ...`` + base64(``ED`` + keynum[8] + sig[64]) +
  ``trusted comment: ...`` + base64(global_sig[64]); sig signs BLAKE2b-512(data) (pre-hashed),
  global_sig signs sig || trusted_comment.

Encrypted secret keys (scrypt) are not supported yet: P0 uses an unencrypted key that stays in
the git-ignored ``runtime/keys/``. Step A6 adds encrypted keys or the ``minisign`` CLI.
"""
from __future__ import annotations

import base64
import hashlib
import os
import struct
from dataclasses import dataclass
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from ..errors import ConfigurationError

SIG_ALG_ED = b"Ed"
SIG_ALG_PREHASHED = b"ED"
KDF_NONE = b"\x00\x00"
CKSUM_ALG = b"B2"
TRUSTED_PREFIX = "trusted comment: "
UNTRUSTED_PREFIX = "untrusted comment: "
SECRET_KEY_LENGTH = 2 + 2 + 2 + 32 + 8 + 8 + 8 + 64 + 32


class SignatureError(ValueError):
    """The signature does not match the data / key, or the file is malformed."""


@dataclass(frozen=True)
class KeyPair:
    keynum: bytes
    seed: bytes  # 32-byte Ed25519 seed

    @property
    def private_key(self) -> Ed25519PrivateKey:
        return Ed25519PrivateKey.from_private_bytes(self.seed)

    @property
    def public_bytes(self) -> bytes:
        return self.private_key.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw
        )

    @property
    def key_id(self) -> str:
        return f"{int.from_bytes(self.keynum, 'little'):016X}"

    def public_key_base64(self) -> str:
        return base64.b64encode(SIG_ALG_ED + self.keynum + self.public_bytes).decode()

    def public_key_file(self) -> str:
        return f"{UNTRUSTED_PREFIX}minisign public key: {self.key_id}\n{self.public_key_base64()}\n"

    def secret_key_file(self) -> str:
        sk = self.seed + self.public_bytes
        checksum = hashlib.blake2b(SIG_ALG_ED + self.keynum + sk, digest_size=32).digest()
        body = (
            SIG_ALG_ED
            + KDF_NONE
            + CKSUM_ALG
            + bytes(32)
            + struct.pack("<QQ", 0, 0)
            + self.keynum
            + sk
            + checksum
        )
        return f"{UNTRUSTED_PREFIX}minisign secret key\n{base64.b64encode(body).decode()}\n"


def generate_keypair() -> KeyPair:
    seed = Ed25519PrivateKey.generate().private_bytes(
        serialization.Encoding.Raw,
        serialization.PrivateFormat.Raw,
        serialization.NoEncryption(),
    )
    return KeyPair(keynum=os.urandom(8), seed=seed)


def _write_private(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def write_keypair(secret_path: Path, public_path: Path, pair: KeyPair) -> None:
    """Write a new key pair. Refuses to overwrite an existing secret key (key loss = all
    installed apps must be reinstalled once)."""
    if secret_path.exists():
        raise ConfigurationError(f"refusing to overwrite existing secret key: {secret_path}")
    _write_private(secret_path, pair.secret_key_file())
    public_path.parent.mkdir(parents=True, exist_ok=True)
    public_path.write_text(pair.public_key_file(), encoding="utf-8", newline="\n")


def load_secret_key(path: Path) -> KeyPair:
    lines = [ln.strip() for ln in path.read_text(encoding="utf-8").strip().splitlines()]
    if len(lines) < 2:
        raise SignatureError("secret key: too few lines")
    try:
        raw = base64.b64decode(lines[1], validate=True)
    except ValueError as exc:
        raise SignatureError("secret key: invalid base64") from exc
    if len(raw) != SECRET_KEY_LENGTH or raw[:2] != SIG_ALG_ED:
        raise SignatureError("secret key: unexpected format")
    if raw[2:4] != KDF_NONE:
        raise ConfigurationError(
            "the secret key is password-encrypted; this tool supports unencrypted keys "
            "only (create one with `minisign -G -W` or `portal-sync keys generate`)"
        )
    keynum = raw[54:62]
    sk = raw[62:126]
    checksum = raw[126:158]
    if hashlib.blake2b(SIG_ALG_ED + keynum + sk, digest_size=32).digest() != checksum:
        raise SignatureError("secret key: checksum mismatch (corrupt file)")
    return KeyPair(keynum=keynum, seed=sk[:32])
