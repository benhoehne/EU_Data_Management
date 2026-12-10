"""Engine/session factory, versioned schema upgrades, backup and restore."""
from __future__ import annotations

import os
import shutil
import sqlite3
import tempfile
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, event, inspect
from sqlalchemy.orm import Session, sessionmaker

from ..errors import ConfigurationError

MIGRATIONS_DIR = Path(__file__).with_name("migrations")
BASELINE_REVISION = "0001"
LEGACY_TABLES = frozenset(
    {
        "change_events", "import_batches", "import_runs", "project_partners",
        "projects", "proposal_annotations", "proposal_partners",
        "proposal_project_links", "proposals", "record_observations",
        "record_presence", "staging_records", "sync_conflicts", "sync_cursors",
        "sync_links", "sync_outbox", "sync_targets",
    }
)


def make_engine(path: str | Path) -> Engine:
    db_path = Path(path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(f"sqlite:///{db_path.resolve().as_posix()}", future=True)

    @event.listens_for(engine, "connect")
    def _enable_foreign_keys(dbapi_conn, _record):  # pragma: no cover - exercised via SQLite
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    return engine


def make_readonly_engine(path: str | Path) -> Engine:
    """Engine that cannot modify the database (SQLite ``mode=ro``)."""
    db_path = Path(path).resolve()
    if not db_path.is_file():
        raise FileNotFoundError(f"Database not found: {db_path}")
    return create_engine(f"sqlite:///file:{db_path.as_posix()}?mode=ro&uri=true", future=True)


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False, future=True)


def _alembic_config(engine: Engine) -> Config:
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    # Alembic stores the URL in a configparser that uses %-interpolation.
    # SQLAlchemy percent-encodes the Windows drive-letter colon (``C:`` ->
    # ``C%3A``), and a bare ``%`` in a config value is interpreted as the
    # start of an interpolation variable. Escape every ``%`` as ``%%`` so
    # configparser stores the URL verbatim. (Windows only; harmless on POSIX.)
    url = engine.url.render_as_string(hide_password=False).replace("%", "%%")
    config.set_main_option("sqlalchemy.url", url)
    return config


def upgrade_db(engine: Engine) -> None:
    """Upgrade new and pre-Alembic databases to the current revision.

    Databases created by the original ``create_all`` MVP are recognized by their
    complete baseline table set and stamped at revision 0001 before upgrading.
    Unknown non-empty schemas are never stamped implicitly.
    """
    config = _alembic_config(engine)
    tables = frozenset(inspect(engine).get_table_names())
    if tables and "alembic_version" not in tables:
        if not LEGACY_TABLES.issubset(tables):
            missing = sorted(LEGACY_TABLES - tables)
            raise ConfigurationError(
                "Cannot migrate unrecognized non-empty database; "
                f"baseline tables missing: {', '.join(missing)}"
            )
        command.stamp(config, BASELINE_REVISION)
    command.upgrade(config, "head")


def _temporary_path(destination: Path) -> Path:
    descriptor, name = tempfile.mkstemp(
        prefix=f".{destination.name}.", suffix=".tmp", dir=destination.parent
    )
    os.close(descriptor)
    return Path(name)


def _check_integrity(path: Path) -> None:
    uri = f"file:{path.resolve().as_posix()}?mode=ro"
    connection = sqlite3.connect(uri, uri=True)
    try:
        rows = connection.execute("PRAGMA integrity_check").fetchall()
    finally:
        connection.close()
    if rows != [("ok",)]:
        messages = "; ".join(str(row[0]) for row in rows)
        raise ValueError(f"SQLite integrity check failed for {path}: {messages}")


def backup_database(source_path: str | Path, dest_path: str | Path) -> Path:
    source = Path(source_path)
    dest = Path(dest_path)
    if not source.is_file():
        raise FileNotFoundError(f"Database not found: {source}")
    if source.resolve() == dest.resolve():
        raise ValueError("Backup destination must differ from the source database")
    dest.parent.mkdir(parents=True, exist_ok=True)
    temporary = _temporary_path(dest)
    connection = sqlite3.connect(str(source))
    try:
        target = sqlite3.connect(str(temporary))
        try:
            with target:
                connection.backup(target)
        finally:
            target.close()
        _check_integrity(temporary)
        os.replace(temporary, dest)
    finally:
        connection.close()
        temporary.unlink(missing_ok=True)
    return dest


def restore_database(backup_path: str | Path, target_path: str | Path) -> Path:
    backup = Path(backup_path)
    target = Path(target_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    if not backup.is_file():
        raise FileNotFoundError(f"Backup not found: {backup}")
    _check_integrity(backup)
    temporary = _temporary_path(target)
    try:
        shutil.copy2(backup, temporary)
        _check_integrity(temporary)
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    return target