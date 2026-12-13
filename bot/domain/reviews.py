from dataclasses import dataclass

from .actors import Actor
from .errors import EmptyReview


@dataclass(frozen=True)
class PlaceReview:
    place_id: int
    author_id: int
    text: str
    id: int | None = None
    status: str = "published"
    author_name: str | None = None

    def __post_init__(self):
        text = (self.text or "").strip()
        if not text:
            raise EmptyReview("Review text cannot be empty")
        object.__setattr__(self, "text", text)

    def can_delete(self, actor: Actor) -> bool:
        return actor.owns(self.author_id)
