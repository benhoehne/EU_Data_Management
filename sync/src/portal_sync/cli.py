"""Command-line interface (guide §12)."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Annotated

import typer

from .acquisition.browser import BrowserAcquirer
from .acquisition.json_file import acquire_from_file
from .adapters.excel import export_excel
from .config import AppConfig, load_config, resolve_local_path
from .conflicts_cli import conflicts_app
from .domain.entities import ALL_ENTITY_TYPES, entity_type_from
from .errors import ConfigurationError, PortalSyncError, SourceSchemaChangedError, StaleMasterError
from .fields_cli import fields_app
from .matches_cli import matches_app
from .persistence import database
from .services.ingest import ingest_payload
from .services.parser import describe_shape
from .services.report import format_changes, format_outcome
from .teams_cli import teams_app

app = typer.Typer(
    name="portal-sync",
    help="EU Funding & Tenders Portal -> SQLite sync",
    no_args_is_help=True,
)
db_app = typer.Typer(help="Database lifecycle commands", no_args_is_help=True)
export_app = typer.Typer(help="Export commands", no_args_is_help=True)
auth_app = typer.Typer(help="Authentication commands", no_args_is_help=True)
sync_app = typer.Typer(help="Microsoft Lists sync commands", no_args_is_help=True)

app.add_typer(db_app, name="db")
app.add_typer(export_app, name="export")
app.add_typer(auth_app, name="auth")
app.add_typer(sync_app, name="sync")
app.add_typer(matches_app, name="matches")
app.add_typer(fields_app, name="fields")
app.add_typer(teams_app, name="teams")
app.add_typer(conflicts_app, name="conflicts")

ConfigOpt = Annotated[str | None, typer.Option("--config", "-c", help="Path to TOML config file")]


def _load_config(path: str | None) -> AppConfig:
    try:
        return load_config(path)
    except PortalSyncError as exc:
        typer.echo(f"configuration error: {exc}", err=True)
        raise typer.Exit(code=exc.exit_code) from exc


def _guard_write(cfg: AppConfig) -> None:
    """Operator guards before a command writes the master: 36, then 2, then 35 (no auto-migrate)."""
    from .ops.write_guards import guard_master_write

    try:
        guard_master_write(cfg, note=lambda line: typer.echo(line, err=True))
    except PortalSyncError as exc:
        typer.echo(f"error [{exc.code}]: {exc}", err=True)
        raise typer.Exit(code=exc.exit_code) from exc


def _guard_read(cfg: AppConfig) -> None:
    from .ops.write_guards import guard_master_read

    try:
        guard_master_read(cfg)
    except PortalSyncError as exc:
        typer.echo(f"error [{exc.code}]: {exc}", err=True)
        raise typer.Exit(code=exc.exit_code) from exc


@app.command()
def doctor(config: ConfigOpt = None) -> None:
    """Diagnose configuration, database and optional dependencies."""
    cfg = _load_config(config)
    typer.echo(f"config: organisation_id={cfg.portal.organisation_id}")
    for name in ("proposal_list", "proposal_export", "project_list", "project_export"):
        typer.echo(f"  {name}: {cfg.portal.endpoint(name)}")

    exit_code = 0
    from .ops.schema import ensure_schema_current

    db_path = cfg.database_path()
    try:
        if not db_path.is_file():
            raise ConfigurationError(
                f"database not found: {db_path}; run `portal-sync db upgrade` to create it")
        engine = database.make_readonly_engine(db_path)
        try:
            with engine.connect() as connection:
                connection.exec_driver_sql("SELECT count(*) FROM sqlite_master").fetchone()
        finally:
            engine.dispose()
        ensure_schema_current(db_path)
        typer.echo(f"database: ok ({cfg.database.path})")
    except PortalSyncError as exc:
        typer.echo(f"database: error: {exc}", err=True)
        exit_code = exc.exit_code
    except Exception as exc:  # noqa: BLE001 - doctor is deliberately diagnostic
        typer.echo(f"database: error: cannot open {cfg.database.path}: {exc}", err=True)
        exit_code = 2

    optional = {}
    for module in ("playwright",):
        try:
            __import__(module)
            optional[module] = "installed"
        except ImportError:
            optional[module] = "missing"
    typer.echo("optional: " + ", ".join(f"{key}={value}" for key, value in optional.items()))
    if exit_code:
        raise typer.Exit(code=exit_code)


@app.command()
def backup(
    dest: Annotated[str, typer.Argument(help="Backup file to write")],
    config: ConfigOpt = None,
) -> None:
    """Back up the database using SQLite's online backup API."""
    cfg = _load_config(config)
    result = database.backup_database(cfg.database_path(), dest)
    typer.echo(f"backup written: {result}")


