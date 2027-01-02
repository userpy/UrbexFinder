"""Celery task entry point for scheduled renovation synchronization."""

import asyncio
import logging

from bootstrap.config import Settings
from celery.exceptions import Reject
from infrastructure.db.engine import create_request_engine
from infrastructure.renovation.worker import synchronize

from .celery_app import RENOVATION_SYNC_TASK, app

log = logging.getLogger(__name__)


async def _synchronize(config: Settings, *, force: bool) -> dict:
    engine = create_request_engine(config.database_url)
    try:
        return await synchronize(engine, config, force=force)
    finally:
        await engine.dispose()


@app.task(
    bind=True,
    name=RENOVATION_SYNC_TASK,
)
def synchronize_renovation(self):
    config = Settings()
    if not config.renovation_sync_enabled:
        return {'enabled': False}

    try:
        result = asyncio.run(_synchronize(config, force=self.request.retries > 0))
        if result.get('busy') or any(
            isinstance(value, dict) and 'error' in value for value in result.values()
        ):
            raise RuntimeError('One or more renovation sources failed')
        return result
    except Exception as exc:
        if self.request.retries >= config.rabbitmq_max_retry_attempts:
            log.exception('Renovation synchronization exhausted its retries')
            raise Reject('Renovation synchronization retries exhausted', requeue=False) from exc
        log.warning(
            'Retrying renovation synchronization (%d/%d)',
            self.request.retries + 1,
            config.rabbitmq_max_retry_attempts,
        )
        raise self.retry(
            exc=exc,
            countdown=config.rabbitmq_retry_delay_ms / 1000,
            max_retries=config.rabbitmq_max_retry_attempts,
            mandatory=True,
        )
