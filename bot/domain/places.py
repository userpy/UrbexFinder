from dataclasses import dataclass

from urbex_shared.domain import is_public_place

from .coordinates import Coordinates


@dataclass(frozen=True)
class Place:
    id: int | None
    name: str
    coordinates: Coordinates | None = None
    status: str = "pending"
    nonexistent_reports_count: int = 0

    @property
    def is_public(self) -> bool:
        return is_public_place(self.status, self.nonexistent_reports_count)
