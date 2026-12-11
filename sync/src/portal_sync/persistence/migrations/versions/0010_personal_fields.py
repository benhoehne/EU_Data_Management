"""field_definitions.owner_user: personal fields (contract v1.4, step B9a); additive

Revision ID: 0010
Revises: 0009

``owner_user`` is NULL for a global or team field and the (sanitised) name of the creating user
for a personal field: only that user can change its values, add dropdown values or archive it.
Mutually exclusive with ``team_key``.  Not access control (the snapshot stays readable by all).
Existing fields keep NULL; no value is touched; the contract ``user_version`` stays 1.
"""
import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # plain nullable column: SQLite adds it in place, no table rebuild
    op.add_column("field_definitions", sa.Column("owner_user", sa.String(40), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("field_definitions", schema=None) as batch_op:
        batch_op.drop_column("owner_user")
