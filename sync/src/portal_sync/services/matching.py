"""PI-based candidate generation (step A3).

Only *suggests*: candidates are rows with status ``open``.  Nothing here changes business data;
accepting a candidate happens in :mod:`portal_sync.services.match_decisions`.
"""
from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from itertools import combinations
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from ..config import MatchingConfig
from ..domain.matching_norm import normalise_pi, normalise_text, token_set_ratio
from ..persistence.models import MatchCandidate, new_id, utc_now_iso

MERGE_KINDS = ("same_proposal", "duplicate")
PI_WEIGHT = 0.40
W_CALL, W_TITLE, W_ACRONYM, W_DEADLINE, W_PARTNERS, W_AMOUNT = 0.20, 0.15, 0.10, 0.05, 0.05, 0.05


@dataclass
class GenerationReport:
    created: int = 0
    updated: int = 0
    superseded: int = 0
    skipped_rejected: int = 0
    by_kind: dict[str, int] = field(default_factory=dict)


@dataclass
class _Rec:
    id: str
    entity_type: str
    row: dict[str, Any]
    pi: str | None
    keys: dict[str, str]  # other match-key field values (normalised)


def _load(session: Session, entity_type: str, table: str, pi_field_ids: dict[str, str],
          mk_fields: dict[str, str]) -> list[_Rec]:
    values: dict[str, dict[str, str]] = defaultdict(dict)
    for r in session.execute(
        text("SELECT entity_id, field_id, value FROM entity_field_values "
             "WHERE entity_type = :t AND value IS NOT NULL"), {"t": entity_type}
    ):
        values[r[0]][r[1]] = r[2]
    pi_field = pi_field_ids.get(entity_type)
    out = []
    for row in session.execute(
        text(f"SELECT * FROM {table} WHERE merged_into IS NULL ORDER BY id")
    ).mappings():
        vals = values.get(row["id"], {})
        keys = {}
        for fid, key in mk_fields.items():
            norm = normalise_pi(vals.get(fid)) if key == "pi" else normalise_text(vals.get(fid))
            if norm:
                keys[key] = norm
        out.append(_Rec(row["id"], entity_type, dict(row),
                        normalise_pi(vals.get(pi_field)) if pi_field else None, keys))
    return out


def _days(a: str | None, b: str | None) -> int | None:
    try:
        return abs((date.fromisoformat((a or "")[:10]) - date.fromisoformat((b or "")[:10])).days)
    except ValueError:
        return None


def _same(a: Any, b: Any) -> bool:
    return a not in (None, "") and a == b


def _signals(left: _Rec, right: _Rec, cfg: MatchingConfig) -> dict[str, Any]:
    a, b = left.row, right.row
    same_call = _same(a.get("call_identifier"), b.get("call_identifier"))
    diff_call = bool(a.get("call_identifier")) and bool(b.get("call_identifier")) and not same_call
    same_topic = _same(a.get("topic"), b.get("topic"))
    title = token_set_ratio(a.get("title"), b.get("title"))
    acr = 1.0 if normalise_text(a.get("acronym")) and \
        normalise_text(a.get("acronym")) == normalise_text(b.get("acronym")) else \
        token_set_ratio(a.get("acronym"), b.get("acronym"))
    deadline = _days(a.get("call_closure_date"), b.get("call_closure_date"))
    return {
        "same_call": same_call, "different_call": diff_call, "same_topic": same_topic,
        "title_similarity": round(title, 3), "acronym_similarity": round(acr, 3),
        "deadline_days": deadline,
        "close_deadline": deadline is not None and deadline <= cfg.deadline_days,
        "same_partner_count": _same(a.get("number_of_partners"), b.get("number_of_partners")),
        "same_amount": _same(a.get("requested_ec_contribution"),
                             b.get("requested_ec_contribution")),
    }


def _raw_score(s: dict[str, Any]) -> float:
    """Portal-only part of the score (without the PI term), 0..0.6."""
    call = W_CALL if s["same_call"] else (W_CALL / 2 if s["same_topic"] else 0.0)
    score = call + W_TITLE * s["title_similarity"] + W_ACRONYM * s["acronym_similarity"]
    score += W_DEADLINE if s["close_deadline"] else 0.0
    score += W_PARTNERS if s["same_partner_count"] else 0.0
    score += W_AMOUNT if s["same_amount"] else 0.0
    return score


