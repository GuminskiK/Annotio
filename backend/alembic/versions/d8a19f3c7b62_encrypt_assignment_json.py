"""encrypt assignment results and drafts

Revision ID: d8a19f3c7b62
Revises: c51e7a9d2b40
"""

import json
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op
from src.app.core.config import settings
from src.app.core.encryption import decode_key, decrypt_text, encrypt_text

revision: str = "d8a19f3c7b62"
down_revision: str | None = "c51e7a9d2b40"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _key() -> bytes:
    return decode_key(settings.ASSIGNMENT_ENCRYPTION_KEY.get_secret_value())


def _aad(field: str) -> bytes:
    return f"annotio:assignment:{field}:v1".encode()


def _require_online() -> None:
    if op.get_context().as_sql:
        raise RuntimeError(
            "Assignment encryption migration requires an online database"
        )


def upgrade() -> None:
    _require_online()
    connection = op.get_bind()
    json_type = (
        postgresql.JSONB() if connection.dialect.name == "postgresql" else sa.JSON()
    )
    with op.batch_alter_table("taskassignment") as batch:
        batch.add_column(sa.Column("_encrypted_result", sa.Text(), nullable=True))
        batch.add_column(sa.Column("_encrypted_draft", sa.Text(), nullable=True))

    table = sa.table(
        "taskassignment",
        sa.column("id", sa.Uuid(as_uuid=True)),
        sa.column("result_data_json", json_type),
        sa.column("draft_data_json", json_type),
        sa.column("_encrypted_result", sa.Text()),
        sa.column("_encrypted_draft", sa.Text()),
    )
    key = _key()
    rows = connection.execute(
        sa.select(table.c.id, table.c.result_data_json, table.c.draft_data_json)
    )
    for row in rows:
        values = {}
        for field in ("result", "draft"):
            value = getattr(row, f"{field}_data_json")
            if value is not None:
                if not isinstance(value, dict):
                    raise ValueError(f"Assignment {row.id} has invalid {field} JSON")
                values[f"_encrypted_{field}"] = encrypt_text(
                    json.dumps(value, ensure_ascii=False, allow_nan=False),
                    key,
                    _aad(field),
                )
        if values:
            connection.execute(
                table.update().where(table.c.id == row.id).values(**values)
            )
    with op.batch_alter_table("taskassignment") as batch:
        batch.drop_column("result_data_json")
        batch.drop_column("draft_data_json")
        batch.alter_column("_encrypted_result", new_column_name="result_data_json")
        batch.alter_column("_encrypted_draft", new_column_name="draft_data_json")


def downgrade() -> None:
    _require_online()
    connection = op.get_bind()
    json_type = (
        postgresql.JSONB() if connection.dialect.name == "postgresql" else sa.JSON()
    )
    with op.batch_alter_table("taskassignment") as batch:
        batch.add_column(sa.Column("_plain_result", json_type, nullable=True))
        batch.add_column(sa.Column("_plain_draft", json_type, nullable=True))

    table = sa.table(
        "taskassignment",
        sa.column("id", sa.Uuid(as_uuid=True)),
        sa.column("result_data_json", sa.Text()),
        sa.column("draft_data_json", sa.Text()),
        sa.column("_plain_result", json_type),
        sa.column("_plain_draft", json_type),
    )
    key = _key()
    rows = connection.execute(
        sa.select(table.c.id, table.c.result_data_json, table.c.draft_data_json)
    )
    for row in rows:
        values = {}
        for field in ("result", "draft"):
            value = getattr(row, f"{field}_data_json")
            if value is not None:
                plaintext = json.loads(decrypt_text(value, key, _aad(field)))
                if not isinstance(plaintext, dict):
                    raise ValueError(f"Assignment {row.id} has invalid {field} JSON")
                values[f"_plain_{field}"] = plaintext
        if values:
            connection.execute(
                table.update().where(table.c.id == row.id).values(**values)
            )
    with op.batch_alter_table("taskassignment") as batch:
        batch.drop_column("result_data_json")
        batch.drop_column("draft_data_json")
        batch.alter_column("_plain_result", new_column_name="result_data_json")
        batch.alter_column("_plain_draft", new_column_name="draft_data_json")
