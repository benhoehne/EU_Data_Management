"""Formula-safe, atomic Excel snapshot and delta exports (guide §10)."""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..domain.classification import classification_parts
from ..domain.entities import ALL_ENTITY_TYPES, EntityType
from ..errors import ConfigurationError
from ..persistence.models import (
    ChangeEvent,
    ExcelExportState,
    ExportRun,
    Project,
    Proposal,
    new_id,
    utc_now_iso,
)

COLUMNS = (
    "id", "organisation_key", "source_key", "source_number", "acronym", "title",
    "status_code", "program_code", "program_name", "funding_scheme", "funding_scheme_name",
    "call_identifier", "call_title", "topic", "topic_title",
    "start_date", "end_date", "record_version", "source_changed_at",
)
# Stored as the portal's classification JSON; exported as code + readable name.
CLASSIFICATION_COLUMNS = {
    "program_code": ("program_code", 0), "program_name": ("program_code", 1),
    "funding_scheme": ("funding_scheme", 0), "funding_scheme_name": ("funding_scheme", 1),
    "call_identifier": ("call_identifier", 0), "call_title": ("call_identifier", 1),
    "topic": ("topic", 0), "topic_title": ("topic", 1),
}
# The portal sends dates as epoch milliseconds; the snapshot shows calendar days (UTC).
EPOCH_MS_COLUMNS = frozenset({"start_date", "end_date"})
CHANGE_COLUMNS = (
    "entity_type", "entity_id", "source_key", "change_type", "old_version",
    "new_version", "changed_fields", "occurred_at",
)
ENTITY_MODELS = {EntityType.PROPOSALS: Proposal, EntityType.PROJECTS: Project}
SHEET_NAMES = {EntityType.PROPOSALS: "Proposals", EntityType.PROJECTS: "Projects"}
SUPPORTED_PROFILES = {"standard"}


@dataclass(frozen=True)
class ExcelExportResult:
    path: Path
    run_id: str
    mode: str
    row_count: int


def _append_text_row(sheet, values) -> None:
    """Force string cells, including values openpyxl would treat as formulas."""
    sheet.append(["" if value is None else str(value) for value in values])
    for cell in sheet[sheet.max_row]:
        cell.data_type = "s"
        cell.number_format = "@"


def _epoch_ms_to_day(raw: Any) -> str | None:
    if raw in (None, ""):
        return None
    try:
        return datetime.fromtimestamp(int(raw) / 1000, UTC).strftime("%Y-%m-%d")
    except (ValueError, OverflowError, OSError):
        return str(raw)  # unknown format: keep the original rather than hide it


def _business_values(entity) -> dict[str, Any]:
    values: dict[str, Any] = {}
    for column in COLUMNS:
        if column in CLASSIFICATION_COLUMNS:
            source, index = CLASSIFICATION_COLUMNS[column]
            values[column] = classification_parts(getattr(entity, source))[index]
        elif column in EPOCH_MS_COLUMNS:
            values[column] = _epoch_ms_to_day(getattr(entity, column))
        else:
            values[column] = getattr(entity, column)
    return values


def _target_hash(values: dict[str, Any]) -> str:
    canonical = json.dumps(
        values, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _scoped_entities(session: Session, organisation_key: str | None):
    for entity_type in ALL_ENTITY_TYPES:
        model = ENTITY_MODELS[entity_type]
        statement = select(model).order_by(model.source_key, model.id)
        if organisation_key is not None:
            statement = statement.where(model.organisation_key == organisation_key)
        yield entity_type, list(session.scalars(statement).all())


def _write_workbook(
    session: Session,
    path: Path,
    selected: dict[EntityType, list[tuple[Any, dict[str, Any], str, int | None]]],
    *,
    include_changes: bool,
) -> None:
    workbook = Workbook()
    proposal_sheet = workbook.active
    proposal_sheet.title = SHEET_NAMES[EntityType.PROPOSALS]
    sheets = {
        EntityType.PROPOSALS: proposal_sheet,
        EntityType.PROJECTS: workbook.create_sheet(SHEET_NAMES[EntityType.PROJECTS]),
    }
    changes_sheet = workbook.create_sheet("Changes") if include_changes else None
    if changes_sheet is not None:
        _append_text_row(changes_sheet, CHANGE_COLUMNS)

    for entity_type in ALL_ENTITY_TYPES:
        sheet = sheets[entity_type]
        _append_text_row(sheet, COLUMNS)
        for entity, values, _target, previous_version in selected[entity_type]:
            _append_text_row(sheet, values.values())
            if changes_sheet is None:
                continue
            statement = (
                select(ChangeEvent)
                .where(
                    ChangeEvent.entity_type == entity_type.value,
                    ChangeEvent.entity_id == entity.id,
                    ChangeEvent.new_version > (previous_version or 0),
                    ChangeEvent.new_version <= entity.record_version,
                )
                .order_by(ChangeEvent.occurred_at, ChangeEvent.id)
            )
            for event in session.scalars(statement):
                _append_text_row(
                    changes_sheet,
                    (
                        entity_type.value, entity.id, entity.source_key,
                        event.change_type, event.old_version, event.new_version,
                        event.changed_fields_json, event.occurred_at,
                    ),
                )

    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".xlsx", dir=path.parent
    )
    os.close(descriptor)
    temporary = Path(temporary_name)
    try:
        workbook.save(temporary)
        workbook.close()
        os.replace(temporary, path)
    finally:
        workbook.close()
        temporary.unlink(missing_ok=True)


