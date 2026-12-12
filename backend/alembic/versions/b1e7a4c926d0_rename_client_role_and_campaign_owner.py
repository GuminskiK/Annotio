"""rename client role and campaign owner

Revision ID: b1e7a4c926d0
Revises: a91d4e6f30c2
Create Date: 2026-12-12 19:57:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "b1e7a4c926d0"
down_revision: str | None = "f6d1a2b3c4e5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _rename_role(old_role: str, new_role: str) -> None:
    if op.get_context().as_sql or op.get_bind().dialect.name == "postgresql":
        op.execute(
            f"""
            UPDATE "user"
            SET roles = (
                SELECT jsonb_agg(
                    CASE
                        WHEN role.value = '"{old_role}"'::jsonb
                        THEN '"{new_role}"'::jsonb
                        ELSE role.value
                    END
                    ORDER BY role.ordinality
                )
                FROM jsonb_array_elements("user".roles)
                    WITH ORDINALITY AS role(value, ordinality)
            )
            WHERE roles @> '["{old_role}"]'::jsonb
            """
        )
        return

    if op.get_bind().dialect.name == "sqlite":
        op.execute(
            f"""
            UPDATE "user"
            SET roles = (
                SELECT json_group_array(
                    CASE WHEN role.value = '{old_role}'
                        THEN '{new_role}' ELSE role.value END
                )
                FROM json_each("user".roles) AS role
            )
            WHERE EXISTS (
                SELECT 1 FROM json_each("user".roles) AS role
                WHERE role.value = '{old_role}'
            )
            """
        )
        return

    raise RuntimeError("The role rename migration requires PostgreSQL or SQLite")


def upgrade() -> None:
    _rename_role("client", "requester")
    op.drop_index("ix_campaign_client_id", table_name="campaign")
    op.alter_column(
        "campaign",
        "client_id",
        new_column_name="requester_id",
        existing_type=sa.Uuid(),
        existing_nullable=False,
    )
    op.create_index(
        "ix_campaign_requester_id",
        "campaign",
        ["requester_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_campaign_requester_id", table_name="campaign")
    op.alter_column(
        "campaign",
        "requester_id",
        new_column_name="client_id",
        existing_type=sa.Uuid(),
        existing_nullable=False,
    )
    op.create_index(
        "ix_campaign_client_id",
        "campaign",
        ["client_id"],
        unique=False,
    )
    _rename_role("requester", "client")
