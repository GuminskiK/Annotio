"""Add distinct box and time-range annotation response types."""

from alembic import op

revision = "c3d781a9e242"
down_revision = "57a63896d85f"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TYPE taskanswertype ADD VALUE IF NOT EXISTS 'BOX_ANNOTATION'")
    op.execute("ALTER TYPE taskanswertype ADD VALUE IF NOT EXISTS 'RANGE_ANNOTATION'")


def downgrade() -> None:
    op.execute(
        "CREATE TYPE taskanswertype_previous AS ENUM "
        "('TEXT', 'SINGLE_CHOICE', 'MULTIPLE_CHOICE', 'FILE', 'QUESTIONNAIRE', 'ANNOTATION')"
    )
    op.execute(
        "ALTER TABLE task ALTER COLUMN task_answer_type TYPE taskanswertype_previous "
        "USING (CASE WHEN task_answer_type::text IN ('BOX_ANNOTATION', 'RANGE_ANNOTATION') "
        "THEN 'ANNOTATION' ELSE task_answer_type::text END)::taskanswertype_previous"
    )
    op.execute("DROP TYPE taskanswertype")
    op.execute("ALTER TYPE taskanswertype_previous RENAME TO taskanswertype")
