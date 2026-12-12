import importlib.util
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

MIGRATION_FILE = (
    Path(__file__).parents[3]
    / "alembic"
    / "versions"
    / "a91d4e6f30c2_add_campaign_auditors.py"
)
spec = importlib.util.spec_from_file_location("campaign_auditors_migration", MIGRATION_FILE)
assert spec is not None and spec.loader is not None
migration = importlib.util.module_from_spec(spec)
spec.loader.exec_module(migration)


@pytest.mark.parametrize("table_exists", [False, True])
def test_campaign_auditor_migration_handles_preexisting_table(monkeypatch, table_exists):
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
        sa.Column("requester_id", sa.Uuid(), sa.ForeignKey("user.id")),
    )
    campaign_auditor = sa.Table(
        "campaignauditor",
        metadata,
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("campaign_id", sa.Uuid(), sa.ForeignKey("campaign.id")),
        sa.Column("auditor_id", sa.Uuid(), sa.ForeignKey("user.id")),
        sa.UniqueConstraint("campaign_id", "auditor_id", name="uq_campaign_auditor"),
    )
    if table_exists:
        sa.Index("ix_campaignauditor_campaign_id", campaign_auditor.c.campaign_id)
        sa.Index("ix_campaignauditor_auditor_id", campaign_auditor.c.auditor_id)

    metadata.create_all(engine, tables=[user, campaign])
    if table_exists:
        metadata.create_all(engine, tables=[campaign_auditor])

    with engine.begin() as connection:
        context = MigrationContext.configure(connection)
        with Operations.context(context) as operations:
            monkeypatch.setattr(migration, "op", operations)
            migration.upgrade()

        inspector = sa.inspect(connection)
        assert inspector.has_table("campaignauditor")
        indexes = {index["name"] for index in inspector.get_indexes("campaignauditor")}
        constraints = {
            constraint["name"]
            for constraint in inspector.get_unique_constraints("campaignauditor")
        }
        assert indexes == {
            "ix_campaignauditor_campaign_id",
            "ix_campaignauditor_auditor_id",
        }
        assert "uq_campaign_auditor" in constraints
