import asyncio
import logging
from contextlib import asynccontextmanager, suppress
from infrastructure.search.elasticsearch import ElasticSearch
from infrastructure.integrations.geocoding import reverse_address, check_description_region
from infrastructure.osint.service import get_or_build_osint_report, load_osint_report
from infrastructure.osint.report_runtime import report_events
from infrastructure.osint.reports.verification import _refilter_report
from infrastructure.osint.photos.source_gallery import source_photos
from infrastructure.storage.source_gallery_cache import SourceGalleryCache
from infrastructure.osint.providers.wikimapia import gallery_source_links
from infrastructure.storage.external_images import ExternalImages
from infrastructure.osint.providers.urban3p_media import fetch_image
from infrastructure.integrations.telegram import send_route, prepare_route_share
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import async_sessionmaker
from infrastructure.db.engine import create_request_engine
from sqlalchemy.exc import IntegrityError
from domain.rules import DomainError
from infrastructure.storage.s3 import S3Storage
from presentation.http import router
from presentation.renovation import router as renovation_router
from infrastructure.renovation.repository import RenovationRepository
from infrastructure.renovation.worker import run_worker, configured_sources
from .config import Settings
from .dependencies import request_context
from infrastructure.storage.s3 import sanitize_photo, MAX_PHOTO_BYTES
from sqlalchemy import text


def create_app(config=None, storage=None):
    config = config or Settings()
    config.validate_runtime()
    @asynccontextmanager
    async def lifespan(app):
        task = None
        renovation_task = None
        async def synchronize():
            while True:
                try:
                    await asyncio.to_thread(app.state.search.sync)
                except Exception:
                    logging.getLogger(__name__).warning('Search synchronization failed; queued changes will be retried')
                await asyncio.sleep(2)
        if config.elasticsearch_url and config.environment != 'test':
            # Initial indexing also has a CLI command; requests can still browse
            # PostgreSQL while ES is unavailable. Text search reports HTTP 503.
            task = asyncio.create_task(synchronize())
        if config.renovation_sync_enabled and config.environment != "test" and configured_sources(config):
            renovation_task = asyncio.create_task(run_worker(app.state.async_engine, config))
        try:
            yield
        finally:
            if renovation_task:
                renovation_task.cancel()
                with suppress(asyncio.CancelledError):
                    await renovation_task
            if task:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
            await asyncio.to_thread(app.state.source_gallery_cache.close)
            await asyncio.to_thread(app.state.external_images.close)
            await app.state.async_engine.dispose()
            await asyncio.to_thread(app.state.engine.dispose)

    app = FastAPI(title='UrbexFinder API', version='0.1.0', lifespan=lifespan)
    app.state.config = config
    app.state.send_route = lambda chat_id, route: send_route(config.telegram_bot_token, chat_id, route)
    app.state.prepare_route_share = lambda user_id, route, url: prepare_route_share(config.telegram_bot_token, user_id, route, url)
    app.state.reverse_address = lambda latitude, longitude: reverse_address(config.geocoder_url, config.origin, latitude, longitude)
    app.state.engine = create_engine(config.database_url, pool_pre_ping=True)
    app.state.async_engine = create_request_engine(config.database_url)
    app.state.sessions = async_sessionmaker(app.state.async_engine, expire_on_commit=False)
    app.state.renovation = RenovationRepository(app.state.sessions)
    app.state.urban3p_image = fetch_image
    def raw_report_events(place, refresh=False):
        def operation(runtime):
            raw_report = get_or_build_osint_report(
                app.state.engine, config.searxng_url, config.origin, place,
                vk_token=config.vk_access_token, semantic_url=config.semantic_url,
                refresh=refresh, runtime=runtime,
            )
            runtime.publish(raw_report, 'photos')
            location = runtime.run('region', check_description_region,
                                   place, app.state.reverse_address, default=None, max_seconds=2)
            if location is not None:
                raw_report.setdefault('verification', {})['location'] = location
            return raw_report
        return report_events(operation)

    def raw_report(place):
        for event in raw_report_events(place):
            if event['type'] == 'error':
                raise DomainError(event['detail'], event['status'])
            if event['type'] == 'complete':
                return event['report']

    def osint_report_events(place, refresh=False):
        for event in raw_report_events(place, refresh):
            if 'report' in event:
                event = dict(event, report=cache_report(event['report'], place))
            yield event

    def osint_report(place, refresh=False):
        for event in osint_report_events(place, refresh):
            if event['type'] == 'error':
                raise DomainError(event['detail'], event['status'])
            if event['type'] == 'complete':
                return event['report']

    app.state.osint_report = osint_report
    app.state.osint_report_events = osint_report_events
    def saved_timeline(place):
        stored = load_osint_report(app.state.engine, place['id'])
        report = _refilter_report(stored, place) if stored is not None else {}
        events = report.get('timeline', [])
        return {'items': events, 'total': len(events), 'has_report': stored is not None,
                'observations': report.get('history_observations', []),
                'partial': bool((stored or {}).get('partial'))}

    app.state.place_timeline = saved_timeline
    app.state.search = ElasticSearch(config, app.state.engine)
    app.state.storage = storage or S3Storage(config)
    app.state.external_images = ExternalImages(app.state.storage)
    app.state.source_gallery_cache = SourceGalleryCache(
        app.state.storage,
        lambda place, report: source_photos(
            place, report, vk_token=config.vk_access_token,
            search_url=config.searxng_url, origin=config.origin,
            report_loader=raw_report,
        ),
        scope=('shared-report-v1', config.searxng_url, config.origin, bool(config.vk_access_token)),
    )
    app.state.source_photos = lambda place: app.state.external_images.photos(gallery_source_links(
        app.state.source_gallery_cache.photos(place, load_osint_report(app.state.engine, place['id'])), place,
    ))

    def source_photo_result(place):
        snapshot = app.state.source_gallery_cache.snapshot(
            place, load_osint_report(app.state.engine, place['id']))
        photos = app.state.external_images.photos(gallery_source_links(snapshot['photos'], place))
        return {'items': photos, 'total': len(photos), 'refreshing': snapshot['refreshing']}

    app.state.source_photo_result = source_photo_result

    def cache_report(report, place):
        photos = app.state.external_images.photos(gallery_source_links(report.get('photos', []), place))
        return dict(report, photos=photos, photos_total=len(photos))

    app.state.request_context = request_context
    app.state.sanitize_photo = sanitize_photo
    app.state.max_photo_bytes = MAX_PHOTO_BYTES

    async def check_database():
        async with app.state.async_engine.connect() as connection:
            await connection.execute(text('SELECT 1 FROM web_alembic_version'))
    app.state.check_database = check_database

    @app.exception_handler(DomainError)
    async def domain_error(request, exc):
        return JSONResponse({'detail': exc.message}, status_code=exc.status)

    @app.exception_handler(IntegrityError)
    async def conflict(request, exc):
        return JSONResponse({'detail': 'Запись уже существует или связана с другими данными'}, status_code=409)

    app.include_router(router)
    app.include_router(renovation_router)
    return app


app = create_app()
