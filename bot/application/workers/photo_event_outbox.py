"""Publish committed photo events; retain them when publication fails."""

from application.ports import CommandPublisher, PhotoEventOutbox


async def publish_pending_photo_events(
    outbox: PhotoEventOutbox, *, publish: CommandPublisher,
) -> None:
    """Publish at most 100 events, acknowledging each only after confirmation."""
    for _ in range(100):
        async with outbox.transaction() as pending:
            event = await pending.next_event()
            if event is None:
                return
            await publish(task_name=event.routing_key, message=event.payload)
            # A crash after publication can cause redelivery; deleting the same
            # S3 key again is safe. Failed publication must leave the event intact.
            await pending.remove(event.id)
