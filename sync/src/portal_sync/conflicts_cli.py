"""``portal-sync conflicts ...``: operator decisions on held operations (contract v1.5, plan D19)."""
from __future__ import annotations

from typing import Annotated

import typer

from .config import load_config
from .errors import PortalSyncError
from .persistence import database

conflicts_app = typer.Typer(
    help="Value clashes held for the operator (list, resolve)", no_args_is_help=True)

ConfigOpt = Annotated[str | None, typer.Option("--config", "-c", help="Path to TOML config file")]


def _fail(exc: PortalSyncError) -> typer.Exit:
    typer.echo(f"error [{exc.code}]: {exc}", err=True)
    return typer.Exit(code=exc.exit_code)


@conflicts_app.command("list")
def list_conflicts(
    all_: Annotated[bool, typer.Option("--all", help="Also show resolved holds")] = False,
    config: ConfigOpt = None,
) -> None:
    """List held operations (default: open ones). Guards 36, 2; opens the master read-only."""
    from .ops.held import list_held
    from .ops.write_guards import guard_master_read

    try:
        cfg = load_config(config)
        master = guard_master_read(cfg)
    except PortalSyncError as exc:
        raise _fail(exc) from exc
    engine = database.make_readonly_engine(master)
    try:
        with database.make_session_factory(engine)() as session:
            rows = list_held(session, include_resolved=all_)
    finally:
        engine.dispose()
    for h in rows:
        field = h.field_key or h.field_id
        typer.echo(f"#{h.id}  [{h.status}]  {h.entity_type} {h.entity_id}  field {field}")
        typer.echo(f"    held ({h.author}, base v{h.base_value_version}): {h.held_value!r}")
        typer.echo(f"    current now (v{h.now_version}): {h.now_value!r}"
                   + (f"   [at hold time: v{h.hold_current_version}]"
                      if h.hold_current_version != h.now_version else ""))
        typer.echo(f"    from changeset {h.changeset_id} op {h.op_index}, held {h.created_at}")
        if h.status != "open":
            typer.echo(f"    decided: {h.decision} by {h.decided_by} at {h.decided_at}"
                       f" -> {h.resolved_value!r}")
    typer.echo(f"{len(rows)} held operation(s)" + ("" if all_ else " open"))


@conflicts_app.command("resolve")
def resolve(
    held_id: Annotated[int, typer.Argument(help="Id from `conflicts list`")],
    keep: Annotated[str | None, typer.Option(
        "--keep", help="'current' keeps the value in the master, 'held' applies the held value")] = None,
    value: Annotated[str | None, typer.Option(
        "--value", help="Write this value instead (typed like the field)")] = None,
    clear: Annotated[bool, typer.Option("--clear", help="Write an empty value")] = False,
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Validate and print; write nothing")] = False,
    config: ConfigOpt = None,
) -> None:
    """Decide one held operation. Guards 36 -> 2 -> 35, cycle lock; one transaction.

    The decision is published by the next `cycle`; until then the author's app shows
    "waiting for the operator". Exit 3 if the hold is unknown/already resolved or the value is invalid.
    """
    from .ops.fields_apply import run_on_master
    from .ops.held import resolve_held

    try:
        cfg = load_config(config)
        notes: list[str] = []
        line = run_on_master(
            cfg, lambda session: resolve_held(
                session, held_id, keep=keep, value=value, clear=clear),
            dry_run=dry_run, lock_path=None, work_root=None, tmp_prefix="conflicts-", notes=notes)
    except PortalSyncError as exc:
        raise _fail(exc) from exc
    for note in notes:
        typer.echo(note, err=True)
    typer.echo(("dry-run: " if dry_run else "") + line)
    if dry_run:
        typer.echo("dry-run: nothing was written")
