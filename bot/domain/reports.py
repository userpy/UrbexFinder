from dataclasses import dataclass

from urbex_shared.domain import (
    MIN_RATINGS_TO_REPORT_NONEXISTENT,
    can_report_nonexistent,
)

from .actors import Actor
from .errors import InsufficientRatings


@dataclass(frozen=True)
class NonexistentReport:
    place_id: int
    author_id: int

    @staticmethod
    def require_eligible(ratings_count: int) -> None:
        if not can_report_nonexistent(ratings_count):
            raise InsufficientRatings(ratings_count, MIN_RATINGS_TO_REPORT_NONEXISTENT)

    def can_cancel(self, actor: Actor) -> bool:
        return actor.owns(self.author_id)
