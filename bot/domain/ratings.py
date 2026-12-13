from dataclasses import dataclass

from .errors import InvalidRating


@dataclass(frozen=True)
class RatingValue:
    value: int

    def __post_init__(self):
        if type(self.value) is not int or not 1 <= self.value <= 5:
            raise InvalidRating("Rating must be an integer from 1 to 5")


@dataclass(frozen=True)
class PlaceRating:
    place_id: int
    author_id: int
    score: RatingValue


@dataclass(frozen=True)
class RatingSummary:
    average: float
    count: int
    weighted: float

    @classmethod
    def calculate(cls, average: float, count: int, global_average: float) -> "RatingSummary":
        """Use ten prior votes, preserving the catalog's existing ranking formula."""
        if count < 0:
            raise ValueError("Rating count cannot be negative")
        if count == 0:
            return cls(0.0, 0, 0.0)
        prior_votes = 10.0
        weighted = (
            count / (count + prior_votes) * average
            + prior_votes / (count + prior_votes) * global_average
        )
        return cls(round(average, 2), count, round(weighted, 3))
