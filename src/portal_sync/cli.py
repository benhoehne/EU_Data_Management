"""Command-line interface (guide §12)."""
from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from .acquisition.json_file import acquire_from_file
from .adapters.excel import export_excel
from .config import AppConfig, load_config
from .domain.entities import entity_type_from
from .errors import PortalSyncError
from .persistence import database, repositories
from .services.importer import import_records
from .services.parser import extract_records
from .services.report import format_changes, format_outcome

app = typer.Typer(
    name="portal-sync",
    help="EU Funding & Tenders Portal -> SQLite sync",
    no_args_is_help=True,
)
db_app = typer.Typer(help="Database lifecycle commands", no_args_is_help=True)
export_app = typer.Typer(help="Export commands", no_args_is_help=True)
auth_app = typer.Typer(help="Authentication commands", no_args_is_help=True)
fetch_app = typer.Typer(help="Browser fetch commands", no_args_is_help=True)
sync_app = typer.Typer(help="Microsoft Lists sync commands", no_args_is_help=True)

app.add_typer(db_app, name="db")
app.add_typer(export_app, name="export")
app.add_typer(auth_app, name="auth")
app.add_typer(fetch_app, name="fetch")
app.add_typer(sync_app, name="sync")

ConfigOpt = Annotated[str | None, typer.Option("--config", "-c", help="Path to TOML config file")]


def _load_config(path: str | None) -> AppConfig:
    try:
        return load_config(path)
    except PortalSyncError as exc:
        typer.echo(f"configuration error: {exc}", err=True)
        raise typer.Exit(code=exc.exit_code) from exc


@app.command()
def doctor(config: ConfigOpt = None) -> None:
    """Diagnose configuration, database and optional dependencies."""
    cfg = _load_config(config)
    typer.echo(f"config: organisation_id={cfg.portal.organisation_id}")
    for name in ("proposal_list", "proposal_export", "project_list", "project_export"):
        typer.echo(f"  {name}: {cfg.portal.endpoint(name)}")

    engine = database.make_engine(cfg.database_path())
    try:
        with engine.connect():
            typer.echo(f"database: ok ({cfg.database.path})")
    except Exception as exc:  # noqa: BLE001 - doctor is deliberately diagnostic
        typer.echo(f"database: error: {exc}", err=True)

    optional = {}
    for module in ("playwright",):
        try:
            __import__(module)
            optional[module] = "installed"
        except ImportError:
            optional[module] = "missing"
    typer.echo("optional: " + ", ".join(f"{key}={value}" for key, value in optional.items()))


@app.command()
def backup(dest: str, config: ConfigOpt = None) -> None:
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
    try:
        entity_type = entity_type_from(entity)
        roots = cfg.response_roots.for_entity(entity_type.value)
        acquired = acquire_from_file(file, entity_type)
        records = extract_records(acquired.payload, entity_type, roots)

        engine = database.make_engine(cfg.database_path())
        database.upgrade_db(engine)
        factory = database.make_session_factory(engine)
        with factory() as session:
            previous_count = repositories.count_entities(
                session, entity_type, cfg.portal.organisation_id
            )
            outcome = import_records(
                session,
                entity_type,
                records,
                cfg.portal.organisation_id,
                dry_run=dry_run,
                retain_raw_exports=cfg.import_.retain_raw_exports,
                min_records=cfg.import_.min_records,
                shrink_ratio=cfg.import_.shrink_ratio,
                previous_count=previous_count,
            )
        typer.echo(format_outcome(outcome))
        if dry_run:
            typer.echo("dry-run: no business data was changed")
    except (PortalSyncError, ValueError) as exc:
        typer.echo(f"error: {exc}", err=True)
        code = getattr(exc, "exit_code", 1)
        raise typer.Exit(code=code) from exc


@app.command()
def changes(run_id: str, config: ConfigOpt = None) -> None:
    """List change events recorded for an import run."""
    cfg = _load_config(config)
    engine = database.make_engine(cfg.database_path())
    factory = database.make_session_factory(engine)
    with factory() as session:
        typer.echo(format_changes(session, run_id))


@db_app.command()
def upgrade(config: ConfigOpt = None) -> None:
    """Create or upgrade the database schema."""
    cfg = _load_config(config)
    engine = database.make_engine(cfg.database_path())
    database.upgrade_db(engine)
    typer.echo(f"schema ready: {cfg.database_path()}")


@db_app.command("backup")
def db_backup(dest: str, config: ConfigOpt = None) -> None:
    """Back up the database (alias of the top-level backup command)."""
    cfg = _load_config(config)
    result = database.backup_database(cfg.database_path(), dest)
    typer.echo(f"backup written: {result}")


@db_app.command()
def restore(source: str, config: ConfigOpt = None) -> None:
    """Restore a backup over the configured database path."""
    cfg = _load_config(config)
    database.restore_database(source, cfg.database_path())
    typer.echo(f"restored: {cfg.database_path()}")


@export_app.command()
def excel(
    out: str = typer.Argument(..., help="Output .xlsx path"),
    profile: str = typer.Option("standard", "--profile", help="Export profile"),
    mode: str = typer.Option("snapshot", "--mode", help="snapshot or delta"),
    config: ConfigOpt = None,
) -> None:
    """Write a full snapshot or latest-state delta with a change sheet."""
    cfg = _load_config(config)
    try:
        engine = database.make_engine(cfg.database_path())
        database.upgrade_db(engine)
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
def login(config: ConfigOpt = None) -> None:
    """Interactive EU Login is performed by the browser (guide §8)."""
    cfg = _load_config(config)
    typer.echo("Interactive EU Login is handled by the browser during `fetch`.")
    typer.echo(f"Browser profile: {cfg.acquisition.browser_profile}")


@fetch_app.command()
def fetch(
    entity: str = typer.Option("all", "--entity", help="proposals, projects or all"),
    dry_run: bool = typer.Option(False, "--dry-run"),
    config: ConfigOpt = None,
) -> None:
    """Browser fetch (scaffolded; UI navigation not implemented yet)."""
    del entity, dry_run
    cfg = _load_config(config)
    typer.echo("Browser fetch is scaffolded (endpoint matcher ready); UI navigation pending (guide §8).")
    typer.echo(f"Mode: {cfg.acquisition.mode}")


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