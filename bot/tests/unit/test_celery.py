import asyncio
import json
import threading
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from celery.exceptions import Reject, Retry
from kombu.utils.url import parse_url

import application.workers.catalog_index_sync as index_sync
import application.workers.photo_event_outbox as outbox
import infrastructure.db.catalog_lock as lock_module
import infrastructure.messaging.migrate_legacy as migration
import infrastructure.messaging.producer as producer
import infrastructure.messaging.task as task_module
import infrastructure.messaging.tasks as tasks
from infrastructure.core.settings import MessagingSettings
from infrastructure.messaging.celery_app import (
    BOOTSTRAP_TASK, CATALOG_SYNC_TASK, DEAD_LETTER_EXCHANGE,
    PHOTO_DELETE_TASK, PHOTO_OUTBOX_TASK, TASK_QUEUE, TASK_NAMES, TEST_TASK, create_celery_app,
)
from infrastructure.messaging.task import ReliableTask


@pytest.fixture
def celery_app():
    settings = MessagingSettings(
        _env_file=None, rabbitmq_user="test/@", rabbitmq_password="secret:/@%",
        rabbitmq_host="localhost", rabbitmq_port=5672, rabbitmq_vhost="urbex/test",
    )
    app = create_celery_app(settings)
    app.conf.task_always_eager = True
    yield app
    app.close()


def test_routes_schedules_and_delivery_guarantees(celery_app):
    config = celery_app.conf
    broker = parse_url(config.broker_url)
    assert broker['userid'] == 'test/@'
    assert broker['password'] == 'secret:/@%'
    assert broker['virtual_host'] == 'urbex/test'
    assert len(config.task_queues) == 1
    assert config.worker_concurrency == 2
    for task_name in TASK_NAMES:
        route = celery_app.amqp.router.route({}, task_name)
        assert route['queue'].name == 'urbexfinder.tasks'
        assert route['queue'].exchange.name == 'urbexfinder'
        assert route['queue'].routing_key == 'urbexfinder.tasks'
        assert route['exchange'] == 'urbexfinder'
        assert route['routing_key'] == 'urbexfinder.tasks'
        assert route['queue'].durable
        assert route['queue'].queue_arguments['x-dead-letter-exchange'] == DEAD_LETTER_EXCHANGE.name
    assert config.broker_transport_options['confirm_publish'] is True
    assert config.task_acks_late is True
    assert config.task_reject_on_worker_lost is True
    assert config.worker_prefetch_multiplier == 1
    assert config.task_create_missing_queues is False
    assert config.beat_schedule['publish-photo-outbox']['schedule'] == 5
    assert config.beat_schedule['refresh-catalog']['schedule'] == 5000


def test_retry_limit_is_initial_attempt_plus_three(celery_app, monkeypatch):
    monkeypatch.setattr(task_module, 'get_messaging_settings', lambda: SimpleNamespace(
        rabbitmq_max_retry_attempts=3, rabbitmq_retry_delay_ms=5000,
    ))
    attempts = []

    @celery_app.task(bind=True, base=ReliableTask, name='test.always-fails')
    def failing(self):
        attempts.append(self.request.retries)
        raise ConnectionError('unavailable')

    result = failing.apply()
    assert attempts == [0, 1, 2, 3]
    assert isinstance(result.result, Reject)
    assert result.result.requeue is False


def test_transient_failure_retries_then_succeeds(celery_app):
    attempts = []

    @celery_app.task(bind=True, base=ReliableTask, name='test.recovers')
    def recovering(self):
        attempts.append(self.request.retries)
        if self.request.retries < 2:
            raise ConnectionError('not ready')
        return 'done'

    assert recovering.apply().result == 'done'
    assert attempts == [0, 1, 2]


def test_validation_error_goes_directly_to_dlq(celery_app):
    attempts = []

    @celery_app.task(base=ReliableTask, name='test.invalid')
    def invalid():
        attempts.append(1)
        raise ValueError('bad payload')

    result = invalid.apply()
    assert isinstance(result.result, Reject)
    assert result.result.requeue is False
    assert attempts == [1]


