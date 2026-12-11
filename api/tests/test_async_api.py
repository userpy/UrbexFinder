"""Request concurrency and transaction guarantees of the async API."""
import asyncio
import threading
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import event, text

from application.service import Service
from bootstrap.dependencies import request_context
from domain.rules import DomainError
from infrastructure.db.engine import create_request_engine


@pytest.mark.asyncio
async def test_slow_database_query_does_not_block_other_requests(app, monkeypatch):
    started = asyncio.Event()
    engine = create_request_engine(app.state.config.database_url)

    @event.listens_for(engine.sync_engine, 'before_cursor_execute')
    def query_started(connection, cursor, statement, parameters, context, executemany):
        if 'pg_sleep' in statement:
            started.set()

    async def slow_categories(self, page):
        async with engine.connect() as connection:
            await connection.execute(text('SELECT pg_sleep(1)'))
        return {'items': [], 'total': 0, 'page': page}

    monkeypatch.setattr(Service, 'categories', slow_categories)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://localhost:3100') as client:
        slow = asyncio.create_task(client.get('/api/categories'))
        try:
            await asyncio.wait_for(started.wait(), 5)
            response = await client.get('/api/public-config')
            assert response.status_code == 200
            assert not slow.done(), 'The DB operation blocked the request event loop'
            assert (await slow).status_code == 200
        finally:
            if not slow.done():
                slow.cancel()
            await asyncio.gather(slow, return_exceptions=True)
            await engine.dispose()


@pytest.mark.asyncio
async def test_synchronous_image_fetch_does_not_block_other_requests(app, monkeypatch):
    started, release, finished = threading.Event(), threading.Event(), threading.Event()

    def slow_content(digest):
        started.set()
        try:
            release.wait(5)
            return b'jpeg'
        finally:
            finished.set()

    monkeypatch.setattr(app.state.external_images, 'content', slow_content)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://localhost:3100') as client:
        slow = asyncio.create_task(client.get('/api/source-images/test'))
        try:
            assert await asyncio.to_thread(started.wait, 5)
            response = await client.get('/api/public-config')
            assert response.status_code == 200
            assert not finished.is_set(), 'Image fetching blocked the request event loop'
        finally:
            release.set()
            response = await slow
        assert response.content == b'jpeg'


def make_request(app):
    return SimpleNamespace(app=app, method='GET', url=SimpleNamespace(path='/api/categories'),
                           query_params={}, cookies={}, headers={})


@pytest.mark.asyncio
async def test_request_transaction_commits_and_rolls_back(app):
    request = make_request(app)
    async with request_context(request) as (service, *_):
        await service.repo.add('categories', {'name': 'Committed'})
    with pytest.raises(DomainError):
        async with request_context(request) as (service, *_):
            await service.repo.add('categories', {'name': 'Rolled back'})
            raise DomainError('Abort request')
    async with app.state.sessions() as session:
        names = (await session.execute(text('SELECT name FROM web_categories'))).scalars().all()
    assert 'Committed' in names
    assert 'Rolled back' not in names


@pytest.mark.asyncio
async def test_cancelled_request_rolls_back_and_releases_connection(app):
    inserted = asyncio.Event()

    async def operation():
        async with request_context(make_request(app)) as (service, *_):
            await service.repo.add('categories', {'name': 'Cancelled'})
            inserted.set()
            await asyncio.Event().wait()

    task = asyncio.create_task(operation())
    await asyncio.wait_for(inserted.wait(), 5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    async with app.state.sessions() as session:
        assert await session.scalar(text("SELECT count(*) FROM web_categories WHERE name='Cancelled'")) == 0


@pytest.mark.asyncio
async def test_commit_error_is_reported_before_success_response(app, monkeypatch):
    # A deferred constraint is checked at commit, after the handler has returned.
    async def invalid_categories(self, page):
        await self.repo.session.execute(text('SET CONSTRAINTS ALL DEFERRED'))
        await self.repo.session.execute(text("""CREATE TEMP TABLE deferred_unique (
            value integer UNIQUE DEFERRABLE INITIALLY DEFERRED
        ) ON COMMIT DROP"""))
        await self.repo.session.execute(text('INSERT INTO deferred_unique VALUES (1), (1)'))
        return {'items': [], 'total': 0, 'page': page}

    monkeypatch.setattr(Service, 'categories', invalid_categories)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://localhost:3100') as client:
        response = await client.get('/api/categories')
    assert response.status_code == 409
