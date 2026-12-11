"""Moving the operator role between machines (owner decision 2026-12-11).

Exactly one writer at a time, but the writer may move (Mac <-> Windows).  Two pieces:

* the **stale-master guard** (``guard_not_stale``): before ``cycle``/``publish`` touch inbox or
  master, the master's last published ``seq`` (``publish_log``) is compared with the ``seq`` of the
  manifest in the shared folder.  Shared folder ahead -> refuse (exit 35).  Equal -> continue.
  Master ahead of the shared folder or manifest missing although something was published -> left to
  the existing preflight, which refuses as well (exit 30).  Empty ``publish_log`` and no manifest
  -> first run, continue.
* ``handover export`` / ``handover import``: online backup with integrity check, an append-only
  ``handover_log`` row (migration 0008), and a "handed over" mark (= last row is ``export``) that
  makes every writing command on the old machine refuse (exit 36).  Nothing is ever deleted: the
  replaced local master is kept as a timestamped file.
"""
from __future__ import annotations

import getpass
import os
import socket
import sqlite3
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from alembic.script import ScriptDirectory

from ..config import AppConfig, resolve_local_path
from ..errors import HandedOverError, HandoverError, PortalSyncError, StaleMasterError
from ..persistence import database
from ..publishing.files import now_iso
from ..publishing.minisign import KeyPair, load_secret_key
from .contract import CONTRACT_SCHEMA_VERSION
from .layout import SharedLayout, read_current
from .lock import FileLock
from .schema import current_revision, ensure_schema_current, head_revision, upgrade_message

HANDOVER_HINT = "take over with `portal-sync handover import <file>`"


@dataclass
class MasterState:
    last_seq: int | None = None  # last *published* seq
    pending_seq: int | None = None  # interrupted publish, completed by the next preflight
    handed_over: bool = False
    handed_over_at: str | None = None
    handed_over_host: str | None = None

    @property
    def known_seq(self) -> int | None:
        seqs = [s for s in (self.last_seq, self.pending_seq) if s is not None]
        return max(seqs) if seqs else None


def read_master_state(db_path: Path) -> MasterState:
    """Read-only look at a master; tolerant of databases that predate 0006/0008."""
    state = MasterState()
    uri = f"file:{Path(db_path).resolve().as_posix()}?mode=ro"
    con = sqlite3.connect(uri, uri=True)
    try:
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "publish_log" in tables:
            row = con.execute("SELECT MAX(seq) FROM publish_log WHERE status='published'").fetchone()
            state.last_seq = row[0]
            row = con.execute("SELECT MAX(seq) FROM publish_log WHERE status='pending'").fetchone()
            state.pending_seq = row[0]
        if "handover_log" in tables:
            row = con.execute(
                "SELECT event, at, host FROM handover_log ORDER BY id DESC LIMIT 1").fetchone()
            if row is not None and row[0] == "export":
                state.handed_over, state.handed_over_at, state.handed_over_host = True, row[1], row[2]
    finally:
        con.close()
    return state


def ensure_not_handed_over(db_path: Path) -> None:
    """Refuse every writing command on a master that was handed over (no-op if it is missing)."""
    if not Path(db_path).is_file():
        return
    state = read_master_state(db_path)
    if state.handed_over:
        raise HandedOverError(
            f"this master was handed over to another machine ({state.handed_over_host}, "
            f"{state.handed_over_at}) and must not be used any more; {HANDOVER_HINT} "
            "or, to get this machine's role back, import a newer backup from the other machine"
        )


@dataclass
class SharedComparison:
    kind: str  # equal | master_unpublished | shared_ahead | master_ahead | shared_empty | first_run | unverifiable | unreachable
    master_seq: int | None
    shared_seq: int | None = None
    detail: str = ""

    def message(self) -> str:
        m, s = self.master_seq, self.shared_seq
        return {
            "equal": f"in step with the shared folder (seq {s})",
            "first_run": "first run: no publication yet, shared folder has no manifest",
            "shared_ahead": (f"this master is behind: the shared folder has seq {s}, this master "
                             f"last published {m if m is not None else 'nothing'} - {HANDOVER_HINT}"),
            "master_unpublished": (
                f"the shared folder has seq {s} but this master never published: it is not the "
                "one that published (hand-over from the machine that did, or `portal-sync recover`); "
                "the first cycle will refuse"),
            "master_ahead": (f"this master is ahead of the shared folder (last published {m}, "
                             f"shared folder has seq {s}): the shared folder was restored from an "
                             "older state; the first cycle will refuse until this is clarified"),
            "shared_empty": (f"shared folder has no manifest although this master last published "
                             f"{m}: not synced yet or deleted; the first cycle will refuse"),
            "unverifiable": f"current manifest cannot be verified ({self.detail}); cycle will refuse",
            "unreachable": f"shared folder not reachable ({self.detail})",
        }[self.kind]


