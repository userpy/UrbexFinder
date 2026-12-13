"""Exercise the Celery protocol, actual retries and RabbitMQ dead-lettering."""

import json
import os
import threading
import time

import pytest
from amqp.exceptions import ChannelError
from celery.contrib.testing.worker import start_worker
from kombu import Exchange, Queue
from kombu.utils.url import parse_url

import infrastructure.messaging.celery_topology as topology
import infrastructure.messaging.migrate_legacy as migration
import infrastructure.messaging.producer as producer
import infrastructure.messaging.task as task_module
from infrastructure.core.settings import MessagingSettings
from infrastructure.messaging.celery_app import (
    CATALOG_SYNC_TASK, PHOTO_DELETE_TASK, TASK_QUEUE, TEST_TASK, create_celery_app, dead_letter_queue,
)
from infrastructure.messaging.task import ReliableTask

pytestmark = pytest.mark.broker


@pytest.fixture
def broker_app(monkeypatch):
    url = os.environ.get('URBEX_TEST_AMQP_URL')
    if not url:
        pytest.skip('URBEX_TEST_AMQP_URL is required for isolated RabbitMQ tests')
    parsed = parse_url(url)
    assert parsed['virtual_host'] == 'urbex-celery-test', 'Refusing to use a non-test vhost'
    settings = MessagingSettings(
        _env_file=None, rabbitmq_user=parsed['userid'], rabbitmq_password=parsed['password'],
        rabbitmq_host=parsed['hostname'], rabbitmq_port=parsed['port'],
        rabbitmq_vhost=parsed['virtual_host'], rabbitmq_retry_delay_ms=100,
        rabbitmq_max_retry_attempts=2,
    )
    app = create_celery_app(settings)
    app.conf.update(include=[], task_always_eager=False, worker_send_task_events=False)
    monkeypatch.setattr(topology, 'app', app)
    monkeypatch.setattr(topology, 'get_messaging_settings', lambda: settings)
    monkeypatch.setattr(task_module, 'get_messaging_settings', lambda: settings)
    monkeypatch.setattr(producer, 'app', app)
    topology.declare_topology()
    with app.connection() as connection:
        for queue in (*app.conf.task_queues, dead_letter_queue()):
            queue(connection.default_channel).purge()
    yield app
    with app.connection() as connection:
        for queue in (*app.conf.task_queues, dead_letter_queue()):
            queue(connection.default_channel).delete()
    app.close()


def wait_for_message(queue, timeout=15):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        message = queue.get(no_ack=False)
        if message is not None:
            return message
        time.sleep(0.05)
    pytest.fail('Timed out waiting for RabbitMQ message')


def test_real_retry_then_success_and_exhaustion_to_dlq(broker_app):
    attempts = {}
    deliveries = []
    finished = threading.Event()

    @broker_app.task(name='test.delivery', base=ReliableTask, bind=True, shared=False)
    def delivery(self, key):
        attempts.setdefault(key, []).append(self.request.retries)
        deliveries.append(dict(self.request.delivery_info))
        if key == 'fail' or self.request.retries == 0:
            raise ConnectionError('transient test failure')
        finished.set()

    with start_worker(broker_app, pool='solo', concurrency=1, perform_ping_check=False,
                      queues=[TASK_QUEUE], shutdown_timeout=15):
        delivery.apply_async(args=['recover'], queue=TASK_QUEUE)
        assert finished.wait(15)
        assert attempts['recover'] == [0, 1]
        failed = delivery.apply_async(args=['fail'], queue=TASK_QUEUE)
        with broker_app.connection() as connection:
            message = wait_for_message(dead_letter_queue()(connection.default_channel))
            assert message.headers['id'] == failed.id
            assert message.headers['retries'] == 2
            assert message.headers['x-death'][0]['reason'] == 'rejected'
            assert message.headers['x-death'][0]['queue'] == TASK_QUEUE
            message.ack()
        assert attempts['fail'] == [0, 1, 2]
        assert len(deliveries) == 5
        assert all(info['exchange'] == 'urbexfinder' for info in deliveries)
        assert all(info['routing_key'] == 'urbexfinder.tasks' for info in deliveries)


