"""Async request engine; existing URLs also remain usable by migrations/workers."""
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine


def create_request_engine(database_url, **options):
    url = make_url(database_url)
    if url.get_backend_name() != 'postgresql':
        raise ValueError('The API requires PostgreSQL')
    return create_async_engine(url.set(drivername='postgresql+psycopg'), pool_pre_ping=True, **options)
