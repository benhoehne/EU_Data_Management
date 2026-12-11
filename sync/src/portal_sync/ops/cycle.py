"""``portal-sync cycle`` / ``publish`` (plan A6/A8): one locked run through phases 0-8.

Phase failures: 0 preflight, 5 build, 6 guards, 7 publish stop the run (exit code of the error
class).  Phase 1 problems with single files are warnings.  Phase 2 (fetch) failure is reported and
the run continues with an ingest-only publish.  ``--dry-run`` works on a temporary copy of the
master and never writes to the master or the shared folder.
"""
from __future__ import annotations

import os
import shutil
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import text

from ..config import AppConfig, resolve_local_path
from ..errors import ConfigurationError, PortalSyncError
from ..persistence import database
from ..publishing.files import atomic_write, now_iso
from ..publishing.minisign import load_secret_key
from . import changesets
from . import publish as pub
from .build import build_snapshot, content_hash
from .guards import raise_on_failure, run_guards
from .handover import ensure_not_handed_over, guard_not_stale
from .layout import SharedLayout, fetch_local
from .lock import FileLock
from .matching_hooks import MatchingHooks, load_hooks
from .schema import ensure_schema_current

PHASE_NAMES = {
    0: "preflight", 1: "ingest", 2: "fetch", 3: "matching", 4: "lists",
    5: "build", 6: "guards", 7: "publish", 8: "tidy",
}
PUBLISH_ONLY = (0, 5, 6, 7)
BACKUP_KEEP = 10

Fetcher = Callable[..., str]


@dataclass
class PhaseResult:
    number: int
    status: str  # ok | skipped | warning | failed
    detail: str = ""


@dataclass
class CycleReport:
    dry_run: bool
    phases: list[PhaseResult] = field(default_factory=list)
    exit_code: int = 0
    manifest: dict | None = None
    details: dict[int, list[str]] = field(default_factory=dict)

    @property
    def lines(self) -> list[str]:
        return [ln for n in sorted(self.details) for ln in self.details[n]]

    def detail(self, number: int, *lines: str) -> None:
        self.details.setdefault(number, []).extend(lines)

    def add(self, number: int, status: str, detail: str = "") -> None:
        self.phases.append(PhaseResult(number, status, detail))

    def render(self) -> str:
        out = [f"portal-sync run report ({'DRY RUN' if self.dry_run else 'live'})"]
        for p in self.phases:
            out.append(f"  phase {p.number} {PHASE_NAMES[p.number]:<10} {p.status:<8} {p.detail}")
            out.extend(f"      {ln.strip()}" for ln in self.details.get(p.number, []))
        out.append(f"exit code: {self.exit_code}")
        return "\n".join(out)


def parse_until(value: str | int | None) -> int:
    if value is None:
        return 8
    if isinstance(value, int) or str(value).isdigit():
        number = int(value)
    else:
        names = {v: k for k, v in PHASE_NAMES.items()}
        if str(value) not in names:
            raise ConfigurationError(f"--until: unknown phase {value!r}")
        number = names[str(value)]
    if number not in PHASE_NAMES:
        raise ConfigurationError("--until must be a phase 0..8")
    return number


def _archive_dir(archive_dir: Path | None) -> Path:
    return archive_dir or resolve_local_path("runtime/changesets")


