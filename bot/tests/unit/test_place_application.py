from unittest.mock import AsyncMock

import pytest

from application.places import PlacesService
from application.social_ports import PlaceContributions
from domain.actors import Actor
from domain.errors import EmptyReview, InsufficientRatings, InvalidRating
from domain.photos import MediaReference


async def test_rating_and_removal_are_distinct_actions():
    repository = AsyncMock(spec=PlaceContributions)
    service = PlacesService(repository)
    await service.rate(42, Actor(1001), 5)
    rating = repository.save_rating.call_args.args[0]
    assert (rating.place_id, rating.author_id, rating.score.value) == (42, 1001, 5)
    with pytest.raises(InvalidRating):
        await service.rate(42, Actor(1001), 0)
    repository.save_rating.assert_awaited_once()
    await service.remove_rating(42, Actor(1001))
    repository.remove_rating.assert_awaited_once_with(place_id=42, user_id=1001)


async def test_reviews_are_validated_before_persistence():
    repository = AsyncMock(spec=PlaceContributions)
    service = PlacesService(repository)
    with pytest.raises(EmptyReview):
        await service.add_review(42, Actor(1001), " \n")
    repository.save_review.assert_not_awaited()
    await service.add_review(42, Actor(1001), "  Хорошее место  ", "Alice")
    review = repository.save_review.call_args.args[0]
    assert (review.text, review.author_id, review.author_name) == ("Хорошее место", 1001, "Alice")


async def test_photos_keep_the_author_and_publish_immediately():
    repository = AsyncMock(spec=PlaceContributions)
    await PlacesService(repository).add_photo(
        42, Actor(1001), MediaReference("telegram", "file-id"), caption="Вход",
    )
    photo = repository.save_photo.call_args.args[0]
    assert (photo.author_id, photo.media.key, photo.status) == (1001, "file-id", "published")
    assert photo.caption == "Вход"


async def test_report_cannot_bypass_eligibility_outside_telegram():
    repository = AsyncMock(spec=PlaceContributions)
    repository.get_user_ratings_count.return_value = 9
    service = PlacesService(repository)
    with pytest.raises(InsufficientRatings):
        await service.report_missing(42, Actor(1001))
    repository.report_place_nonexistent.assert_not_awaited()
    repository.get_user_ratings_count.return_value = 10
    await service.report_missing(42, Actor(1001))
    repository.report_place_nonexistent.assert_awaited_once_with(place_id=42, user_id=1001)


async def test_cancellation_does_not_require_ratings():
    repository = AsyncMock(spec=PlaceContributions)
    await PlacesService(repository).cancel_missing_report(42, Actor(1001))
    repository.get_user_ratings_count.assert_not_awaited()
    repository.cancel_place_nonexistent_report.assert_awaited_once_with(place_id=42, user_id=1001)


async def test_deletion_is_scoped_to_the_actor():
    repository = AsyncMock(spec=PlaceContributions)
    service = PlacesService(repository)
    await service.delete_review(12, Actor(1001))
    await service.delete_own_reviews(42, Actor(1001))
    await service.delete_own_photos(42, Actor(1001))
    repository.delete_place_review.assert_awaited_once_with(review_id=12, user_id=1001)
    repository.delete_all_user_reviews.assert_awaited_once_with(place_id=42, user_id=1001)
    repository.delete_all_user_photos.assert_awaited_once_with(place_id=42, user_id=1001)
