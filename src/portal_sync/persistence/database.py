"""Engine/session factory, schema upgrade, backup and restore."""
from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from .models import Base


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


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False, future=True)


def upgrade_db(engine: Engine) -> None:
    """Create or upgrade the schema.

    MVP: idempotent ``create_all``. Alembic-based versioned migrations are a
    planned follow-up (guide §5 acceptance criteria).
    """
    Base.metadata.create_all(engine)


def backup_database(source_path: str | Path, dest_path: str | Path) -> Path:
    source = Path(source_path)
    dest = Path(dest_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(str(source))
    try:
        target = sqlite3.connect(str(dest))
        try:
            with target:
                connection.backup(target)
        finally:
            target.close()
    finally:
        connection.close()
    return dest


def restore_database(backup_path: str | Path, target_path: str | Path) -> Path:
    backup = Path(backup_path)
    target = Path(target_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    if not backup.is_file():
        raise FileNotFoundError(f"Backup not found: {backup}")
    shutil.copy2(backup, target)
    return target