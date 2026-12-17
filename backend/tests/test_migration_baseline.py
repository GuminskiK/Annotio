from io import StringIO
from pathlib import Path

from alembic import command
from alembic.config import Config

from src.app.core.config import settings


def test_baseline_generates_postgresql_upgrade_and_downgrade(monkeypatch):
    monkeypatch.setattr(settings, "DATABASE_URL", "postgresql://localhost/unused")
    output = StringIO()
    config = Config(str(Path(__file__).parents[1] / "alembic.ini"), output_buffer=output)

    command.upgrade(config, "head", sql=True)
    upgrade_sql = output.getvalue()
    assert "CREATE TABLE taskassignment" in upgrade_sql
    assert "CREATE TABLE fileuploadsession" in upgrade_sql
    assert "CREATE TABLE idempotencykey" not in upgrade_sql

    output.seek(0)
    output.truncate()
    command.downgrade(config, "head:base", sql=True)
    downgrade_sql = output.getvalue()
    assert "DROP TABLE taskassignment" in downgrade_sql
    assert "DROP TYPE taskassignmentstatus" in downgrade_sql
