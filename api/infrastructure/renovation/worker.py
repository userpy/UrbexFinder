import asyncio
import logging
from datetime import datetime, timedelta, timezone
import httpx
from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker
from .models import RenovationSyncSettings, SyncState, Building
from .sources import RenRadar, JsonFeed, USER_AGENT
from .mosmap import MosMap
from .records import Observation
from .geocoding import geocode
from .ingest import apply_observations
from domain.renovation import normalize_address
from infrastructure.features import read_features

log = logging.getLogger(__name__)
LOCK_ID = 734836217


def configured_sources(config):
    sources = []
    if config.renovation_mosmap_enabled:
        sources.append(MosMap())
    if config.renovation_renradar_enabled:
        sources.append(RenRadar())
    if config.renovation_feed_url:
        sources.append(JsonFeed(config.renovation_feed_url))
    return sources


async def synchronize(engine, config, *, force=False, sources=None):
    sources = configured_sources(config) if sources is None else sources
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with sessions() as session:
        settings = await session.get(RenovationSyncSettings, 1)
        interval = timedelta(minutes=settings.interval_minutes if settings else 1440)
    active_names = {source.name for source in sources}
    async with sessions.begin() as session:
        if active_names:
            await session.execute(delete(SyncState).where(SyncState.source.not_in(active_names)))
        else:
            await session.execute(delete(SyncState))
    if not sources:
        return {'configured': False}
    results = {}
    # One lock across providers and API replicas. The dedicated connection has
    # no open transaction during network I/O; imports themselves are atomic.
    async with engine.connect() as lock:
        acquired = await lock.scalar(text('SELECT pg_try_advisory_lock(:id)'), {'id': LOCK_ID})
        await lock.commit()
        if not acquired:
            return {'busy': True}
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(30, connect=15), follow_redirects=False,
                                         transport=httpx.AsyncHTTPTransport(retries=2),
                                         headers={'User-Agent': USER_AGENT + ' (' + config.origin + ')'}) as client:
                for source in sources:
                    now = datetime.now(timezone.utc)
                    async with sessions.begin() as session:
                        if not (await read_features(session))['renovation']:
                            results['enabled'] = False
                            break
                        state = await session.get(SyncState, source.name)
                        if state and not force:
                            next_attempt = (
                                state.last_attempt_at + interval
                                if state.last_attempt_at
                                else state.next_attempt_at
                            )
                            if next_attempt and next_attempt > now:
                                state.next_attempt_at = next_attempt
                                continue
                        if state is None:
                            state = SyncState(source=source.name)
                            session.add(state)
                        state.last_attempt_at = now
                        state.next_attempt_at = now + interval
                    try:
                        log.info('Renovation %s: synchronization started', source.name)
                        records, skipped = await source.collect(client)
                        # Reuse known exact-address coordinates before optional geocoding.
                        async with sessions() as session:
                            known = {b.normalized_address: b for b in (await session.scalars(select(Building))).all()}
                        resolved = []
                        for record in records:
                            if record.latitude is None:
                                existing = known.get(normalize_address(record.address))
                                if existing:
                                    record = record.model_copy(update={'latitude': existing.latitude, 'longitude': existing.longitude,
                                                                      'coordinates_source_url': existing.coordinates_source_url})
                                elif config.renovation_geocoder_url:
                                    await asyncio.sleep(1.1)
                                    record = await geocode(record, client, config.renovation_geocoder_url)
                                else:
                                    skipped += 1
                                    continue
                            resolved.append(Observation.model_validate(record.model_dump()))
                        if not resolved:
                            raise ValueError('No records with verified building coordinates')
                        async with sessions.begin() as session:
                            if not (await read_features(session))['renovation']:
                                # A download may already be in progress when an admin disables the feature.
                                state = await session.get(SyncState, source.name)
                                state.next_attempt_at = None
                                results['enabled'] = False
                                break
                            count = await apply_observations(session, resolved)
                            state = await session.get(SyncState, source.name)
                            state.last_success_at = datetime.now(timezone.utc)
                            state.error = None
                            state.imported, state.skipped = count, skipped
                        results[source.name] = {'imported': count, 'skipped': skipped}
                        log.info('Renovation %s: imported=%d skipped=%d', source.name, count, skipped)
                    except Exception as exc:
                        # Error messages can contain credentials from configured feed URLs.
                        error = f'{type(exc).__name__}: обновление не выполнено; сохранены предыдущие данные'
                        async with sessions.begin() as session:
                            state = await session.get(SyncState, source.name)
                            state.error = error
                        results[source.name] = {'error': error}
                        log.warning('Renovation source %s failed (%s)', source.name, type(exc).__name__)
        except BaseException:
            # Session-level locks must never return to the pool on cancellation.
            await asyncio.shield(lock.invalidate())
            raise
        else:
            await lock.execute(text('SELECT pg_advisory_unlock(:id)'), {'id': LOCK_ID})
            await lock.commit()
    return results
