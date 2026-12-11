"""user fields, edit log, applied changesets, match tables (contract schema v1)

Revision ID: 0005
Revises: 0003
Create Date: 2026-12-11

NOTE: ``down_revision`` is ``0003`` because migration ``0004`` (step A2, aliases) is not merged
yet. When it lands, change ``down_revision`` to ``"0004"``; nothing here depends on it.

Replaces the (empty) ``proposal_annotations`` / ``project_annotations`` tables.  Any rows
that do exist are carried over into user fields (one text field per distinct key).
Sets ``PRAGMA user_version`` to the contract schema version (see contracts/schema.md).
"""
import uuid

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0003"
branch_labels = None
depends_on = None

CONTRACT_SCHEMA_VERSION = 1
SEED_TIME = "2026-01-01T00:00:00Z"  # constant: the migration must be deterministic
FIELD_NS = uuid.UUID("6f1c1a52-3d0e-4c53-9d9b-0e5a1f2b7c10")

ENTITY_TABLES = (("proposal", "proposals"), ("project", "projects"))


def _field_id(entity_type: str, key: str) -> str:
    return str(uuid.uuid5(FIELD_NS, f"{entity_type}:{key}"))


def upgrade() -> None:
    bind = op.get_bind()

    op.create_table(
        "field_definitions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("entity_type", sa.String(40), nullable=False),
        sa.Column("key", sa.String(100), nullable=False),
        sa.Column("label", sa.String(255), nullable=False),
        sa.Column("type", sa.String(20), nullable=False),
        sa.Column("is_match_key", sa.Integer, nullable=False, server_default="0"),
        sa.Column("choices_json", sa.Text, nullable=True),
        sa.Column("owner", sa.String(20), nullable=False, server_default="user"),
        sa.Column("created_by", sa.String(100), nullable=False),
        sa.Column("created_at", sa.String(40), nullable=False),
        sa.Column("archived_at", sa.String(40), nullable=True),
        sa.UniqueConstraint("entity_type", "key", name="uq_field_definitions_entity_key"),
        sa.CheckConstraint("entity_type IN ('proposal','project')", name="ck_field_entity_type"),
        sa.CheckConstraint(
            "type IN ('text','number','date','bool','choice','user')", name="ck_field_type"
        ),
        sa.CheckConstraint("owner IN ('portal','user')", name="ck_field_owner"),
        sa.CheckConstraint("is_match_key IN (0,1)", name="ck_field_match_key"),
    )
    op.create_table(
        "entity_field_values",
        sa.Column("entity_type", sa.String(40), nullable=False),
        sa.Column("entity_id", sa.String(36), nullable=False),
        sa.Column("field_id", sa.String(36), sa.ForeignKey("field_definitions.id"), nullable=False),
        sa.Column("value", sa.Text, nullable=True),
        sa.Column("value_version", sa.Integer, nullable=False, server_default="1"),
        sa.Column("updated_by", sa.String(100), nullable=False),
        sa.Column("updated_at", sa.String(40), nullable=False),
        sa.PrimaryKeyConstraint("entity_type", "entity_id", "field_id"),
    )
    op.create_index("ix_entity_field_values_entity_id", "entity_field_values", ["entity_id"])
    op.create_index("ix_entity_field_values_field_id", "entity_field_values", ["field_id"])

    op.create_table(
        "edit_log",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("changeset_id", sa.String(36), nullable=True),
        sa.Column("op_index", sa.Integer, nullable=True),
        sa.Column("op", sa.String(40), nullable=False),
        sa.Column("author", sa.String(100), nullable=False),
        sa.Column("at", sa.String(40), nullable=False),
        sa.Column("entity_type", sa.String(40), nullable=True),
        sa.Column("entity_id", sa.String(36), nullable=True),
        sa.Column("field_id", sa.String(36), nullable=True),
        sa.Column("old_value", sa.Text, nullable=True),
        sa.Column("new_value", sa.Text, nullable=True),
        sa.Column("detail_json", sa.Text, nullable=True),
    )
    op.create_index("ix_edit_log_changeset_id", "edit_log", ["changeset_id"])
    op.execute(
        "CREATE TRIGGER edit_log_no_update BEFORE UPDATE ON edit_log "
        "BEGIN SELECT RAISE(ABORT, 'edit_log is append-only'); END"
    )
    op.execute(
        "CREATE TRIGGER edit_log_no_delete BEFORE DELETE ON edit_log "
        "BEGIN SELECT RAISE(ABORT, 'edit_log is append-only'); END"
    )

    op.create_table(
        "applied_changesets",
        sa.Column("changeset_id", sa.String(36), primary_key=True),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("reason", sa.Text, nullable=True),
        sa.Column("applied_at", sa.String(40), nullable=False),
        sa.Column("author", sa.String(100), nullable=True),
        sa.Column("results_json", sa.Text, nullable=True),
        sa.CheckConstraint(
            "status IN ('applied','partial','conflict','rejected')", name="ck_applied_status"
        ),
    )

    op.create_table(
        "match_candidates",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("kind", sa.String(30), nullable=False),
        sa.Column("left_id", sa.String(36), nullable=False),
        sa.Column("right_id", sa.String(36), nullable=False),
        sa.Column("score", sa.Float, nullable=False, server_default="0"),
        sa.Column("evidence_json", sa.Text, nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="open"),
        sa.Column("created_at", sa.String(40), nullable=False),
        sa.Column("decided_by", sa.String(100), nullable=True),
        sa.Column("decided_at", sa.String(40), nullable=True),
        sa.Column("decision_changeset_id", sa.String(36), nullable=True),
        sa.CheckConstraint(
            "kind IN ('same_proposal','duplicate','resubmission','proposal_project')",
            name="ck_match_kind",
        ),
        sa.CheckConstraint(
            "status IN ('open','accepted','rejected','superseded')", name="ck_match_status"
        ),
    )
    op.create_index("ix_match_candidates_left_id", "match_candidates", ["left_id"])
    op.create_index("ix_match_candidates_right_id", "match_candidates", ["right_id"])

    op.create_table(
        "merge_log",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("entity_type", sa.String(40), nullable=False),
        sa.Column("survivor_id", sa.String(36), nullable=False),
        sa.Column("merged_id", sa.String(36), nullable=False),
        sa.Column("candidate_id", sa.String(36), nullable=True),
        sa.Column("merged_by", sa.String(100), nullable=False),
        sa.Column("merged_at", sa.String(40), nullable=False),
        sa.Column("undone_at", sa.String(40), nullable=True),
        sa.Column("undone_by", sa.String(100), nullable=True),
        sa.Column("detail_json", sa.Text, nullable=True),
    )
    op.create_index("ix_merge_log_survivor_id", "merge_log", ["survivor_id"])
    op.create_index("ix_merge_log_merged_id", "merge_log", ["merged_id"])

    for _etype, table in ENTITY_TABLES:
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.add_column(sa.Column("merged_into", sa.String(36), nullable=True))

    # Seed the predefined match key.
    fields = sa.table(
        "field_definitions",
        *[
            sa.column(c)
            for c in (
                "id", "entity_type", "key", "label", "type", "is_match_key", "owner",
                "created_by", "created_at",
            )
        ],
    )
    op.bulk_insert(
        fields,
        [
            {
                "id": _field_id(etype, "pi"), "entity_type": etype, "key": "pi",
                "label": "PI", "type": "text", "is_match_key": 1, "owner": "user",
                "created_by": "system", "created_at": SEED_TIME,
            }
            for etype, _t in ENTITY_TABLES
        ],
    )

    # Carry over annotations (empty in practice), then drop the old tables.
    for etype, _table in ENTITY_TABLES:
        ann, fk = f"{etype}_annotations", f"{etype}_id"
        rows = bind.execute(
            sa.text(f"SELECT {fk}, key, value, created_at, updated_at FROM {ann} ORDER BY id")
        ).fetchall()
        for key in sorted({r[1] for r in rows if r[1] != "pi"}):
            bind.execute(
                sa.text(
                    "INSERT INTO field_definitions (id, entity_type, key, label, type, "
                    "is_match_key, owner, created_by, created_at) "
                    "VALUES (:id, :e, :k, :k, 'text', 0, 'user', 'migration', :t)"
                ),
                {"id": _field_id(etype, key), "e": etype, "k": key, "t": SEED_TIME},
            )
        for entity_id, key, value, created_at, updated_at in rows:
            bind.execute(
                sa.text(
                    "INSERT OR REPLACE INTO entity_field_values (entity_type, entity_id, "
                    "field_id, value, value_version, updated_by, updated_at) "
                    "VALUES (:e, :i, :f, :v, 1, 'migration', :t)"
                ),
                {
                    "e": etype, "i": entity_id, "f": _field_id(etype, key), "v": value,
                    "t": updated_at or created_at,
                },
            )
        op.drop_table(ann)  # SQLite drops the table's indexes with it

    op.execute(f"PRAGMA user_version = {CONTRACT_SCHEMA_VERSION}")