@app.command()
def import_json(
    entity: Annotated[str, typer.Option("--entity", help="proposals or projects")],
    file: Annotated[Path, typer.Option("--file", help="JSON file with the export envelope")],
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Plan only; do not write")] = False,
    config: ConfigOpt = None,
) -> None:
    """Import an offline JSON export into the staging/delta pipeline."""
    cfg = _load_config(config)
    _guard_write(cfg)
    try:
        entity_type = entity_type_from(entity)
        acquired = acquire_from_file(file, entity_type)

        engine = database.make_engine(cfg.database_path())
        factory = database.make_session_factory(engine)
        with factory() as session:
            outcome = ingest_payload(
                session, entity_type, acquired.payload, cfg, dry_run=dry_run
            )
        typer.echo(format_outcome(outcome))
        if dry_run:
            typer.echo("dry-run: no business data was changed")
    except (PortalSyncError, ValueError) as exc:
        typer.echo(f"error: {exc}", err=True)
        code = getattr(exc, "exit_code", 1)
        raise typer.Exit(code=code) from exc


@app.command()
def ui(
    port: Annotated[int | None, typer.Option("--port", help="Port to use instead of ui.port from the config")] = None,
    open_browser: Annotated[
        bool, typer.Option("--open/--no-open", help="Open the explorer in your browser")
    ] = True,
    config: ConfigOpt = None,
) -> None:
    """Start the local, read-only data explorer (bound to 127.0.0.1 only)."""
    import importlib.util
    import threading
    import webbrowser

    cfg = _load_config(config)
    if importlib.util.find_spec("fastapi") is None or importlib.util.find_spec("uvicorn") is None:
        typer.echo("error: the UI needs `pip install -e '.[ui]'`", err=True)
        raise typer.Exit(code=2)
    if port is not None:
        cfg.ui.port = port
    _guard_read(cfg)  # read-only explorer: never migrates; schema behind -> exit 2 `db upgrade`
    try:
        from zoneinfo import ZoneInfo

        ZoneInfo(cfg.ui.timezone)
    except PortalSyncError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(code=exc.exit_code) from exc
    except Exception as exc:
        typer.echo(f"error: cannot start the explorer: {exc}", err=True)
        raise typer.Exit(code=2) from exc

    import uvicorn

    from .web.app import create_app

    url = f"http://127.0.0.1:{cfg.ui.port}/"
    typer.echo(f"Explorer: {url}  (read-only, local only; Ctrl+C to stop)")
    if open_browser:
        threading.Timer(1.0, webbrowser.open, args=(url,)).start()
    uvicorn.run(create_app(cfg), host="127.0.0.1", port=cfg.ui.port, log_level="warning")


@app.command()
def changes(run_id: str, config: ConfigOpt = None) -> None:
    """List change events recorded for an import run."""
    cfg = _load_config(config)
    engine = database.make_engine(cfg.database_path())
    factory = database.make_session_factory(engine)
    with factory() as session:
        typer.echo(format_changes(session, run_id))


@app.command("identity-report")
def identity_report(config: ConfigOpt = None) -> None:
    """Read-only proposal identity analysis over retained raw exports (counts and shapes only).

    Needs `retain_raw_exports = true` at import time. Never prints record content and
    opens the database read-only. Evidence for decision D1 (plan v2, step A1).
    """
    from sqlalchemy.exc import OperationalError

    from .services import identity_report as ir

    cfg = _load_config(config)
    try:
        engine = database.make_readonly_engine(cfg.database_path())
    except FileNotFoundError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(code=2) from exc
    try:
        factory = database.make_session_factory(engine)
        with factory() as session:
            runs, without = ir.load_runs(session, cfg.portal.organisation_id)
    except OperationalError as exc:
        typer.echo("error: database has no import history yet (run `db upgrade` and import)", err=True)
        raise typer.Exit(code=2) from exc
    finally:
        engine.dispose()
    if not runs:
        typer.echo(ir.NO_RETAINED_MESSAGE, err=True)
        if without:
            typer.echo(f"({without} successful proposal run(s) exist without retained payload)", err=True)
        raise typer.Exit(code=3)
    report = ir.analyse(runs)
    report.runs_without_payload = without
    typer.echo(ir.format_report(report))


