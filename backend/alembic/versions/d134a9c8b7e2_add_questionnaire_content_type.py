"""add questionnaire task content type

Revision ID: d134a9c8b7e2
Revises: c9d1f6a4e2b8
Create Date: 2026-12-05 22:00:00.000000
"""
from collections.abc import Sequence

from alembic import op

revision: str = "d134a9c8b7e2"
down_revision: str | None = "c9d1f6a4e2b8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    if op.get_context().dialect.name == "postgresql":
        op.execute(
            "ALTER TYPE taskcontenttype "
            "ADD VALUE IF NOT EXISTS 'QUESTIONNAIRE'"
        )


def downgrade() -> None:
    pass
