"""Track assignments whose payout belongs to the platform.

Revision ID: f2b3c4d5e6f7
Revises: d8a19f3c7b62
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f2b3c4d5e6f7"
down_revision: str | None = "d8a19f3c7b62"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "user",
        sa.Column("closure_confirmed", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "taskassignment",
        sa.Column("platform_payout", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_table(
        "systemwallettransfer",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("source_user_id", sa.Uuid(), nullable=True),
        sa.Column("available_amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("locked_amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["source_user_id"], ["user.id"], ondelete="SET NULL"),
    )
    op.create_index(
        "ix_systemwallettransfer_source_user_id",
        "systemwallettransfer",
        ["source_user_id"],
        unique=True,
    )
    op.create_table(
        "pendingstripeaccountclosure",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("encrypted_account_id", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "storagecleanup",
        sa.Column("storage_path", sa.String(), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    connection = op.get_bind()
    for table in ("systemwallettransfer", "pendingstripeaccountclosure", "storagecleanup"):
        if connection.execute(sa.text(f"SELECT 1 FROM {table} LIMIT 1")).first() is not None:
            raise RuntimeError(f"Cannot downgrade while {table} contains records")
    if connection.execute(
        sa.text("SELECT 1 FROM taskassignment WHERE platform_payout = :value LIMIT 1"),
        {"value": True},
    ).first() is not None:
        raise RuntimeError("Cannot downgrade while platform payouts are pending")
    if connection.execute(
        sa.text('SELECT 1 FROM "user" WHERE closure_confirmed = :value LIMIT 1'),
        {"value": True},
    ).first() is not None:
        raise RuntimeError("Cannot downgrade while account closures are pending")
    op.drop_table("storagecleanup")
    op.drop_table("pendingstripeaccountclosure")
    op.drop_index("ix_systemwallettransfer_source_user_id", table_name="systemwallettransfer")
    op.drop_table("systemwallettransfer")
    op.drop_column("taskassignment", "platform_payout")
    op.drop_column("user", "closure_confirmed")