@db_app.command()
def upgrade(config: ConfigOpt = None) -> None:
    """Create or upgrade the database schema."""
    from .ops.schema import current_revision, head_revision, upgrade_message

    cfg = _load_config(config)
    path = cfg.database_path()
    before = current_revision(path) if path.is_file() else None
    engine = database.make_engine(path)
    database.upgrade_db(engine)
    engine.dispose()
    typer.echo(upgrade_message(before, head_revision()))
    typer.echo(f"schema ready: {path}")


@db_app.command("rebuild-partners")
def rebuild_partners_command(config: ConfigOpt = None) -> None:
    """Re-derive partner rows from retained payloads (business data stays untouched).

    Run after an update of the partner mapping. Needs `retain_raw_exports = true`
    at the time of the original import; records without a payload are reported.
    """
    from .services.rebuild import rebuild_partners

    cfg = _load_config(config)
    _guard_write(cfg)
    engine = database.make_engine(cfg.database_path())
    factory = database.make_session_factory(engine)
    with factory() as session:
        results = rebuild_partners(
            session,
            cfg.portal.organisation_id,
            retain_raw_exports=cfg.import_.retain_raw_exports,
        )
    for result in results:
        typer.echo(
            f"{result.entity_type.value}: rebuilt {result.rebuilt}, "
            f"skipped (no retained payload) {result.skipped_no_payload}"
        )


@db_app.command("backup")
def db_backup(dest: str, config: ConfigOpt = None) -> None:
    """Back up the database (alias of the top-level backup command)."""
    cfg = _load_config(config)
    result = database.backup_database(cfg.database_path(), dest)
    typer.echo(f"backup written: {result}")


@db_app.command()
def restore(source: str, config: ConfigOpt = None) -> None:
    """Restore a backup over the configured database path."""
    import shutil

    from .ops.handover import ensure_not_handed_over
    from .ops.lock import FileLock
    from .ops.schema import UPGRADE_HINT, current_revision, head_revision
    from .publishing.files import now_iso

    cfg = _load_config(config)
    target = cfg.database_path()
    src = Path(source)
    try:
        with FileLock(resolve_local_path("runtime/cycle.lock")):
            ensure_not_handed_over(target)  # exit 36: do not overwrite a handed-over master
            if not src.is_file():
                raise PortalSyncError(f"backup not found: {src}")
            try:
                database._check_integrity(src)  # refuse a damaged file before touching the master
            except (ValueError, sqlite3.DatabaseError) as exc:
                raise PortalSyncError(f"backup is not a usable database, master untouched: {exc}") from exc
            kept = None
            if target.is_file():
                kept = target.with_name(f"{target.name}.before-restore-{now_iso().replace(':', '')}")
                shutil.copy2(target, kept)
            database.restore_database(src, target)
    except PortalSyncError as exc:
        code = exc.exit_code if exc.code != "UNKNOWN" else 2
        typer.echo(f"error [{exc.code}]: {exc}", err=True)
        raise typer.Exit(code=code) from exc
    if kept is not None:
        typer.echo(f"previous master kept as {kept}")
    typer.echo(f"restored: {target}")
    try:
        if current_revision(target) != head_revision():
            typer.echo(f"note: the restored database is not at the current schema; {UPGRADE_HINT}")
    except sqlite3.DatabaseError:
        pass


@export_app.command()
def excel(
    out: str = typer.Argument(..., help="Output .xlsx path"),
    profile: str = typer.Option("standard", "--profile", help="Export profile"),
    mode: str = typer.Option("snapshot", "--mode", help="snapshot or delta"),
    config: ConfigOpt = None,
) -> None:
    """Write a full snapshot or latest-state delta with a change sheet."""
    cfg = _load_config(config)
    _guard_write(cfg)  # the export records its state in the master
    try:
        engine = database.make_engine(cfg.database_path())
        factory = database.make_session_factory(engine)
        with factory() as session:
            result = export_excel(
                session,
                out,
                profile=profile,
                mode=mode,
                organisation_key=cfg.portal.organisation_id,
            )
    except PortalSyncError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(code=exc.exit_code) from exc
    typer.echo(
        f"Excel {result.mode} written: {result.path} "
        f"({result.row_count} rows, run {result.run_id})"
    )


