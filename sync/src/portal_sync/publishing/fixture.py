"""Prototype P0: publish a synthetic snapshot and a signed release folder to a test directory.

Imitates what step A6 will do for real (immutable snapshot first, signed manifest LAST) so the
Explorer prototype can be tested end-to-end without the portal or real data. Synthetic data
only: nothing here reads the master database.
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from . import signing
from .minisign import KeyPair

SUBFOLDER = "EU-Data-Explorer"
MANIFEST_FORMAT = 1
SCHEMA_VERSION = 1  # PRAGMA user_version of the snapshot (P0: throw-away contract)
PLATFORM_WINDOWS = "windows-x86_64"
PLATFORM_MACOS = "darwin-universal"


def extended_path(path: Path) -> Path:
    """Windows: use the ``\\\\?\\`` prefix so paths longer than 260 characters work (D16).

    Python's ``os`` functions do not add the prefix by themselves (the Rust standard library
    does) and the machine-wide ``LongPathsEnabled`` switch is off by default. Other platforms
    return the absolute path unchanged. Never pass such a path to SQLite or to other tools.
    """
    absolute = Path(os.path.abspath(path))
    if os.name != "nt":
        return absolute
    text = str(absolute)
    if text.startswith("\\\\?\\"):
        return absolute
    if text.startswith("\\\\"):  # UNC: \\server\share -> \\?\UNC\server\share
        return Path("\\\\?\\UNC\\" + text[2:])
    return Path("\\\\?\\" + text)


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_file(path: Path) -> tuple[str, int]:
    digest, size = hashlib.sha256(), 0
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def build_fixture_snapshot(path: Path, proposals: int = 5, projects: int = 3) -> None:
    """Create a tiny synthetic snapshot database (journal mode DELETE, user_version set)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    connection = sqlite3.connect(path)
    try:
        connection.executescript(
            "CREATE TABLE proposals(id TEXT PRIMARY KEY, acronym TEXT, title TEXT);"
            "CREATE TABLE projects(id TEXT PRIMARY KEY, acronym TEXT, title TEXT);"
        )
        connection.executemany(
            "INSERT INTO proposals VALUES (?, ?, ?)",
            [(f"prop-{i:03d}", f"PROP{i}", f"Synthetic proposal {i}") for i in range(proposals)],
        )
        connection.executemany(
            "INSERT INTO projects VALUES (?, ?, ?)",
            [(f"proj-{i:03d}", f"PROJ{i}", f"Synthetic project {i}") for i in range(projects)],
        )
        connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        connection.commit()
        connection.execute("VACUUM")
    finally:
        connection.close()


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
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
    _atomic_write(path, payload)
    _atomic_write(path.with_name(path.name + ".minisig"), signature)


def publish_snapshot(
    root: Path,
    pair: KeyPair,
    seq: int,
    *,
    proposals: int = 5,
    projects: int = 3,
    min_app_version: str = "0.0.1",
) -> dict:
    """Publish snapshot ``seq`` below ``root/EU-Data-Explorer``: snapshot first, manifest LAST."""
    base = extended_path(root) / SUBFOLDER
    name = f"explorer-{seq}.sqlite3"
    target = base / "snapshots" / name
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as scratch:
        built = Path(scratch) / name
        build_fixture_snapshot(built, proposals, projects)
        # copy with the standard library: SQLite cannot open paths > 260 characters on Windows
        data = built.read_bytes()
    _atomic_write(target, data)
    sha, size = sha256_file(target)
    manifest = {
        "format_version": MANIFEST_FORMAT,
        "seq": seq,
        "snapshot": name,
        "sha256": sha,
        "size": size,
        "schema_version": SCHEMA_VERSION,
        "min_app_version": min_app_version,
        "published_at": _now(),
        "previous_seq": seq - 1 if seq > 1 else None,
        "counts": {"records": proposals + projects, "field_values": 0},
    }
    write_signed(base / "manifest.json", manifest, pair, f"seq:{seq}")
    return manifest


def publish_release(
    root: Path,
    pair: KeyPair,
    version: str,
    installers: dict[str, Path],
    notes: str = "",
) -> dict:
    """Copy installers to ``releases/`` and write the signed ``latest.json``.

    ``installers`` maps a platform key (``windows-x86_64``, ``darwin-universal``) to a file.
    """
    releases = extended_path(root) / SUBFOLDER / "releases"
    platforms: dict[str, dict] = {}
    for platform, source in installers.items():
        target = releases / source.name
        _atomic_write(target, source.read_bytes())
        sha, size = sha256_file(target)
        platforms[platform] = {"file": source.name, "sha256": sha, "size": size}
    latest = {
        "format_version": 1,
        "version": version,
        "notes": notes,
        "pub_date": _now(),
        "platforms": platforms,
    }
    write_signed(releases / "latest.json", latest, pair, f"version:{version}")
    return latest