def export_excel(
    session: Session,
    path: str | Path,
    *,
    profile: str = "standard",
    mode: str = "snapshot",
    organisation_key: str | None = None,
) -> ExcelExportResult:
    """Write a snapshot or latest-state delta and checkpoint successful output.

    Delta hashes cover only ``COLUMNS``. A successful snapshot is required once
    per profile and organisation scope. Files and SQLite cannot commit atomically
    together; a database failure after file replacement therefore causes a safe,
    repeated delta on the next run rather than a skipped change.
    """
    if profile not in SUPPORTED_PROFILES:
        raise ConfigurationError(
            f"Unknown Excel profile {profile!r}; available: {', '.join(SUPPORTED_PROFILES)}"
        )
    if mode not in {"snapshot", "delta"}:
        raise ConfigurationError("Excel export mode must be 'snapshot' or 'delta'")
    started_at = utc_now_iso()
    scope = organisation_key if organisation_key is not None else "*"

    successful_runs = select(ExportRun).where(
        ExportRun.adapter == "excel",
        ExportRun.profile == profile,
        ExportRun.organisation_key == scope,
        ExportRun.status == "success",
    )
    if mode == "delta":
        snapshot = session.scalars(
            successful_runs.where(ExportRun.mode == "snapshot").limit(1)
        ).first()
        if snapshot is None:
            raise ConfigurationError(
                "Excel delta requires a successful snapshot for this profile and organisation"
            )

    states = session.scalars(
        select(ExcelExportState).where(
            ExcelExportState.profile == profile,
            ExcelExportState.organisation_key == scope,
        )
    ).all()
    state_by_entity = {(state.entity_type, state.entity_id): state for state in states}
    selected: dict[EntityType, list[tuple[Any, dict[str, Any], str, int | None]]] = {
        entity_type: [] for entity_type in ALL_ENTITY_TYPES
    }
    for entity_type, entities in _scoped_entities(session, organisation_key):
        for entity in entities:
            values = _business_values(entity)
            target_hash = _target_hash(values)
            state = state_by_entity.get((entity_type.value, entity.id))
            previous_version = state.confirmed_version if state is not None else None
            if mode == "snapshot" or state is None or state.target_hash != target_hash:
                selected[entity_type].append((entity, values, target_hash, previous_version))

    out = Path(path)
    _write_workbook(session, out, selected, include_changes=mode == "delta")
    completed_at = utc_now_iso()

    try:
        for entity_type, rows in selected.items():
            for entity, _values, target_hash, _previous_version in rows:
                key = (entity_type.value, entity.id)
                state = state_by_entity.get(key)
                if state is None:
                    state = ExcelExportState(
                        profile=profile,
                        organisation_key=scope,
                        entity_type=entity_type.value,
                        entity_id=entity.id,
                    )
                    session.add(state)
                    state_by_entity[key] = state
                state.target_hash = target_hash
                state.confirmed_version = entity.record_version
                state.exported_at = completed_at
        run_id = new_id()
        row_count = sum(len(rows) for rows in selected.values())
        session.add(
            ExportRun(
                id=run_id,
                adapter="excel",
                profile=profile,
                mode=mode,
                organisation_key=scope,
                status="success",
                row_count=row_count,
                output_path=str(out),
                started_at=started_at,
                completed_at=completed_at,
            )
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
    return ExcelExportResult(path=out, run_id=run_id, mode=mode, row_count=row_count)


def export_snapshot(
    session: Session,
    path: str | Path,
    profile: str = "standard",
    organisation_key: str | None = None,
) -> Path:
    """Backward-compatible snapshot wrapper."""
    return export_excel(
        session,
        path,
        profile=profile,
        mode="snapshot",
        organisation_key=organisation_key,
    ).path

