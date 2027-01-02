import os
import sys
from logging.config import fileConfig

from sqlalchemy import engine_from_config, pool

from alembic import context
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory

# Add the project root to Python path so we can import our app modules
sys.path.insert(
    0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
)

from app.core.config import settings

# Import your database Base and settings
from app.models.models import Base

# this is the Alembic Config object, which provides
# access to the values within the .ini file in use.
config = context.config

# Interpret the config file for Python logging.
# This line sets up loggers basically.
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Set the SQLAlchemy URL from your app settings
# Escape % signs for configparser (it uses % for interpolation)
# URL-encoded passwords contain %XX sequences that need to be escaped as %%XX
escaped_url = settings.DATABASE_URL.replace("%", "%%")
config.set_main_option("sqlalchemy.url", escaped_url)

# add your model's MetaData object here
# for 'autogenerate' support
target_metadata = Base.metadata

# Tables a migration keeps for itself. They have no model, so autogenerate would
# otherwise propose dropping them.
MIGRATION_ONLY_TABLES = {"removed_record_references", "corrected_symptom_dates"}


def include_object(_object, name, type_, _reflected, _compare_to):
    return not (type_ == "table" and name in MIGRATION_ONLY_TABLES)


# The migration that converts stored times from the server's zone to UTC
UTC_BACKFILL_REVISION = "b8d4f1a6c3e9"


def _is_applied(connection, revision: str) -> bool:
    heads = MigrationContext.configure(connection).get_current_heads()
    if not heads:
        return False
    script = ScriptDirectory.from_config(config)
    return any(r.revision == revision for r in script.iterate_revisions(heads, "base"))


def _prepare_time_zone(connection) -> None:
    """Record the server's zone for the UTC backfill, then work in UTC.

    Until the backfill has run, migrations keep the server's zone: rows they write
    then match the existing ones, and the backfill converts them all alike. The
    backfill itself switches to UTC for the migrations that follow it.
    """
    config.attributes["server_timezone"] = connection.exec_driver_sql(
        "SHOW timezone"
    ).scalar()
    if _is_applied(connection, UTC_BACKFILL_REVISION):
        connection.exec_driver_sql("SET TIME ZONE 'UTC'")
    # A session-level SET persists once committed
    connection.commit()


# other values from the config, defined by the needs of env.py,
# can be acquired:
# my_important_option = config.get_main_option("my_important_option")
# ... etc.


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode.

    This configures the context with just a URL
    and not an Engine, though an Engine is acceptable
    here as well.  By skipping the Engine creation
    we don't even need a DBAPI to be available.

    Calls to context.execute() here emit the given string to the
    script output.

    """
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        compare_server_default=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode.

    In this scenario we need to create an Engine
    and associate a connection with the context.

    """
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
        # A failed migration prints its traceback to the container log
        hide_parameters=True,
    )

    with connectable.connect() as connection:
        if connection.dialect.name == "postgresql":
            _prepare_time_zone(connection)

        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            include_object=include_object,
            compare_type=True,
            compare_server_default=True,
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
