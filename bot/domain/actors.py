from dataclasses import dataclass


@dataclass(frozen=True)
class Actor:
    """An acting bot user; id is the Telegram user id, not users.id."""

    id: int
    role: str = "user"

    def owns(self, author_id: int) -> bool:
        return self.id == author_id
