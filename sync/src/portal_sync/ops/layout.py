"""Shared-folder layout and the *reader* side (what the Explorer app does with it).

Every path below the shared root goes through ``extended_path`` (D16: umlauts, spaces, > 260
characters on Windows).  SQLite never gets such a path: files are copied to a local temp file
(``fetch_local``) before they are opened.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from ..errors import SharedFolderError
from ..publishing import signing
from ..publishing.fixture import extended_path
from ..publishing.minisign import SignatureError
from .contract import validator

SNAPSHOT_RE = re.compile(r"^explorer-(\d+)\.sqlite3$")


class SharedLayout:
    def __init__(self, root: Path, subfolder: str):
        self.root = Path(root)
        self.subfolder = subfolder
        self.base = extended_path(self.root) / subfolder

    @property
    def manifest(self) -> Path:
        return self.base / "manifest.json"

    @property
    def minisig(self) -> Path:
        return self.base / "manifest.json.minisig"

    @property
    def snapshots(self) -> Path:
        return self.base / "snapshots"

    @property
    def inbox(self) -> Path:
        return self.base / "inbox"

    @property
    def inbox_rejected(self) -> Path:
        return self.base / "inbox-rejected"

    def snapshot_path(self, name: str) -> Path:
        return self.snapshots / name

    def root_reachable(self) -> bool:
        return os.path.isdir(extended_path(self.root))

    def list_snapshot_dir(self) -> list[str]:
        try:
            return sorted(os.listdir(self.snapshots))
        except FileNotFoundError:
            return []


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def fetch_local(path: Path, dest: Path) -> Path:
    """Copy a (possibly very long) shared path into a local file SQLite may open."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "rb") as src, open(dest, "wb") as out:
        out.writelines(iter(lambda: src.read(1 << 20), b""))
    return dest


@dataclass
class CurrentState:
    """What a reader resolves from the shared folder right now.

    ``status``: ``absent`` | ``ok`` | ``bad_signature`` | ``malformed`` | ``snapshot_missing`` |
    ``snapshot_mismatch``.  Only ``ok`` is a complete, verified snapshot; ``absent`` means nothing
    was published yet.  Everything else means "keep your cache and retry" for the app.
    """

    status: str
    detail: str = ""
    manifest: dict | None = None
    manifest_bytes: bytes = b""
    extra: dict = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.status == "ok"


def read_current(layout: SharedLayout, public_key_text: str, *, check_snapshot: bool = True):
    """Resolve the current publication like the app: signature, schema, snapshot checksum."""
    if not os.path.exists(layout.manifest):
        return CurrentState("absent", "no manifest.json")
    try:
        data = layout.manifest.read_bytes()
        sig = layout.minisig.read_text(encoding="utf-8")
    except FileNotFoundError:
        return CurrentState("bad_signature", "manifest.json.minisig missing")
    except OSError as exc:
        return CurrentState("malformed", f"cannot read manifest: {exc}")
    try:
        signing.verify(public_key_text, data, sig)
    except SignatureError as exc:
        return CurrentState("bad_signature", str(exc), manifest_bytes=data)
    try:
        manifest = json.loads(data)
    except ValueError as exc:
        return CurrentState("malformed", f"manifest is not JSON: {exc}", manifest_bytes=data)
    errors = sorted(e.message for e in validator("manifest.schema.json").iter_errors(manifest))
    if errors:
        return CurrentState("malformed", "; ".join(errors[:3]), manifest_bytes=data)
    state = CurrentState("ok", manifest=manifest, manifest_bytes=data)
    if not check_snapshot:
        return state
    snap = layout.snapshot_path(manifest["snapshot"])
    if not os.path.exists(snap):
        return CurrentState(
            "snapshot_missing",
            f"manifest points to {manifest['snapshot']} which is not there (sync delay?)",
            manifest=manifest, manifest_bytes=data,
        )
    digest, size = _hash_file(snap)
    if (digest, size) != (manifest["sha256"], manifest["size"]):
        return CurrentState(
            "snapshot_mismatch",
            f"{manifest['snapshot']} does not match manifest checksum (partly synced?)",
            manifest=manifest, manifest_bytes=data,
        )
    return state


def _hash_file(path: Path) -> tuple[str, int]:
    digest, size = hashlib.sha256(), 0
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def require_root(layout: SharedLayout) -> None:
    if not layout.root_reachable():
        raise SharedFolderError(
            f"shared.root is not reachable: {layout.root} (is the library synced/linked?)"
        )