@auth_app.command()
def discover(
    out: Annotated[
        Path | None,
        typer.Option(
            "--out",
            help="Where to write the recording (JSON, mode 0600); "
            "default: <sync>/runtime/discovery/portal_flow.json",
        ),
    ] = None,
    config: ConfigOpt = None,
) -> None:
    """Record clicks, navigation and API calls while you reach the exports by hand.

    The recording contains control labels and sanitised URLs only (no response
    bodies, headers, cookies, form values or table-row text) and is meant to
    build verified UI automation. Review it before sharing it.
    """
    import asyncio
    import importlib.util

    from .acquisition.discover import run_discovery

    cfg = _load_config(config)
    if out is None:
        out = resolve_local_path("runtime/discovery/portal_flow.json")
    organisation_id = cfg.portal.organisation_id.strip()
    if not organisation_id or organisation_id.startswith("<"):
        typer.echo("error: portal.organisation_id is not set in your local config", err=True)
        raise typer.Exit(code=2)
    if importlib.util.find_spec("playwright") is None:
        typer.echo("error: playwright is not installed (pip install -e '.[browser]')", err=True)
        raise typer.Exit(code=22)
    try:
        recorder = asyncio.run(run_discovery(cfg, typer.echo, out))
    except PortalSyncError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(code=exc.exit_code) from exc
    kinds: dict[str, int] = {}
    for event in recorder.events:
        kinds[event["kind"]] = kinds.get(event["kind"], 0) + 1
    typer.echo(f"recording written: {out}")
    typer.echo("events: " + ", ".join(f"{k}={v}" for k, v in sorted(kinds.items())))
    matched = sorted(e.value for e in recorder.exports_matched)
    typer.echo(f"export endpoints seen: {', '.join(matched) if matched else 'none'}")


@auth_app.command()
def login(config: ConfigOpt = None) -> None:
    """Open the persistent browser profile so you can log in to EU Login."""
    cfg = _load_config(config)
    try:
        BrowserAcquirer(cfg, notify=typer.echo).login()
    except PortalSyncError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(code=exc.exit_code) from exc
    typer.echo("Browser closed; the session is kept in the browser profile.")


@app.command()
def fetch(
    entity: Annotated[str, typer.Option("--entity", help="proposals, projects or all")] = "all",
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Fetch and validate only")] = False,
    auto: Annotated[
        bool,
        typer.Option(
            "--auto",
            help="After you log in, drive the portal pages (Download > Download Json) automatically; falls back to manual",
        ),
    ] = False,
    config: ConfigOpt = None,
) -> None:
    """Capture the portal export(s) in a live browser and import them."""
    cfg = _load_config(config)
    _guard_write(cfg)  # before the browser opens: a refused machine must not capture anything
    try:
        entities = (
            list(ALL_ENTITY_TYPES) if entity.strip().lower() == "all" else [entity_type_from(entity)]
        )
    except ValueError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    try:
        result = BrowserAcquirer(cfg, notify=typer.echo).acquire(entities, auto=auto)
    except PortalSyncError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(code=exc.exit_code) from exc

    errors = dict(result.errors)
    outcomes = {}
    if result.exports:
        try:
            engine = database.make_engine(cfg.database_path())
            factory = database.make_session_factory(engine)
        except PortalSyncError as exc:
            typer.echo(f"error: {exc}", err=True)
            raise typer.Exit(code=exc.exit_code) from exc
        for entity_type, acquired in result.exports.items():
            try:
                with factory() as session:
                    outcomes[entity_type] = ingest_payload(
                        session,
                        entity_type,
                        acquired.payload,
                        cfg,
                        dry_run=dry_run,
                        run_kind="browser_fetch",
                    )
            except SourceSchemaChangedError as exc:
                errors[entity_type] = exc
                typer.echo(f"{entity_type.value}: payload structure (keys/types only):")
                typer.echo(json.dumps(describe_shape(acquired.payload), indent=2))
            except PortalSyncError as exc:
                errors[entity_type] = exc

    for entity_type, outcome in outcomes.items():
        typer.echo(format_outcome(outcome))
    if dry_run and outcomes:
        typer.echo("dry-run: no business data was changed")
    for entity_type, exc in errors.items():
        typer.echo(f"error [{exc.code}]: {exc}", err=True)
    if errors:
        typer.echo("observed API calls (sanitised, no values or headers):", err=True)
        for call in result.observed:
            typer.echo(f"  {call.describe()}", err=True)
        if outcomes:
            typer.echo("status: partial_success", err=True)
        raise typer.Exit(code=next(iter(errors.values())).exit_code)