def test_unknown_task_is_dead_lettered(broker_app):
    with start_worker(broker_app, pool='solo', concurrency=1, perform_ping_check=False,
                      queues=[TASK_QUEUE], shutdown_timeout=15):
        unknown = broker_app.send_task('test.unknown-task', queue=TASK_QUEUE)
        with broker_app.connection() as connection:
            message = wait_for_message(dead_letter_queue()(connection.default_channel))
            assert message.headers['id'] == unknown.id
            message.ack()


def test_legacy_command_becomes_celery_message(broker_app, monkeypatch):
    monkeypatch.setattr(migration, 'app', broker_app)
    monkeypatch.setattr(migration, 'LEGACY_QUEUES', ('test.absent', 'test.legacy'))
    with broker_app.connection() as connection:
        channel = connection.default_channel
        exchange = Exchange('test.legacy', type='topic', durable=True)
        legacy = Queue('test.legacy', exchange=exchange, routing_key='#', durable=True)(channel)
        legacy.declare()
        legacy.purge()
        try:
            connection.Producer().publish(
                {'message': 'migration'}, exchange=exchange, routing_key=TEST_TASK,
                serializer='json', headers={'x-retry-count': 1}, message_id='legacy-test',
                delivery_mode=2,
            )
            migration.main()
            migrated = wait_for_message(broker_app.amqp.queues[TASK_QUEUE](channel))
            assert migrated.headers['task'] == TEST_TASK
            assert migrated.headers['id'] == 'legacy-test'
            assert migrated.headers['retries'] == 1
            assert migrated.delivery_info['exchange'] == 'urbexfinder'
            assert json.loads(migrated.body)[0] == [{'message': 'migration', 'message_id': 'legacy-test'}]
            migrated.ack()
            assert legacy.get() is None
        finally:
            legacy.delete()
            exchange(channel).delete()


def test_unroutable_publication_raises_instead_of_losing_outbox_event(broker_app, monkeypatch):
    with broker_app.connection() as connection:
        exchange = Exchange('test.unroutable', type='direct', durable=True)(connection.default_channel)
        exchange.declare()
        original_route = broker_app.amqp.router.route
        def route(*args, **kwargs):
            options = original_route(*args, **kwargs)
            options.update(exchange=exchange.name, routing_key='no-bound-queue')
            return options
        monkeypatch.setattr(broker_app.amqp.router, 'route', route)
        try:
            with pytest.raises(ChannelError):
                producer.publish_command_sync(task_name=TEST_TASK, message={})
        finally:
            exchange.delete()


@pytest.mark.parametrize('old_queue,routing_key,task,args', [
    ('bot.celery.places', 'places', CATALOG_SYNC_TASK, []),
    ('bot.celery.photos', 'photos', PHOTO_DELETE_TASK, [{'object_key': 'photos/test.jpg'}]),
])
def test_existing_celery_tasks_move_to_shared_queue(
    broker_app, monkeypatch, old_queue, routing_key, task, args,
):
    monkeypatch.setattr(migration, 'app', broker_app)
    # Use the actual migration queue list, including missing legacy queues.
    with broker_app.connection() as connection:
        channel = connection.default_channel
        exchange = Exchange('bot.celery', type='direct', durable=True)
        legacy = Queue(old_queue, exchange=exchange, routing_key=routing_key, durable=True)(channel)
        legacy.declare()
        legacy.purge()
        headers = {
            'task': task, 'id': 'existing-celery-task', 'retries': 2,
            'eta': '2030-01-01T10:00:00+00:00', 'expires': '2030-01-01T12:00:00+00:00',
            'root_id': 'root-task', 'origin': 'old-worker',
        }
        body = [args, {}, {'callbacks': None, 'errbacks': None, 'chain': None, 'chord': None}]
        try:
            connection.Producer().publish(
                body, exchange=exchange, routing_key=routing_key, serializer='json',
                headers=headers, correlation_id='existing-celery-task', priority=3,
                delivery_mode=2,
            )
            migration.main()
            migrated = wait_for_message(broker_app.amqp.queues[TASK_QUEUE](channel))
            assert migrated.headers == headers
            assert json.loads(migrated.body) == body
            assert migrated.properties['correlation_id'] == 'existing-celery-task'
            assert migrated.properties['priority'] == 3
            assert migrated.properties['delivery_mode'] == 2
            assert migrated.delivery_info['exchange'] == 'urbexfinder'
            assert migrated.delivery_info['routing_key'] == 'urbexfinder.tasks'
            migrated.ack()
            assert legacy.get() is None
        finally:
            legacy.delete()
            exchange(channel).delete()