def compare_with_shared(state: MasterState, layout: SharedLayout, pair: KeyPair) -> SharedComparison:
    master = state.known_seq
    if not layout.root_reachable():
        return SharedComparison("unreachable", master, detail=str(layout.root))
    current = read_current(layout, pair.public_key_file(), check_snapshot=False)
    if current.status == "absent":
        return SharedComparison("first_run" if master is None else "shared_empty", master)
    if not current.ok:
        return SharedComparison("unverifiable", master, detail=f"{current.status}: {current.detail}")
    shared = current.manifest["seq"]
    if master is None:  # a manifest exists, this master never published: preflight points to recover
        return SharedComparison("master_unpublished", master, shared)
    if shared > master:
        return SharedComparison("shared_ahead", master, shared)
    if shared < master:
        return SharedComparison("master_ahead", master, shared)
    return SharedComparison("equal", master, shared)


def guard_not_stale(db_path: Path, layout: SharedLayout, pair: KeyPair) -> SharedComparison:
    """Run first in ``cycle``/``publish``: refuse (exit 35) if the shared folder is ahead."""
    result = compare_with_shared(read_master_state(db_path), layout, pair)
    if result.kind == "shared_ahead":
        raise StaleMasterError(result.message())
    return result


def _identity() -> tuple[str, str]:
    try:
        who = getpass.getuser()
    except Exception:  # noqa: BLE001 - no login name in some service contexts
        who = "unknown"
    return socket.gethostname(), who


def _shared_pair(cfg: AppConfig) -> tuple[SharedLayout | None, KeyPair | None, str]:
    """Layout and key for the shared-folder comparison, or why they are not available."""
    if cfg.shared is None:
        return None, None, "[shared] is not configured"
    try:
        pair = load_secret_key(cfg.shared.signing_key_path())
    except (OSError, PortalSyncError, ValueError) as exc:
        return None, None, f"signing key not usable ({exc})"
    return SharedLayout(cfg.shared.root_path(), cfg.shared.subfolder), pair, ""


def _inside(path: Path, folder: Path) -> bool:
    try:
        Path(os.path.abspath(path)).relative_to(Path(os.path.abspath(folder)))
        return True
    except ValueError:
        return False


# ------------------------------------------------------------------------------ export ---------
@dataclass
class ExportResult:
    dest: Path
    last_seq: int | None
    lines: list[str] = field(default_factory=list)


def _append_event(db: Path, event: str, last_seq: int | None, note: str | None = None) -> None:
    host, who = _identity()
    con = sqlite3.connect(str(db))
    try:
        with con:
            con.execute(
                "INSERT INTO handover_log (event, at, host, operator, last_seq, note) "
                "VALUES (?,?,?,?,?,?)", (event, now_iso(), host, who, last_seq, note))
    finally:
        con.close()


def export_handover(cfg: AppConfig, dest: Path, *, lock_path: Path | None = None) -> ExportResult:
    dest = Path(dest)
    master = cfg.database_path()
    if not master.is_file():
        raise HandoverError(f"master database not found: {master}")
    if dest.exists():
        raise HandoverError(f"{dest} already exists; choose a new file name (nothing is overwritten)")
    if cfg.shared is not None and _inside(dest, cfg.shared.root_path()):
        raise HandoverError("the hand-over file must not be written into the shared folder; "
                            "use a USB stick or a private folder")
    with FileLock(lock_path or resolve_local_path("runtime/cycle.lock")):  # LockError if held
        ensure_not_handed_over(master)
        ensure_schema_current(master)  # exit 2: `portal-sync db upgrade` first (no silent migration)
        state = read_master_state(master)
        lines: list[str] = []
        layout, pair, why = _shared_pair(cfg)
        if layout is None:
            lines.append(f"warning: no shared-folder check ({why})")
        else:
            comparison = guard_not_stale(master, layout, pair)  # exit 35 if behind
            lines.append(f"shared folder: {comparison.message()}")
            if comparison.kind not in ("equal", "first_run"):
                lines.append("warning: resolve this before the other machine publishes")
        if state.pending_seq is not None:
            raise HandoverError(
                f"an interrupted publish (seq {state.pending_seq}) is pending; run `portal-sync "
                "publish` first, then export")
        _append_event(master, "export", state.last_seq, f"exported to {dest.name}")
        try:
            database.backup_database(master, dest)  # online backup + integrity check
        except Exception:
            _append_event(master, "export_aborted", state.last_seq, "backup failed")
            raise
        lines.append(f"hand-over file written: {dest}")
        lines.append("this master is now marked HANDED OVER; cycle/publish/import-json/fetch "
                     "refuse here until a newer master is imported")
        return ExportResult(dest, state.last_seq, lines)


