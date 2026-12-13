"""Create and close resources at application entry points."""

from contextlib import AsyncExitStack, asynccontextmanager

from infrastructure.core.settings import AppSettings
from infrastructure.db.EasticSearch import ElasticPlacesIndexer
from infrastructure.db.PgDb import AsyncDatabase


@asynccontextmanager
async def database(settings: AppSettings, *, initialize_admin: bool = False):
    db = AsyncDatabase(
        pg_user=settings.postgres_user,
        pg_password=settings.postgres_password,
        pg_database=settings.postgres_db,
        pg_host=settings.postgres_host,
        pg_port=settings.postgres_port,
        user_admin_name=settings.admin_name if initialize_admin else None,
        user_admin_id=settings.admin_id if initialize_admin else None,
    )
    try:
        await db.connect()
        yield db
    finally:
        await db.close()


@asynccontextmanager
async def catalog_resources(settings: AppSettings, *, initialize_admin: bool = False):
    async with AsyncExitStack() as stack:
        db = await stack.enter_async_context(database(settings, initialize_admin=initialize_admin))
        indexer = ElasticPlacesIndexer(
            db=db,
            es_url=settings.elasticsearch_host,
            es_user=settings.elasticsearch_user,
            es_password=settings.elasticsearch_password,
            index_name=settings.elasticsearch_index,
        )
        stack.push_async_callback(indexer.close)
        yield db, indexer
