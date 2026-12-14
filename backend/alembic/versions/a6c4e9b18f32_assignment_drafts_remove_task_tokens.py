"""add assignment draft storage and remove worker assignment tokens

Revision ID: a6c4e9b18f32
Revises: e82c1a7b490d
Create Date: 2026-12-14 10:00:00.000000
"""
from collections.abc import Sequence
from uuid import uuid4

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "a6c4e9b18f32"
down_revision: str | None = "e82c1a7b490d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "taskassignment",
        sa.Column("draft_data_json", postgresql.JSONB(), nullable=True),
    )
    op.add_column(
        "taskassignment",
        sa.Column("draft_updated_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.drop_column("taskassignment", "token")


def downgrade() -> None:
    op.add_column(
        "taskassignment",
        sa.Column("token", sa.String(), nullable=True),
    )
    bind = op.get_bind()
    taskassignment = sa.table(
        "taskassignment",
        sa.column("id", sa.Uuid(as_uuid=True)),
        sa.column("token", sa.String()),
    )
    for (assignment_id,) in bind.execute(sa.select(taskassignment.c.id)):
        bind.execute(
            taskassignment.update()
            .where(taskassignment.c.id == assignment_id)
            .values(token=uuid4().hex)
        )
    with op.batch_alter_table("taskassignment") as batch_op:
        batch_op.alter_column("token", existing_type=sa.String(), nullable=False)
        batch_op.drop_column("draft_updated_at")
        batch_op.drop_column("draft_data_json")
