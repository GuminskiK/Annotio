import importlib.util
from pathlib import Path
from uuid import UUID

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

MIGRATION_FILE = (
    Path(__file__).parents[3]
    / "alembic"
    / "versions"
    / "b1e7a4c926d0_rename_client_role_and_campaign_owner.py"
)
spec = importlib.util.spec_from_file_location("role_rename_migration", MIGRATION_FILE)
assert spec is not None and spec.loader is not None
migration = importlib.util.module_from_spec(spec)
spec.loader.exec_module(migration)


def test_role_and_campaign_owner_rename_migration(monkeypatch):
    engine = sa.create_engine("sqlite://")
    metadata = sa.MetaData()
    user = sa.Table(
        "user",
        metadata,
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("roles", sa.JSON(), nullable=False),
    )
    campaign = sa.Table(
        "campaign",
        metadata,
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("client_id", sa.Uuid(), sa.ForeignKey("user.id")),
    )
    sa.Index("ix_campaign_client_id", campaign.c.client_id)
    metadata.create_all(engine)

    user_id = UUID("00000000-0000-0000-0000-000000000001")
    with engine.begin() as connection:
        connection.execute(
            user.insert(),
            [
                {"id": user_id, "roles": ["worker", "client", "auditor"]},
                {
                    "id": UUID("00000000-0000-0000-0000-000000000002"),
                    "roles": ["worker"],
                },
            ],
        )
        context = MigrationContext.configure(connection)
        with Operations.context(context) as operations:
            monkeypatch.setattr(migration, "op", operations)
            migration.upgrade()

        updated_roles = connection.execute(
            sa.select(user.c.roles).where(user.c.id == user_id)
        ).scalar_one()
        untouched_roles = connection.execute(
            sa.select(user.c.roles).where(
                user.c.id == UUID("00000000-0000-0000-0000-000000000002")
            )
        ).scalar_one()
        campaign_columns = {
            column["name"] for column in sa.inspect(connection).get_columns("campaign")
        }
        campaign_indexes = {
            index["name"] for index in sa.inspect(connection).get_indexes("campaign")
        }

    assert updated_roles == ["worker", "requester", "auditor"]
    assert untouched_roles == ["worker"]
    assert "requester_id" in campaign_columns
    assert "client_id" not in campaign_columns
    assert campaign_indexes == {"ix_campaign_requester_id"}
