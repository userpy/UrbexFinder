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
        conn.execute(text('UPDATE web_feature_settings SET enabled=true'))
        conn.execute(text('UPDATE renovation_sync_settings SET interval_minutes=1440 WHERE id=1'))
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


def test_events_exclude_initial_imports_and_keep_demolition(renovation_client, renovation_db):
    client, sessions = renovation_client, renovation_db[1]
    start = observation(status='planned', demolished=False,
                        source_verified_at=datetime(2026, 12, 1, tzinfo=timezone.utc))
    asyncio.run(ingest(sessions, start))
    assert client.get('/api/renovation/events').json() == {
        'items': [], 'total': 0, 'limit': 20, 'offset': 0,
    }
    progress = start.model_copy(update={'status': RenovationStatus.in_progress,
                                      'source_verified_at': start.source_verified_at + timedelta(days=1)})
    asyncio.run(ingest(sessions, progress))
    completed = start.model_copy(update={'status': RenovationStatus.completed,
                                       'source_verified_at': start.source_verified_at + timedelta(days=2)})
    asyncio.run(ingest(sessions, completed))
    demolished = completed.model_copy(update={'demolished': True,
                                             'source_verified_at': start.source_verified_at + timedelta(days=3)})
    asyncio.run(ingest(sessions, demolished))
    asyncio.run(ingest(sessions, demolished))
    assert client.get('/api/renovation/buildings').json()['total'] == 0
    result = client.get('/api/renovation/events?limit=2').json()
    assert result['total'] == 3 and result['limit'] == 2 and result['offset'] == 0
    assert [(e['previous_status'], e['status']) for e in result['items']] == [
        ('completed', 'completed'), ('in_progress', 'completed'),
    ]
    event = result['items'][0]
    assert event['building_id'] == 1 and event['address'] == start.address
    assert event['demolished'] and not event['previous_demolished']
    assert event['source_url'] == str(start.source_url) and event['detected_at']
    last = client.get('/api/renovation/events?limit=2&offset=2').json()
    assert last['total'] == 3 and len(last['items']) == 1
    assert last['items'][0]['previous_status'] == 'planned'
    corrected = demolished.model_copy(update={'demolished': False, 'correction': True,
                                              'source_verified_at': start.source_verified_at + timedelta(days=4)})
    asyncio.run(ingest(sessions, corrected))
    latest = client.get('/api/renovation/events').json()['items'][0]
    assert latest['previous_demolished'] and not latest['demolished']
    for params in ({'limit': 0}, {'limit': 1001}, {'offset': -1}):
        assert client.get('/api/renovation/events', params=params).status_code == 422


def test_events_exclude_evidence_changes_and_order_same_snapshot(renovation_client, renovation_db):
    client, sessions = renovation_client, renovation_db[1]
    start = observation(status='planned', demolished=False, status_is_inferred=True,
                        source_verified_at=datetime(2026, 12, 1, tzinfo=timezone.utc))
    asyncio.run(ingest(sessions, start))
    confirmed = start.model_copy(update={'status_is_inferred': False,
                                        'source_verified_at': start.source_verified_at + timedelta(days=1)})
    asyncio.run(ingest(sessions, confirmed))
    assert client.get('/api/renovation/buildings/1/history').json()['total'] == 2
    assert client.get('/api/renovation/events').json()['total'] == 0

    async def change_in_same_snapshot():
        async with sessions.begin() as session:
            checked_at = datetime(2026, 12, 5, tzinfo=timezone.utc)
            for days, status in ((2, RenovationStatus.in_progress), (3, RenovationStatus.completed)):
                await apply_observations(session, [confirmed.model_copy(update={
                    'status': status, 'source_verified_at': start.source_verified_at + timedelta(days=days),
                })], checked_at=checked_at)

    asyncio.run(change_in_same_snapshot())
    result = client.get('/api/renovation/events').json()
    assert [e['status'] for e in result['items']] == ['completed', 'in_progress']
    assert result['items'][0]['detected_at'] == result['items'][1]['detected_at']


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
async def test_feature_switch_pauses_worker_and_preserves_saved_data(renovation_db):
    engine, sessions = renovation_db
    config = SimpleNamespace(origin='http://localhost', renovation_geocoder_url='')
    source = Source()
    await synchronize(engine, config, sources=[source])
    async with sessions.begin() as session:
        await session.execute(text("UPDATE web_feature_settings SET enabled=false WHERE key='renovation'"))
    assert await synchronize(engine, config, sources=[source], force=True) == {'enabled': False}
    assert source.calls == 1
    assert not await RenovationRepository(sessions).enabled()
    async with sessions.begin() as session:
        assert len((await session.scalars(select(Building))).all()) == 1
        assert len((await session.scalars(select(History))).all()) == 1
        await session.execute(text("UPDATE web_feature_settings SET enabled=true WHERE key='renovation'"))
    assert (await synchronize(engine, config, sources=[source], force=True))['test_source']['imported'] == 1
    assert source.calls == 2


