"""Alembic environment: runs migrations against the database the application is configured to use."""
from __future__ import annotations

from logging.config import fileConfig

from alembic import context
from sqlalchemy.engine import make_url

from app.db import Base, create_db_engine, database_url

# Model modules must be imported here, so that their tables are registered on Base.metadata for autogenerate.
from app.inventory import models as _inventory_models  # noqa: F401
from app.maintenance import models as _maintenance_models  # noqa: F401

config = context.config

# Callers that embed Alembic (the tests) set attributes["configure_logging"] = False to keep their own logging.
if config.config_file_name and config.attributes.get("configure_logging", True):
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def _url():
    """An explicitly supplied sqlalchemy.url wins; otherwise KNOT_DATABASE_URL or the default SQLite file."""
    return config.get_main_option("sqlalchemy.url") or database_url()


def run_migrations_offline() -> None:
    """Emit SQL without connecting (``alembic upgrade head --sql``)."""
    url = make_url(_url())
    context.configure(
        url=url.render_as_string(hide_password=False),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=url.get_backend_name() == "sqlite",
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_db_engine(_url())
    try:
        with engine.connect() as connection:
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                # SQLite cannot alter most constraints in place; batch mode rebuilds the table instead.
                render_as_batch=connection.dialect.name == "sqlite",
            )
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
