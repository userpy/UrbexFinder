from types import SimpleNamespace
from unittest.mock import AsyncMock

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from kombu.utils.url import parse_url

from bootstrap.config import Settings
from presentation import http
from infrastructure.renovation.celery_app import (
    RENOVATION_SYNC_TASK,
    RENOVATION_TASK_QUEUE,
    create_celery_app,
)


def test_renovation_celery_app_uses_shared_broker_and_dedicated_queue():
    settings = Settings(
        _env_file=None,
        RABBITMQ_USER='test/@',
        RABBITMQ_PASSWORD='secret:/@%',
        RABBITMQ_HOST='rabbitmq',
        RABBITMQ_PORT=5672,
        RABBITMQ_VHOST='urbex/test',
    )
    app = create_celery_app(settings)
    broker = parse_url(app.conf.broker_url)
    route = app.amqp.router.route({}, RENOVATION_SYNC_TASK)

    assert broker['userid'] == 'test/@'
    assert broker['password'] == 'secret:/@%'
    assert broker['virtual_host'] == 'urbex/test'
    assert route['queue'].name == RENOVATION_TASK_QUEUE
    assert route['queue'].exchange.name == 'urbexfinder'
    assert route['queue'].routing_key == RENOVATION_TASK_QUEUE
    assert app.conf.task_acks_late is True
    assert app.conf.task_reject_on_worker_lost is True
    app.close()


def test_renovation_sync_task_respects_sync_switch(monkeypatch):
    import infrastructure.renovation.celery_tasks as tasks

    async def unexpected_sync(*_args, **_kwargs):
        raise AssertionError('unexpected sync')

    monkeypatch.setattr(
        tasks,
        'Settings',
        lambda: SimpleNamespace(renovation_sync_enabled=False),
    )
    monkeypatch.setattr(tasks, '_synchronize', unexpected_sync)

    result = tasks.synchronize_renovation.apply().get()

    assert result == {'enabled': False}


def test_saving_interval_publishes_check_after_request_commit(monkeypatch):
    events = []
    result = {'interval_minutes': 6, 'last_started_at': None}
    service = SimpleNamespace(
        moderation=SimpleNamespace(
            set_renovation_sync_interval=AsyncMock(return_value=result)
        )
    )
    actor = SimpleNamespace(id=1)

    async def request_context(_request: Request):
        yield service, None, actor, None, None
        events.append('commit')

    def send_task(task_name, **options):
        events.append(('publish', task_name, options))

    monkeypatch.setattr(http.renovation_celery_app, 'send_task', send_task)
    app = FastAPI()
    app.include_router(http.router)
    app.dependency_overrides[http.context] = request_context

    with TestClient(app) as client:
        response = client.put(
            '/api/admin/renovation-sync', json={'interval_minutes': 6}
        )

    assert response.status_code == 200, response.text
    assert response.json() == result
    assert events == [
        'commit',
        ('publish', RENOVATION_SYNC_TASK, {'mandatory': True}),
    ]
