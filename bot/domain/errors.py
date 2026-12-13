"""Business failures, independent of Telegram messages and HTTP codes."""


class DomainError(ValueError):
    pass


class InvalidRating(DomainError):
    pass


class EmptyReview(DomainError):
    pass


class InvalidCoordinates(DomainError):
    pass


class InvalidMediaReference(DomainError):
    pass


class InsufficientRatings(DomainError):
    def __init__(self, actual: int, required: int):
        self.actual = actual
        self.required = required
        super().__init__(f"At least {required} rated places required; got {actual}")
