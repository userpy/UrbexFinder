"""Dependencies required by background operations, independent of adapters."""

from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from typing import Any, Protocol


class CatalogImporter(Protocol):
    async def seed_kml(self, path: str) -> None: ...
    async def seed_csv(self, path: str) -> None: ...
    async def deduplicate(self) -> None: ...
    async def update_addresses(self, path: str) -> None: ...


class CatalogIndexer(Protocol):
    async def reindex(self) -> None: ...


class PhotoStorage(Protocol):
    async def delete_object(self, key: str) -> None: ...


@dataclass(frozen=True)
class PhotoEvent:
    id: int
    routing_key: str
    payload: dict[str, Any]


class PhotoEventTransaction(Protocol):
    async def next_event(self) -> PhotoEvent | None: ...
    async def remove(self, event_id: int) -> None: ...


class PhotoEventOutbox(Protocol):
    def transaction(self) -> AbstractAsyncContextManager[PhotoEventTransaction]: ...


class CommandPublisher(Protocol):
    async def __call__(self, *, task_name: str, message: dict[str, Any]) -> Any: ...
