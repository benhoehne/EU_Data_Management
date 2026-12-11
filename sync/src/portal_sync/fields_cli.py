"""``portal-sync fields ...`` operator commands (contract v1.2)."""
from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from .config import load_config
from .errors import PortalSyncError

fields_app = typer.Typer(help="Predefine user fields (operator)", no_args_is_help=True)

ConfigOpt = Annotated[str | None, typer.Option("--config", "-c", help="Path to TOML config file")]


@fields_app.command("apply")
def apply(
    file: Annotated[Path, typer.Argument(help="fields TOML (see fields.example.toml)")],
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Print the plan; write nothing")] = False,
    config: ConfigOpt = None,
) -> None:
    """Define fields and append dropdown values from FILE; idempotent, never removes anything."""
    from .ops.fields_apply import run_fields_apply

    try:
        cfg = load_config(config)
        notes: list[str] = []
        lines = run_fields_apply(cfg, file, dry_run=dry_run, notes=notes)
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
