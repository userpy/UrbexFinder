"""Small Celery entry points around the asynchronous application handlers."""

import asyncio

from celery.signals import worker_process_init
from loguru import logger

from application.workers.catalog_index_sync import sync_catalog_index
from application.workers.catalog_lock import catalog_lock
from application.workers.handlers.handle_photo_s3_delete import handle_photo_s3_delete
from application.workers.handlers.handle_places_bootstrap import handle_places_bootstrap
from application.workers.photo_event_outbox import relay_photo_events
from infrastructure.core.logger_config import setup_logger
from infrastructure.core.settings import get_app_settings
from infrastructure.messaging.celery_app import (
    BOOTSTRAP_TASK, CATALOG_SYNC_TASK, PHOTO_DELETE_TASK, PHOTO_OUTBOX_TASK,
    TEST_TASK, app,
)
from infrastructure.messaging.task import ReliableTask


@worker_process_init.connect
def configure_worker_logging(**kwargs):
    setup_logger()


async def _bootstrap(message):
    settings = get_app_settings()
    async with catalog_lock(settings):
        await handle_places_bootstrap(message, settings=settings)


async def _sync_catalog():
    settings = get_app_settings()
    async with catalog_lock(settings):
        await sync_catalog_index(settings)


@app.task(name=BOOTSTRAP_TASK, base=ReliableTask)
def bootstrap_places(message: dict):
    asyncio.run(_bootstrap(message))


@app.task(name=PHOTO_DELETE_TASK, base=ReliableTask)
def delete_photo(message: dict):
    asyncio.run(handle_photo_s3_delete(message, settings=get_app_settings()))


@app.task(name=CATALOG_SYNC_TASK, base=ReliableTask)
def refresh_catalog():
    asyncio.run(_sync_catalog())


@app.task(name=PHOTO_OUTBOX_TASK, base=ReliableTask)
def publish_photo_outbox():
    asyncio.run(relay_photo_events(get_app_settings()))


@app.task(name=TEST_TASK, base=ReliableTask)
def test_command(message: dict):
    logger.info("Hello world: task='{}', message={}", TEST_TASK, message)