# ------------------------------------------------------------------------------ import ---------
@dataclass
class ImportResult:
    target: Path
    kept_old: Path | None
    comparison: SharedComparison | None
    lines: list[str] = field(default_factory=list)


def _known_revisions() -> tuple[set[str], str]:
    script = ScriptDirectory(str(database.MIGRATIONS_DIR))
    return {r.revision for r in script.walk_revisions()}, script.get_current_head()


def import_handover(cfg: AppConfig, source: Path, *, replace_local: bool = False,
                    lock_path: Path | None = None) -> ImportResult:
    source = Path(source)
    master = cfg.database_path()
    if not source.is_file():
        raise HandoverError(f"hand-over file not found: {source}")
    lines: list[str] = []
    with FileLock(lock_path or resolve_local_path("runtime/cycle.lock")):
        existing = master.is_file()
        if existing and not replace_local and not read_master_state(master).handed_over:
            raise HandoverError(
                f"a local master exists at {master} and is not marked handed over; refusing to "
                "replace it. Check that it is not the current one, then use --replace-local "
                "(the old file is kept as a timestamped backup)")
        master.parent.mkdir(parents=True, exist_ok=True)
        descriptor, name = tempfile.mkstemp(prefix=".handover-import.", suffix=".tmp", dir=master.parent)
        os.close(descriptor)
        staging = Path(name)
        engine = None
        try:
            try:
                database.restore_database(source, staging)  # integrity check, copy
            except (ValueError, sqlite3.DatabaseError) as exc:
                raise HandoverError(f"hand-over file is not a usable database: {exc}") from exc
            _verify_revision(staging)
            revision_before = current_revision(staging)
            engine = database.make_engine(staging)
            database.upgrade_db(engine)  # purpose of the import: bring an older master to head
            engine.dispose()
            engine = None
            lines.append(upgrade_message(revision_before, head_revision()))
            user_version = _user_version(staging)
            if user_version != CONTRACT_SCHEMA_VERSION:
                raise HandoverError(
                    f"hand-over file has contract user_version {user_version}, expected "
                    f"{CONTRACT_SCHEMA_VERSION}")
            before = read_master_state(staging)
            if not before.handed_over:
                lines.append("warning: the file was not made by `handover export` (no hand-over "
                             "mark); accepted, the stale guard still compares seq values")
            _append_event(staging, "import", before.last_seq, f"imported from {source.name}")
            database._check_integrity(staging)
            kept = None
            if existing:
                kept = master.with_name(f"{master.name}.before-import-{now_iso().replace(':', '')}")
                database.backup_database(master, kept)
                lines.append(f"previous local master kept as {kept}")
            os.replace(staging, master)
        finally:
            if engine is not None:
                engine.dispose()
            staging.unlink(missing_ok=True)
    lines.append(f"master imported: {master} (last published seq "
                 f"{before.last_seq if before.last_seq is not None else 'none'})")
    comparison = None
    layout, pair, why = _shared_pair(cfg)
    if layout is None:
        lines.append(f"warning: shared folder not checked ({why}); the guard checks on the first cycle")
    else:
        comparison = compare_with_shared(read_master_state(master), layout, pair)
        prefix = "warning: " if comparison.kind in ("unreachable", "unverifiable") else ""
        lines.append(f"{prefix}shared folder: {comparison.message()}")
        if comparison.kind == "unreachable":
            lines.append("the guard checks on the first cycle")
    return ImportResult(master, kept, comparison, lines)


def _user_version(path: Path) -> int:
    con = sqlite3.connect(str(path))
    try:
        return con.execute("PRAGMA user_version").fetchone()[0]
    finally:
        con.close()


def _verify_revision(path: Path) -> None:
    con = sqlite3.connect(str(path))
    try:
        try:
            row = con.execute("SELECT version_num FROM alembic_version").fetchone()
        except sqlite3.DatabaseError as exc:
            raise HandoverError("hand-over file has no alembic_version: not a master database") from exc
    finally:
        con.close()
    known, head = _known_revisions()
    if row is None or row[0] not in known:
        raise HandoverError(
            f"hand-over file is at schema revision {row[0] if row else None}, unknown to this "
            f"version (head {head}); update portal-sync on this machine first")
