"""Declare Celery queues and the DLQ before any producer or worker starts."""

from infrastructure.core.settings import get_messaging_settings
from infrastructure.messaging.celery_app import app, dead_letter_queue


def declare_topology():
    settings = get_messaging_settings()
    with app.connection_for_write() as connection:
        connection.ensure_connection(
            max_retries=settings.rabbitmq_connection_max_attempts,
            interval_start=settings.rabbitmq_connection_retry_delay_ms / 1000,
            interval_step=settings.rabbitmq_connection_retry_delay_ms / 1000,
            interval_max=5,
        )
        with connection.channel() as channel:
            dead_letter_queue()(channel).declare()
            for queue in app.conf.task_queues:
                queue(channel).declare()


if __name__ == "__main__":
    declare_topology()