def run_cycle(
    cfg: AppConfig,
    *,
    fetch: bool = False,
    dry_run: bool = False,
    until: int = 8,
    only_publish: bool = False,
    fetcher: Fetcher | None = None,
    hooks: MatchingHooks | None = None,
    fault: Callable[[str], None] | None = None,
    lock_path: Path | None = None,
    archive_dir: Path | None = None,
    backup_dir: Path | None = None,
    work_root: Path | None = None,
) -> CycleReport:
    if cfg.shared is None:
        raise ConfigurationError("[shared] section missing in the config (see config.example.toml)")
    shared = cfg.shared
    report = CycleReport(dry_run=dry_run)
    wanted = set(PUBLISH_ONLY) if only_publish else set(PHASE_NAMES)
    if not fetch:
        wanted.discard(2)
    wanted = {n for n in wanted if n <= until}
    hooks = hooks or load_hooks()
    layout = SharedLayout(shared.root_path(), shared.subfolder)
    master = cfg.database_path()
    if not master.is_file():
        raise ConfigurationError(f"master database not found: {master}")
    pair = load_secret_key(shared.signing_key_path())

    def skip(n: int, why: str) -> None:
        report.add(n, "skipped", why)

    with FileLock(lock_path or resolve_local_path("runtime/cycle.lock")):
        # Operator-role guards: before anything touches the master, inbox or shared folder.
        ensure_not_handed_over(master)  # exit 36
        ensure_schema_current(master)  # exit 2: `portal-sync db upgrade` first
        guard_not_stale(master, layout, pair)  # exit 35: shared folder is ahead of this master
        work_root = work_root or resolve_local_path("runtime/tmp")
        work_root.mkdir(parents=True, exist_ok=True)
        workdir = Path(tempfile.mkdtemp(prefix="cycle-", dir=work_root))
        engine = None
        try:
            if dry_run:
                work_db = workdir / "master-copy.sqlite3"
                database.backup_database(master, work_db)
            else:
                work_db = master
            engine = database.make_engine(work_db)
            database.upgrade_db(engine)
            factory = database.make_session_factory(engine)
            return _run(report, cfg, layout, pair, factory, work_db, workdir, wanted, fetch,
                        dry_run, fetcher, hooks, fault, archive_dir, backup_dir, skip)
        except PortalSyncError as exc:
            _fail(report, exc)
            return report
        finally:
            if engine is not None:
                engine.dispose()
            shutil.rmtree(workdir, ignore_errors=True)


def _fail(report: CycleReport, exc: PortalSyncError) -> None:
    done = {p.number for p in report.phases}
    current = next((n for n in PHASE_NAMES if n not in done), 0)
    report.add(current, "failed", f"[{exc.code}] {exc}")
    report.exit_code = exc.exit_code


