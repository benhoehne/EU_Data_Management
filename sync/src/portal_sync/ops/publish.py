"""Cycle phases 0 (preflight) and 7 (publish) - the only code that writes to the shared folder.

Order of writes for publication ``seq``: immutable snapshot (tmp -> fsync -> rename -> re-read and
SHA-256) -> ``manifest.json`` -> ``manifest.json.minisig``.  The manifest/signature pair cannot
be switched atomically; for a moment a reader sees the new manifest with the old signature, which
fails verification and makes the app keep its verified cache and retry.  A published file is never
modified in place.  ``publish_log`` gets a ``pending`` row BEFORE the first shared write, so an
interrupted publish is completed (or aborted) by the next preflight.
"""
from __future__ import annotations

import json
import os
import re
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.orm import Session

from ..errors import PublishError, SharedFolderError
from ..publishing import signing
from ..publishing.files import atomic_write, now_iso
from ..publishing.minisign import KeyPair
from .build import BuildResult
from .contract import CONTRACT_SCHEMA_VERSION, MANIFEST_FORMAT_VERSION
from .layout import (
    SNAPSHOT_RE,
    CurrentState,
    SharedLayout,
    _hash_file,
    read_current,
    require_root,
    sha256_bytes,
)

Fault = Callable[[str], None] | None
TMP_RE = re.compile(r"^\..+\.tmp$")


@dataclass
class PreflightResult:
    state: CurrentState
    resumed: str | None = None  # message when an interrupted publish was completed/aborted


def manifest_bytes_for(document: dict) -> bytes:
    return json.dumps(document, indent=2, sort_keys=True).encode("utf-8")


def _trusted(seq: int) -> str:
    return f"seq:{seq}"


# ---------------------------------------------------------------- publish_log ------------------
def last_log(session: Session, status: str | None = None):
    sql = "SELECT * FROM publish_log"
    params: dict = {}
    if status:
        sql += " WHERE status = :s"
        params["s"] = status
    return session.execute(text(sql + " ORDER BY id DESC LIMIT 1"), params).mappings().first()


def _set_status(session: Session, row_id: int, status: str) -> None:
    session.execute(
        text("UPDATE publish_log SET status=:s, published_at=:t WHERE id=:i"),
        {"s": status, "t": now_iso() if status == "published" else None, "i": row_id},
    )
    session.commit()


def record_published(session: Session, manifest: dict, manifest_bytes: bytes) -> None:
    """Used by ``recover``: remember the manifest the new master continues from."""
    session.execute(
        text(
            "INSERT INTO publish_log (seq, status, snapshot, sha256, size, manifest_json, "
            "manifest_sha256, created_at, published_at) VALUES (:q,'published',:n,:h,:z,:j,:m,:t,:t)"
        ),
        {"q": manifest["seq"], "n": manifest["snapshot"], "h": manifest["sha256"],
         "z": manifest["size"], "j": manifest_bytes.decode("utf-8"),
         "m": sha256_bytes(manifest_bytes), "t": now_iso()},
    )
    session.commit()


