"""Celery transport, routing and schedules shared by producers and workers."""

from urllib.parse import quote

from celery import Celery
from celery.schedules import schedule
from kombu import Exchange, Queue

from infrastructure.core.settings import MessagingSettings, get_messaging_settings

TASK_QUEUE = "urbexfinder.tasks"
RENOVATION_TASK_QUEUE = "urbexfinder.renovation"
RENOVATION_SYNC_TASK = "renovation.sync"
DEAD_LETTER_QUEUE = "bot.commands.dead"
DEAD_LETTER_EXCHANGE = Exchange("bot.commands.dead.exchange", type="topic", durable=True)
TASK_EXCHANGE = Exchange("urbexfinder", type="direct", durable=True)

BOOTSTRAP_TASK = "places.bootstrap.requested"
PHOTO_DELETE_TASK = "places.photo.s3.delete"
TEST_TASK = "places.bootstrap.test"
CATALOG_SYNC_TASK = "places.catalog.sync"
PHOTO_OUTBOX_TASK = "places.photo.outbox.publish"
TASK_NAMES = frozenset((
    BOOTSTRAP_TASK, PHOTO_DELETE_TASK, TEST_TASK, CATALOG_SYNC_TASK, PHOTO_OUTBOX_TASK,
))


def task_queues():
    return (
        Queue(
            TASK_QUEUE,
            exchange=TASK_EXCHANGE,
            routing_key=TASK_QUEUE,
            durable=True,
            queue_arguments={"x-dead-letter-exchange": DEAD_LETTER_EXCHANGE.name},
        ),
        Queue(
            RENOVATION_TASK_QUEUE,
            exchange=TASK_EXCHANGE,
            routing_key=RENOVATION_TASK_QUEUE,
            durable=True,
            queue_arguments={"x-dead-letter-exchange": DEAD_LETTER_EXCHANGE.name},
        ),
    )


def dead_letter_queue():
    return Queue(
        DEAD_LETTER_QUEUE, exchange=DEAD_LETTER_EXCHANGE, routing_key="#", durable=True,
    )


def create_celery_app(settings: MessagingSettings) -> Celery:
    host = settings.rabbitmq_host
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    broker = (
        f"amqp://{quote(settings.rabbitmq_user, safe='')}:"
        f"{quote(settings.rabbitmq_password, safe='')}@{host}:"
        f"{settings.rabbitmq_port}/{quote(settings.rabbitmq_vhost, safe='')}"
    )
    app = Celery("urbexfinder", broker=broker, include=["infrastructure.messaging.tasks"])
    app.conf.update(
        task_queues=task_queues(),
        task_default_queue=TASK_QUEUE,
        task_default_exchange=TASK_EXCHANGE.name,
        task_default_exchange_type="direct",
        task_default_routing_key=TASK_QUEUE,
        task_create_missing_queues=False,
        # A direct queue alone lets Celery publish via RabbitMQ's default
        # exchange (""). Set both fields so tasks really use our named exchange.
        task_routes={
            RENOVATION_SYNC_TASK: {
                "queue": RENOVATION_TASK_QUEUE,
                "exchange": TASK_EXCHANGE.name,
                "routing_key": RENOVATION_TASK_QUEUE,
            },
            "*": {
                "queue": TASK_QUEUE,
                "exchange": TASK_EXCHANGE.name,
                "routing_key": TASK_QUEUE,
            },
        },
        task_serializer="json",
        accept_content=["json"],
        task_default_delivery_mode="persistent",
        task_ignore_result=True,
        task_acks_late=True,
        task_reject_on_worker_lost=True,
        worker_concurrency=2,
        worker_prefetch_multiplier=1,
        worker_redirect_stdouts=False,
        broker_transport_options={"confirm_publish": True},
        broker_connection_timeout=3,
        broker_connection_retry_on_startup=True,
        broker_connection_max_retries=settings.rabbitmq_connection_max_attempts,
        task_publish_retry=True,
        task_publish_retry_policy={
            "max_retries": settings.rabbitmq_connection_max_attempts,
            "interval_start": settings.rabbitmq_connection_retry_delay_ms / 1000,
            "interval_step": settings.rabbitmq_connection_retry_delay_ms / 1000,
            "interval_max": 5,
        },
        beat_schedule={
            "refresh-catalog": {
                "task": CATALOG_SYNC_TASK,
                "schedule": settings.celery_catalog_sync_interval_seconds,
                "options": {
                    "expires": settings.celery_catalog_sync_interval_seconds,
                    "mandatory": True,
                },
            },
            "publish-photo-outbox": {
                "task": PHOTO_OUTBOX_TASK,
                "schedule": settings.celery_photo_outbox_interval_seconds,
                "options": {
                    "expires": settings.celery_photo_outbox_interval_seconds,
                    "mandatory": True,
                },
            },
            "check-renovation-sync": {
                "task": RENOVATION_SYNC_TASK,
                "schedule": schedule(60),
                "options": {
                    "expires": 60,
                    "mandatory": True,
                },
            },
        },
        timezone="UTC",
        enable_utc=True,
    )
    return app


# Configuration needs only broker settings, not Telegram, S3 or database credentials.
app = create_celery_app(get_messaging_settings())
