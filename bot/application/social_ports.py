"""Persistence contract for place contributions; writes are atomic."""

from typing import Protocol, TypedDict

from domain.photos import PlacePhoto
from domain.ratings import PlaceRating
from domain.reviews import PlaceReview


class ReportResult(TypedDict):
    added: bool
    count: int
    hidden: bool
    not_found: bool


class CancelReportResult(TypedDict):
    deleted: bool
    count: int
    hidden: bool
    not_found: bool


class PlaceContributions(Protocol):
    async def save_rating(self, rating: PlaceRating) -> bool: ...
    async def remove_rating(self, place_id: int, user_id: int) -> bool: ...
    async def save_review(self, review: PlaceReview) -> bool: ...
    async def save_photo(self, photo: PlacePhoto) -> bool: ...
    async def delete_place_review(self, review_id: int, user_id: int) -> bool: ...
    async def delete_all_user_reviews(self, place_id: int, user_id: int) -> int: ...
    async def delete_all_user_photos(self, place_id: int, user_id: int) -> int: ...
    async def get_user_ratings_count(self, user_id: int) -> int: ...
    async def report_place_nonexistent(self, place_id: int, user_id: int) -> ReportResult:
        """Recheck eligibility and insert once, updating the count in one transaction."""
        ...
    async def cancel_place_nonexistent_report(self, place_id: int, user_id: int) -> CancelReportResult: ...
