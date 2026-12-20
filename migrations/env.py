"""Alembic environment: URL from Parlance settings, schema from parlance.db."""

from alembic import context
from sqlalchemy import create_engine

from parlance.config import get_settings
from parlance.db import metadata

target_metadata = metadata


def _database_url() -> str:
    return get_settings().database_url.get_secret_value()


def run_migrations_offline() -> None:
    context.configure(url=_database_url(), target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    # As `db.get_engine`: an address that never answers (e.g. localhost resolving to an IPv6
    # address Docker does not listen on) fails over in seconds instead of hanging silently.
    engine = create_engine(
        _database_url(),
        connect_args={"connect_timeout": get_settings().database_connect_timeout_seconds},
    )
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