def test_failed_retry_publication_requeues_original(celery_app, monkeypatch):
    @celery_app.task(base=ReliableTask, name='test.publish-fails')
    def failing():
        raise ConnectionError('temporary')

    signature = MagicMock()
    signature.apply_async.side_effect = ConnectionError('broker unavailable')
    monkeypatch.setattr(failing, 'signature_from_request', lambda *a, **k: signature)
    failing.push_request(called_directly=False, is_eager=False, retries=0)
    try:
        with pytest.raises(Reject) as error:
            failing()
        assert error.value.requeue is True
    finally:
        failing.pop_request()


def test_retry_preserves_request_and_uses_configured_delay(celery_app, monkeypatch):
    @celery_app.task(base=ReliableTask, name='test.retry-routing')
    def failing(payload):
        raise ConnectionError('temporary')

    signature = MagicMock()
    factory = MagicMock(return_value=signature)
    monkeypatch.setattr(failing, 'signature_from_request', factory)
    failing.push_request(called_directly=False, is_eager=False, retries=1,
                         delivery_info={'routing_key': TASK_QUEUE}, id='event-1')
    try:
        with pytest.raises(Retry):
            failing({'object_key': 'x'})
        request = factory.call_args.args[0]
        assert request.id == 'event-1'
        assert request.delivery_info['routing_key'] == TASK_QUEUE
        assert factory.call_args.kwargs['retries'] == 2
        assert factory.call_args.kwargs['countdown'] == 5
        assert factory.call_args.kwargs['mandatory'] is True
        signature.apply_async.assert_called_once()
    finally:
        failing.pop_request()


async def test_producer_sends_celery_payload_off_event_loop(monkeypatch):
    loop_thread = threading.get_ident()
    def send(*args, **kwargs):
        assert threading.get_ident() != loop_thread
        return 'result'
    sender = MagicMock(side_effect=send)
    monkeypatch.setattr(producer, 'app', SimpleNamespace(send_task=sender))
    payload = {'object_key': 'photo.jpg', 'message_id': 'event-1'}
    assert await producer.publish_command(task_name=PHOTO_DELETE_TASK, message=payload) == 'result'
    sender.assert_called_once_with(
        PHOTO_DELETE_TASK, args=[payload], task_id='event-1', retries=0, mandatory=True,
    )


@pytest.mark.parametrize('name,payload', [('unknown', {}), (TEST_TASK, []), (TEST_TASK, {'message_id': 1})])
def test_producer_rejects_bad_commands(name, payload, monkeypatch):
    sender = MagicMock()
    monkeypatch.setattr(producer, 'app', SimpleNamespace(send_task=sender))
    with pytest.raises(ValueError):
        producer.publish_command_sync(task_name=name, message=payload)
    sender.assert_not_called()


def test_celery_calls_async_handler_in_fresh_loop(monkeypatch):
    settings = object()
    loops = []
    async def delete(payload, *, settings):
        loops.append(asyncio.get_running_loop())
    handler = AsyncMock(side_effect=delete)
    monkeypatch.setattr(tasks, 'get_app_settings', lambda: settings)
    monkeypatch.setattr(tasks, 'handle_photo_s3_delete', handler)
    payload = {'object_key': 'x'}
    tasks.delete_photo.apply(args=[payload], throw=True)
    tasks.delete_photo.apply(args=[payload], throw=True)
    handler.assert_awaited_with(payload, settings=settings)
    assert len(loops) == 2 and loops[0] is not loops[1]
    assert all(loop.is_closed() for loop in loops)


def test_bootstrap_and_refresh_use_same_catalog_lock(monkeypatch):
    settings = object()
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
    monkeypatch.setattr(tasks, 'get_app_settings', lambda: settings)
    monkeypatch.setattr(tasks, 'catalog_lock', lock)
    monkeypatch.setattr(tasks, 'handle_places_bootstrap', bootstrap)
    monkeypatch.setattr(tasks, 'sync_catalog_index', refresh)
    tasks.bootstrap_places.apply(args=[{'seed_places': False}], throw=True)
    tasks.refresh_catalog.apply(throw=True)
    bootstrap.assert_awaited_once()
    refresh.assert_awaited_once()
    assert not locked


