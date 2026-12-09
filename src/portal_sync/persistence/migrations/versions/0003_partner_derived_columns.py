"""partner derived columns (status, country, money)

Revision ID: 0003
Revises: 0002
"""
import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

TABLES = ("proposal_partners", "project_partners")
COLUMNS = (
    ("partner_status", sa.String(length=40)),
    ("country", sa.String(length=100)),
    ("total_cost", sa.String(length=64)),
    ("requested_ec_contribution", sa.String(length=64)),
)


def upgrade() -> None:
    for table in TABLES:
        for name, kind in COLUMNS:
            op.add_column(table, sa.Column(name, kind, nullable=True))


def downgrade() -> None:
    for table in TABLES:
        with op.batch_alter_table(table, schema=None) as batch_op:
            for name, _kind in COLUMNS:
                batch_op.drop_column(name)
