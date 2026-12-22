"""Associate task resources with questionnaire questions."""

import sqlalchemy as sa

from alembic import op

revision = "57a63896d85f"
down_revision = "01943466227b"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("resourcefile", sa.Column("question_key", sa.String(length=100), nullable=True))


def downgrade() -> None:
    op.drop_column("resourcefile", "question_key")
