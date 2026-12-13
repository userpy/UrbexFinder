"""Publish Celery tasks without blocking the bot's asyncio event loop."""

import asyncio

from infrastructure.messaging.celery_app import (
    BOOTSTRAP_TASK, PHOTO_DELETE_TASK, TEST_TASK, app,
)

COMMAND_TASKS = frozenset((BOOTSTRAP_TASK, PHOTO_DELETE_TASK, TEST_TASK))


def publish_command_sync(*, task_name: str, message: dict, retries: int = 0):
    if task_name not in COMMAND_TASKS:
        raise ValueError(f"Unsupported command: {task_name!r}")
    if not isinstance(message, dict):
        raise ValueError("Command payload must be a JSON object.")
    message_id = message.get("message_id")
    if message_id is not None and not isinstance(message_id, str):
        raise ValueError("message_id must be a string or null.")
    # Queue declaration + publisher confirms must complete before an outbox row
    # is removed. Reusing an event ID provides traceability, not deduplication.
    return app.send_task(
        task_name, args=[message], task_id=message_id, retries=retries,
        mandatory=True,
    )


async def publish_command(*, task_name: str, message: dict):
    return await asyncio.to_thread(
        publish_command_sync, task_name=task_name, message=message,
    )
