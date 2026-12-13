"""User actions on places, independent of Telegram and database adapters."""

from domain.actors import Actor
from domain.photos import MediaReference, PlacePhoto
from domain.ratings import PlaceRating, RatingValue
from domain.reports import NonexistentReport
from domain.reviews import PlaceReview

from .social_ports import CancelReportResult, PlaceContributions, ReportResult


class PlacesService:
    def __init__(self, contributions: PlaceContributions):
        self.contributions = contributions

    async def rate(self, place_id: int, actor: Actor, score: int) -> bool:
        rating = PlaceRating(place_id, actor.id, RatingValue(score))
        return await self.contributions.save_rating(rating)

    async def remove_rating(self, place_id: int, actor: Actor) -> bool:
        return await self.contributions.remove_rating(place_id=place_id, user_id=actor.id)

    async def add_review(
        self, place_id: int, actor: Actor, text: str, author_name: str | None = None,
    ) -> bool:
        review = PlaceReview(place_id, actor.id, text, author_name=author_name)
        return await self.contributions.save_review(review)

    async def add_photo(
        self, place_id: int, actor: Actor, media: MediaReference,
        caption: str | None = None, author_name: str | None = None,
    ) -> bool:
        photo = PlacePhoto(place_id, actor.id, media, caption=caption, author_name=author_name)
        return await self.contributions.save_photo(photo)

    async def delete_review(self, review_id: int, actor: Actor) -> bool:
        return await self.contributions.delete_place_review(review_id=review_id, user_id=actor.id)

    async def delete_own_reviews(self, place_id: int, actor: Actor) -> int:
        return await self.contributions.delete_all_user_reviews(place_id=place_id, user_id=actor.id)

    async def delete_own_photos(self, place_id: int, actor: Actor) -> int:
        return await self.contributions.delete_all_user_photos(place_id=place_id, user_id=actor.id)

    async def report_missing(self, place_id: int, actor: Actor) -> ReportResult:
        count = await self.contributions.get_user_ratings_count(user_id=actor.id)
        NonexistentReport.require_eligible(count)
        report = NonexistentReport(place_id, actor.id)
        return await self.contributions.report_place_nonexistent(
            place_id=report.place_id, user_id=report.author_id,
        )

    async def cancel_missing_report(self, place_id: int, actor: Actor) -> CancelReportResult:
        # Cancellation remains available even if the user has since removed ratings.
        return await self.contributions.cancel_place_nonexistent_report(
            place_id=place_id, user_id=actor.id,
        )
