"""link provenance and resubmission links (steps A3/A4); additive

Revision ID: 0006
Revises: 0005

Adds ``link_source`` / ``candidate_id`` / ``created_at`` to ``proposal_project_links``
(``number`` = automatic link on exact portal number, ``candidate`` = accepted match, NULL =
pre-existing) and the new ``proposal_links`` table (resubmission links between two proposals).
Additive only, so the contract ``user_version`` stays 1.
"""
import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("proposal_project_links", schema=None) as batch_op:
        batch_op.add_column(sa.Column("link_source", sa.String(20), nullable=True))
        batch_op.add_column(sa.Column("candidate_id", sa.String(36), nullable=True))
        batch_op.add_column(sa.Column("created_at", sa.String(40), nullable=True))
    op.create_table(
        "proposal_links",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("left_id", sa.String(36), sa.ForeignKey("proposals.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("right_id", sa.String(36), sa.ForeignKey("proposals.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("link_kind", sa.String(30), nullable=False),
        sa.Column("candidate_id", sa.String(36), nullable=True),
        sa.Column("created_by", sa.String(100), nullable=False),
        sa.Column("created_at", sa.String(40), nullable=False),
        sa.Column("note", sa.Text, nullable=True),
        sa.UniqueConstraint("left_id", "right_id", "link_kind", name="uq_proposal_links_pair"),
        sa.CheckConstraint("left_id <> right_id", name="ck_proposal_links_distinct"),
    )
    op.create_index("ix_proposal_links_left_id", "proposal_links", ["left_id"])
    op.create_index("ix_proposal_links_right_id", "proposal_links", ["right_id"])


def downgrade() -> None:
    op.drop_table("proposal_links")
    with op.batch_alter_table("proposal_project_links", schema=None) as batch_op:
        batch_op.drop_column("created_at")
        batch_op.drop_column("candidate_id")
        batch_op.drop_column("link_source")
