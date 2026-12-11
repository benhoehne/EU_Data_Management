"""``portal-sync matches ...`` operator commands (step A3).

Decisions use the same functions as the changeset ingest, with author = operator, and are
recorded in ``applied_changesets`` like any other changeset.
"""
from __future__ import annotations

import json
from typing import Annotated, Any

import typer
from sqlalchemy import text
from sqlalchemy.orm import Session

from .config import AppConfig, load_config
from .errors import PortalSyncError
from .persistence import database
from .persistence.models import AppliedChangeset, MatchCandidate, MergeLog, new_id, utc_now_iso
from .services import match_decisions as md
from .services.links import link_by_number
from .services.matching import generate_candidates

matches_app = typer.Typer(help="Match candidates, decisions and merges", no_args_is_help=True)

ConfigOpt = Annotated[str | None, typer.Option("--config", "-c", help="Path to TOML config file")]
ByOpt = Annotated[str, typer.Option("--by", help="Author recorded for the decision")]


def _open(config: str | None, *, write: bool = True) -> tuple[AppConfig, Any]:
    """Load the config, run the operator guards and open the master.

    Write commands run guards 36 -> 2 -> 35 (like ``cycle``); read-only commands (``list``,
    ``show``, ``merges``) run 36 -> 2 and open the database read-only.  Nothing migrates.
    """
    from .ops.write_guards import guard_master_read, guard_master_write

    try:
        cfg = load_config(config)
    except PortalSyncError as exc:
        typer.echo(f"configuration error: {exc}", err=True)
        raise typer.Exit(code=exc.exit_code) from exc
    try:
        if write:
            guard_master_write(cfg, note=lambda line: typer.echo(line, err=True))
        else:
            guard_master_read(cfg)
    except PortalSyncError as exc:
        typer.echo(f"error [{exc.code}]: {exc}", err=True)
        raise typer.Exit(code=exc.exit_code) from exc
    engine = (database.make_engine if write else database.make_readonly_engine)(cfg.database_path())
    return cfg, database.make_session_factory(engine)


def _record(session: Session, op: str, author: str, result: md.ApplyResult, changeset_id: str):
    status = "applied" if result.ok else "conflict"
    session.add(AppliedChangeset(
        changeset_id=changeset_id, status=status, reason=result.reason,
        applied_at=utc_now_iso(), author=author,
        results_json=json.dumps([{"op_index": 0, "op": op, "status": status,
                                  **({"reason": result.reason} if result.reason else {})}])))


def _finish(session: Session, op: str, author: str, result: md.ApplyResult, cs: str) -> None:
    _record(session, op, author, result, cs)
    session.commit()
    if result.ok:
        typer.echo(f"{op}: applied " + json.dumps(result.detail, sort_keys=True))
    else:
        typer.echo(f"{op}: conflict: {result.reason}", err=True)
        raise typer.Exit(code=3)


@matches_app.command("list")
def list_matches(
    status: Annotated[str | None, typer.Option("--status")] = "open",
    kind: Annotated[str | None, typer.Option("--kind")] = None,
    config: ConfigOpt = None,
) -> None:
    """List candidates (default: open), best score first."""
    _, factory = _open(config, write=False)
    with factory() as session:
        query = session.query(MatchCandidate)
        if status and status != "all":
            query = query.filter(MatchCandidate.status == status)
        if kind:
            query = query.filter(MatchCandidate.kind == kind)
        rows = query.order_by(MatchCandidate.score.desc(), MatchCandidate.id).all()
        for c in rows:
            ev = json.loads(c.evidence_json or "{}")
            flag = "  [PI missing]" if ev.get("pi_missing") else ""
            typer.echo(f"{c.id}  {c.kind:<16} {c.score:.2f}  {c.status:<10} "
                       f"{c.left_id} <-> {c.right_id}{flag}")
        typer.echo(f"{len(rows)} candidate(s)")


@matches_app.command("show")
def show_match(candidate_id: str, config: ConfigOpt = None) -> None:
    """Show one candidate with evidence and both records."""
    _, factory = _open(config, write=False)
    with factory() as session:
        c = session.get(MatchCandidate, candidate_id)
        if c is None:
            typer.echo("error: unknown candidate", err=True)
            raise typer.Exit(code=1)
        typer.echo(f"{c.id}  kind={c.kind} score={c.score:.2f} status={c.status}")
        if c.decided_by:
            typer.echo(f"decided by {c.decided_by} at {c.decided_at}")
        left_t, right_t = md._entity_types(c.kind)
        for label, etype, rid in (("left", left_t, c.left_id), ("right", right_t, c.right_id)):
            row = session.execute(
                text(
                    f"SELECT acronym, title, source_number, call_identifier, merged_into "
                    f"FROM {etype}s WHERE id = :i"), {"i": rid}).first()
            typer.echo(f"{label}: {etype} {rid}  " + (" | ".join(str(v) for v in row) if row
                                                      else "(missing)"))
        typer.echo("evidence: " + json.dumps(json.loads(c.evidence_json or "{}"), indent=2))


def _decide(candidate_id: str, decision: str, by: str, config: str | None) -> None:
    _, factory = _open(config)
    with factory() as session:
        cs = new_id()
        result = md.apply_decide_match(session, candidate_id=candidate_id, decision=decision,
                                       base_status="open", author=by, changeset_id=cs)
        _finish(session, "decide_match", by, result, cs)


@matches_app.command("accept")
def accept(candidate_id: str, by: ByOpt = "operator", config: ConfigOpt = None) -> None:
    """Accept a candidate (merge or link). Never happens without this explicit command."""
    _decide(candidate_id, "accept", by, config)


@matches_app.command("reject")
def reject(candidate_id: str, by: ByOpt = "operator", config: ConfigOpt = None) -> None:
    """Reject a candidate; the pair is not suggested again unless the evidence changes."""
    _decide(candidate_id, "reject", by, config)


@matches_app.command("undo")
def undo(merge_id: str, by: ByOpt = "operator", config: ConfigOpt = None) -> None:
    """Undo a merge (restores the absorbed record and everything moved to the survivor)."""
    _, factory = _open(config)
    with factory() as session:
        cs = new_id()
        result = md.apply_undo_merge(session, merge_id=merge_id, author=by, changeset_id=cs)
        _finish(session, "undo_merge", by, result, cs)


@matches_app.command("merges")
def merges(config: ConfigOpt = None) -> None:
    """List merges (to find the id for ``undo``)."""
    _, factory = _open(config, write=False)
    with factory() as session:
        for m in session.query(MergeLog).order_by(MergeLog.merged_at):
            state = f"undone {m.undone_at}" if m.undone_at else "active"
            typer.echo(f"{m.id}  {m.entity_type} {m.merged_id} -> {m.survivor_id}  "
                       f"by {m.merged_by}  {state}")


@matches_app.command("generate")
def generate(config: ConfigOpt = None) -> None:
    """Create automatic number links (A4) and refresh match suggestions (A3). Merges nothing."""
    cfg, factory = _open(config)
    with factory() as session:
        links = link_by_number(session)
        report = generate_candidates(session, cfg.matching)
        session.commit()
    typer.echo(f"links by number: created={links.created} already={links.already_linked} "
               f"ambiguous={links.ambiguous}")
    typer.echo(f"candidates: created={report.created} updated={report.updated} "
               f"superseded={report.superseded} rejected-skipped={report.skipped_rejected}")