def _run(report, cfg, layout, pair, factory, work_db, workdir, wanted, fetch, dry_run,
         fetcher, hooks, fault, archive_dir, backup_dir, skip) -> CycleReport:
    shared = cfg.shared
    ingest = None
    state = None
    built = None
    fetch_error: PortalSyncError | None = None
    previous_local = None

    with factory() as session:
        # ---- 0 preflight
        if 0 in wanted:
            result = pub.preflight(session, layout, pair, resume=not dry_run)
            state = result.state
            if not dry_run:
                backups = backup_dir or resolve_local_path("runtime/backup")
                dest = database.backup_database(
                    work_db, backups / f"cycle-{now_iso().replace(':', '')}.sqlite3")
                for old in sorted(backups.glob("cycle-*.sqlite3"))[:-BACKUP_KEEP]:
                    old.unlink(missing_ok=True)
                note = f"backup {dest.name}"
            else:
                note = "dry run: no backup, working on a copy"
            if result.resumed:
                note += f"; {result.resumed}"
            report.add(0, "ok", f"manifest {state.status}; {note}")
        else:
            skip(0, "not requested")
        # ---- 1 ingest
        if 1 in wanted:
            ingest = changesets.ingest_inbox(
                session, layout, quarantine_hours=shared.changeset_quarantine_hours, hooks=hooks)
            bad = [f for f in ingest.files if f.status in ("error", "pending", "rejected")]
            report.add(1, "warning" if bad else "ok", ingest.summary())
            for f in bad:
                report.detail(1, f"{f.status}: {f.path.name}: {f.reason}")
            from .held import open_count

            n_held = open_count(session)
            if n_held:
                report.detail(1, f"held: {n_held} open (run `portal-sync conflicts list`)")
        else:
            skip(1, "not requested")
        # ---- 2 fetch
        if 2 in wanted:
            if fetcher is None:
                raise ConfigurationError("fetch requested but no fetcher available")
            try:
                report.add(2, "ok", fetcher(factory) or "")
            except PortalSyncError as exc:
                fetch_error = exc
                report.add(2, "warning", f"[{exc.code}] {exc}; continuing with ingest-only publish")
        else:
            skip(2, "use --fetch")
        # ---- 3 matching
        if 3 in wanted:
            if hooks.generate_candidates:
                summary = hooks.generate_candidates(session, at=now_iso())
                session.commit()
                detail = f"candidates: {summary}" if summary else "candidates generated"
            else:
                detail = "matching module not available: no-op"
            open_rows = session.execute(text(
                "SELECT kind, COUNT(*) FROM match_candidates WHERE status='open' GROUP BY kind"
            )).all()
            report.add(3, "ok", detail + "; open: " + (
                ", ".join(f"{k}={n}" for k, n in open_rows) or "none"))
        else:
            skip(3, "not requested")
        if 4 in wanted:
            skip(4, "Phase C not enabled")
        # ---- 5 build
        if 5 in wanted:
            session.commit()
            built = build_snapshot(work_db, workdir / "snapshot.sqlite3")
            report.add(5, "ok", f"{built.records} records, {built.field_values} user values, "
                                f"{built.size} bytes")
        else:
            skip(5, "not requested")
        # ---- 6 guards
        if 6 in wanted and built is not None:
            if state is not None and state.ok:
                previous_local = fetch_local(
                    layout.snapshot_path(state.manifest["snapshot"]), workdir / "previous.sqlite3")
            results = run_guards(
                built.path, previous_local, shrink_ratio=cfg.import_.shrink_ratio,
                size_tolerance=shared.size_tolerance,
                previous_size=state.manifest["size"] if state is not None and state.ok else None)
            report.detail(6, *(
                f"guard {r.name}: {'ok' if r.ok else 'FAILED'} - {r.detail}" for r in results))
            raise_on_failure(results)
            report.add(6, "ok", f"{len(results)} guards passed")
        else:
            skip(6, "not requested")
        # ---- 7 publish
        if 7 in wanted and built is not None:
            if dry_run:
                skip(7, "dry run")
            elif (state is not None and state.ok
                  and state.manifest.get("min_app_version") == shared.min_app_version
                  and _unchanged(built, state, layout, workdir, previous_local)):
                skip(7, f"nothing changed since seq {state.manifest['seq']}")
            else:
                manifest = pub.publish(
                    session, layout, pair, built, state, min_app_version=shared.min_app_version,
                    keep_snapshots=shared.keep_snapshots, fault=fault)
                report.manifest = manifest
                report.add(7, "ok", f"published seq {manifest['seq']} ({manifest['snapshot']})")
        else:
            skip(7, "not requested")
        # ---- 8 tidy
        if 8 in wanted and not dry_run and ingest is not None:
            moved = tidy(layout, ingest, _archive_dir(archive_dir))
            pub.cleanup_stale_tmp(layout)
            report.add(8, "ok", f"{moved} changeset file(s) moved to the local archive")
        else:
            skip(8, "dry run" if dry_run else "not requested")

    if fetch_error is not None:
        report.exit_code = fetch_error.exit_code
    return report


def _unchanged(built, state, layout, workdir, previous_local) -> bool:
    """Nothing to publish: identical bytes, or identical content (a master rebuilt by ``recover``
    produces the same tables with different file bytes)."""
    if built.sha256 == state.manifest["sha256"]:
        return True
    if previous_local is None:
        previous_local = fetch_local(
            layout.snapshot_path(state.manifest["snapshot"]), workdir / "previous.sqlite3")
    return built.content_hash == content_hash(previous_local)


def tidy(layout: SharedLayout, ingest: changesets.IngestResult, archive: Path) -> int:
    """Phase 8: copy processed files to the local archive, then remove them from inbox/."""
    moved = 0
    for outcome in ingest.files:
        if outcome.disposition == "leave":
            continue
        data = outcome.path.read_bytes()
        stem = outcome.changeset_id or outcome.sha256[:16]
        target = archive / f"{stem}.json"
        if target.exists() and target.read_bytes() != data:
            target = archive / f"{stem}-{outcome.sha256[:8]}.json"
        atomic_write(target, data)
        if outcome.disposition == "reject":
            rejected = layout.inbox_rejected / outcome.path.name
            atomic_write(rejected, data)
            atomic_write(rejected.with_name(rejected.name + ".reason.txt"),
                         (outcome.reason or "").encode("utf-8"))
        os.unlink(outcome.path)
        moved += 1
    return moved
