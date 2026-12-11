"""held_operations: value-vs-value clashes held for the operator (contract v1.5); additive

Revision ID: 0011
Revises: 0010

A ``set_value`` whose ``base_value_version`` is behind the current version and whose value differs
from the current one is not a conflict for the author any more: the ingest records it here
(``status`` = ``open``) and the operator decides with ``portal-sync conflicts resolve``.  The table
is published in the snapshot (additive, optional; apps that do not know it ignore it).  No existing
table or value is touched; the contract ``user_version`` stays 1.
"""
import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "held_operations",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("changeset_id", sa.String(36), nullable=False),
        sa.Column("op_index", sa.Integer, nullable=False),
        sa.Column("author", sa.String(100), nullable=False),
        sa.Column("entity_type", sa.String(40), nullable=False),
        sa.Column("entity_id", sa.String(36), nullable=False),
        sa.Column("field_id", sa.String(36), nullable=False),
        sa.Column("held_value", sa.Text, nullable=True),
        sa.Column("base_value_version", sa.Integer, nullable=False),
        sa.Column("current_value", sa.Text, nullable=True),
        sa.Column("current_version", sa.Integer, nullable=False),
        sa.Column("created_at", sa.String(40), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="open"),
        sa.Column("decision", sa.String(20), nullable=True),
        sa.Column("resolved_value", sa.Text, nullable=True),
        sa.Column("decided_by", sa.String(100), nullable=True),
        sa.Column("decided_at", sa.String(40), nullable=True),
        sa.UniqueConstraint("changeset_id", "op_index", name="uq_held_operations_op"),
    )
    op.create_index("ix_held_operations_status", "held_operations", ["status"])


def downgrade() -> None:
    op.drop_index("ix_held_operations_status", table_name="held_operations")
    op.drop_table("held_operations")
