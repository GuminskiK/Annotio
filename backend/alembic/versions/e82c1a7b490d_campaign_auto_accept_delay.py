"""replace campaign acceptance strategy with an automatic approval delay

Revision ID: e82c1a7b490d
Revises: f7a9c2d4b610
Create Date: 2026-12-13 22:00:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e82c1a7b490d"
down_revision: str | None = "f7a9c2d4b610"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "campaign",
        sa.Column("auto_accept_delay_hours", sa.Integer(), nullable=True),
    )
    op.execute(
        "UPDATE campaign SET auto_accept_delay_hours = 48 "
        "WHERE auto_accept_delay_hours IS NULL"
    )
    op.alter_column(
        "campaign",
        "auto_accept_delay_hours",
        existing_type=sa.Integer(),
        nullable=False,
        server_default=sa.text("48"),
    )
    op.create_check_constraint(
        "ck_campaign_auto_accept_delay_non_negative",
        "campaign",
        "auto_accept_delay_hours >= 0",
    )
    op.drop_column("campaign", "acceptance_strategy")
    if op.get_context().dialect.name == "postgresql":
        op.execute("DROP TYPE acceptancestrategy")


def downgrade() -> None:
    if op.get_context().dialect.name == "postgresql":
        sa.Enum(
            "AUTO_ACCEPT",
            "AUDITOR_REQUIRED",
            name="acceptancestrategy",
        ).create(op.get_bind(), checkfirst=True)
    op.add_column(
        "campaign",
        sa.Column(
            "acceptance_strategy",
            sa.Enum(
                "AUTO_ACCEPT",
                "AUDITOR_REQUIRED",
                name="acceptancestrategy",
            ),
            nullable=True,
        ),
    )
    op.execute(
        "UPDATE campaign SET acceptance_strategy = 'AUTO_ACCEPT' "
        "WHERE acceptance_strategy IS NULL"
    )
    op.alter_column(
        "campaign",
        "acceptance_strategy",
        nullable=False,
    )
    op.drop_constraint(
        "ck_campaign_auto_accept_delay_non_negative",
        "campaign",
        type_="check",
    )
    op.drop_column("campaign", "auto_accept_delay_hours")
