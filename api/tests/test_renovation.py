"""Isolated integration tests. Workflow transitions below are test scenarios,
not asserted facts about the real address; nothing is seeded into production.
"""
import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlalchemy.pool import NullPool

from bootstrap.config import Settings
from domain.rules import DomainError
from domain.renovation import RenovationStatus, normalize_address, parse_bbox
from infrastructure.db.engine import create_request_engine
from infrastructure.renovation.models import Building, History, SourceRecord, SyncState
from infrastructure.renovation.records import Observation
from infrastructure.renovation.repository import RenovationRepository
from infrastructure.renovation.ingest import apply_observations
from infrastructure.renovation.sources import parse_renradar, RenRadar, JsonFeed
from infrastructure.renovation.geocoding import geocode
from infrastructure.renovation.worker import synchronize
from presentation.renovation import router

# Factual address/coordinates and demolition label from https://renradar.ru/dom/31885,
# inspected 2026-12-31. Only source facts needed by the parser are retained.
SOURCE_HTML = '''<main><h1>11-я Парковая улица, дом 53</h1><div class="facts">
<div><div class="fact__label">Статус</div><div class="fact__value">Дом снесён</div></div>
<div><div class="fact__label">Тип объекта</div><div class="fact__value">Дом в программе</div></div>
<div><div class="fact__label">Район</div><div class="fact__value">Северное Измайлово</div></div>
<div><div class="fact__label">Округ</div><div class="fact__value">ВАО</div></div>
<div><div class="fact__label">Данные сверены</div><div class="fact__value">31 декабря 2026 г.</div></div>
</div><a href="https://fr.mos.ru/districts/severnoe-izmajlovo/">fr.mos.ru</a>
<p>Координаты дома: 55.80835, 37.80434</p></main>'''


def observation(**updates):
    data = parse_renradar(SOURCE_HTML, 'https://renradar.ru/dom/31885').model_dump()
    data.update(updates)
    return Observation.model_validate(data)


@pytest.fixture
def renovation_db():
    config = Settings()
    assert config.environment == 'test' and config.database_url.endswith('/urbex_test')
    engine = create_engine(config.database_url)
    with engine.begin() as conn:
        conn.execute(text('TRUNCATE renovation_history, renovation_source_records, renovation_buildings, renovation_sync_state RESTART IDENTITY CASCADE'))
    async_engine = create_request_engine(config.database_url, poolclass=NullPool)
    yield async_engine, async_sessionmaker(async_engine, expire_on_commit=False)
    asyncio.run(async_engine.dispose())
    engine.dispose()


@pytest.fixture
def renovation_client(renovation_db):
    app = FastAPI()
    app.state.renovation = RenovationRepository(renovation_db[1])
    app.include_router(router)

    @app.exception_handler(DomainError)
    async def error(request, exc):
        return JSONResponse({'detail': exc.message}, status_code=exc.status)

    with TestClient(app) as client:
        yield client


async def ingest(sessions, *records):
    async with sessions.begin() as session:
        return await apply_observations(session, records)


def test_normalization_and_bbox():
    assert normalize_address('г. Москва, ул. 11-я Парковая, д.53, корп. 1') == normalize_address('11-я Парковая улица, дом 53, корпус 1')
    assert normalize_address('г Москва, ул 11-я Парковая д53 корп1') == normalize_address('11-я Парковая улица, дом 53, корпус 1')
    assert normalize_address('улица Гоголя, дом 11Б') != normalize_address('улица Гоголя, дом 11')
    assert normalize_address('улица Гоголя, дом 11/2') != normalize_address('улица Гоголя, дом 112')
    assert parse_bbox('170,-10,-170,10') == (170, -10, -170, 10)
    for value in ('0,0,0,1', '0,1,1,0', 'NaN,0,1,1', '0,0,inf,1', '0,0,1', '181,0,0,1'):
        with pytest.raises(ValueError):
            parse_bbox(value)


def test_source_parser_uses_explicit_facts_only():
    record = observation()
    assert record.status == 'completed' and record.demolished
    assert record.completed_at is None  # Check date is not a completion date.
    assert record.latitude == 55.80835 and record.longitude == 37.80434
    # React separates interpolated numbers with comments/elements; text extraction
    # inserts whitespace before the comma on current public cards.
    fragmented = SOURCE_HTML.replace('55.80835, 37.80434', '<span>55.80835</span>, <span>37.80434</span>')
    parsed = parse_renradar(fragmented, str(record.source_url))
    assert parsed.latitude == 55.80835 and parsed.longitude == 37.80434
    assert parse_renradar(SOURCE_HTML.replace('Дом снесён', 'В программе реновации'), str(record.source_url)) is None
    assert parse_renradar(SOURCE_HTML.replace('Дом в программе', 'Новостройка'), str(record.source_url)) is None
    with pytest.raises(ValueError):
        parse_renradar('<main>Temporary error</main>', str(record.source_url))
    with pytest.raises(ValueError):
        observation(status='unknown')
    with pytest.raises(ValueError):
        observation(longitude=0)


