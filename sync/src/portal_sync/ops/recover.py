"""``portal-sync recover --from-snapshot``: rebuild a lost master from a published snapshot.

Restores everything the snapshot contains (records, partners, links, user fields and values,
edit log, applied changesets, match candidates, merge log, aliases) including ``source_hash``,
so the next ``cycle --fetch`` sees unchanged records as unchanged (no version bump).  Raw portal
payloads are not published; they are refilled when a record next changes on the portal.  A
snapshot written before G3 has no ``source_hash``: the column is then filled with ``''`` and the
first fetch bumps every record once (legacy case).
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from ..config import AppConfig
from ..errors import RecoveryError
from ..persistence import database
from ..publishing import signing
from ..publishing.minisign import SignatureError, load_secret_key
from . import publish as pub
from .build import published_table_names
from .contract import CONTRACT_SCHEMA_VERSION, PUBLISHED_TABLES
from .layout import _hash_file, fetch_local, sha256_bytes
from .schema import head_revision, upgrade_message


@dataclass
class RecoveryResult:
    target: Path
    verified_manifest: dict | None
    counts: dict[str, int] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


def _verify_against_manifest(snapshot: Path, public_key: str | None, notes: list[str]):
    manifest_path = Path(os.path.abspath(snapshot)).parent.parent / "manifest.json"
    if not manifest_path.is_file():
        notes.append("no manifest next to the snapshot: content NOT verified against a signature")
        return None, b""
    data = manifest_path.read_bytes()
    manifest = json.loads(data)
    if manifest.get("snapshot") != snapshot.name:
        notes.append("snapshot is not the one the manifest points to: not verified")
        return None, b""
    if public_key is None:
        notes.append("no signing key available to verify the manifest: not verified")
        return None, b""
    sig = (manifest_path.with_name("manifest.json.minisig")).read_text(encoding="utf-8")
    try:
        signing.verify(public_key, data, sig)
    except SignatureError as exc:
        raise RecoveryError(f"manifest signature invalid: {exc}") from exc
    digest, size = _hash_file(snapshot)
    if (digest, size) != (manifest["sha256"], manifest["size"]):
        raise RecoveryError("snapshot does not match the checksum in the signed manifest")
    return manifest, data


def recover_from_snapshot(
    cfg: AppConfig, snapshot: Path, *, force: bool = False, backup_dir: Path | None = None
) -> RecoveryResult:
    snapshot = Path(snapshot)
    target = cfg.database_path()
    if target.exists() and not force:
        raise RecoveryError(f"master database exists ({target}); use --force to replace it "
                            "(the old file is kept as a backup)")
    notes: list[str] = []
    public = None
    if cfg.shared is not None and cfg.shared.signing_key_path().is_file():
        public = load_secret_key(cfg.shared.signing_key_path()).public_key_file()
    from ..publishing.fixture import extended_path

    source = extended_path(snapshot)
    if not os.path.isfile(source):
        raise RecoveryError(f"snapshot not found: {snapshot}")
    manifest, manifest_bytes = _verify_against_manifest(source, public, notes)

    target.parent.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=".recover-", dir=target.parent))
    try:
        local = fetch_local(source, work / "snapshot.sqlite3")
        snap = sqlite3.connect(f"file:{local.as_posix()}?mode=ro", uri=True)
        try:
            if snap.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise RecoveryError("snapshot fails integrity_check")
            version = snap.execute("PRAGMA user_version").fetchone()[0]
            if version > CONTRACT_SCHEMA_VERSION:
                raise RecoveryError(f"snapshot schema {version} is newer than this tool knows")
            snap_tables = {r[0] for r in snap.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
        finally:
            snap.close()
        missing = set(PUBLISHED_TABLES) - snap_tables
        if missing:
            raise RecoveryError("snapshot lacks tables: " + ", ".join(sorted(missing)))

        new_db = work / "master.sqlite3"
        engine = database.make_engine(new_db)
        database.upgrade_db(engine)  # purpose of recover: a new master at the current schema
        engine.dispose()
        notes.append(upgrade_message(None, head_revision()).replace(
            "no revision (new or pre-Alembic database)", "a new database"))

        con = sqlite3.connect(new_db, isolation_level=None)
        counts: dict[str, int] = {}
        try:
            con.execute("PRAGMA foreign_keys=OFF")
            con.execute("ATTACH DATABASE ? AS snap", (str(local),))
            con.execute("BEGIN")
            # replace the seeded definitions (same ids for pi, deterministic) by the snapshot's
            con.execute("DELETE FROM entity_field_values")
            con.execute("DELETE FROM field_definitions")
            main_tables = {r[0] for r in con.execute(
                "SELECT name FROM main.sqlite_master WHERE type='table'")}
            copy = [t for t in sorted(published_table_names(snap_tables)) if t in main_tables]
            order = [t for t in ("proposals", "projects", "field_definitions") if t in copy]
            order += [t for t in copy if t not in order]
            for table in order:
                counts[table] = _copy_table(con, table)
            con.execute("COMMIT")
            fk = con.execute("PRAGMA foreign_key_check").fetchall()
            if fk:
                notes.append(f"foreign key check reported {len(fk)} issue(s) (first: {fk[0]})")
            con.execute("DETACH DATABASE snap")
        except BaseException:
            try:
                con.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise
        finally:
            con.close()

        if manifest is not None:
            engine = database.make_engine(new_db)
            with database.make_session_factory(engine)() as session:
                pub.record_published(session, manifest, manifest_bytes)
            engine.dispose()
        database._check_integrity(new_db)
        if target.exists():
            backups = backup_dir or (target.parent / "backup")
            backups.mkdir(parents=True, exist_ok=True)
            shutil.copy2(target, backups / f"{target.stem}-before-recover.sqlite3")
        os.replace(new_db, target)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    notes.append("run `portal-sync cycle` next: it re-ingests the inbox (known changesets are "
                 "no-ops); the next `cycle --fetch` restores portal payloads")
    return RecoveryResult(target, manifest, counts, notes)


def _copy_table(con: sqlite3.Connection, table: str) -> int:
    master_cols = list(con.execute(f'PRAGMA main.table_info("{table}")'))
    snap_cols = {r[1] for r in con.execute(f'PRAGMA snap.table_info("{table}")')}
    names, exprs = [], []
    for _cid, name, ctype, notnull, default, _pk in master_cols:
        if name in snap_cols:
            names.append(f'"{name}"')
            exprs.append(f'"{name}"')
        elif notnull and default is None:  # stripped column that the master requires
            names.append(f'"{name}"')
            exprs.append("0" if "INT" in (ctype or "").upper() else "''")
    con.execute(
        f'INSERT INTO main."{table}" ({", ".join(names)}) '
        f'SELECT {", ".join(exprs)} FROM snap."{table}"'
    )
    return con.execute(f'SELECT COUNT(*) FROM main."{table}"').fetchone()[0]


__all__ = ["RecoveryResult", "recover_from_snapshot", "sha256_bytes"]
