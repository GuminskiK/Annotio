"""add file answers, questionnaires, and per-worker task limits

Revision ID: c54e9f2a13bc
Revises: d2ca7b91e840
Create Date: 2026-11-29 15:57:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c54e9f2a13bc"
down_revision: str | None = "d2ca7b91e840"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    if op.get_context().dialect.name == "postgresql":
        op.execute("ALTER TYPE taskcontenttype ADD VALUE IF NOT EXISTS 'AUDIO'")
        op.execute("ALTER TYPE taskanswertype ADD VALUE IF NOT EXISTS 'FILE'")
        op.execute("ALTER TYPE taskanswertype ADD VALUE IF NOT EXISTS 'QUESTIONNAIRE'")

    op.add_column(
        "task",
        sa.Column(
            "max_assignments_per_worker",
            sa.Integer(),
            nullable=True,
            server_default="1",
        ),
    )
    op.create_check_constraint(
        "ck_task_worker_execution_limit_positive",
        "task",
        "max_assignments_per_worker IS NULL OR max_assignments_per_worker > 0",
    )
    op.create_table(
        "assignmentresponsefile",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("assignment_id", sa.Uuid(), nullable=False),
        sa.Column("question_key", sa.String(length=100), nullable=False),
        sa.Column("storage_path", sa.String(), nullable=False),
        sa.Column("original_name", sa.String(), nullable=False),
        sa.Column("content_type", sa.String(), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("uploaded_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("size_bytes > 0", name="ck_assignmentresponsefile_size_positive"),
        sa.ForeignKeyConstraint(["assignment_id"], ["taskassignment.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_assignmentresponsefile_assignment_id",
        "assignmentresponsefile",
        ["assignment_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_assignmentresponsefile_assignment_id",
        table_name="assignmentresponsefile",
    )
    op.drop_table("assignmentresponsefile")
    op.drop_constraint(
        "ck_task_worker_execution_limit_positive",
        "task",
        type_="check",
    )
    op.drop_column("task", "max_assignments_per_worker")
