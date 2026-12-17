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


def test_system_closure_migration_adds_and_removes_required_schema(monkeypatch):
    migration_file = (
        Path(__file__).parents[3]
        / "alembic"
        / "versions"
        / "f2b3c4d5e6f7_add_platform_payout.py"
    )
    migration_spec = importlib.util.spec_from_file_location("system_closure_migration", migration_file)
    assert migration_spec is not None and migration_spec.loader is not None
    closure_migration = importlib.util.module_from_spec(migration_spec)
    migration_spec.loader.exec_module(closure_migration)
    engine = sa.create_engine("sqlite://")
    metadata = sa.MetaData()
    sa.Table("user", metadata, sa.Column("id", sa.Uuid(), primary_key=True))
    sa.Table("taskassignment", metadata, sa.Column("id", sa.Uuid(), primary_key=True))
    metadata.create_all(engine)
    with engine.begin() as connection:
        context = MigrationContext.configure(connection)
        operations = Operations(context)
        with Operations.context(context):
            monkeypatch.setattr(closure_migration, "op", operations)
            closure_migration.upgrade()
            inspector = sa.inspect(connection)
            assert "closure_confirmed" in {column["name"] for column in inspector.get_columns("user")}
            assert "platform_payout" in {column["name"] for column in inspector.get_columns("taskassignment")}
            assert inspector.has_table("systemwallettransfer")
            assert inspector.has_table("pendingstripeaccountclosure")
            assert inspector.has_table("storagecleanup")
            closure_migration.downgrade()
            inspector = sa.inspect(connection)
            assert not inspector.has_table("systemwallettransfer")
            assert not inspector.has_table("pendingstripeaccountclosure")
            assert not inspector.has_table("storagecleanup")


def test_stripe_closure_retry_migration(monkeypatch):
    migration_file = (
        Path(__file__).parents[3]
        / "alembic"
        / "versions"
        / "b7e4f2c1a903_stripe_account_closure_retry.py"
    )
    migration_spec = importlib.util.spec_from_file_location("stripe_retry_migration", migration_file)
    assert migration_spec is not None and migration_spec.loader is not None
    retry_migration = importlib.util.module_from_spec(migration_spec)
    migration_spec.loader.exec_module(retry_migration)
    engine = sa.create_engine("sqlite://")
    metadata = sa.MetaData()
    sa.Table("pendingstripeaccountclosure", metadata, sa.Column("id", sa.Uuid(), primary_key=True))
    metadata.create_all(engine)
    with engine.begin() as connection:
        context = MigrationContext.configure(connection)
        with Operations.context(context):
            monkeypatch.setattr(retry_migration, "op", Operations(context))
            retry_migration.upgrade()
            inspector = sa.inspect(connection)
            assert {"failure_count", "next_attempt_at", "waiting_since", "error_alerted"} <= {
                column["name"] for column in inspector.get_columns("pendingstripeaccountclosure")
            }
            assert inspector.has_table("stripeeventreceipt")
            retry_migration.downgrade()
            assert not sa.inspect(connection).has_table("stripeeventreceipt")
