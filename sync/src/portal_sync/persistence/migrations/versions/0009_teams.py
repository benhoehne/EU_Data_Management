"""teams, team_members and field_definitions.team_key (contract v1.3, step B9); additive

Revision ID: 0009
Revises: 0008

``teams`` (key, label) and ``team_members`` (team_key, user) are maintained by the operator
command ``portal-sync teams apply``; ``field_definitions.team_key`` is NULL for a global field
and the key of a team for a team field.  Published in the snapshot (contract v1.3).  Additive
only: existing fields stay global, no value is touched, the contract ``user_version`` stays 1.
"""
import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "teams",
        sa.Column("key", sa.String(64), primary_key=True),
        sa.Column("label", sa.String(100), nullable=False),
    )
    op.create_table(
        "team_members",
        sa.Column("team_key", sa.String(64), sa.ForeignKey("teams.key", ondelete="CASCADE"),
                  primary_key=True),
        sa.Column("user", sa.String(40), primary_key=True),
    )
    # plain nullable column (no foreign key): SQLite adds it in place, no table rebuild
    op.add_column("field_definitions", sa.Column("team_key", sa.String(64), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("field_definitions", schema=None) as batch_op:
        batch_op.drop_column("team_key")
    op.drop_table("team_members")
    op.drop_table("teams")
