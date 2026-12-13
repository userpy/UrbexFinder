"""Move old JSON commands and Celery deliveries into the shared task queue."""

import json

from amqp.exceptions import NotFound
from kombu import Queue

from infrastructure.messaging.celery_app import TASK_EXCHANGE, TASK_NAMES, TASK_QUEUE, app
from infrastructure.messaging.celery_topology import declare_topology
from infrastructure.messaging.producer import publish_command_sync

# Drain retry first: a legacy TTL may move a message back to bot.commands.
LEGACY_QUEUES = (
    "bot.commands.retry", "bot.commands", "bot.celery.places", "bot.celery.photos",
)


def republish_celery_message(message):
    """Preserve the protocol, task ID, retries, ETA and expiry when rerouting."""
    if message.headers['task'] not in TASK_NAMES:
        raise ValueError(f"Unsupported Celery task: {message.headers['task']!r}")
    if message.content_type != 'application/json':
        raise ValueError("Only JSON Celery tasks can be migrated.")
    properties = {
        key: value for key, value in message.properties.items()
        if key in {'correlation_id', 'reply_to', 'priority', 'expiration',
                   'message_id', 'timestamp', 'type', 'app_id'}
    }
    with app.producer_or_acquire() as producer:
        producer.publish(
            message.body,
            exchange=TASK_EXCHANGE,
            routing_key=TASK_QUEUE,
            headers=dict(message.headers),
            content_type=message.content_type,
            content_encoding=message.content_encoding,
            delivery_mode=2,
            mandatory=True,
            declare=[app.amqp.queues[TASK_QUEUE]],
            retry=True,
            retry_policy=app.conf.task_publish_retry_policy,
            **properties,
        )


def migrate_message(message):
    """Acknowledge the legacy delivery only after confirmed Celery publication."""
    try:
        if (message.headers or {}).get('task'):
            republish_celery_message(message)
        else:
            payload = json.loads(message.body)
            if not isinstance(payload, dict):
                raise ValueError("Legacy command must contain a JSON object.")
            payload.setdefault("message_id", message.properties.get("message_id"))
            retries = max(0, int((message.headers or {}).get("x-retry-count", 0)))
            publish_command_sync(
                task_name=message.delivery_info["routing_key"],
                message=payload,
                retries=retries,
            )
    except Exception:
        message.reject(requeue=True)
        raise
    message.ack()


def main():
    # Stop legacy bot/worker first. DLQ entries remain available for inspection;
    # migrating them automatically could repeat intentionally failed commands.
    declare_topology()
    with app.connection_for_read() as connection:
        for name in LEGACY_QUEUES:
            with connection.channel() as channel:
                try:
                    channel.queue_declare(queue=name, passive=True)
                except NotFound:
                    continue
                queue = Queue(name, channel=channel)
                count = 0
                while (message := queue.get(no_ack=False)) is not None:
                    migrate_message(message)
                    count += 1
                print(f"{name}: migrated {count} commands")


if __name__ == "__main__":
    main()
