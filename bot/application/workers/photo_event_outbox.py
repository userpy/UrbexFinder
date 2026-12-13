"""Publish committed photo events; retain them when RabbitMQ is unavailable."""
from sqlalchemy import text

from infrastructure.db.PgDb import AsyncDatabase
from infrastructure.messaging.producer import publish_command


async def publish_pending_photo_events(session_factory):
    # Lock one event per transaction, allowing multiple worker instances.
    for _ in range(100):
        async with session_factory() as session:
            async with session.begin():
                result = await session.execute(text(
                    "SELECT id, routing_key, payload FROM photo_event_outbox "
                    "ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED"
                ))
                event = result.mappings().first()
                if event is None:
                    return
                await publish_command(
                    task_name=event['routing_key'],
                    message=event['payload'],
                )
                # Publisher confirms arrive before removal. A crash can cause
                # redelivery; deleting the same S3 key again is safe.
                await session.execute(text(
                    "DELETE FROM photo_event_outbox WHERE id=:id"
                ), {'id': event['id']})


async def relay_photo_events(settings):
    """Publish one bounded batch; Celery Beat schedules the next invocation."""
    db = AsyncDatabase(
        pg_user=settings.postgres_user, pg_password=settings.postgres_password,
        pg_database=settings.postgres_db, pg_host=settings.postgres_host,
        pg_port=settings.postgres_port,
    )
    try:
        await db.connect()
        await publish_pending_photo_events(db.async_session)
    finally:
        await db.close()
