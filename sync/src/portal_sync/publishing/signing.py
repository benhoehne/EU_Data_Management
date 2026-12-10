"""Sign and verify detached minisign signatures (pre-hashed Ed25519). See ``minisign.py``."""
from __future__ import annotations

import base64
import hashlib

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from .minisign import (
    SIG_ALG_ED,
    SIG_ALG_PREHASHED,
    TRUSTED_PREFIX,
    UNTRUSTED_PREFIX,
    KeyPair,
    SignatureError,
)


def sign(pair: KeyPair, data: bytes, trusted_comment: str, untrusted_comment: str = "") -> str:
    """Return the content of the detached ``.minisig`` file (pre-hashed signature)."""
    if "\n" in trusted_comment or "\n" in untrusted_comment:
        raise ValueError("comments must be single-line")
    digest = hashlib.blake2b(data, digest_size=64).digest()
    signature = pair.private_key.sign(digest)
    global_signature = pair.private_key.sign(signature + trusted_comment.encode("utf-8"))
    header = SIG_ALG_PREHASHED + pair.keynum + signature
    return (
        f"{UNTRUSTED_PREFIX}{untrusted_comment or 'signature from portal-sync'}\n"
        f"{base64.b64encode(header).decode()}\n"
        f"{TRUSTED_PREFIX}{trusted_comment}\n"
        f"{base64.b64encode(global_signature).decode()}\n"
    )


def parse_public_key(text: str) -> tuple[bytes, Ed25519PublicKey]:
    lines = [line.strip() for line in text.strip().splitlines() if line.strip()]
    encoded = next((ln for ln in lines if not ln.startswith(UNTRUSTED_PREFIX)), "")
    try:
        raw = base64.b64decode(encoded, validate=True)
    except ValueError as exc:
        raise SignatureError("public key: invalid base64") from exc
    if len(raw) != 42 or raw[:2] != SIG_ALG_ED:
        raise SignatureError("public key: unexpected format")
    return raw[2:10], Ed25519PublicKey.from_public_bytes(raw[10:])


def verify(public_key_text: str, data: bytes, signature_text: str) -> str:
    """Verify a detached signature; return the trusted comment. Raises SignatureError."""
    keynum, public_key = parse_public_key(public_key_text)
    lines = [ln.strip() for ln in signature_text.strip().splitlines()]
    if len(lines) < 4 or not lines[2].startswith(TRUSTED_PREFIX):
        raise SignatureError("signature: malformed (expected 4 lines)")
    trusted = lines[2][len(TRUSTED_PREFIX):]
    try:
        header = base64.b64decode(lines[1], validate=True)
        global_signature = base64.b64decode(lines[3], validate=True)
    except ValueError as exc:
        raise SignatureError("signature: invalid base64") from exc
    if len(header) != 74 or header[:2] != SIG_ALG_PREHASHED:
        raise SignatureError("signature: unsupported algorithm (only pre-hashed 'ED')")
    if header[2:10] != keynum:
        raise SignatureError("signature: made with a different key")
    signature = header[10:]
    try:
        public_key.verify(signature, hashlib.blake2b(data, digest_size=64).digest())
        public_key.verify(global_signature, signature + trusted.encode("utf-8"))
    except InvalidSignature as exc:
        raise SignatureError("signature does not match the data") from exc
    return trusted
