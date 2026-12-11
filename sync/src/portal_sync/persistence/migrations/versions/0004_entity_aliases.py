"""entity aliases and acronym history (step A2), with backfill

Revision ID: 0004
Revises: 0003

``entity_aliases`` maps every portal identifier a record was ever seen under
(``internal_id``, ``draft_id``, ``number``, ``business_identifier``) to the stable local
record id.  ``acronym_history`` keeps every acronym a record has carried.

Backfill: aliases from the identifier columns of existing records (and ``draftId`` from the
retained raw payload, when there is one).  Deterministic order (first import, then id).  If two
existing records already share an identifier value the first one keeps the alias and the
duplicate is skipped (the migration never fails and never deletes a record); the importer then
reports such a conflict explicitly when it meets it.
"""
import json

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

ENTITY_TABLES = ("proposals", "projects")


def upgrade() -> None:
    op.create_table(
        "entity_aliases",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("organisation_key", sa.String(255), nullable=False),
        sa.Column("entity_type", sa.String(40), nullable=False),
        sa.Column("entity_id", sa.String(36), nullable=False),
        sa.Column("alias_kind", sa.String(30), nullable=False),
        sa.Column("alias_value", sa.String(255), nullable=False),
        sa.Column("first_seen_run", sa.String(36), nullable=True),
        sa.Column("last_seen_run", sa.String(36), nullable=True),
        sa.UniqueConstraint(
            "organisation_key", "entity_type", "alias_kind", "alias_value",
            name="uq_entity_aliases_value",
        ),
        sa.CheckConstraint(
            "alias_kind IN ('internal_id','draft_id','number','business_identifier')",
            name="ck_entity_alias_kind",
        ),
        sa.CheckConstraint("entity_type IN ('proposals','projects')", name="ck_entity_alias_type"),
    )
    op.create_index("ix_entity_aliases_entity", "entity_aliases", ["entity_type", "entity_id"])
    op.create_table(
        "acronym_history",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("entity_type", sa.String(40), nullable=False),
        sa.Column("entity_id", sa.String(36), nullable=False),
        sa.Column("acronym", sa.String(255), nullable=False),
        sa.Column("first_seen_at", sa.String(40), nullable=False),
        sa.Column("last_seen_at", sa.String(40), nullable=False),
        sa.UniqueConstraint("entity_type", "entity_id", "acronym", name="uq_acronym_history"),
    )

    bind = op.get_bind()
    for table in ENTITY_TABLES:
        rows = bind.execute(
            sa.text(
                f"SELECT id, organisation_key, internal_id, source_number, business_identifier, "
                f"acronym, first_imported_at, COALESCE(source_changed_at, first_imported_at), "
                f"source_payload_json FROM {table} ORDER BY first_imported_at, id"
            )
        ).all()
        seen: set[tuple[str, str, str]] = set()
        for row in rows:
            entity_id, org = row[0], row[1]
            values = {"internal_id": row[2], "number": row[3], "business_identifier": row[4]}
            if row[8]:
                try:
                    draft = json.loads(row[8]).get("draftId")
                except (ValueError, AttributeError):
                    draft = None
                if draft not in (None, ""):
                    values["draft_id"] = str(draft).strip()
            for kind, value in values.items():
                if value in (None, ""):
                    continue
                key = (org, kind, str(value))
                if key in seen:
                    continue
                seen.add(key)
                bind.execute(
                    sa.text(
                        "INSERT INTO entity_aliases (organisation_key, entity_type, entity_id, "
                        "alias_kind, alias_value) VALUES (:o, :t, :e, :k, :v)"
                    ),
                    {"o": org, "t": table, "e": entity_id, "k": kind, "v": str(value)},
                )
            if row[5] not in (None, ""):
                bind.execute(
                    sa.text(
                        "INSERT INTO acronym_history (entity_type, entity_id, acronym, "
                        "first_seen_at, last_seen_at) VALUES (:t, :e, :a, :f, :l)"
                    ),
                    {"t": table, "e": entity_id, "a": row[5], "f": row[6], "l": row[7]},
                )


def downgrade() -> None:
    op.drop_table("acronym_history")
    op.drop_index("ix_entity_aliases_entity", table_name="entity_aliases")
    op.drop_table("entity_aliases")
