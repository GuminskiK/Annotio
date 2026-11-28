"""add campaign auditors

Revision ID: a91d4e6f30c2
Revises: 80450a12b717
Create Date: 2026-11-28 11:30:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a91d4e6f30c2"
down_revision: str | None = "80450a12b717"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "campaignauditor",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("campaign_id", sa.Uuid(), nullable=False),
        sa.Column("auditor_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(["campaign_id"], ["campaign.id"]),
        sa.ForeignKeyConstraint(["auditor_id"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("campaign_id", "auditor_id", name="uq_campaign_auditor"),
    )
    op.create_index(
        op.f("ix_campaignauditor_campaign_id"),
        "campaignauditor",
        ["campaign_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_campaignauditor_auditor_id"),
        "campaignauditor",
        ["auditor_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_campaignauditor_auditor_id"), table_name="campaignauditor")
    op.drop_index(op.f("ix_campaignauditor_campaign_id"), table_name="campaignauditor")
    op.drop_table("campaignauditor")
