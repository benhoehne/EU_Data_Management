"""Cycle phase 5: build the publishable snapshot from the master, entirely on local disk.

Online-backup copy (consistent, master untouched) -> drop everything outside the whitelist ->
``journal_mode=DELETE`` -> ``VACUUM`` -> ``user_version`` -> ``integrity_check``.
The result is a local file; it is copied to the shared folder later (SQLite never sees a
shared-folder path).
"""
from __future__ import annotations

import hashlib
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from ..errors import PublishError
from .contract import (
    CONTRACT_SCHEMA_VERSION,
    OPTIONAL_PUBLISHED_TABLES,
    PUBLISHED_TABLES,
    STRIPPED_COLUMNS,
)
from .layout import _hash_file


@dataclass
class BuildResult:
    path: Path
    sha256: str
    size: int
    records: int
    field_values: int
    content_hash: str = ""


def content_hash(path: Path) -> str:
    """Deterministic hash of what a snapshot *says*: user_version, and per table (sorted by name)
    its columns and all rows in a total order.  File bytes (page layout, free pages, rowid
    history) do not matter, so a master rebuilt by ``recover`` hashes like the one it replaced."""
    con = sqlite3.connect(f"file:{Path(path).resolve().as_posix()}?mode=ro", uri=True)
    try:
        digest = hashlib.sha256()
        digest.update(f"user_version={con.execute('PRAGMA user_version').fetchone()[0]}\n".encode())
        for (name,) in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' "
            "ORDER BY name"
        ).fetchall():
            columns = [(r[1], r[2], r[5]) for r in con.execute(f'PRAGMA table_info("{name}")')]
            digest.update(f"table {name} {columns!r}\n".encode())
            order = ", ".join(f'"{c[0]}"' for c in columns)
            for row in con.execute(f'SELECT * FROM "{name}" ORDER BY {order}'):
                digest.update(repr(row).encode("utf-8", "surrogatepass") + b"\n")
        return digest.hexdigest()
    finally:
        con.close()


def published_table_names(existing: set[str]) -> set[str]:
    return set(PUBLISHED_TABLES) | (set(OPTIONAL_PUBLISHED_TABLES) & existing)


def build_snapshot(master: Path, dest: Path) -> BuildResult:
    """Build ``dest`` from the master database file (read-only access to the master)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.unlink(missing_ok=True)
    source = sqlite3.connect(f"file:{Path(master).resolve().as_posix()}?mode=ro", uri=True)
    try:
        target = sqlite3.connect(dest)
        try:
            source.backup(target)
        finally:
            target.close()
    finally:
        source.close()

    con = sqlite3.connect(dest, isolation_level=None)
    try:
        tables = {r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
        keep = published_table_names(tables)
        missing = set(PUBLISHED_TABLES) - tables
        if missing:
            raise PublishError(f"master lacks contract tables: {', '.join(sorted(missing))}")
        con.execute("PRAGMA foreign_keys=OFF")
        for name in sorted(tables - keep):
            con.execute(f'DROP TABLE "{name}"')
        for table, columns in STRIPPED_COLUMNS.items():
            present = {r[1] for r in con.execute(f'PRAGMA table_info("{table}")')}
            for column in columns:
                if column in present:
                    for index in [r[1] for r in con.execute(f'PRAGMA index_list("{table}")')]:
                        cols = [r[2] for r in con.execute(f'PRAGMA index_info("{index}")')]
                        if column in cols and not index.startswith("sqlite_autoindex"):
                            con.execute(f'DROP INDEX "{index}"')
                    con.execute(f'ALTER TABLE "{table}" DROP COLUMN "{column}"')
        con.execute("PRAGMA journal_mode=DELETE")
        con.execute(f"PRAGMA user_version = {CONTRACT_SCHEMA_VERSION}")
        con.execute("VACUUM")
        result = con.execute("PRAGMA integrity_check").fetchall()
        if result != [("ok",)]:
            raise PublishError(f"integrity_check of the built snapshot failed: {result[:3]}")
        records = sum(
            con.execute(f"SELECT COUNT(*) FROM {t} WHERE merged_into IS NULL").fetchone()[0]
            for t in ("proposals", "projects")
        )
        field_values = con.execute("SELECT COUNT(*) FROM entity_field_values").fetchone()[0]
    except sqlite3.DatabaseError as exc:
        raise PublishError(f"building the snapshot failed: {exc}") from exc
    finally:
        con.close()
    digest, size = _hash_file(dest)
    return BuildResult(dest, digest, size, records, field_values, content_hash(dest))
