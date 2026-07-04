from logging.config import fileConfig

from alembic import context
from pyramid.paster import get_appsettings
from sqlalchemy import engine_from_config, pool

import ims.models  # noqa: F401  (registers all tables on the metadata)
from ims.models.meta import Base

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

settings = get_appsettings(config.config_file_name)
target_metadata = Base.metadata


def run_migrations_offline():
    context.configure(
        url=settings["sqlalchemy.url"],
        target_metadata=target_metadata,
        literal_binds=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online():
    connectable = engine_from_config(
        settings, prefix="sqlalchemy.", poolclass=pool.NullPool
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            # required for ALTER TABLE emulation on SQLite
            render_as_batch=True,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
