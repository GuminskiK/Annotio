from importlib import import_module
from logging.config import fileConfig

from sqlalchemy import engine_from_config, pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config
from sqlmodel import SQLModel

from alembic import context
from src.app.core.config import settings

MODEL_MODULES = (
    "src.app.modules.auth.models.APIKeys",
    "src.app.modules.auth.models.BackupCodes",
    "src.app.modules.auth.models.Users",
    "src.app.modules.audit.models.AuditEntry",
    "src.app.modules.audit.models.Dispute",
    "src.app.modules.audit.models.QualityMetric",
    "src.app.modules.campaigns.models.Campaigns",
    "src.app.modules.campaigns.models.CampaignAuditor",
    "src.app.modules.finance.models.IdempotencyKey",
    "src.app.modules.finance.models.PaymentOperation",
    "src.app.modules.finance.models.PendingStripeAccountClosure",
    "src.app.modules.finance.models.StripeEventReceipt",
    "src.app.modules.finance.models.SystemWalletTransfer",
    "src.app.modules.finance.models.Transaction",
    "src.app.modules.finance.models.Wallet",
    "src.app.modules.monitoring.models.AccessLog",
    "src.app.modules.monitoring.models.Privacy",
    "src.app.modules.monitoring.models.StorageCleanup",
    "src.app.modules.notifications.models.Notifications",
    "src.app.modules.tasks.models.ResourceFile",
    "src.app.modules.tasks.models.AssignmentResponseFile",
    "src.app.modules.tasks.models.ExportJob",
    "src.app.modules.tasks.models.FileUpload",
    "src.app.modules.tasks.models.TaskAssignments",
    "src.app.modules.tasks.models.Tasks",
)

for model_module in MODEL_MODULES:
    import_module(model_module)

config = context.config
config.set_main_option("sqlalchemy.url", settings.DATABASE_URL.replace("%", "%%"))

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = SQLModel.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_sync_migrations(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online_sync() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        run_sync_migrations(connection)


async def run_migrations_online_async() -> None:
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    async with connectable.connect() as connection:
        await connection.run_sync(run_sync_migrations)
    await connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
elif "+asyncpg" in settings.DATABASE_URL or "+aiosqlite" in settings.DATABASE_URL:
    import asyncio

    asyncio.run(run_migrations_online_async())
else:
    run_migrations_online_sync()