def _fingerprint(left: _Rec, right: _Rec) -> dict[str, Any]:
    """Facts whose change makes a previously rejected pair worth suggesting again."""
    return {
        "pi": [left.pi, right.pi],
        "numbers": [left.row.get("source_number"), right.row.get("source_number")],
    }


def _lifecycle(session: Session, run_id: str | None) -> tuple[set[str], set[str]]:
    """(new ids, not-seen ids) of the latest proposal import run (or of ``run_id``)."""
    if run_id is None:
        run_id = session.execute(text(
            "SELECT r.id FROM import_runs r WHERE r.entity_type = 'proposals' "
            "AND EXISTS (SELECT 1 FROM record_presence p WHERE p.run_id = r.id) "
            "ORDER BY r.started_at DESC, r.rowid DESC LIMIT 1"
        )).scalar()
    if run_id is None:
        return set(), set()
    new = {r[0] for r in session.execute(
        text("SELECT entity_id FROM change_events WHERE run_id = :r AND change_type = 'created' "
             "AND entity_type = 'proposals'"), {"r": run_id})}
    gone = {r[0] for r in session.execute(
        text("SELECT entity_id FROM record_presence WHERE run_id = :r AND seen = 0 "
             "AND entity_type = 'proposals'"), {"r": run_id})}
    return new, gone


def _proposal_pair(left: _Rec, right: _Rec, new: set[str], gone: set[str],
                   cfg: MatchingConfig) -> tuple[str, float, dict[str, Any]] | None:
    sig = _signals(left, right, cfg)
    sim = max(sig["title_similarity"], sig["acronym_similarity"])
    similar = sim >= cfg.min_title_similarity
    ctx_match = sig["same_call"] or sig["same_topic"] or sig["close_deadline"]
    no_numbers = not left.row.get("source_number") and not right.row.get("source_number")
    swapped = (left.id in new and right.id in gone) or (right.id in new and left.id in gone)
    pi_known = left.pi is not None and right.pi is not None
    if pi_known and left.pi != right.pi:
        return None  # different PI: never a candidate
    if pi_known:
        if (swapped or no_numbers) and ctx_match:
            kind = "same_proposal"
        elif ctx_match and similar and not sig["different_call"]:
            kind = "duplicate"
        elif sig["different_call"] and similar:
            kind = "resubmission"
        else:
            return None
        score = PI_WEIGHT + _raw_score(sig)
        evidence = {"pi_match": True, "pi": left.pi, "signals": sig, "swapped_lifecycle": swapped}
    else:
        # PI missing on at least one side: portal-only, low score, "please add PI"
        if not (sig["same_call"] and (sig["acronym_similarity"] == 1.0
                                      or sig["title_similarity"] >= 0.9)):
            return None
        kind = "duplicate"
        score = cfg.missing_pi_max_score * _raw_score(sig) / (1 - PI_WEIGHT)
        evidence = {"pi_match": False, "pi_missing": True, "hint": "PI missing - please add PI",
                    "signals": sig}
    evidence["fingerprint"] = _fingerprint(left, right)
    return kind, min(round(score, 4), 1.0), evidence


def _project_pair(prop: _Rec, proj: _Rec, cfg: MatchingConfig):
    if prop.pi is None or proj.pi is None or prop.pi != proj.pi:
        return None
    sig = _signals(prop, proj, cfg)
    score = PI_WEIGHT + _raw_score(sig)
    evidence = {"pi_match": True, "pi": prop.pi, "signals": sig,
                "fingerprint": _fingerprint(prop, proj)}
    return "proposal_project", min(round(score, 4), 1.0), evidence


def _pair_key(a: str, b: str) -> tuple[str, str]:
    return (a, b) if a <= b else (b, a)


