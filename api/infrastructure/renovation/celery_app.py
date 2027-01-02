"""Celery app for renovation synchronization tasks."""

from urllib.parse import quote

from celery import Celery
from kombu import Exchange, Queue

from bootstrap.config import Settings

RENOVATION_SYNC_TASK = 'renovation.sync'
RENOVATION_TASK_QUEUE = 'urbexfinder.renovation'
TASK_EXCHANGE = Exchange('urbexfinder', type='direct', durable=True)
DEAD_LETTER_EXCHANGE = 'bot.commands.dead.exchange'


def create_celery_app(settings: Settings) -> Celery:
    host = settings.rabbitmq_host
    if ':' in host and not host.startswith('['):
        host = f'[{host}]'
    broker = (
        f'amqp://{quote(settings.rabbitmq_user, safe="")}:'
        f'{quote(settings.rabbitmq_password, safe="")}@{host}:'
        f'{settings.rabbitmq_port}/{quote(settings.rabbitmq_vhost, safe="")}'
    )
    queue = Queue(
        RENOVATION_TASK_QUEUE,
        exchange=TASK_EXCHANGE,
        routing_key=RENOVATION_TASK_QUEUE,
        durable=True,
        queue_arguments={'x-dead-letter-exchange': DEAD_LETTER_EXCHANGE},
    )
    app = Celery(
        'urbexfinder-renovation',
        broker=broker,
        include=['infrastructure.renovation.celery_tasks'],
    )
    app.conf.update(
        task_queues=(queue,),
        task_default_queue=RENOVATION_TASK_QUEUE,
        task_default_exchange=TASK_EXCHANGE.name,
        task_default_exchange_type='direct',
        task_default_routing_key=RENOVATION_TASK_QUEUE,
        task_create_missing_queues=False,
        task_routes={
            RENOVATION_SYNC_TASK: {
                'queue': RENOVATION_TASK_QUEUE,
                'exchange': TASK_EXCHANGE.name,
                'routing_key': RENOVATION_TASK_QUEUE,
            },
        },
        task_serializer='json',
        accept_content=['json'],
        task_default_delivery_mode='persistent',
        task_ignore_result=True,
        task_acks_late=True,
        task_reject_on_worker_lost=True,
        worker_prefetch_multiplier=1,
        worker_redirect_stdouts=False,
        broker_transport_options={'confirm_publish': True},
        broker_connection_timeout=3,
        broker_connection_retry_on_startup=True,
        broker_connection_max_retries=settings.rabbitmq_connection_max_attempts,
        task_publish_retry=True,
        timezone='UTC',
        enable_utc=True,
    )
    return app


app = create_celery_app(Settings())
