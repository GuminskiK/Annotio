"""add campaign pause state

Revision ID: c4a8d1e20f6b
Revises: b1e7a4c926d0
Create Date: 2026-12-12 21:45:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c4a8d1e20f6b"
down_revision: str | None = "b1e7a4c926d0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "campaign",
        sa.Column("pause_requested_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "campaign",
        sa.Column("paused_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_campaign_pause_requested_at",
        "campaign",
        ["pause_requested_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_campaign_pause_requested_at", table_name="campaign")
    op.drop_column("campaign", "paused_at")
    op.drop_column("campaign", "pause_requested_at")