def generate_candidates(
    session: Session,
    config: MatchingConfig | None = None,
    *,
    run_id: str | None = None,
    now: str | None = None,
) -> GenerationReport:
    """Create/refresh ``open`` candidates.  Never merges or links anything."""
    cfg = config or MatchingConfig()
    now = now or utc_now_iso()
    report = GenerationReport()

    mk = session.execute(text(
        "SELECT id, entity_type, key FROM field_definitions "
        "WHERE is_match_key = 1 AND archived_at IS NULL"
    )).all()
    pi_ids = {r[1]: r[0] for r in mk if r[2] == "pi"}
    proposals = _load(session, "proposal", "proposals", pi_ids,
                      {r[0]: r[2] for r in mk if r[1] == "proposal"})
    projects = _load(session, "project", "projects", pi_ids,
                     {r[0]: r[2] for r in mk if r[1] == "project"})
    new, gone = _lifecycle(session, run_id)

    proposed: dict[tuple[str, str, str], tuple[str, float, dict]] = {}

    def keep(kind: str, score: float, pair_key: tuple[str, str, str], ev, *, missing: bool):
        floor = cfg.missing_pi_min_score if missing else cfg.min_score.get(kind, 0.5)
        if score >= floor:
            proposed[pair_key] = (kind, score, ev)

    by_pi: dict[str, list[_Rec]] = defaultdict(list)
    no_pi: list[_Rec] = []
    for rec in proposals:
        (by_pi[rec.pi] if rec.pi else no_pi).append(rec)
    pairs = [c for group in by_pi.values() for c in combinations(group, 2)]
    no_pi_ids = {r.id for r in no_pi}
    # A pair with a missing PI can only become a candidate within the same call (see
    # ``_proposal_pair``), so compare only inside the same ``call_identifier``. Comparing every
    # record with every other one was quadratic: ~2 million fuzzy comparisons for 2,000
    # proposals before anyone had entered a PI.
    by_call: dict[Any, list[_Rec]] = defaultdict(list)
    for rec in proposals:
        call = rec.row.get("call_identifier")
        if call not in (None, ""):
            by_call[call].append(rec)
    pairs += [(a, b) for a in no_pi for b in by_call.get(a.row.get("call_identifier"), [])
              if a.id != b.id and not (b.id in no_pi_ids and b.id < a.id)]
    for a, b in pairs:
        left, right = sorted((a, b), key=lambda r: r.id)
        res = _proposal_pair(left, right, new, gone, cfg)
        if res:
            kind, score, ev = res
            keep(kind, score, ("proposal", *_pair_key(left.id, right.id)), ev,
                 missing=bool(ev.get("pi_missing")))

    proj_by_pi: dict[str, list[_Rec]] = defaultdict(list)
    for rec in projects:
        if rec.pi:
            proj_by_pi[rec.pi].append(rec)
    linked = {(r[0], r[1]) for r in session.execute(
        text("SELECT proposal_id, project_id FROM proposal_project_links"))}
    for prop in proposals:
        for proj in proj_by_pi.get(prop.pi or "", []):
            if (prop.id, proj.id) in linked:
                continue
            res = _project_pair(prop, proj, cfg)
            if res:
                keep(res[0], res[1], ("pp", prop.id, proj.id), res[2], missing=False)

    existing: dict[tuple[str, str, str], list[MatchCandidate]] = defaultdict(list)
    for cand in session.query(MatchCandidate).order_by(MatchCandidate.created_at,
                                                       MatchCandidate.id):
        scope = "pp" if cand.kind == "proposal_project" else "proposal"
        a, b = (cand.left_id, cand.right_id) if scope == "pp" else \
            _pair_key(cand.left_id, cand.right_id)
        existing[(scope, a, b)].append(cand)

    for key, (kind, score, ev) in sorted(proposed.items()):
        scope, a, b = key
        cands = existing.get(key, [])
        latest = cands[-1] if cands else None
        evidence_json = json.dumps(ev, sort_keys=True)
        if latest is not None and latest.status == "accepted":
            continue
        if latest is not None and latest.status == "rejected":
            old_fp = (json.loads(latest.evidence_json or "{}")).get("fingerprint")
            if old_fp == ev.get("fingerprint"):
                report.skipped_rejected += 1
                continue
            latest.status = "superseded"
            report.superseded += 1
            latest = None
        if latest is not None and latest.status == "open":
            latest.kind, latest.score, latest.evidence_json = kind, score, evidence_json
            report.updated += 1
            continue
        left_id, right_id = (a, b)
        session.add(MatchCandidate(
            id=new_id(), kind=kind, left_id=left_id, right_id=right_id, score=score,
            evidence_json=evidence_json, status="open", created_at=now))
        report.created += 1
        report.by_kind[kind] = report.by_kind.get(kind, 0) + 1

    # open candidates that no longer qualify (PI changed, record merged, ...) are superseded
    for key, cands in existing.items():
        if key in proposed:
            continue
        for cand in cands:
            if cand.status == "open":
                cand.status = "superseded"
                report.superseded += 1
    session.flush()
    return report
