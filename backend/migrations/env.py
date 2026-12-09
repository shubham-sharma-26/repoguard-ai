from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from app.core.config import get_settings
from app.database import Base

config = context.config
if config.attributes.get("connection") is None and get_settings().database_url:
    config.set_main_option("sqlalchemy.url", get_settings().database_url.replace("%", "%%"))
if config.config_file_name and config.attributes.get("connection") is None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def guard_original(connection):
    from pathlib import Path

    url = connection.engine.url
    backend = Path(__file__).resolve().parents[1]
    if (
        url.get_backend_name() == "sqlite"
        and url.database
        and Path(url.database).resolve()
        in {backend / "repoguard.db", backend.parent / "repoguard.db"}
    ):
        raise RuntimeError(
            "Original local databases are protected; migrate an isolated copy instead."
        )


def run_migrations_online() -> None:
    provided = config.attributes.get("connection")
    if provided is not None:
        guard_original(provided)
        if (
            provided.dialect.name == "sqlite"
            and not provided.connection.driver_connection.in_transaction
        ):
            provided.exec_driver_sql("BEGIN IMMEDIATE")
        context.configure(
            connection=provided, target_metadata=target_metadata, render_as_batch=True
        )
        with context.begin_transaction():
            context.run_migrations()
        return
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.begin() as connection:
        guard_original(connection)
        if (
            connection.dialect.name == "sqlite"
            and not connection.connection.driver_connection.in_transaction
        ):
            connection.exec_driver_sql("BEGIN IMMEDIATE")
        context.configure(
            connection=connection, target_metadata=target_metadata, render_as_batch=True
        )
        with context.begin_transaction():
            context.run_migrations()


run_migrations_offline() if context.is_offline_mode() else run_migrations_online()