def _browser_fetcher(cfg: AppConfig, *, auto: bool = False):
    """Fetcher for ``cycle --fetch``: browser capture (manual login; ``auto`` clicks the exports
    itself and falls back to manual) + import into ``factory``."""

    def run(factory) -> str:
        result = BrowserAcquirer(cfg, notify=typer.echo).acquire(list(ALL_ENTITY_TYPES), auto=auto)
        if result.errors:
            raise next(iter(dict(result.errors).values()))
        lines = []
        for entity_type, acquired in result.exports.items():
            with factory() as session:
                outcome = ingest_payload(
                    session, entity_type, acquired.payload, cfg, run_kind="browser_fetch")
            lines.append(f"{entity_type.value}: +{outcome.new} ~{outcome.changed} "
                         f"={outcome.unchanged}")
        return "; ".join(lines)

    return run


def _run_cycle_command(config, *, auto: bool = False, **options) -> None:
    from .ops.cycle import run_cycle

    cfg = _load_config(config)
    try:
        report = run_cycle(
            cfg, fetcher=_browser_fetcher(cfg, auto=auto) if options.get("fetch") else None,
            **options)
    except PortalSyncError as exc:
        typer.echo(f"error [{exc.code}]: {exc}", err=True)
        raise typer.Exit(code=exc.exit_code) from exc
    text_report = report.render()
    typer.echo(text_report)
    if not report.dry_run:
        from .config import resolve_local_path
        from .publishing.files import now_iso

        reports = resolve_local_path("runtime/reports")
        reports.mkdir(parents=True, exist_ok=True)
        (reports / f"run-{now_iso().replace(':', '')}.txt").write_text(
            text_report, encoding="utf-8")
    if report.exit_code:
        raise typer.Exit(code=report.exit_code)


@app.command()
def cycle(
    fetch: Annotated[bool, typer.Option("--fetch", help="Also run phase 2: browser fetch of the portal exports (you log in by hand)")] = False,
    auto: Annotated[bool, typer.Option("--auto", help="With --fetch: after you log in, the tool clicks the portal exports itself; falls back to manual")] = False,
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Run on a throw-away copy of the master; writes nothing to the master or the shared folder (no publish)")] = False,
    until: Annotated[str | None, typer.Option("--until", help="Stop after this phase: a number 0-8 or a name (preflight, ingest, fetch, matching, lists, build, guards, publish, tidy)")] = None,
    config: ConfigOpt = None,
) -> None:
    """One locked run: preflight, ingest inbox, (fetch), matching, build, guards, publish, tidy.

    Run it weekly with --fetch, or without --fetch whenever edits should reach everyone.
    Refuses on a handed-over master (36), a master behind the shared folder (35) and a master
    whose schema is not current (2: run `portal-sync db upgrade`). Writes a report to
    runtime/reports/ (not with --dry-run).
    """
    from .ops.cycle import parse_until

    try:
        limit = parse_until(until)
    except PortalSyncError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(code=exc.exit_code) from exc
    if auto and not fetch:
        typer.echo("error: --auto only makes sense together with --fetch", err=True)
        raise typer.Exit(code=2)
    _run_cycle_command(config, auto=auto, fetch=fetch, dry_run=dry_run, until=limit)


@app.command()
def publish(
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Build and run the guards on a throw-away copy; write nothing")] = False,
    config: ConfigOpt = None,
) -> None:
    """Publish the current master state (phases 0, 5, 6, 7 only; no ingest, no fetch)."""
    _run_cycle_command(config, dry_run=dry_run, only_publish=True)


@app.command()
def recover(
    from_snapshot: Annotated[str, typer.Option("--from-snapshot", help="Published snapshot file")],
    force: Annotated[bool, typer.Option("--force", help="Replace an existing master (kept as backup)")] = False,
    config: ConfigOpt = None,
) -> None:
    """Rebuild a lost master database from a published snapshot (the one manifest.json names)."""
    from .ops.lock import FileLock
    from .ops.recover import recover_from_snapshot

    cfg = _load_config(config)
    from .config import resolve_local_path

    try:
        with FileLock(resolve_local_path("runtime/cycle.lock")):
            result = recover_from_snapshot(cfg, Path(from_snapshot), force=force)
    except PortalSyncError as exc:
        typer.echo(f"error [{exc.code}]: {exc}", err=True)
        raise typer.Exit(code=exc.exit_code) from exc
    typer.echo(f"master rebuilt: {result.target}")
    for table, count in result.counts.items():
        typer.echo(f"  {table}: {count}")
    for note in result.notes:
        typer.echo(f"note: {note}")


handover_app = typer.Typer(
    help="Move the operator role (master database) to the other machine", no_args_is_help=True)
