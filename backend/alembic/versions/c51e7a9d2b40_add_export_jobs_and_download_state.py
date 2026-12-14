"""add export jobs and per-account download state

Revision ID: c51e7a9d2b40
Revises: a6c4e9b18f32
Create Date: 2026-12-15 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "c51e7a9d2b40"
down_revision: str | None = "a6c4e9b18f32"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "taskassignment",
        sa.Column(
            "downloaded", sa.Boolean(), server_default=sa.false(), nullable=False
        ),
    )
    op.create_index(
        "ix_taskassignment_downloaded",
        "taskassignment",
        ["downloaded"],
    )
    op.create_table(
        "exportjob",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("task_id", sa.Uuid(), nullable=True),
        sa.Column("campaign_id", sa.Uuid(), nullable=True),
        sa.Column("new_only", sa.Boolean(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("progress_percentage", sa.Integer(), nullable=False),
        sa.Column(
            "assignment_ids_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("storage_path", sa.String(), nullable=True),
        sa.Column("size_bytes", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("downloaded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_message", sa.String(), nullable=True),
        sa.CheckConstraint(
            "(task_id IS NOT NULL AND campaign_id IS NULL) OR "
            "(task_id IS NULL AND campaign_id IS NOT NULL)",
            name="ck_exportjob_single_scope",
        ),
        sa.CheckConstraint(
            "progress_percentage >= 0 AND progress_percentage <= 100",
            name="ck_exportjob_progress_range",
        ),
        sa.ForeignKeyConstraint(["campaign_id"], ["campaign.id"]),
        sa.ForeignKeyConstraint(["task_id"], ["task.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_exportjob_user_id", "exportjob", ["user_id"])
    op.create_index("ix_exportjob_task_id", "exportjob", ["task_id"])
    op.create_index("ix_exportjob_campaign_id", "exportjob", ["campaign_id"])
    op.create_index("ix_exportjob_status", "exportjob", ["status"])
    op.create_index("ix_exportjob_created_at", "exportjob", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_exportjob_created_at", table_name="exportjob")
    op.drop_index("ix_exportjob_status", table_name="exportjob")
    op.drop_index("ix_exportjob_campaign_id", table_name="exportjob")
    op.drop_index("ix_exportjob_task_id", table_name="exportjob")
    op.drop_index("ix_exportjob_user_id", table_name="exportjob")
    op.drop_table("exportjob")
    op.drop_index("ix_taskassignment_downloaded", table_name="taskassignment")
    op.drop_column("taskassignment", "downloaded")
