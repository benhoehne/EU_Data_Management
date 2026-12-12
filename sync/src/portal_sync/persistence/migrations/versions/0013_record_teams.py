"""record_teams: the team of a proposal or project (contract v1.8, step B14); additive

Revision ID: 0013
Revises: 0012

One row per record that was ever assigned to a team (``assign_team`` operation or ``portal-sync
teams assign``).  ``team_key`` is NULL after a release: the row stays so that ``version`` keeps
counting (a deleted row would restart at 0 and let a stale base-0 claim apply).  No foreign key
(``entity_id`` points into two tables, ``team_key`` may name a team that was removed later; readers
treat an unknown key as "not assigned").  Published in the snapshot (optional table, absent in older
snapshots).  Nothing existing is touched; the contract ``user_version`` stays 1.
"""
import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "record_teams",
        sa.Column("entity_type", sa.String(40), nullable=False),
        sa.Column("entity_id", sa.String(36), nullable=False),
        sa.Column("team_key", sa.String(64), nullable=True),
        sa.Column("version", sa.Integer, nullable=False, server_default="1"),
        sa.Column("updated_by", sa.String(100), nullable=False),
        sa.Column("updated_at", sa.String(40), nullable=False),
        sa.Column("changeset_id", sa.String(36), nullable=True),
        sa.PrimaryKeyConstraint("entity_type", "entity_id", name="pk_record_teams"),
    )
    op.create_index("ix_record_teams_team", "record_teams", ["team_key"])


def downgrade() -> None:
    op.drop_index("ix_record_teams_team", table_name="record_teams")
    op.drop_table("record_teams")