app.add_typer(handover_app, name="handover")


@handover_app.command("export")
def handover_export(
    file: Annotated[Path, typer.Argument(help="New file to write (must not exist, not inside the shared folder)")],
    config: ConfigOpt = None) -> None:
    """Old machine: write the hand-over file and mark this master as handed over."""
    from .ops.handover import export_handover

    cfg = _load_config(config)
    try:
        result = export_handover(cfg, file)
    except PortalSyncError as exc:
        typer.echo(f"error [{exc.code}]: {exc}", err=True)
        raise typer.Exit(code=exc.exit_code) from exc
    for line in result.lines:
        typer.echo(line)


@handover_app.command("import")
def handover_import(
    file: Annotated[Path, typer.Argument(help="Hand-over file written by `handover export` on the other machine")],
    replace_local: Annotated[
        bool, typer.Option("--replace-local", help="Replace a local master that is not marked "
                           "handed over (the old file is kept as a timestamped backup)")] = False,
    config: ConfigOpt = None,
) -> None:
    """New machine: verify and install the hand-over file as this machine's master."""
    from .ops.handover import import_handover

    cfg = _load_config(config)
    try:
        result = import_handover(cfg, file, replace_local=replace_local)
    except PortalSyncError as exc:
        typer.echo(f"error [{exc.code}]: {exc}", err=True)
        raise typer.Exit(code=exc.exit_code) from exc
    for line in result.lines:
        typer.echo(line)
    if result.comparison is not None and result.comparison.kind == "shared_ahead":
        raise typer.Exit(code=StaleMasterError.exit_code)


@app.command()
def status(config: ConfigOpt = None) -> None:
    """Operator role (hand-over), last fetch/publish, inbox, conflicts, suggestions, PI coverage (read-only)."""
    from .ops.layout import SharedLayout
    from .ops.status import collect_handover, collect_status, format_status

    cfg = _load_config(config)
    engine = database.make_readonly_engine(cfg.database_path())
    layout = SharedLayout(cfg.shared.root_path(), cfg.shared.subfolder) if cfg.shared else None
    with database.make_session_factory(engine)() as session:
        data = collect_status(session, layout)
    data["handover"] = collect_handover(cfg)
    typer.echo(format_status(data))


release_app = typer.Typer(help="Update channel: shared-folder fallback (D7)", no_args_is_help=True)
app.add_typer(release_app, name="release")


@release_app.command("mirror")
def release_mirror(
    version: Annotated[str, typer.Argument(help="Published GitHub release, e.g. 0.0.2")],
    from_dir: Annotated[Path | None, typer.Option(
        "--from", help="Use a local folder (e.g. the workflow artifact) instead of downloading")] = None,
    repo: Annotated[str | None, typer.Option(
        "--repo", help="GitHub owner/name; default: releases_repo from the shared section of the config")] = None,
    public_key: Annotated[Path | None, typer.Option(
        "--public-key", help="Public minisign key file; default: the key embedded in the app (explorer/src-tauri/pubkey/minisign.pub)")] = None,
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Verify, write nothing")] = False,
    config: ConfigOpt = None,
) -> None:
    """Verify a GitHub release and copy it into the shared folder's releases/ (fallback channel)."""
    from .ops.release_mirror import mirror_release

    cfg = _load_config(config)
    try:
        key_text = public_key.read_text(encoding="utf-8") if public_key else None
        result = mirror_release(cfg, version, source_dir=from_dir, repo=repo,
                                public_key_text=key_text, dry_run=dry_run)
    except (PortalSyncError, OSError) as exc:
        code = exc.exit_code if isinstance(exc, PortalSyncError) else 2
        typer.echo(f"error [{getattr(exc, 'code', 'IO')}]: {exc}", err=True)
        raise typer.Exit(code=code) from exc
    typer.echo(f"release mirror {result.version} ({'DRY RUN' if dry_run else 'live'})")
    for line in result.lines:
        typer.echo(f"  {line}")


@sync_app.command()
def lists(
    target: str = typer.Option(..., "--target", help="Sync target name"),
    dry_run: bool = typer.Option(False, "--dry-run"),
    apply: bool = typer.Option(False, "--apply"),
    config: ConfigOpt = None,
) -> None:
    """Microsoft Lists sync (schema scaffolded; worker not implemented)."""
    del target, dry_run, apply
    _load_config(config)
    typer.echo("Microsoft Lists sync is scaffolded; worker not implemented (guide §11).")


if __name__ == "__main__":
    app()