@pytest.mark.asyncio
async def test_idempotence_history_and_demolition(renovation_db):
    _, sessions = renovation_db
    start = observation(status='planned', demolished=False, source_verified_at=datetime(2026, 12, 1, tzinfo=timezone.utc))
    await ingest(sessions, start)
    await ingest(sessions, start)
    await ingest(sessions, start.model_copy(update={'status': RenovationStatus.in_progress, 'source_verified_at': start.source_verified_at + timedelta(days=1)}))
    completed = start.model_copy(update={'status': RenovationStatus.completed, 'source_verified_at': start.source_verified_at + timedelta(days=2)})
    await ingest(sessions, completed)
    await ingest(sessions, completed.model_copy(update={'demolished': True, 'source_verified_at': start.source_verified_at + timedelta(days=3)}))
    async with sessions() as session:
        history = (await session.scalars(select(History).order_by(History.id))).all()
        assert [(h.previous_status, h.status) for h in history] == [(None, 'planned'), ('planned', 'in_progress'), ('in_progress', 'completed'), ('completed', 'completed')]
        assert history[-1].previous_demolished is False and history[-1].demolished is True
        assert len((await session.scalars(select(Building))).all()) == 1


@pytest.mark.asyncio
async def test_deduplication_across_source_ids_and_stale_observations(renovation_db):
    _, sessions = renovation_db
    record = observation()
    await ingest(sessions, record)
    await ingest(sessions, record.model_copy(update={'source': 'official_export', 'source_id': '31885', 'address': 'г. Москва, ул. 11-я Парковая, д. 53'}))
    async with sessions() as session:
        building = await session.scalar(select(Building))
        checked = building.last_checked_at
        assert len((await session.scalars(select(SourceRecord))).all()) == 2
        assert len((await session.scalars(select(History))).all()) == 1
    old = record.model_copy(update={'status': RenovationStatus.planned, 'demolished': False, 'source_verified_at': record.source_verified_at - timedelta(days=1)})
    assert await ingest(sessions, old) == 0
    async with sessions() as session:
        building = await session.scalar(select(Building))
        assert building.demolished and building.last_checked_at == checked


@pytest.mark.asyncio
async def test_conflicts_rollback_entire_batch(renovation_db):
    _, sessions = renovation_db
    record = observation(source_verified_at=datetime(2026, 12, 1, tzinfo=timezone.utc))
    await ingest(sessions, record)
    newer = record.model_copy(update={'source_verified_at': record.source_verified_at + timedelta(days=1)})
    with pytest.raises(ValueError, match='Duplicate'):
        await ingest(sessions, newer, newer)
    with pytest.raises(ValueError, match='regression'):
        await ingest(sessions, newer.model_copy(update={'status': RenovationStatus.planned, 'demolished': False}))
    with pytest.raises(ValueError, match='changed address'):
        await ingest(sessions, newer.model_copy(update={'address': '11-я Парковая улица, дом 57, корпус 1'}))
    with pytest.raises(ValueError, match='different district'):
        await ingest(sessions, newer.model_copy(update={'district': 'САО'}))
    with pytest.raises(ValueError, match='newer source'):
        await ingest(sessions, record.model_copy(update={'correction': True}))
    async with sessions() as session:
        assert (await session.scalar(select(Building))).source_verified_at == record.source_verified_at
        assert len((await session.scalars(select(History))).all()) == 1
    await ingest(sessions, newer.model_copy(update={'status': RenovationStatus.planned, 'demolished': False, 'correction': True}))
    async with sessions() as session:
        assert (await session.scalar(select(Building))).status == 'planned'


def test_endpoints_exclude_demolished_filter_space_and_validate(renovation_client, renovation_db):
    client = renovation_client
    asyncio.run(ingest(renovation_db[1], observation()))
    assert client.get('/api/renovation/buildings').json()['total'] == 0
    assert client.get('/api/renovation/geojson').json()['features'] == []
    assert client.get('/api/renovation/statistics').json()['statuses']['completed'] == 0
    detail = client.get('/api/renovation/buildings/1').json()
    assert detail['demolished'] and detail['sources'][0]['source_id'] == '31885'
    assert client.get('/api/renovation/buildings/1/history').json()['items'][0]['status'] == 'completed'
    result = client.get('/api/renovation/geojson', params={'include_demolished': True, 'bbox': '37.8,55.8,37.9,55.9', 'district': 'ВАО', 'area': 'Северное Измайлово', 'q': 'Парковая', 'status': RenovationStatus.completed}).json()
    assert result['total'] == 1 and result['features'][0]['geometry']['coordinates'] == [37.80434, 55.80835]
    for params in ({'bbox': '0,0,1,1'}, {'district': 'САО'}, {'status': RenovationStatus.planned}, {'q': '%'}):
        assert client.get('/api/renovation/buildings', params={'include_demolished': True, **params}).json()['total'] == 0
    for params in ({'bbox': 'nan,0,1,1'}, {'status': 'nonsense'}, {'limit': 1001}, {'offset': -1}):
        assert client.get('/api/renovation/buildings', params=params).status_code == 422
    for suffix in ('', '/history'):
        assert client.get('/api/renovation/buildings/999' + suffix).status_code == 404
    result = client.get('/api/renovation/buildings?include_demolished=true&offset=1&limit=1').json()
    assert result['total'] == 1 and result['items'] == []


