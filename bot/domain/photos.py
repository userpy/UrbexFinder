from dataclasses import dataclass
from typing import Literal

from .actors import Actor
from .errors import InvalidMediaReference
from .places import Place


@dataclass(frozen=True)
class MediaReference:
    kind: Literal["telegram", "s3"]
    key: str

    def __post_init__(self):
        if self.kind not in {"telegram", "s3"} or not self.key or not self.key.strip():
            raise InvalidMediaReference("Media must reference a Telegram file or an S3 object")


@dataclass(frozen=True)
class PlacePhoto:
    place_id: int
    author_id: int
    media: MediaReference
    id: int | None = None
    caption: str | None = None
    status: str = "published"
    author_name: str | None = None

    def can_delete(self, actor: Actor) -> bool:
        return actor.owns(self.author_id)

    def is_public(self, place: Place) -> bool:
        return self.place_id == place.id and self.status == "published" and place.is_public
