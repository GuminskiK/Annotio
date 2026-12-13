"""add campaign ending state and task availability flag

Revision ID: f7a9c2d4b610
Revises: d2e6f4a91c30
Create Date: 2026-12-13 21:00:00.000000
"""
from collections.abc import Sequence
from uuid import uuid4

import sqlalchemy as sa
from alembic import op

revision: str = "f7a9c2d4b610"
down_revision: str | None = "d2e6f4a91c30"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    if op.get_context().dialect.name == "postgresql":
        op.execute(
            "ALTER TYPE campaignstatus ADD VALUE IF NOT EXISTS 'ENDING'"
        )
    op.add_column(
        "user",
        sa.Column("history_id", sa.Uuid(as_uuid=True), nullable=True),
    )
    op.add_column(
        "taskassignment",
        sa.Column("worker_history_id", sa.Uuid(as_uuid=True), nullable=True),
    )
    bind = op.get_bind()
    user_table = sa.table(
        "user",
        sa.column("id", sa.Uuid(as_uuid=True)),
        sa.column("history_id", sa.Uuid(as_uuid=True)),
    )
    for (user_id,) in bind.execute(sa.select(user_table.c.id)):
        bind.execute(
            user_table.update()
            .where(user_table.c.id == user_id)
            .values(history_id=uuid4())
        )
    task_assignment_table = sa.table(
        "taskassignment",
        sa.column("worker_id", sa.Uuid(as_uuid=True)),
        sa.column("worker_history_id", sa.Uuid(as_uuid=True)),
    )
    bind.execute(
        task_assignment_table.update()
        .where(
            task_assignment_table.c.worker_id.is_not(None),
            task_assignment_table.c.worker_history_id.is_(None),
        )
        .values(
            worker_history_id=sa.select(user_table.c.history_id)
            .where(user_table.c.id == task_assignment_table.c.worker_id)
            .scalar_subquery()
        )
    )
    op.alter_column("user", "history_id", nullable=False)
    op.create_index("ix_user_history_id", "user", ["history_id"], unique=True)
    op.create_index(
        "ix_taskassignment_worker_history_id",
        "taskassignment",
        ["worker_history_id"],
    )
    op.add_column(
        "task",
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.create_index("ix_task_active", "task", ["active"])


def downgrade() -> None:
    op.drop_index("ix_task_active", table_name="task")
    op.drop_column("task", "active")
    op.drop_index(
        "ix_taskassignment_worker_history_id",
        table_name="taskassignment",
    )
    op.drop_column("taskassignment", "worker_history_id")
    op.drop_index("ix_user_history_id", table_name="user")
    op.drop_column("user", "history_id")
