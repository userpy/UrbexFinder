"""Small Celery entry points around the asynchronous application handlers."""

import asyncio

from celery.signals import worker_process_init
from loguru import logger

from bootstrap import workers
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


@app.task(name=BOOTSTRAP_TASK, base=ReliableTask)
def bootstrap_places(message: dict):
    asyncio.run(workers.bootstrap_places(message, settings=get_app_settings()))


@app.task(name=PHOTO_DELETE_TASK, base=ReliableTask)
def delete_photo(message: dict):
    asyncio.run(workers.delete_photo(message, settings=get_app_settings()))


@app.task(name=CATALOG_SYNC_TASK, base=ReliableTask)
def refresh_catalog():
    asyncio.run(workers.refresh_catalog(settings=get_app_settings()))


@app.task(name=PHOTO_OUTBOX_TASK, base=ReliableTask)
def publish_photo_outbox():
    asyncio.run(workers.publish_photo_outbox(settings=get_app_settings()))


@app.task(name=TEST_TASK, base=ReliableTask)
def test_command(message: dict):
    logger.info("Hello world: task='{}', message={}", TEST_TASK, message)
