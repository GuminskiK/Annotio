"""require at least one task assignment

Revision ID: d2e6f4a91c30
Revises: c4a8d1e20f6b
Create Date: 2026-12-12 22:15:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d2e6f4a91c30"
down_revision: str | None = "c4a8d1e20f6b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("UPDATE task SET required_assignments = 1 WHERE required_assignments < 1")
    op.create_check_constraint(
        "ck_task_required_assignments_positive",
        "task",
        "required_assignments >= 1",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_task_required_assignments_positive",
        "task",
        type_="check",
    )
