"""Automatic proposal -> project links on exact portal number (step A4).

Only exact equality of the non-empty ``source_number`` within one organisation counts.
Ambiguous numbers (several visible records on one side) are skipped and reported, never guessed.
Existing links are never changed or removed; the function is idempotent.
"""
from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.orm import Session

from ..persistence.models import new_id, utc_now_iso


@dataclass
class LinkReport:
    created: int = 0
    already_linked: int = 0
    ambiguous: int = 0


def link_by_number(session: Session, *, now: str | None = None) -> LinkReport:
    now = now or utc_now_iso()
    report = LinkReport()
    rows = session.execute(text(
        "SELECT a.organisation_key, a.source_number, "
        "  (SELECT COUNT(*) FROM proposals x WHERE x.organisation_key = a.organisation_key "
        "     AND x.source_number = a.source_number AND x.merged_into IS NULL) AS n_prop, "
        "  (SELECT COUNT(*) FROM projects y WHERE y.organisation_key = a.organisation_key "
        "     AND y.source_number = a.source_number AND y.merged_into IS NULL) AS n_proj "
        "FROM proposals a WHERE a.merged_into IS NULL AND TRIM(COALESCE(a.source_number,'')) <> '' "
        "AND EXISTS (SELECT 1 FROM projects p WHERE p.organisation_key = a.organisation_key "
        "  AND p.source_number = a.source_number AND p.merged_into IS NULL) "
        "GROUP BY a.organisation_key, a.source_number ORDER BY a.organisation_key, a.source_number"
    )).all()
    for org, number, n_prop, n_proj in rows:
        if n_prop != 1 or n_proj != 1:
            report.ambiguous += 1
            continue
        prop = session.execute(text(
            "SELECT id FROM proposals WHERE organisation_key = :o AND source_number = :n "
            "AND merged_into IS NULL"), {"o": org, "n": number}).scalar()
        proj = session.execute(text(
            "SELECT id FROM projects WHERE organisation_key = :o AND source_number = :n "
            "AND merged_into IS NULL"), {"o": org, "n": number}).scalar()
        exists = session.execute(text(
            "SELECT 1 FROM proposal_project_links WHERE proposal_id = :p AND project_id = :q"),
            {"p": prop, "q": proj}).first()
        if exists:
            report.already_linked += 1
            continue
        session.execute(text(
            "INSERT INTO proposal_project_links (id, proposal_id, project_id, link_source, "
            "created_at) VALUES (:i, :p, :q, 'number', :t)"),
            {"i": new_id(), "p": prop, "q": proj, "t": now})
        report.created += 1
    session.flush()
    return report
