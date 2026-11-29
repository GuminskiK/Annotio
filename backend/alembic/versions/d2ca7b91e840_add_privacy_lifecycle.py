"""add privacy lifecycle data

Revision ID: d2ca7b91e840
Revises: a91d4e6f30c2
Create Date: 2026-11-28 17:56:00.000000
"""
import json
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d2ca7b91e840"
down_revision: str | None = "a91d4e6f30c2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("user", sa.Column("deletion_requested_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("user", sa.Column("anonymized_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "user",
        sa.Column("is_anonymized", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_index("ix_user_deletion_requested_at", "user", ["deletion_requested_at"])

    op.add_column("campaign", sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_campaign_completed_at", "campaign", ["completed_at"])

    with op.batch_alter_table("taskassignment") as batch:
        batch.alter_column("task_id", existing_type=sa.Uuid(), nullable=True)
        batch.alter_column("worker_id", existing_type=sa.Uuid(), nullable=True)
        batch.add_column(sa.Column("task_title", sa.String(), nullable=True))

    if not op.get_context().as_sql:
        connection = op.get_bind()
        rows = connection.execute(
            sa.text(
                "SELECT assignment.id, assignment.task_id, task.data_json "
                "FROM taskassignment AS assignment "
                "LEFT JOIN task ON task.id = assignment.task_id"
            )
        ).all()
        for assignment_id, task_id, data_json in rows:
            if isinstance(data_json, str):
                try:
                    data_json = json.loads(data_json)
                except json.JSONDecodeError:
                    data_json = {}
            title = data_json.get("instruction") if isinstance(data_json, dict) else None
            connection.execute(
                sa.text(
                    "UPDATE taskassignment SET task_title = :title WHERE id = :assignment_id"
                ),
                {
                    "title": title or f"Task {task_id}",
                    "assignment_id": assignment_id,
                },
            )

    with op.batch_alter_table("accesslog") as batch:
        batch.alter_column("user_id", existing_type=sa.Uuid(), nullable=True)

    op.create_table(
        "privacyjobrun",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("job_name", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("processed_count", sa.Integer(), nullable=False),
        sa.Column("error_type", sa.String(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_privacyjobrun_job_name", "privacyjobrun", ["job_name"])
    op.create_index("ix_privacyjobrun_started_at", "privacyjobrun", ["started_at"])


def downgrade() -> None:
    connection = op.get_bind()
    if not op.get_context().as_sql:
        for table, column in (
            ("taskassignment", "task_id"),
            ("taskassignment", "worker_id"),
            ("accesslog", "user_id"),
        ):
            has_anonymized_rows = connection.execute(
                sa.text(f"SELECT 1 FROM {table} WHERE {column} IS NULL LIMIT 1")
            ).first()
            if has_anonymized_rows:
                raise RuntimeError(
                    "Cannot downgrade privacy lifecycle migration after anonymized records exist"
                )

    op.drop_index("ix_privacyjobrun_started_at", table_name="privacyjobrun")
    op.drop_index("ix_privacyjobrun_job_name", table_name="privacyjobrun")
    op.drop_table("privacyjobrun")

    with op.batch_alter_table("accesslog") as batch:
        batch.alter_column("user_id", existing_type=sa.Uuid(), nullable=False)

    with op.batch_alter_table("taskassignment") as batch:
        batch.drop_column("task_title")
        batch.alter_column("task_id", existing_type=sa.Uuid(), nullable=False)
        batch.alter_column("worker_id", existing_type=sa.Uuid(), nullable=False)

    op.drop_index("ix_campaign_completed_at", table_name="campaign")
    op.drop_column("campaign", "completed_at")
    op.drop_index("ix_user_deletion_requested_at", table_name="user")
    op.drop_column("user", "is_anonymized")
    op.drop_column("user", "anonymized_at")
    op.drop_column("user", "deletion_requested_at")