def downgrade() -> None:
    bind = op.get_bind()
    for etype, table in ENTITY_TABLES:
        ann, fk = f"{etype}_annotations", f"{etype}_id"
        op.create_table(
            ann,
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column(
                fk, sa.String(36), sa.ForeignKey(f"{table}.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("key", sa.String(255), nullable=False),
            sa.Column("value", sa.Text, nullable=True),
            sa.Column("created_at", sa.String(40), nullable=False),
            sa.Column("updated_at", sa.String(40), nullable=True),
        )
        with op.batch_alter_table(ann, schema=None) as batch_op:
            batch_op.create_index(f"ix_{ann}_{fk}", [fk], unique=False)
        rows = bind.execute(
            sa.text(
                "SELECT v.entity_id, d.key, v.value, v.updated_at FROM entity_field_values v "
                "JOIN field_definitions d ON d.id = v.field_id WHERE v.entity_type = :e"
            ),
            {"e": etype},
        ).fetchall()
        for entity_id, key, value, updated_at in rows:
            bind.execute(
                sa.text(
                    f"INSERT INTO {ann} (id, {fk}, key, value, created_at, updated_at) "
                    "VALUES (:id, :i, :k, :v, :t, :t)"
                ),
                {"id": str(uuid.uuid4()), "i": entity_id, "k": key, "v": value, "t": updated_at},
            )
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.drop_column("merged_into")
    for table in ("merge_log", "match_candidates", "applied_changesets"):
        op.drop_table(table)
    op.execute("DROP TRIGGER IF EXISTS edit_log_no_update")
    op.execute("DROP TRIGGER IF EXISTS edit_log_no_delete")
    op.drop_table("edit_log")
    op.drop_table("entity_field_values")
    op.drop_table("field_definitions")
    op.execute("PRAGMA user_version = 0")