# ---------------------------------------------------------------- preflight --------------------
def _write_tmp(directory: Path, name: str, data: bytes) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    tmp = directory / f".{name}.{uuid.uuid4().hex[:8]}.tmp"
    with open(tmp, "wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    return tmp


def _resume(session: Session, layout: SharedLayout, pair: KeyPair, pending) -> str:
    public = pair.public_key_file()
    snap = layout.snapshot_path(pending["snapshot"])
    manifest_bytes = pending["manifest_json"].encode("utf-8")
    seq = pending["seq"]
    state = read_current(layout, public, check_snapshot=False)
    on_disk = state.manifest_bytes or (
        layout.manifest.read_bytes() if os.path.exists(layout.manifest) else b""
    )
    snap_ok = False
    if os.path.exists(snap):
        digest, size = _hash_file(snap)
        snap_ok = (digest, size) == (pending["sha256"], pending["size"])
        if not snap_ok:
            raise SharedFolderError(
                f"interrupted publish {seq}: {pending['snapshot']} exists but does not match the "
                "recorded checksum; remove that file after checking it and run again"
            )
    if sha256_bytes(on_disk) == pending["manifest_sha256"]:
        if not snap_ok:
            raise SharedFolderError(f"manifest {seq} is in place but its snapshot is missing")
        if not state.ok:  # new manifest, signature of the old one: finish the pair
            atomic_write(layout.minisig, signing.sign(pair, manifest_bytes, _trusted(seq)).encode())
        _set_status(session, pending["id"], "published")
        return f"completed interrupted publish of seq {seq} (signature written)"
    if snap_ok:
        atomic_write(layout.manifest, manifest_bytes)
        atomic_write(layout.minisig, signing.sign(pair, manifest_bytes, _trusted(seq)).encode())
        _set_status(session, pending["id"], "published")
        return f"completed interrupted publish of seq {seq} (manifest written)"
    _set_status(session, pending["id"], "aborted")
    return f"interrupted publish of seq {seq} never reached the shared folder; marked aborted"


def preflight(
    session: Session, layout: SharedLayout, pair: KeyPair, *, resume: bool
) -> PreflightResult:
    require_root(layout)
    public = pair.public_key_file()
    resumed = None
    pending = last_log(session, "pending")
    if pending is not None:
        if not resume:
            raise SharedFolderError(
                f"an interrupted publish (seq {pending['seq']}) is pending; run `portal-sync "
                "publish` or `cycle` without --dry-run to complete it"
            )
        resumed = _resume(session, layout, pair, pending)

    state = read_current(layout, public)
    last = last_log(session, "published")
    manifest_seq = state.manifest["seq"] if state.ok else 0

    if state.status == "absent" and last is not None:
        raise SharedFolderError(
            "manifest.json is missing in the shared folder although publication "
            f"{last['seq']} was made (not synced yet, or deleted); not publishing"
        )
    for name in layout.list_snapshot_dir():
        match = SNAPSHOT_RE.match(name)
        if TMP_RE.match(name):
            continue
        if not match:
            raise SharedFolderError(f"foreign file in snapshots/: {name!r}; check it and remove it")
        if int(match.group(1)) > manifest_seq and state.status in ("ok", "absent"):
            raise SharedFolderError(
                f"snapshots/{name} is newer than the current manifest (seq {manifest_seq}): "
                "foreign or orphaned file; check it and remove it"
            )

    if state.status == "absent":
        return PreflightResult(state, resumed)
    if not state.ok:
        raise SharedFolderError(
            f"current manifest cannot be verified ({state.status}: {state.detail}); "
            "possibly a sync delay (retry later) or a foreign/edited file"
        )
    digest = sha256_bytes(state.manifest_bytes)
    if last is None:
        raise SharedFolderError(
            "the manifest in the shared folder was not published by this master (no publish_log "
            "entry). If the master was lost, use `portal-sync recover --from-snapshot`"
        )
    if (last["seq"], last["manifest_sha256"]) != (state.manifest["seq"], digest):
        raise SharedFolderError(
            f"the manifest in the shared folder (seq {state.manifest['seq']}) differs from the "
            f"one recorded at the last publish (seq {last['seq']}); someone else published, the "
            "file was edited, or this master is older than the shared folder"
        )
    return PreflightResult(state, resumed)


# ---------------------------------------------------------------- publish ---------------------
def publish(
    session: Session,
    layout: SharedLayout,
    pair: KeyPair,
    built: BuildResult,
    state: CurrentState,
    *,
    min_app_version: str,
    keep_snapshots: int,
    fault: Fault = None,
) -> dict:
    def step(name: str) -> None:
        if fault:
            fault(name)

    previous_seq = state.manifest["seq"] if state.ok else None
    seq = (previous_seq or 0) + 1
    name = f"explorer-{seq}.sqlite3"
    manifest = {
        "format_version": MANIFEST_FORMAT_VERSION,
        "seq": seq,
        "snapshot": name,
        "sha256": built.sha256,
        "size": built.size,
        "schema_version": CONTRACT_SCHEMA_VERSION,
        "min_app_version": min_app_version,
        "published_at": now_iso(),
        "previous_seq": previous_seq,
        "counts": {"records": built.records, "field_values": built.field_values},
    }
    mbytes = manifest_bytes_for(manifest)
    sig = signing.sign(pair, mbytes, _trusted(seq)).encode("utf-8")
    session.execute(
        text(
            "INSERT INTO publish_log (seq, status, snapshot, sha256, size, manifest_json, "
            "manifest_sha256, created_at) VALUES (:q,'pending',:n,:h,:z,:j,:m,:t)"
        ),
        {"q": seq, "n": name, "h": built.sha256, "z": built.size, "j": mbytes.decode("utf-8"),
         "m": sha256_bytes(mbytes), "t": now_iso()},
    )
    session.commit()
    pending_id = last_log(session, "pending")["id"]
    step("logged_pending")

    target = layout.snapshot_path(name)
    if os.path.exists(target):
        raise PublishError(f"{name} already exists in the shared folder; refusing to overwrite")
    layout.snapshots.mkdir(parents=True, exist_ok=True)
    tmp = _write_tmp(layout.snapshots, name, built.path.read_bytes())
    step("snapshot_tmp_written")
    os.replace(tmp, target)
    step("snapshot_renamed")
    digest, size = _hash_file(target)
    if (digest, size) != (built.sha256, built.size):
        os.unlink(target)  # our own never-referenced file
        _set_status(session, pending_id, "aborted")
        raise PublishError(
            f"checksum mismatch after writing {name}; aborted, the old manifest is untouched"
        )
    step("snapshot_verified")

    manifest_tmp = _write_tmp(layout.base, "manifest.json", mbytes)
    step("manifest_tmp_written")
    sig_tmp = _write_tmp(layout.base, "manifest.json.minisig", sig)
    step("minisig_tmp_written")
    os.replace(manifest_tmp, layout.manifest)
    step("manifest_renamed")
    os.replace(sig_tmp, layout.minisig)
    step("minisig_renamed")
    _set_status(session, pending_id, "published")
    step("logged_published")
    prune_snapshots(layout, seq, previous_seq, keep_snapshots)
    return manifest


def prune_snapshots(layout: SharedLayout, current: int, previous: int | None, keep: int) -> list[str]:
    numbered = sorted(
        (int(m.group(1)), n) for n in layout.list_snapshot_dir() if (m := SNAPSHOT_RE.match(n))
    )
    protected = {current} | ({previous} if previous else set())
    protected |= {n for n, _ in numbered[-keep:]}
    removed = []
    for number, fname in numbered:
        if number < current and number not in protected:
            os.unlink(layout.snapshot_path(fname))
            removed.append(fname)
    return removed


def cleanup_stale_tmp(layout: SharedLayout, older_than_seconds: int = 3600) -> list[str]:
    removed = []
    for folder in (layout.base, layout.snapshots):
        try:
            names = os.listdir(folder)
        except FileNotFoundError:
            continue
        for name in names:
            path = folder / name
            if TMP_RE.match(name) and time.time() - os.path.getmtime(path) > older_than_seconds:
                os.unlink(path)
                removed.append(name)
    return removed
