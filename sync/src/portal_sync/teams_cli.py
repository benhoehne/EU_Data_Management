"""``portal-sync teams ...`` operator commands (contract v1.3)."""
from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from .config import load_config
from .errors import PortalSyncError

teams_app = typer.Typer(help="Maintain teams and their fields (operator)", no_args_is_help=True)

ConfigOpt = Annotated[str | None, typer.Option("--config", "-c", help="Path to TOML config file")]


@teams_app.command("apply")
def apply(
    file: Annotated[Path, typer.Argument(help="teams TOML (see teams.example.toml)")],
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Print the plan; write nothing")] = False,
    remove_missing: Annotated[bool, typer.Option(
        "--remove-missing", help="Also remove members that the file does not list")] = False,
    move_fields: Annotated[bool, typer.Option(
        "--move-fields", help="Allow moving a field from one team to another")] = False,
    config: ConfigOpt = None,
) -> None:
    """Create teams, add members and assign fields from FILE; idempotent. Members missing from
    the file are only reported unless --remove-missing is given."""
    from .ops.teams_apply import run_teams_apply

    try:
        cfg = load_config(config)
        notes: list[str] = []
        lines = run_teams_apply(cfg, file, dry_run=dry_run, remove_missing=remove_missing,
                                move_fields=move_fields, notes=notes)
    except PortalSyncError as exc:
        typer.echo(f"error [{exc.code}]: {exc}", err=True)
        raise typer.Exit(code=exc.exit_code) from exc
    for note in notes:
        typer.echo(note, err=True)
    prefix = "dry-run: " if dry_run else ""
    for line in lines:
        typer.echo(prefix + line)
    if dry_run:
        typer.echo("dry-run: nothing was written")
