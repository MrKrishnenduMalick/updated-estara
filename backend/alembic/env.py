"""Alembic migrations, run against DATABASE_URL (async psycopg)."""

import asyncio
from logging.config import fileConfig

from sqlalchemy.ext.asyncio import create_async_engine

from alembic import context
from app import models  # noqa: F401  (registers every table)
from app.db import Base
from app.settings import get_settings

config = context.config
if config.config_file_name:
    fileConfig(config.config_file_name)
target_metadata = Base.metadata


# Objects that live in the database but not in the models: PostGIS's own table, and the
# generated geography and embedding columns (and their indexes) added by raw SQL in
# migrations 0005 and 0006. Autogenerate must neither drop nor recreate them.
UNMODELLED_COLUMNS = {"geog", "embedding"}
UNMODELLED_TABLES = {"spatial_ref_sys"}


def include_object(obj, name, type_, reflected, compare_to) -> bool:  # noqa: ANN001
    if type_ == "table" and name in UNMODELLED_TABLES:
        return False
    if type_ == "column" and name in UNMODELLED_COLUMNS and compare_to is None:
        return False
    if type_ == "index" and reflected and compare_to is None and (
        name.endswith("_geog") or name.endswith("_embedding")
    ):
        return False
    return True


def run(connection) -> None:  # noqa: ANN001
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        include_object=include_object,
    )
    with context.begin_transaction():
        context.run_migrations()


async def main() -> None:
    url = config.attributes.get("url") or get_settings().database_url
    engine = create_async_engine(url, connect_args={"prepare_threshold": None})
    async with engine.connect() as conn:
        await conn.run_sync(run)
    await engine.dispose()


if context.is_offline_mode():
    raise SystemExit("Offline migrations are not used")
asyncio.run(main())
