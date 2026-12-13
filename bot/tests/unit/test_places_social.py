from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from presentation.handlers.places_social import rate_place, report_place_missing


async def test_nonexistent_report_requires_ten_user_ratings():
    places = SimpleNamespace(
        get_user_ratings_count=AsyncMock(return_value=9),
        report_place_nonexistent=AsyncMock(),
    )
    callback = SimpleNamespace(
        data="place_missing_42",
        from_user=SimpleNamespace(id=1001),
        answer=AsyncMock(),
    )

    await report_place_missing.__wrapped__(
        callback=callback,
        state=SimpleNamespace(),
        db=SimpleNamespace(places=places),
    )

    callback.answer.assert_awaited_once_with(
        "Чтобы отметить место как несуществующее, сначала оцените 10 мест. "
        "Сейчас: 9/10",
        show_alert=True,
    )
    places.report_place_nonexistent.assert_not_awaited()


async def test_nonexistent_report_is_allowed_after_ten_user_ratings():
    places = SimpleNamespace(
        get_user_ratings_count=AsyncMock(return_value=10),
        report_place_nonexistent=AsyncMock(
            return_value={
                "added": False,
                "count": 1,
                "hidden": False,
                "not_found": False,
            }
        ),
    )
    callback = SimpleNamespace(
        data="place_missing_42",
        from_user=SimpleNamespace(id=1001),
        answer=AsyncMock(),
    )

    await report_place_missing.__wrapped__(
        callback=callback,
        state=SimpleNamespace(),
        db=SimpleNamespace(places=places),
    )

    places.report_place_nonexistent.assert_awaited_once_with(
        place_id=42,
        user_id=1001,
    )
    callback.answer.assert_awaited_once_with(
        "Вы уже отмечали это место",
        show_alert=True,
    )


@pytest.mark.parametrize("score", [0, 5, 6])
async def test_rating_callback_translates_zero_to_removal(score):
    places = SimpleNamespace(
        save_rating=AsyncMock(return_value=False),
        remove_rating=AsyncMock(return_value=False),
    )
    callback = SimpleNamespace(
        data=f"rate_42_{score}", from_user=SimpleNamespace(id=1001), answer=AsyncMock(),
    )
    await rate_place.__wrapped__(callback, SimpleNamespace(), SimpleNamespace(places=places))
    if score == 0:
        places.remove_rating.assert_awaited_once_with(place_id=42, user_id=1001)
        places.save_rating.assert_not_awaited()
    elif score == 5:
        places.save_rating.assert_awaited_once()
        assert places.save_rating.call_args.args[0].score.value == 5
        places.remove_rating.assert_not_awaited()
    else:
        places.save_rating.assert_not_awaited()
        places.remove_rating.assert_not_awaited()
    callback.answer.assert_awaited_once_with("Не удалось сохранить оценку", show_alert=True)