@pytest.mark.asyncio
async def test_feature_disabled_during_download_skips_import_and_releases_lock(renovation_db):
    engine, sessions = renovation_db
    config = SimpleNamespace(origin='http://localhost', renovation_geocoder_url='')

    class DisablingSource(Source):
        async def collect(self, client):
            async with sessions.begin() as session:
                await session.execute(text("UPDATE web_feature_settings SET enabled=false WHERE key='renovation'"))
            return await super().collect(client)

    assert await synchronize(engine, config, sources=[DisablingSource()]) == {'enabled': False}
    async with sessions.begin() as session:
        assert (await session.scalars(select(Building))).all() == []
        assert (await session.get(SyncState, 'test_source')).next_attempt_at is None
        await session.execute(text("UPDATE web_feature_settings SET enabled=true WHERE key='renovation'"))
    assert (await synchronize(engine, config, sources=[Source()]))['test_source']['imported'] == 1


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


def mosmap_snapshot(*colors):
    # Deliberately identical short addresses: MosMap IDs must keep houses apart.
    return {'all-points': len(colors), 'points': [
        {'id': index + 1, 'name': 'Тестовая улица,1', 'icon': 'shield-home',
         'color': color, 'crd': [55.75 + index * .001, 37.62]}
        for index, color in enumerate(colors)
    ]}


def test_mosmap_parser_estimates_and_excludes_new_buildings():
    from infrastructure.renovation.mosmap import parse_mosmap
    data = mosmap_snapshot('33ff00', '007700', 'E1A408FB', 'A22826FF', '2400ff', '33ff00')
    data['points'][-1]['icon'] = 'shield-key'
    records, skipped = parse_mosmap(data)
    assert skipped == 1
    assert [r.status for r in records] == ['completed', 'completed', 'in_progress', 'planned', 'unknown']
    assert all(r.status_is_inferred and not r.demolished and r.completed_at is None for r in records)


@pytest.mark.parametrize('damage', ['empty', 'count', 'duplicate', 'coordinates', 'color'])
def test_mosmap_invalid_snapshot_is_rejected(damage):
    from infrastructure.renovation.mosmap import parse_mosmap
    data = mosmap_snapshot('33ff00', 'A22826FF')
    if damage == 'empty':
        data = {'all-points': 0, 'points': []}
    elif damage == 'count':
        data['all-points'] = 3
    elif damage == 'duplicate':
        data['points'][1]['id'] = 1
    elif damage == 'coordinates':
        data['points'][0]['crd'] = [0, 0]
    else:
        data['points'][0]['color'] = 'invalid'
    with pytest.raises(ValueError):
        parse_mosmap(data)