class Source:
    name = 'test_source'
    def __init__(self, fail=False):
        self.calls = 0
        self.fail = fail

    async def collect(self, client):
        self.calls += 1
        if self.fail:
            raise httpx.ConnectError('test failure with secret URL')
        return [observation()], 0


@pytest.mark.asyncio
async def test_daily_schedule_failure_retention_and_lock(renovation_db):
    engine, sessions = renovation_db
    config = SimpleNamespace(origin='http://localhost', renovation_geocoder_url='')
    source = Source()
    assert (await synchronize(engine, config, sources=[source]))['test_source']['imported'] == 1
    assert await synchronize(engine, config, sources=[source]) == {}
    assert source.calls == 1
    failed = Source(fail=True)
    result = await synchronize(engine, config, sources=[failed], force=True)
    assert 'secret' not in result['test_source']['error']
    async with sessions() as session:
        assert len((await session.scalars(select(Building))).all()) == 1
        state = await session.get(SyncState, 'test_source')
        assert state.last_success_at and state.error and state.next_attempt_at > datetime.now(timezone.utc)
    async with engine.connect() as conn:
        await conn.execute(text('SELECT pg_advisory_lock(734836217)'))
        assert await synchronize(engine, config, sources=[source], force=True) == {'busy': True}
        await conn.execute(text('SELECT pg_advisory_unlock(734836217)'))
    assert source.calls == 1


@pytest.mark.asyncio
async def test_cancellation_releases_worker_lock(renovation_db):
    engine, _ = renovation_db
    entered = asyncio.Event()
    class WaitingSource(Source):
        async def collect(self, client):
            entered.set()
            await asyncio.Event().wait()
    config = SimpleNamespace(origin='http://localhost', renovation_geocoder_url='')
    task = asyncio.create_task(synchronize(engine, config, sources=[WaitingSource()]))
    await asyncio.wait_for(entered.wait(), 5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    result = await synchronize(engine, config, sources=[Source()], force=True)
    assert result['test_source']['imported'] == 1


@pytest.mark.asyncio
async def test_geocoder_rejects_street_or_ambiguous_match():
    record = observation(latitude=None, longitude=None, coordinates_source_url=None)
    async def handle(request):
        return httpx.Response(200, json=[{'lat': '55.80835', 'lon': '37.80434', 'address': {'road': '11-я Парковая улица'}}])
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        with pytest.raises(ValueError, match='unambiguous'):
            await geocode(record, client, 'https://geocoder.example')
        with pytest.raises(ValueError, match='private/contracted'):
            await geocode(record, client, 'https://nominatim.openstreetmap.org')


@pytest.mark.asyncio
async def test_robots_blocks_scraping_and_feed_requires_valid_shape():
    calls = []
    async def handle(request):
        calls.append(str(request.url))
        return httpx.Response(200, text='User-agent: *\nDisallow: /\n')
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        with pytest.raises(ValueError, match='robots'):
            await RenRadar().collect(client)
    assert calls == ['https://renradar.ru/robots.txt']
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={'version': 1, 'items': []}))) as client:
        with pytest.raises(ValueError, match='Empty'):
            await JsonFeed('https://feed.example').collect(client)


@pytest.mark.asyncio
async def test_geocoding_accepts_one_moscow_building_and_rejects_suburbs():
    record = observation(latitude=None, longitude=None, coordinates_source_url=None)
    candidate = {'lat': '55.80835', 'lon': '37.80434', 'addresstype': 'building',
                 'address': {'road': '11-я Парковая улица', 'house_number': '53', 'state': 'Москва', 'country_code': 'ru'}}
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=[candidate]))) as client:
        result = await geocode(record, client, 'https://geocoder.example')
        assert result.latitude == 55.80835 and result.longitude == 37.80434
    candidate['address']['state'] = 'Московская область'
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=[candidate]))) as client:
        with pytest.raises(ValueError, match='unambiguous'):
            await geocode(record, client, 'https://geocoder.example')
