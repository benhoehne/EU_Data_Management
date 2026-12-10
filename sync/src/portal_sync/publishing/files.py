"""File helpers shared by the publishing modules: checksums, atomic writes, signed JSON.

No dependency on the fixture or release modules, so both can import from here without a cycle.
"""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from . import signing
from .minisign import KeyPair

PLATFORM_WINDOWS = "windows-x86_64"
PLATFORM_MACOS = "darwin-universal"


def now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_file(path: Path) -> tuple[str, int]:
    digest, size = hashlib.sha256(), 0
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def atomic_write(path: Path, data: bytes) -> None:
    """Write ``path`` via a temp file in the same directory, fsync, then rename."""
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temp_name = tempfile.mkstemp(
        dir=path.parent, prefix=f".{path.name}.", suffix=".tmp"
    )
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, path)
    except BaseException:
        Path(temp_name).unlink(missing_ok=True)
        raise


def write_signed(path: Path, document: dict, pair: KeyPair, trusted_comment: str) -> None:
    """Write ``path`` (JSON) and ``path.minisig``, each atomically (temp file + rename).

    Two files cannot be switched atomically together: for a short moment a reader may see the
    new JSON with the old signature (or the reverse). That fails verification, and the app
    treats it as "update arriving": it keeps its verified cache and retries on the next poll.
    A forged or half-synced pair is never accepted."""
    payload = json.dumps(document, indent=2, sort_keys=True).encode("utf-8")
    signature = signing.sign(pair, payload, trusted_comment).encode("utf-8")
    atomic_write(path, payload)
    atomic_write(path.with_name(path.name + ".minisig"), signature)