@pytest.mark.asyncio
async def test_mosmap_worker_upserts_statuses_and_preserves_snapshot(renovation_db):
    from infrastructure.renovation.mosmap import parse_mosmap
    from infrastructure.renovation.models import RenovationSyncSettings, SyncState
    engine, sessions = renovation_db
    config = SimpleNamespace(origin='http://localhost', renovation_geocoder_url='')
    snapshot = mosmap_snapshot('33ff00', 'A22826FF')
    checked_at = datetime.now(timezone.utc) - timedelta(days=2)

    class MapSource:
        name = 'mosmap'
        async def collect(self, client):
            return parse_mosmap(snapshot, checked_at=checked_at)

    source = MapSource()
    assert (await synchronize(engine, config, sources=[source]))['mosmap']['imported'] == 2
    assert await synchronize(engine, config, sources=[source]) == {}
    async with sessions.begin() as session:
        settings = await session.get(RenovationSyncSettings, 1)
        if settings is None:
            session.add(RenovationSyncSettings(id=1, interval_minutes=60))
        else:
            settings.interval_minutes = 60
        state = await session.get(SyncState, 'mosmap')
        state.last_attempt_at = datetime.now(timezone.utc) - timedelta(hours=2)
    assert (await synchronize(engine, config, sources=[source]))['mosmap']['imported'] == 2
    assert (await synchronize(engine, config, sources=[source], force=True))['mosmap']['imported'] == 2
    # Colour estimates may move backwards or become unknown; record actual changes.
    snapshot = mosmap_snapshot('E1A408FB', '2400ff')
    snapshot['points'][0]['name'] = 'Уточнённая тестовая улица,1'
    checked_at += timedelta(days=1)
    await synchronize(engine, config, sources=[source], force=True)
    repo = RenovationRepository(sessions)
    result = await repo.buildings({}, 100, 0)
    assert result['total'] == 2
    assert [b['status'] for b in result['items']] == ['in_progress', 'unknown']
    assert result['items'][0]['address'] == 'Уточнённая тестовая улица, дом 1'
    assert all(b['status_is_inferred'] for b in result['items'])
    assert (await repo.history(1, 100, 0))['total'] == 2
    assert (await repo.statistics({}))['statuses']['unknown'] == 1
    # Broken/empty fetches cannot delete or partially replace stored houses.
    snapshot = {'all-points': 0, 'points': []}
    assert 'error' in (await synchronize(engine, config, sources=[source], force=True))['mosmap']
    assert (await repo.buildings({}, 100, 0))['items'] == result['items']


@pytest.mark.asyncio
async def test_confirmed_facts_replace_estimates_and_cannot_be_overwritten(renovation_db):
    _, sessions = renovation_db
    confirmed = observation(source_verified_at=datetime.now(timezone.utc) - timedelta(days=2))
    estimate = confirmed.model_copy(update={
        'status_is_inferred': True, 'status': RenovationStatus.completed,
        'demolished': False, 'district': 'Не указан', 'area': 'Не указан',
        'source_verified_at': confirmed.source_verified_at + timedelta(days=1),
    })
    await ingest(sessions, estimate)
    await ingest(sessions, confirmed)
    await ingest(sessions, estimate)
    async with sessions() as session:
        building = await session.scalar(select(Building))
        assert building.demolished and not building.status_is_inferred
        assert building.district == confirmed.district
        assert len((await session.scalars(select(History))).all()) == 2


@pytest.mark.asyncio
async def test_disabled_sources_are_removed_from_sync_statistics(renovation_db):
    engine, sessions = renovation_db
    async with sessions.begin() as session:
        session.add(SyncState(source='renradar', error='ReadError'))
    await synchronize(
        engine,
        SimpleNamespace(origin='http://localhost', renovation_geocoder_url=''),
        sources=[Source()],
    )
    async with sessions() as session:
        assert await session.get(SyncState, 'renradar') is None


def test_mosmap_and_renradar_can_be_enabled_together():
    from infrastructure.renovation.worker import configured_sources
    config = Settings(renovation_mosmap_enabled=True, renovation_renradar_enabled=True, renovation_feed_url='')
    assert [source.name for source in configured_sources(config)] == ['mosmap', 'renradar']


@pytest.mark.asyncio
async def test_one_failed_source_does_not_block_the_other(renovation_db):
    engine, sessions = renovation_db
    config = SimpleNamespace(origin='http://localhost', renovation_geocoder_url='')
    failed, successful = Source(fail=True), Source()
    failed.name = 'failed_source'
    successful.name = 'successful_source'
    result = await synchronize(engine, config, sources=[failed, successful])
    assert 'error' in result['failed_source']
    assert result['successful_source']['imported'] == 1
    async with sessions() as session:
        assert (await session.get(SyncState, 'failed_source')).last_success_at is None
        assert (await session.get(SyncState, 'successful_source')).last_success_at is not None
        assert len((await session.scalars(select(Building))).all()) == 1
