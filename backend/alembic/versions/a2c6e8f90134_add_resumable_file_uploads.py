"""add resumable S3 multipart upload sessions

Revision ID: a2c6e8f90134
Revises: c54e9f2a13bc
Create Date: 2026-12-05 18:00:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a2c6e8f90134"
down_revision: str | None = "c54e9f2a13bc"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column(
        "assignmentresponsefile",
        "size_bytes",
        existing_type=sa.Integer(),
        type_=sa.BigInteger(),
        existing_nullable=False,
    )
    op.add_column(
        "resourcefile",
        sa.Column("size_bytes", sa.BigInteger(), nullable=True),
    )
    op.create_table(
        "fileuploadsession",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("client_upload_id", sa.Uuid(), nullable=False),
        sa.Column("purpose", sa.String(length=32), nullable=False),
        sa.Column("task_id", sa.Uuid(), nullable=True),
        sa.Column("assignment_id", sa.Uuid(), nullable=True),
        sa.Column("question_key", sa.String(length=100), nullable=True),
        sa.Column("storage_path", sa.String(), nullable=False),
        sa.Column("multipart_upload_id", sa.String(), nullable=False),
        sa.Column("original_name", sa.String(), nullable=False),
        sa.Column("content_type", sa.String(), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("part_size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "(purpose = 'task_resource' AND task_id IS NOT NULL AND assignment_id IS NULL) "
            "OR (purpose = 'assignment_response' AND task_id IS NULL AND assignment_id IS NOT NULL)",
            name="ck_fileuploadsession_target",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'completed', 'aborted')",
            name="ck_fileuploadsession_status",
        ),
        sa.CheckConstraint("size_bytes > 0", name="ck_fileuploadsession_size_positive"),
        sa.CheckConstraint("part_size_bytes >= 5242880", name="ck_fileuploadsession_part_size"),
        sa.ForeignKeyConstraint(["assignment_id"], ["taskassignment.id"]),
        sa.ForeignKeyConstraint(["task_id"], ["task.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("client_upload_id"),
        sa.UniqueConstraint("storage_path"),
    )
    op.create_index(
        "ix_fileuploadsession_assignment_id",
        "fileuploadsession",
        ["assignment_id"],
    )
    op.create_index(
        "ix_fileuploadsession_client_upload_id",
        "fileuploadsession",
        ["client_upload_id"],
    )
    op.create_index(
        "ix_fileuploadsession_created_at",
        "fileuploadsession",
        ["created_at"],
    )
    op.create_index(
        "ix_fileuploadsession_expires_at",
        "fileuploadsession",
        ["expires_at"],
    )
    op.create_index(
        "ix_fileuploadsession_status",
        "fileuploadsession",
        ["status"],
    )
    op.create_index(
        "ix_fileuploadsession_storage_path",
        "fileuploadsession",
        ["storage_path"],
    )
    op.create_index(
        "ix_fileuploadsession_task_id",
        "fileuploadsession",
        ["task_id"],
    )
    op.create_index(
        "ix_fileuploadsession_user_id",
        "fileuploadsession",
        ["user_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_fileuploadsession_user_id", table_name="fileuploadsession")
    op.drop_index("ix_fileuploadsession_task_id", table_name="fileuploadsession")
    op.drop_index("ix_fileuploadsession_storage_path", table_name="fileuploadsession")
    op.drop_index("ix_fileuploadsession_status", table_name="fileuploadsession")
    op.drop_index("ix_fileuploadsession_expires_at", table_name="fileuploadsession")
    op.drop_index("ix_fileuploadsession_created_at", table_name="fileuploadsession")
    op.drop_index(
        "ix_fileuploadsession_client_upload_id",
        table_name="fileuploadsession",
    )
    op.drop_index(
        "ix_fileuploadsession_assignment_id",
        table_name="fileuploadsession",
    )
    op.drop_table("fileuploadsession")
    op.drop_column("resourcefile", "size_bytes")
    op.alter_column(
        "assignmentresponsefile",
        "size_bytes",
        existing_type=sa.BigInteger(),
        type_=sa.Integer(),
        existing_nullable=False,
    )
