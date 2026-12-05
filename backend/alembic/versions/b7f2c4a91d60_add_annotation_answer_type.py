"""add annotation task answer type

Revision ID: b7f2c4a91d60
Revises: a2c6e8f90134
Create Date: 2026-12-05 20:40:00.000000
"""
from collections.abc import Sequence

from alembic import op

revision: str = "b7f2c4a91d60"
down_revision: str | None = "a2c6e8f90134"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    if op.get_context().dialect.name == "postgresql":
        op.execute("ALTER TYPE taskanswertype ADD VALUE IF NOT EXISTS 'ANNOTATION'")


def downgrade() -> None:
    pass
