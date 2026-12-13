from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

import bootstrap.dependencies as dependencies
import bootstrap.workers as workers


@pytest.fixture
def settings():
    return SimpleNamespace(
        postgres_user='test', postgres_password='test', postgres_db='test',
        postgres_host='localhost', postgres_port=5432,
        elasticsearch_host='http://localhost:9200', elasticsearch_user='test',
        elasticsearch_password='test', elasticsearch_index='test',
        admin_name='admin', admin_id='1', seed_places=False, seed_places_source='kmz',
        kmz_path='places.kmz', csv_path='addresses.csv', places_csv_path='places.csv',
    )


@pytest.fixture
def resources(monkeypatch):
    db = SimpleNamespace(connect=AsyncMock(), close=AsyncMock(), async_session=object())
    indexer = SimpleNamespace(reindex=AsyncMock(), close=AsyncMock())
    monkeypatch.setattr(dependencies, 'AsyncDatabase', MagicMock(return_value=db))
    monkeypatch.setattr(dependencies, 'ElasticPlacesIndexer', MagicMock(return_value=indexer))

    @asynccontextmanager
    async def lock(settings):
        yield

    monkeypatch.setattr(workers, 'catalog_lock', lock)
    return db, indexer


async def test_bootstrap_and_refresh_use_same_catalog_lock(monkeypatch, settings, resources):
    locked = []

    @asynccontextmanager
    async def lock(received):
        assert received is settings
        locked.append(True)
        try:
            yield
        finally:
            locked.pop()

    async def run(*args, **kwargs):
        assert locked == [True]

    bootstrap = AsyncMock(side_effect=run)
    refresh = AsyncMock(side_effect=run)
    monkeypatch.setattr(workers, 'catalog_lock', lock)
    monkeypatch.setattr(workers, 'handle_places_bootstrap', bootstrap)
    monkeypatch.setattr(workers, 'sync_catalog_index', refresh)
    await workers.bootstrap_places({'seed_places': False}, settings=settings)
    await workers.refresh_catalog(settings=settings)
    bootstrap.assert_awaited_once()
    refresh.assert_awaited_once()
    assert not locked
    db, indexer = resources
    assert db.close.await_count == 2
    assert indexer.close.await_count == 2
    assert dependencies.AsyncDatabase.call_args_list[0].kwargs['user_admin_id'] == '1'
    assert dependencies.AsyncDatabase.call_args_list[1].kwargs['user_admin_id'] is None


@pytest.mark.parametrize('operation', ['bootstrap_places', 'refresh_catalog', 'publish_photo_outbox'])
async def test_jobs_close_resources_on_failure(operation, monkeypatch, settings, resources):
    db, indexer = resources
    failing = AsyncMock(side_effect=RuntimeError('unavailable'))
    if operation == 'bootstrap_places':
        monkeypatch.setattr(workers, 'handle_places_bootstrap', failing)
        args = ({},)
    elif operation == 'refresh_catalog':
        indexer.reindex.side_effect = failing.side_effect
        failing = indexer.reindex
        args = ()
    else:
        monkeypatch.setattr(workers, 'publish_pending_photo_events', failing)
        args = ()
    with pytest.raises(RuntimeError, match='unavailable'):
        await getattr(workers, operation)(*args, settings=settings)
    failing.assert_awaited_once()
    db.close.assert_awaited_once()
    if operation != 'publish_photo_outbox':
        indexer.close.assert_awaited_once()


async def test_database_closes_when_connection_fails(settings, resources):
    db, _ = resources
    db.connect.side_effect = RuntimeError('connection failed')
    with pytest.raises(RuntimeError, match='connection failed'):
        async with dependencies.database(settings):
            pytest.fail('A failed connection must not be handed to the operation')
    db.close.assert_awaited_once()


async def test_bootstrap_rejects_bad_payload_before_opening_resources(settings, resources):
    db, _ = resources
    with pytest.raises(ValueError, match='seed_places must be a boolean'):
        await workers.bootstrap_places({'seed_places': 'yes'}, settings=settings)
    db.connect.assert_not_awaited()
    dependencies.ElasticPlacesIndexer.assert_not_called()


async def test_database_closes_when_indexer_creation_fails(monkeypatch, settings, resources):
    db, _ = resources
    monkeypatch.setattr(dependencies, 'ElasticPlacesIndexer', MagicMock(side_effect=RuntimeError('invalid URL')))
    with pytest.raises(RuntimeError, match='invalid URL'):
        async with dependencies.catalog_resources(settings):
            pytest.fail('Resource creation should have failed')
    db.close.assert_awaited_once()


async def test_database_closes_even_if_indexer_close_fails(settings, resources):
    db, indexer = resources
    indexer.close.side_effect = RuntimeError('close failed')
    with pytest.raises(RuntimeError, match='close failed'):
        async with dependencies.catalog_resources(settings):
            pass
    db.close.assert_awaited_once()


async def test_photo_delete_uses_configured_storage(monkeypatch, settings):
    storage = SimpleNamespace(delete_object=AsyncMock())
    factory = MagicMock(return_value=storage)
    monkeypatch.setattr(workers, 'S3Storage', factory)
    await workers.delete_photo({'object_key': 'photos/test.jpg'}, settings=settings)
    factory.assert_called_once_with(settings)
    storage.delete_object.assert_awaited_once_with('photos/test.jpg')
