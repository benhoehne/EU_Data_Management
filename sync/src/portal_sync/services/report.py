"""Run reporting helpers (guide §8, §12)."""
from __future__ import annotations

from sqlalchemy.orm import Session

from ..persistence import repositories


def format_outcome(outcome) -> str:
    lines = [
        f"entity: {outcome.entity_type.value}",
        f"received:   {outcome.received}",
        f"valid:      {outcome.valid}",
        f"new:        {outcome.new}",
        f"changed:    {outcome.changed}",
        f"unchanged:  {outcome.unchanged}",
        f"not_seen:   {outcome.not_seen}",
        f"blocked:    {outcome.blocked}",
        f"failed:     {outcome.failed}",
    ]
    if outcome.run_id:
        lines.append(f"run_id:     {outcome.run_id}")
    if outcome.unknown_fields:
        lines.append("unknown source fields: " + ", ".join(outcome.unknown_fields))
    if outcome.errors:
        lines.append("errors:")
        lines.extend(f"  - {error}" for error in outcome.errors)
    return "\n".join(lines)


def format_changes(session: Session, run_id: str) -> str:
    events = repositories.list_change_events(session, run_id)
    if not events:
        return f"No change events recorded for run {run_id}"
    lines = [f"Change events for run {run_id} ({len(events)}):"]
    for event in events:
        lines.append(
            f"  {event.change_type:8} {event.entity_type}:{event.entity_id} "
            f"v{event.old_version}->v{event.new_version}"
        )
        if event.changed_fields_json:
            lines.append(f"      fields: {event.changed_fields_json}")
    return "\n".join(lines)