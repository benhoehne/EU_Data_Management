"""Excel snapshot export (guide §10).

Writes a single-file snapshot with one sheet per entity type. IDs and any
formula-like values are emitted as text. The workbook is written to a
temporary file and atomically replaced once closed.
"""
from __future__ import annotations

import os
from pathlib import Path

from openpyxl import Workbook
from sqlalchemy.orm import Session

from ..persistence.models import Project, Proposal

COLUMNS = (
    "id",
    "organisation_key",
    "source_key",
    "source_number",
    "acronym",
    "title",
    "status_code",
    "program_code",
    "call_identifier",
    "start_date",
    "end_date",
    "record_version",
    "source_changed_at",
)


def _as_text(value) -> str:
    if value is None:
        return ""
    return str(value)


def export_snapshot(session: Session, path: str | Path, profile: str = "standard") -> Path:
    del profile  # single built-in profile for now; field/column config is a follow-up
    workbook = Workbook()
    proposal_sheet = workbook.active
    proposal_sheet.title = "Proposals"
    project_sheet = workbook.create_sheet("Projects")

    for sheet, model in ((proposal_sheet, Proposal), (project_sheet, Project)):
        sheet.append(list(COLUMNS))
        for row in session.query(model).order_by(model.source_key):
            sheet.append([_as_text(getattr(row, column)) for column in COLUMNS])

    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".tmp")
    workbook.save(tmp)
    workbook.close()
    os.replace(tmp, out)
    return out