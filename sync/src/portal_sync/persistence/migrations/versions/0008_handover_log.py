"""handover_log: operator-role hand-over bookkeeping (append-only, local, not published)

Revision ID: 0008
Revises: 0007

``portal-sync handover export`` appends an ``export`` row (who/when/host/last published seq) and
the master then counts as handed over until a later ``import`` row exists.  Additive; not part of
the published snapshot, so the contract ``user_version`` stays 1.
"""
import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "handover_log",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("event", sa.String(20), nullable=False),
        sa.Column("at", sa.String(40), nullable=False),
        sa.Column("host", sa.String(255), nullable=False),
        sa.Column("operator", sa.String(255), nullable=False),
        sa.Column("last_seq", sa.Integer, nullable=True),
        sa.Column("note", sa.Text, nullable=True),
        sa.CheckConstraint("event IN ('export','export_aborted','import')", name="ck_handover_event"),
    )


def downgrade() -> None:
    op.drop_table("handover_log")
