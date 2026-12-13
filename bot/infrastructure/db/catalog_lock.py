"""Serialize bootstrap and full reindex even when workers are scaled."""

from contextlib import asynccontextmanager

import asyncpg

CATALOG_LOCK_ID = 739130068


@asynccontextmanager
async def catalog_lock(settings):
    connection = await asyncpg.connect(
        user=settings.postgres_user,
        password=settings.postgres_password,
        database=settings.postgres_db,
        host=settings.postgres_host,
        port=int(settings.postgres_port),
        timeout=10,
    )
    try:
        await connection.execute("SELECT pg_advisory_lock($1)", CATALOG_LOCK_ID)
        yield
    finally:
        # Closing the dedicated session releases the advisory lock, including
        # after an exception or process termination. No pooled lock can leak.
        await connection.close()
