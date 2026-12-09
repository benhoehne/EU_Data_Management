"""Repository helpers for the business and change-event tables."""
from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..domain.entities import EntityType
from .models import ChangeEvent, Project, Proposal

ENTITY_MODELS = {
    EntityType.PROPOSALS: Proposal,
    EntityType.PROJECTS: Project,
}


def entity_model(entity_type: EntityType):
    return ENTITY_MODELS[entity_type]


def find_entity(
    session: Session, entity_type: EntityType, organisation_key: str, source_key: str
):
    model = entity_model(entity_type)
    statement = select(model).where(
        model.organisation_key == organisation_key,
        model.source_key == source_key,
    )
    return session.scalars(statement).first()


def count_entities(session: Session, entity_type: EntityType, organisation_key: str) -> int:
    model = entity_model(entity_type)
    statement = (
        select(func.count())
        .select_from(model)
        .where(model.organisation_key == organisation_key)
    )
    return session.scalar(statement) or 0


def existing_entities(session: Session, entity_type: EntityType, organisation_key: str) -> dict:
    """Return existing entities keyed by source_key."""
    model = entity_model(entity_type)
    rows = session.scalars(
        select(model).where(model.organisation_key == organisation_key)
    ).all()
    return {row.source_key: row for row in rows}


def list_change_events(session: Session, run_id: str) -> list[ChangeEvent]:
    statement = (
        select(ChangeEvent)
        .where(ChangeEvent.run_id == run_id)
        .order_by(ChangeEvent.occurred_at, ChangeEvent.entity_type)
    )
    return list(session.scalars(statement).all())