from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool

from gisl_api.database import database_url, sqlalchemy_url

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Table metadata arrives with the first school schema. Until then,
# revisions are written by hand.
target_metadata = None


def _url() -> str:
    url = database_url()
    if not url:
        raise RuntimeError("Set DATABASE_URL before running migrations")
    return sqlalchemy_url(url)


def run_migrations_offline() -> None:
    context.configure(url=_url(), target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(_url(), poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
