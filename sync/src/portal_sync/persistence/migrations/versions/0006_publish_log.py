"""publish_log (operator side) and changeset metadata (app version, base snapshot seq)

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-11

Step A6. ``publish_log`` is local bookkeeping and is NOT part of the published snapshot.
``applied_changesets`` gets two nullable columns so that ``portal-sync status`` can list the app
versions seen; additive, no contract version bump.
Chain note: ``0005`` still has ``down_revision = "0003"`` until A2 (``0004``) is merged.
"""
import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "publish_log",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("seq", sa.Integer, nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("snapshot", sa.String(128), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("size", sa.Integer, nullable=False),
        sa.Column("manifest_json", sa.Text, nullable=False),
        sa.Column("manifest_sha256", sa.String(64), nullable=False),
        sa.Column("created_at", sa.String(40), nullable=False),
        sa.Column("published_at", sa.String(40), nullable=True),
        sa.CheckConstraint("status IN ('pending','published','aborted')", name="ck_publish_status"),
    )
    op.create_index("ix_publish_log_seq", "publish_log", ["seq"])
    with op.batch_alter_table("applied_changesets", schema=None) as batch_op:
        batch_op.add_column(sa.Column("app_version", sa.String(40), nullable=True))
        batch_op.add_column(sa.Column("base_snapshot_seq", sa.Integer, nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("applied_changesets", schema=None) as batch_op:
        batch_op.drop_column("base_snapshot_seq")
        batch_op.drop_column("app_version")
    op.drop_table("publish_log")
