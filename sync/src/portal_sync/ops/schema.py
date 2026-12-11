"""Early check that the master's schema matches this code (``cycle``, ``fields apply``, ``teams apply``).

The operator commands do not migrate silently: a master that is behind the code stops with one
line pointing to ``portal-sync db upgrade``; a master that is newer than the code stops with a
hint to update portal-sync.  Read-only (never opens the master for writing).
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

from alembic.script import ScriptDirectory

from ..errors import SchemaBehindError
from ..persistence import database

UPGRADE_HINT = "database schema is behind; run `portal-sync db upgrade`"


def head_revision() -> str:
    return ScriptDirectory(str(database.MIGRATIONS_DIR)).get_current_head()


def current_revision(db_path: Path) -> str | None:
    """Alembic revision of a database file (read-only), ``None`` if it has none."""
    con = sqlite3.connect(f"file:{Path(db_path).resolve().as_posix()}?mode=ro", uri=True)
    try:
        try:
            row = con.execute("SELECT version_num FROM alembic_version").fetchone()
        except sqlite3.DatabaseError:
            row = None
    finally:
        con.close()
    return row[0] if row else None


def upgrade_message(before: str | None, after: str | None) -> str:
    """One line for commands whose purpose includes bringing a database to head."""
    if before == after:
        return f"schema already current ({after})"
    return f"upgraded schema from {before or 'no revision (new or pre-Alembic database)'} to {after}"


def ensure_schema_current(db_path: Path) -> None:
    """Raise :class:`SchemaBehindError` unless the master is at the head revision (no-op if the
    file is missing)."""
    if not Path(db_path).is_file():
        return
    script = ScriptDirectory(str(database.MIGRATIONS_DIR))
    head = script.get_current_head()
    known = {r.revision for r in script.walk_revisions()}
    con = sqlite3.connect(f"file:{Path(db_path).resolve().as_posix()}?mode=ro", uri=True)
    try:
        try:
            row = con.execute("SELECT version_num FROM alembic_version").fetchone()
        except sqlite3.DatabaseError:
            row = None  # no alembic_version: a pre-Alembic database, `db upgrade` stamps it
    finally:
        con.close()
    current = row[0] if row else None
    if current == head:
        return
    if current is not None and current not in known:
        raise SchemaBehindError(
            f"database schema is newer than this portal-sync (revision {current}, code head "
            f"{head}); update portal-sync on this machine")
    raise SchemaBehindError(f"{UPGRADE_HINT} (at {current or 'no revision'}, code head {head})")