async def test_catalog_lock_released_on_failure(monkeypatch):
    connection = SimpleNamespace(execute=AsyncMock(), close=AsyncMock())
    monkeypatch.setattr(lock_module.asyncpg, 'connect', AsyncMock(return_value=connection))
    settings = SimpleNamespace(postgres_user='test', postgres_password='test',
                               postgres_db='test', postgres_host='localhost', postgres_port=5432)
    with pytest.raises(RuntimeError):
        async with lock_module.catalog_lock(settings):
            raise RuntimeError('failed')
    connection.execute.assert_awaited_once_with('SELECT pg_advisory_lock($1)', lock_module.CATALOG_LOCK_ID)
    connection.close.assert_awaited_once()


@pytest.mark.parametrize('module,operation', [(outbox, 'relay_photo_events'), (index_sync, 'sync_catalog_index')])
async def test_periodic_jobs_run_once_and_close_on_failure(module, operation, monkeypatch):
    db = SimpleNamespace(connect=AsyncMock(), close=AsyncMock(), async_session=object())
    failing = AsyncMock(side_effect=RuntimeError('unavailable'))
    indexer = SimpleNamespace(reindex=failing, close=AsyncMock())
    monkeypatch.setattr(module, 'AsyncDatabase', lambda **kwargs: db)
    if module is outbox:
        monkeypatch.setattr(module, 'publish_pending_photo_events', failing)
    else:
        monkeypatch.setattr(module, 'ElasticPlacesIndexer', lambda **kwargs: indexer)
    settings = SimpleNamespace(postgres_user='t', postgres_password='t', postgres_db='t',
                               postgres_host='localhost', postgres_port=5432,
                               elasticsearch_host='http://localhost:9200', elasticsearch_user='t',
                               elasticsearch_password='t', elasticsearch_index='t')
    with pytest.raises(RuntimeError, match='unavailable'):
        await getattr(module, operation)(settings)
    failing.assert_awaited_once()
    db.close.assert_awaited_once()
    if module is index_sync:
        indexer.close.assert_awaited_once()


def test_legacy_migration_confirms_before_ack(monkeypatch):
    message = MagicMock(body=json.dumps({'seed_places': True}),
                        headers={'x-retry-count': 2}, properties={'message_id': 'legacy-1'},
                        delivery_info={'routing_key': BOOTSTRAP_TASK})
    def publish(**kwargs):
        message.ack.assert_not_called()
        assert kwargs == {'task_name': BOOTSTRAP_TASK,
                          'message': {'seed_places': True, 'message_id': 'legacy-1'}, 'retries': 2}
    publisher = MagicMock(side_effect=publish)
    monkeypatch.setattr(migration, 'publish_command_sync', publisher)
    migration.migrate_message(message)
    publisher.assert_called_once()
    message.ack.assert_called_once()


def test_legacy_migration_keeps_original_on_failure(monkeypatch):
    message = MagicMock(body='{}', headers={}, properties={}, delivery_info={'routing_key': TEST_TASK})
    monkeypatch.setattr(migration, 'publish_command_sync', MagicMock(side_effect=ConnectionError('down')))
    with pytest.raises(ConnectionError):
        migration.migrate_message(message)
    message.ack.assert_not_called()
    message.reject.assert_called_once_with(requeue=True)


def test_celery_migration_keeps_original_if_republishing_fails(monkeypatch, celery_app):
    message = MagicMock(
        body=b'[[], {}, {}]', headers={'task': CATALOG_SYNC_TASK},
        properties={'correlation_id': 'task-1'},
        content_type='application/json', content_encoding='utf-8',
    )
    producer_context = MagicMock()
    sender = producer_context.__enter__.return_value
    sender.publish.side_effect = ConnectionError('broker unavailable')
    monkeypatch.setattr(migration, 'app', celery_app)
    monkeypatch.setattr(celery_app, 'producer_or_acquire', lambda: producer_context)
    with pytest.raises(ConnectionError):
        migration.migrate_message(message)
    message.ack.assert_not_called()
    message.reject.assert_called_once_with(requeue=True)


def test_celery_migration_does_not_discard_unknown_tasks(monkeypatch):
    message = MagicMock(headers={'task': 'unsupported.task'})
    with pytest.raises(ValueError, match='Unsupported Celery task'):
        migration.migrate_message(message)
    message.ack.assert_not_called()
    message.reject.assert_called_once_with(requeue=True)
