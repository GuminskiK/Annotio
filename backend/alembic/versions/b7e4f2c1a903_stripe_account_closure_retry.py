"""Track Stripe account closure attempts and payout events.

Revision ID: b7e4f2c1a903
Revises: f2b3c4d5e6f7
"""

import sqlalchemy as sa
from alembic import op

revision = "b7e4f2c1a903"
down_revision = "f2b3c4d5e6f7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("pendingstripeaccountclosure", sa.Column("failure_count", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("pendingstripeaccountclosure", sa.Column("last_error", sa.String(), nullable=True))
    op.add_column("pendingstripeaccountclosure", sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("pendingstripeaccountclosure", sa.Column("waiting_since", sa.DateTime(timezone=True), nullable=True))
    for column in ("error_alerted", "waiting_alerted", "payout_alerted"):
        op.add_column("pendingstripeaccountclosure", sa.Column(column, sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_table("stripeeventreceipt", sa.Column("event_id", sa.String(), primary_key=True))


def downgrade() -> None:
    connection = op.get_bind()
    if connection.execute(sa.text("SELECT 1 FROM pendingstripeaccountclosure LIMIT 1")).first():
        raise RuntimeError("Cannot discard pending Stripe account closure state")
    if connection.execute(sa.text("SELECT 1 FROM stripeeventreceipt LIMIT 1")).first():
        raise RuntimeError("Cannot discard Stripe event deduplication records")
    op.drop_table("stripeeventreceipt")
    for column in ("payout_alerted", "waiting_alerted", "error_alerted", "waiting_since", "next_attempt_at", "last_error", "failure_count"):
        op.drop_column("pendingstripeaccountclosure", column)
