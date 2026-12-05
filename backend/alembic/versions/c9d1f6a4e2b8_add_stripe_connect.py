"""add Stripe Connect fields and payment approval state

Revision ID: c9d1f6a4e2b8
Revises: b7f2c4a91d60
Create Date: 2026-12-05 21:00:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c9d1f6a4e2b8"
down_revision: str | None = "b7f2c4a91d60"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "user",
        sa.Column("stripe_account_id", sa.String(length=255), nullable=True),
    )
    op.create_index(
        "ix_user_stripe_account_id",
        "user",
        ["stripe_account_id"],
        unique=True,
    )
    op.add_column(
        "paymentoperation",
        sa.Column(
            "requires_admin_approval",
            sa.Boolean(),
            server_default=sa.true(),
            nullable=False,
        ),
    )
    op.add_column(
        "paymentoperation",
        sa.Column("checkout_url", sa.String(length=2048), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("paymentoperation", "checkout_url")
    op.drop_column("paymentoperation", "requires_admin_approval")
    op.drop_index("ix_user_stripe_account_id", table_name="user")
    op.drop_column("user", "stripe_account_id")
