"""PostgreSQL transactions and row locks for pending photo events."""

from contextlib import asynccontextmanager

from sqlalchemy import text

from application.ports import PhotoEvent


class SqlPhotoEventTransaction:
    def __init__(self, session):
        self.session = session

    async def next_event(self) -> PhotoEvent | None:
        result = await self.session.execute(text(
            "SELECT id, routing_key, payload FROM photo_event_outbox "
            "ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED"
        ))
        row = result.mappings().first()
        return PhotoEvent(**row) if row is not None else None

    async def remove(self, event_id: int) -> None:
        await self.session.execute(text(
            "DELETE FROM photo_event_outbox WHERE id=:id"
        ), {"id": event_id})


class SqlPhotoEventOutbox:
    def __init__(self, session_factory):
        self.session_factory = session_factory

    @asynccontextmanager
    async def transaction(self):
        # Keep the row lock until publication and removal have both completed.
        async with self.session_factory() as session:
            async with session.begin():
                yield SqlPhotoEventTransaction(session)
