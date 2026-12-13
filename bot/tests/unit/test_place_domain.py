from decimal import Decimal

import pytest

from domain.actors import Actor
from domain.coordinates import Coordinates
from domain.errors import (
    EmptyReview, InsufficientRatings, InvalidCoordinates, InvalidMediaReference, InvalidRating,
)
from domain.photos import MediaReference, PlacePhoto
from domain.places import Place
from domain.ratings import RatingSummary, RatingValue
from domain.reports import NonexistentReport
from domain.reviews import PlaceReview


@pytest.mark.parametrize("value", [0, -1, 6, True, 3.5, "5", None])
def test_invalid_rating_is_rejected(value):
    with pytest.raises(InvalidRating):
        RatingValue(value)


@pytest.mark.parametrize("value", [1, 2, 3, 4, 5])
def test_valid_rating(value):
    assert RatingValue(value).value == value


def test_weighted_rating_and_empty_summary():
    assert RatingSummary.calculate(5, 2, 3) == RatingSummary(5, 2, 3.333)
    assert RatingSummary.calculate(0, 0, 4) == RatingSummary(0, 0, 0)
    assert RatingSummary.calculate(3.666666, 3, 3.666666) == RatingSummary(3.67, 3, 3.667)


def test_coordinates_are_normalized():
    coordinates = Coordinates("55.1234565", "-180")
    assert coordinates.latitude == Decimal("55.123457")
    assert coordinates.longitude == Decimal("-180.000000")


@pytest.mark.parametrize("lat,lon", [
    (90.0000001, 0), (-90.1, 0), (0, 180.0000001), (0, -181),
    ("NaN", 0), (0, "Infinity"), (None, 0), ("bad", 0),
])
def test_invalid_coordinates_are_rejected_before_rounding(lat, lon):
    with pytest.raises(InvalidCoordinates):
        Coordinates(lat, lon)


@pytest.mark.parametrize("status,count,visible", [
    ("published", 9, True), ("published", 10, False),
    ("published", 11, False), ("pending", 0, False), ("rejected", 0, False),
])
def test_place_and_photo_visibility(status, count, visible):
    place = Place(42, "Factory", status=status, nonexistent_reports_count=count)
    photo = PlacePhoto(42, 1001, MediaReference("telegram", "file"))
    assert place.is_public is visible
    assert photo.is_public(place) is visible
    assert not PlacePhoto(42, 1001, photo.media, status="rejected").is_public(place)
    assert not photo.is_public(Place(43, "Another", status="published"))


def test_review_text_and_ownership():
    review = PlaceReview(42, 1001, "  Сохранилась лестница. \n")
    assert review.text == "Сохранилась лестница."
    assert review.can_delete(Actor(1001))
    assert not review.can_delete(Actor(1002, role="admin"))
    with pytest.raises(EmptyReview):
        PlaceReview(42, 1001, " \n")


def test_report_eligibility_and_ownership():
    with pytest.raises(InsufficientRatings) as failure:
        NonexistentReport.require_eligible(9)
    assert failure.value.actual == 9
    assert failure.value.required == 10
    NonexistentReport.require_eligible(10)
    NonexistentReport.require_eligible(11)
    report = NonexistentReport(42, 1001)
    assert report.can_cancel(Actor(1001))
    assert not report.can_cancel(Actor(1002))


@pytest.mark.parametrize("kind,key", [("telegram", ""), ("s3", "  "), ("unknown", "key")])
def test_invalid_media_reference(kind, key):
    with pytest.raises(InvalidMediaReference):
        MediaReference(kind, key)


def test_photo_ownership_does_not_depend_on_storage():
    for kind in ("telegram", "s3"):
        photo = PlacePhoto(42, 1001, MediaReference(kind, "key"))
        assert photo.can_delete(Actor(1001))
        assert not photo.can_delete(Actor(1002))
