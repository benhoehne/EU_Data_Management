"""``portal-sync status`` (plan A8): read-only overview of the operator's state."""
from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.orm import Session

from ..config import AppConfig
from . import changesets
from .handover import _shared_pair, compare_with_shared, read_master_state
from .layout import SharedLayout


def collect_handover(cfg: AppConfig) -> dict:
    """Operator-role state: handed over or active, and master seq vs shared manifest seq."""
    state = read_master_state(cfg.database_path())
    info = {"handed_over": state.handed_over, "at": state.handed_over_at,
            "host": state.handed_over_host, "last_seq": state.last_seq,
            "pending_seq": state.pending_seq, "shared_seq": None, "comparison": None}
    layout, pair, why = _shared_pair(cfg)
    if layout is None:
        info["comparison"] = f"no shared-folder comparison ({why})"
    else:
        comparison = compare_with_shared(state, layout, pair)
        info["shared_seq"] = comparison.shared_seq
        info["comparison"] = comparison.message()
    return info


def collect_status(session: Session, layout: SharedLayout | None) -> dict:
    q = session.execute
    fetch = q(text(
        "SELECT finished_at, status FROM import_runs WHERE run_kind='browser_fetch' "
        "AND status NOT LIKE '%dry%' ORDER BY started_at DESC LIMIT 1")).first()
    any_import = q(text(
        "SELECT finished_at, run_kind FROM import_runs WHERE finished_at IS NOT NULL "
        "ORDER BY finished_at DESC LIMIT 1")).first()
    pub = q(text(
        "SELECT seq, published_at, snapshot FROM publish_log WHERE status='published' "
        "ORDER BY id DESC LIMIT 1")).first()
    pending_publish = q(text("SELECT COUNT(*) FROM publish_log WHERE status='pending'")).scalar()

    inbox = None
    if layout is not None and layout.root_reachable():
        files = changesets.list_inbox_files(layout)
        known = 0
        for path in files:
            try:
                import json

                cs_id = json.loads(path.read_bytes().decode("utf-8-sig")).get("changeset_id")
            except (ValueError, OSError, AttributeError):
                continue
            if cs_id and q(text("SELECT 1 FROM applied_changesets WHERE changeset_id=:i"),
                           {"i": cs_id}).first():
                known += 1
        inbox = {"files": len(files), "already_ingested": known}

    conflicts = {r[0]: r[1] for r in q(text(
        "SELECT status, COUNT(*) FROM applied_changesets "
        "WHERE status IN ('partial','conflict','rejected') GROUP BY status"))}
    pi_ids = {r[0]: r[1] for r in q(text(
        "SELECT entity_type, id FROM field_definitions WHERE key='pi'"))}

    def has_pi(entity_type: str, column: str) -> str:
        fid = pi_ids.get(entity_type, "")
        return (f"EXISTS (SELECT 1 FROM entity_field_values v WHERE v.field_id='{fid}' "
                f"AND v.entity_id = {column} AND v.value IS NOT NULL AND TRIM(v.value) <> '')")

    suggestions = []
    for kind, left_table, right_table in (
        ("same_proposal", "proposal", "proposal"), ("duplicate", "proposal", "proposal"),
        ("resubmission", "proposal", "proposal"), ("proposal_project", "proposal", "project"),
    ):
        total, with_pi = q(text(
            "SELECT COUNT(*), COALESCE(SUM(CASE WHEN "
            f"{has_pi(left_table, 'c.left_id')} AND {has_pi(right_table, 'c.right_id')} "
            "THEN 1 ELSE 0 END), 0) FROM match_candidates c WHERE c.status='open' AND c.kind=:k"),
            {"k": kind}).one()
        if total:
            suggestions.append({"kind": kind, "open": total, "with_pi": with_pi,
                                "without_pi": total - with_pi})
    proposals = q(text("SELECT COUNT(*) FROM proposals WHERE merged_into IS NULL")).scalar()
    with_pi_n = q(text(
        f"SELECT COUNT(*) FROM proposals p WHERE p.merged_into IS NULL AND {has_pi('proposal', 'p.id')}"
    )).scalar()
    versions = [tuple(r) for r in q(text(
        "SELECT app_version, COUNT(*) FROM (SELECT app_version FROM applied_changesets "
        "WHERE app_version IS NOT NULL ORDER BY applied_at DESC LIMIT 200) GROUP BY app_version "
        "ORDER BY app_version"))]
    return {
        "last_fetch": tuple(fetch) if fetch else None,
        "last_import": tuple(any_import) if any_import else None,
        "last_publish": tuple(pub) if pub else None,
        "pending_publish": pending_publish,
        "inbox": inbox,
        "changeset_problems": conflicts,
        "held_open": q(text("SELECT COUNT(*) FROM held_operations WHERE status='open'")).scalar(),
        "open_suggestions": suggestions,
        "pi_coverage": (with_pi_n, proposals),
        "app_versions": versions,
    }


def format_status(data: dict) -> str:
    lines = []
    ho = data.get("handover")
    if ho is not None:
        if ho["handed_over"]:
            lines.append(f"operator role: HANDED OVER at {ho['at']} (by host {ho['host']}); "
                         "cycle/publish/fetch refuse on this machine")
        else:
            lines.append("operator role: active (this machine may publish)")
        mine = ho["last_seq"] if ho["last_seq"] is not None else "none"
        shared = ho["shared_seq"] if ho["shared_seq"] is not None else "none"
        lines.append(f"  last published seq: {mine} (this master)  |  {shared} (shared manifest)")
        if ho["pending_seq"] is not None:
            lines.append(f"  interrupted publish pending: seq {ho['pending_seq']}")
        lines.append(f"  {ho['comparison']}")
    lf = data["last_fetch"]
    lines.append(f"last fetch:    {lf[0] if lf else 'never'}")
    lp = data["last_publish"]
    lines.append(f"last publish:  {f'seq {lp[0]} at {lp[1]} ({lp[2]})' if lp else 'never'}")
    if data["pending_publish"]:
        lines.append("  !! an interrupted publish is pending: run `portal-sync publish`")
    inbox = data["inbox"]
    lines.append("inbox:         " + (
        f"{inbox['files']} file(s), {inbox['already_ingested']} already ingested"
        if inbox else "unavailable (shared folder not reachable / not configured)"))
    cp = data["changeset_problems"]
    lines.append("changeset problems: " + (", ".join(f"{k}={v}" for k, v in cp.items()) or "none"))
    if data.get("held_open"):
        lines.append(f"held for the operator: {data['held_open']} open "
                     "(run `portal-sync conflicts list`)")
    lines.append("open match suggestions:")
    if data["open_suggestions"]:
        for s in data["open_suggestions"]:
            lines.append(f"  {s['kind']}: {s['open']} (with PI {s['with_pi']}, "
                         f"without PI {s['without_pi']})")
    else:
        lines.append("  none")
    have, total = data["pi_coverage"]
    pct = f"{100 * have / total:.0f} %" if total else "n/a"
    lines.append(f"PI coverage (current proposals): {have}/{total} ({pct})")
    lines.append("app versions seen: " + (
        ", ".join(f"{v} x{n}" for v, n in data["app_versions"]) or "none"))
    return "\n".join(lines)
