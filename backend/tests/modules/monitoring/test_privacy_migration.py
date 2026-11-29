import importlib.util
from pathlib import Path
from uuid import uuid4

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

MIGRATION_FILE = (
    Path(__file__).parents[3]
    / "alembic"
    / "versions"
    / "d2ca7b91e840_add_privacy_lifecycle.py"
)
spec = importlib.util.spec_from_file_location("privacy_lifecycle_migration", MIGRATION_FILE)
assert spec is not None and spec.loader is not None
migration = importlib.util.module_from_spec(spec)
spec.loader.exec_module(migration)


def test_privacy_migration_backfills_task_titles_and_makes_history_nullable(monkeypatch):
    engine = sa.create_engine("sqlite://")
    metadata = sa.MetaData()
    user = sa.Table(
        "user",
        metadata,
        sa.Column("id", sa.Uuid(), primary_key=True),
    )
    campaign = sa.Table(
        "campaign",
        metadata,
        sa.Column("id", sa.Uuid(), primary_key=True),
    )
    task = sa.Table(
        "task",
        metadata,
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("data_json", sa.JSON(), nullable=False),
    )
    assignment = sa.Table(
        "taskassignment",
        metadata,
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("task_id", sa.Uuid(), sa.ForeignKey("task.id"), nullable=False),
        sa.Column("worker_id", sa.Uuid(), sa.ForeignKey("user.id"), nullable=False),
    )
    access_log = sa.Table(
        "accesslog",
        metadata,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("file_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("user.id"), nullable=False),
    )
    metadata.create_all(engine)

    user_id = uuid4()
    task_id = uuid4()
    assignment_id = uuid4()
    with engine.begin() as connection:
        connection.execute(user.insert().values(id=user_id))
        connection.execute(task.insert().values(id=task_id, data_json={"instruction": "Saved title"}))
        connection.execute(
            assignment.insert().values(
                id=assignment_id,
                task_id=task_id,
                worker_id=user_id,
            )
        )
        connection.execute(
            access_log.insert().values(id=1, file_id=uuid4(), user_id=user_id)
        )

        context = MigrationContext.configure(connection)
        operations = Operations(context)
        with Operations.context(context):
            monkeypatch.setattr(migration, "op", operations)
            migration.upgrade()

        inspector = sa.inspect(connection)
        assignment_columns = {
            column["name"]: column for column in inspector.get_columns("taskassignment")
        }
        access_columns = {
            column["name"]: column for column in inspector.get_columns("accesslog")
        }
        assert assignment_columns["task_id"]["nullable"]
        assert assignment_columns["worker_id"]["nullable"]
        assert access_columns["user_id"]["nullable"]

        assert connection.execute(
            sa.text("SELECT task_title FROM taskassignment WHERE id = :id"),
            {"id": assignment_id.hex},
        ).scalar_one() == "Saved title"
        assert inspector.has_table("privacyjobrun")
