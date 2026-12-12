"""proposal_partners: contact person columns (contract v1.7); additive

Revision ID: 0012
Revises: 0011

The portal's own-organisation partner entry of a proposal carries ``contactInfo`` (e-mail, first and
last name, contact role).  Three nullable text columns hold it next to ``role``; the snapshot
publishes them (they are not stripped).  Existing rows stay NULL until ``portal-sync db
rebuild-partners`` re-derives them from the retained raw payloads, or until the record changes.
Nothing else is touched; the contract ``user_version`` stays 1.
"""
import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None

COLUMNS = ("contact_email", "contact_name", "contact_role")


def upgrade() -> None:
    with op.batch_alter_table("proposal_partners") as batch_op:
        for name in COLUMNS:
            batch_op.add_column(sa.Column(name, sa.String(255), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("proposal_partners") as batch_op:
        for name in reversed(COLUMNS):
            batch_op.drop_column(name)
