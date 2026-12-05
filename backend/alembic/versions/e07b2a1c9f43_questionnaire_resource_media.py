"""store questionnaire media type and migrate existing questionnaires

Revision ID: e07b2a1c9f43
Revises: d134a9c8b7e2
Create Date: 2026-12-05 22:00:01.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e07b2a1c9f43"
down_revision: str | None = "d134a9c8b7e2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "resourcefile",
        sa.Column("content_type", sa.String(length=255), nullable=True),
    )
    op.execute(
        sa.text(
            """
            UPDATE resourcefile
            SET content_type = (
                SELECT CASE task.task_content_type
                    WHEN 'IMAGE' THEN 'image/unknown'
                    WHEN 'VIDEO' THEN 'video/unknown'
                    WHEN 'AUDIO' THEN 'audio/unknown'
                    ELSE 'application/octet-stream'
                END
                FROM task
                WHERE task.id = resourcefile.task_id
            )
            WHERE content_type IS NULL
            """
        )
    )
    op.execute(
        sa.text(
            """
            UPDATE task
            SET task_content_type = 'QUESTIONNAIRE'
            WHERE task_answer_type = 'QUESTIONNAIRE'
            """
        )
    )


def downgrade() -> None:
    if op.get_context().dialect.name == "postgresql":
        op.execute(
            sa.text(
                """
                UPDATE task
                SET task_content_type = COALESCE(
                    (
                        SELECT CASE
                            WHEN resourcefile.content_type LIKE 'image/%'
                                THEN 'IMAGE'::taskcontenttype
                            WHEN resourcefile.content_type LIKE 'video/%'
                                THEN 'VIDEO'::taskcontenttype
                            WHEN resourcefile.content_type LIKE 'audio/%'
                                THEN 'AUDIO'::taskcontenttype
                            ELSE NULL
                        END
                        FROM resourcefile
                        WHERE resourcefile.task_id = task.id
                        LIMIT 1
                    ),
                    'TEXT'::taskcontenttype
                )
                WHERE task_answer_type = 'QUESTIONNAIRE'
                """
            )
        )
    else:
        op.execute(
            sa.text(
                """
                UPDATE task
                SET task_content_type = COALESCE(
                    (
                        SELECT CASE
                            WHEN resourcefile.content_type LIKE 'image/%' THEN 'IMAGE'
                            WHEN resourcefile.content_type LIKE 'video/%' THEN 'VIDEO'
                            WHEN resourcefile.content_type LIKE 'audio/%' THEN 'AUDIO'
                            ELSE NULL
                        END
                        FROM resourcefile
                        WHERE resourcefile.task_id = task.id
                        LIMIT 1
                    ),
                    'TEXT'
                )
                WHERE task_answer_type = 'QUESTIONNAIRE'
                """
            )
        )
    op.drop_column("resourcefile", "content_type")
