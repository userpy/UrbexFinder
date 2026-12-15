from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from application.places import PlacesService
from domain.actors import Actor
from domain.errors import EmptyReview, InsufficientRatings, InvalidRating
from domain.photos import MediaReference
from urbex_shared.domain import NONEXISTENT_HIDE_THRESHOLD

from presentation.place_social_service import PlaceSocialService
from presentation.places_view import PlacesView
from infrastructure.core.error_handler import catch_handler_errors
from infrastructure.db.PgDb import AsyncDatabase
from presentation.handlers.places import PAGE_SIZE, PlacesState

from presentation.events import log_event, track_handler

router = Router()


@router.callback_query(F.data.startswith("rate_"), StateFilter(PlacesState.industrial_and_abandoned_places))
@catch_handler_errors()
@track_handler
async def rate_place(callback: CallbackQuery, state: FSMContext, db: AsyncDatabase):
    _, place_id_raw, score_raw = callback.data.split("_")
    place_id = int(place_id_raw)
    score = int(score_raw)

    service = PlacesService(db.places)
    actor = Actor(callback.from_user.id)
    try:
        updated = (
            await service.remove_rating(place_id, actor)
            if score == 0 else await service.rate(place_id, actor, score)
        )
    except InvalidRating:
        updated = False
    log_event("rating_saved" if score else "rating_removed", callback.from_user.id,
              "success" if updated else "rejected", place_id)
    if not updated:
        await callback.answer("Не удалось сохранить оценку", show_alert=True)
        return

    info = await state.get_data()
    callback_data = PlaceSocialService.normalize_back_callback_data(info.get("callback_data"))
    search = info.get("search")

    try:
        await PlacesView.edit_place_description(
            message=callback.message,
            place_id=place_id,
            callback_data=callback_data,
            db=db,
            search=search,
            user_id=callback.from_user.id,
        )
    except TelegramBadRequest as error:
        if "message is not modified" not in str(error):
            raise

    if score == 0:
        await callback.answer("Оценка удалена")
    else:
        await callback.answer(f"Оценка {score}/5 сохранена")


@router.callback_query(
    F.data.startswith("place_missing_cancel_"),
    StateFilter(PlacesState.industrial_and_abandoned_places),
)
@catch_handler_errors()
@track_handler
async def cancel_place_missing_report(
    callback: CallbackQuery,
    state: FSMContext,
    db: AsyncDatabase,
):
    place_id = int(callback.data.split("_")[3])
    result = await PlacesService(db.places).cancel_missing_report(
        place_id=place_id,
        actor=Actor(callback.from_user.id),
    )
    log_event("missing_report", callback.from_user.id,
              "unavailable" if result["not_found"] else
              "success" if result.get("added") or result.get("deleted") else "unchanged", place_id)
    if result["not_found"]:
        await callback.answer("Место не найдено", show_alert=True)
        return

    if not result["deleted"]:
        await callback.answer("Отметка уже отменена", show_alert=True)
        return

    info = await state.get_data()
    callback_data = PlaceSocialService.normalize_back_callback_data(info.get("callback_data"))
    search = info.get("search")
    try:
        await PlacesView.edit_place_description(
            message=callback.message,
            place_id=place_id,
            callback_data=callback_data,
            db=db,
            search=search,
            user_id=callback.from_user.id,
        )
    except TelegramBadRequest as error:
        if "message is not modified" not in str(error):
            raise

    await callback.answer(f"Отметка отменена. Отметок: {result['count']}/{NONEXISTENT_HIDE_THRESHOLD}")


@router.callback_query(F.data.startswith("place_missing_"), StateFilter(PlacesState.industrial_and_abandoned_places))
@catch_handler_errors()
@track_handler
async def report_place_missing(callback: CallbackQuery, state: FSMContext, db: AsyncDatabase):
    place_id = int(callback.data.split("_")[2])
    try:
        result = await PlacesService(db.places).report_missing(
            place_id=place_id, actor=Actor(callback.from_user.id),
        )
    except InsufficientRatings as error:
        log_event("missing_report", callback.from_user.id, "rejected", place_id)
        await callback.answer(
            "Чтобы отметить место как несуществующее, сначала оцените "
            f"{error.required} мест. "
            f"Сейчас: {error.actual}/{error.required}",
            show_alert=True,
        )
        return

    log_event("missing_report", callback.from_user.id,
              "unavailable" if result["not_found"] else
              "success" if result.get("added") or result.get("deleted") else "unchanged", place_id)
    if result["not_found"]:
        await callback.answer("Место не найдено", show_alert=True)
        return

    if not result["added"]:
        await callback.answer("Вы уже отмечали это место", show_alert=True)
        return

    info = await state.get_data()
    callback_data = PlaceSocialService.normalize_back_callback_data(info.get("callback_data"))
    search = info.get("search")
    if result["hidden"]:
        try:
            await PlacesView.edit_place_description(
                message=callback.message,
                place_id=place_id,
                callback_data=callback_data,
                db=db,
                search=search,
                user_id=callback.from_user.id,
            )
        except TelegramBadRequest as error:
            if "message is not modified" not in str(error):
                raise
        await callback.answer("Спасибо! Место скрыто из поиска")
        return

    try:
        await PlacesView.edit_place_description(
            message=callback.message,
            place_id=place_id,
            callback_data=callback_data,
            db=db,
            search=search,
            user_id=callback.from_user.id,
        )
    except TelegramBadRequest as error:
        if "message is not modified" not in str(error):
            raise

    await callback.answer(f"Спасибо! Отметок: {result['count']}/{NONEXISTENT_HIDE_THRESHOLD}")


@router.callback_query(F.data.startswith("review_show_"), StateFilter(PlacesState.industrial_and_abandoned_places))
@catch_handler_errors()
@track_handler
async def show_place_reviews(callback: CallbackQuery, db: AsyncDatabase):
    _, _, place_id_raw, offset_raw = callback.data.split("_")
    place_id = int(place_id_raw)
    offset = max(0, int(offset_raw))
    await PlacesView.edit_reviews_page(
        message=callback.message,
        db=db,
        place_id=place_id,
        offset=offset,
        reviews_page_size=PAGE_SIZE,
        include_bulk_delete=True,
        include_single_delete=False,
    )
    await callback.answer()


@router.callback_query(F.data.startswith("review_del_all_"), StateFilter(PlacesState.industrial_and_abandoned_places))
@catch_handler_errors()
@track_handler
async def delete_all_my_reviews(callback: CallbackQuery, db: AsyncDatabase):
    _, _, _, place_id_raw, offset_raw = callback.data.split("_")
    place_id = int(place_id_raw)
    offset = max(0, int(offset_raw))
    deleted_count = await PlacesService(db.places).delete_own_reviews(
        place_id=place_id,
        actor=Actor(callback.from_user.id),
    )
    log_event("own_contributions_deleted", callback.from_user.id,
              "success" if deleted_count else "unchanged", place_id)
    if deleted_count == 0:
        await callback.answer("У вас нет отзывов для удаления", show_alert=True)
        return

    await PlacesView.edit_reviews_page(
        message=callback.message,
        db=db,
        place_id=place_id,
        offset=offset,
        reviews_page_size=PAGE_SIZE,
        include_bulk_delete=True,
        include_single_delete=False,
    )
    await callback.answer(f"Удалено отзывов: {deleted_count}")


@router.callback_query(F.data.startswith("review_del_"), StateFilter(PlacesState.industrial_and_abandoned_places))
@catch_handler_errors()
@track_handler
async def delete_my_review(callback: CallbackQuery, db: AsyncDatabase):
    _, _, place_id_raw, review_id_raw, offset_raw = callback.data.split("_")
    place_id = int(place_id_raw)
    review_id = int(review_id_raw)
    offset = max(0, int(offset_raw))

    deleted = await PlacesService(db.places).delete_review(review_id, Actor(callback.from_user.id))
    log_event("review_deleted", callback.from_user.id, "success" if deleted else "rejected", place_id)
    if not deleted:
        await callback.answer("Можно удалить только свой отзыв", show_alert=True)
        return

    await PlacesView.edit_reviews_page(
        message=callback.message,
        db=db,
        place_id=place_id,
        offset=offset,
        reviews_page_size=PAGE_SIZE,
        user_id=callback.from_user.id,
        include_bulk_delete=False,
        include_single_delete=True,
        normalize_offset=True,
    )
    await callback.answer("Отзыв удален")


@router.callback_query(F.data.startswith("review_back_"), StateFilter(PlacesState.industrial_and_abandoned_places))
@catch_handler_errors()
@track_handler
async def reviews_back_to_place(callback: CallbackQuery, state: FSMContext, db: AsyncDatabase):
    place_id = int(callback.data.split("_")[2])
    info = await state.get_data()
    callback_data = PlaceSocialService.normalize_back_callback_data(info.get("callback_data"))
    search = info.get("search")
    await PlacesView.edit_place_description(
        message=callback.message,
        place_id=place_id,
        callback_data=callback_data,
        db=db,
        search=search,
        user_id=callback.from_user.id,
    )
    await callback.answer()


@router.callback_query(F.data.startswith("photo_open_"), StateFilter(PlacesState.industrial_and_abandoned_places))
@catch_handler_errors()
@track_handler
async def open_place_media(callback: CallbackQuery, state: FSMContext):
    place_id = int(callback.data.split("_")[2])

    await state.update_data(
        social_place_id=place_id,
        social_message_id=callback.message.message_id,
        social_chat_id=callback.message.chat.id,
        social_prompt_message_id=None,
    )
    await state.set_state(PlacesState.awaiting_social_input)
    await callback.message.edit_reply_markup(reply_markup=PlaceSocialService.social_cancel_keyboard())
    await callback.answer("Отправьте текст отзыва или фото (можно с подписью)")


@router.callback_query(F.data.startswith("photo_show_"), StateFilter(PlacesState.industrial_and_abandoned_places))
@catch_handler_errors()
@track_handler
async def show_place_photos(callback: CallbackQuery, db: AsyncDatabase):
    _, _, place_id_raw, offset_raw = callback.data.split("_")
    place_id = int(place_id_raw)
    offset = max(0, int(offset_raw))
    shown = await PlacesView.show_photos_page(
        message=callback.message,
        db=db,
        place_id=place_id,
        offset=offset,
    )
    log_event("photos_viewed", callback.from_user.id, "success" if shown else "empty", place_id)
    if not shown:
        await callback.answer("Пока нет фото", show_alert=True)
        return
    await callback.answer()


@router.callback_query(F.data.startswith("photo_del_all_"), StateFilter(PlacesState.industrial_and_abandoned_places))
@catch_handler_errors()
@track_handler
async def delete_all_my_photos(
    callback: CallbackQuery,
    state: FSMContext,
    db: AsyncDatabase,
):
    _, _, _, place_id_raw, _ = callback.data.split("_")
    place_id = int(place_id_raw)
    deleted_count = await PlacesService(db.places).delete_own_photos(
        place_id=place_id,
        actor=Actor(callback.from_user.id),
    )
    log_event("own_contributions_deleted", callback.from_user.id,
              "success" if deleted_count else "unchanged", place_id)
    if deleted_count == 0:
        await callback.answer("У вас нет фото для удаления", show_alert=True)
        return

    info = await state.get_data()
    callback_data = PlaceSocialService.normalize_back_callback_data(info.get("callback_data"))
    search = info.get("search")
    try:
        await PlacesView.edit_place_description(
            message=callback.message,
            place_id=place_id,
            callback_data=callback_data,
            db=db,
            search=search,
            user_id=callback.from_user.id,
        )
    except TelegramBadRequest:
        try:
            await callback.message.delete()
        except TelegramBadRequest:
            pass
        await PlacesView.view_place_description(
            message=callback.message,
            place_id=place_id,
            callback_data=callback_data,
            db=db,
            search=search,
            user_id=callback.from_user.id,
        )
    await callback.answer(f"Удалено фото: {deleted_count}")


@router.callback_query(F.data.startswith("photo_back_"), StateFilter(PlacesState.industrial_and_abandoned_places))
@catch_handler_errors()
@track_handler
async def photos_back_to_place(callback: CallbackQuery, state: FSMContext, db: AsyncDatabase):
    place_id = int(callback.data.split("_")[2])
    info = await state.get_data()
    callback_data = PlaceSocialService.normalize_back_callback_data(info.get("callback_data"))
    search = info.get("search")
    try:
        await PlacesView.edit_place_description(
            message=callback.message,
            place_id=place_id,
            callback_data=callback_data,
            db=db,
            search=search,
            user_id=callback.from_user.id,
        )
    except TelegramBadRequest:
        try:
            await callback.message.delete()
        except TelegramBadRequest:
            pass
        await PlacesView.view_place_description(
            message=callback.message,
            place_id=place_id,
            callback_data=callback_data,
            db=db,
            search=search,
            user_id=callback.from_user.id,
        )
    await callback.answer()


@router.callback_query(
    F.data == "social_cancel",
    StateFilter(PlacesState.awaiting_social_input),
)
@catch_handler_errors()
@track_handler
async def cancel_social_action_callback(callback: CallbackQuery, state: FSMContext, db: AsyncDatabase):
    await PlaceSocialService.finish_social_action(
        message=callback.message,
        state=state,
        db=db,
        user_id=callback.from_user.id,
        target_state=PlacesState.industrial_and_abandoned_places,
        delete_current_message=False,
    )
    await callback.answer()


@router.message(StateFilter(PlacesState.awaiting_social_input), F.text)
@catch_handler_errors()
@track_handler
async def save_review(message: Message, state: FSMContext, db: AsyncDatabase):
    info = await state.get_data()
    place_id = info.get("social_place_id")
    social_message_id = info.get("social_message_id")
    social_chat_id = info.get("social_chat_id")
    social_prompt_message_id = info.get("social_prompt_message_id")
    callback_data = PlaceSocialService.normalize_back_callback_data(info.get("callback_data"))
    search = info.get("search")
    user_name = message.from_user.username or message.from_user.full_name
    try:
        added = await PlacesService(db.places).add_review(
            place_id=int(place_id),
            actor=Actor(message.from_user.id),
            text=message.text or "",
            author_name=user_name,
        )
    except EmptyReview:
        log_event("review_saved", message.from_user.id, "rejected", place_id)
        await message.answer("Отзыв не может быть пустым. Отправьте текст отзыва.")
        return
    await state.set_state(PlacesState.industrial_and_abandoned_places)
    log_event("review_saved", message.from_user.id, "success" if added else "rejected", place_id)
    if not added:
        await message.answer("Не удалось сохранить отзыв.")
        return

    if social_prompt_message_id is not None:
        await PlaceSocialService.delete_message_by_id_safely(message=message, message_id=int(social_prompt_message_id))
    await PlaceSocialService.delete_chat_message_safely(message=message)
    if social_message_id is not None and social_chat_id is not None:
        try:
            await PlacesView.edit_place_description_by_ids(
                bot=message.bot,
                chat_id=int(social_chat_id),
                message_id=int(social_message_id),
                place_id=place_id,
                callback_data=callback_data,
                db=db,
                search=search,
                user_id=message.from_user.id,
            )
            return
        except TelegramBadRequest as error:
            if "message is not modified" in str(error):
                return

    await PlacesView.view_place_description(
        message=message,
        place_id=place_id,
        callback_data=callback_data,
        db=db,
        search=search,
        user_id=message.from_user.id,
    )


@router.message(StateFilter(PlacesState.awaiting_social_input), F.photo)
@catch_handler_errors()
@track_handler
async def save_photo(message: Message, state: FSMContext, db: AsyncDatabase):
    info = await state.get_data()
    place_id = info.get("social_place_id")
    social_message_id = info.get("social_message_id")
    social_chat_id = info.get("social_chat_id")
    social_prompt_message_id = info.get("social_prompt_message_id")
    callback_data = PlaceSocialService.normalize_back_callback_data(info.get("callback_data"))
    search = info.get("search")
    user_name = message.from_user.username or message.from_user.full_name

    file_id = message.photo[-1].file_id
    added = await PlacesService(db.places).add_photo(
        place_id=int(place_id),
        actor=Actor(message.from_user.id),
        author_name=user_name,
        media=MediaReference("telegram", file_id),
        caption=message.caption,
    )
    await state.set_state(PlacesState.industrial_and_abandoned_places)
    log_event("photo_saved", message.from_user.id, "success" if added else "rejected", place_id)
    if not added:
        await message.answer("Не удалось сохранить фото.")
        return

    await message.answer("Фото добавлено в карточку места.")

    if social_prompt_message_id is not None:
        await PlaceSocialService.delete_message_by_id_safely(message=message, message_id=int(social_prompt_message_id))
    await PlaceSocialService.delete_chat_message_safely(message=message)
    if social_message_id is not None and social_chat_id is not None:
        try:
            await PlacesView.edit_place_description_by_ids(
                bot=message.bot,
                chat_id=int(social_chat_id),
                message_id=int(social_message_id),
                place_id=place_id,
                callback_data=callback_data,
                db=db,
                search=search,
                user_id=message.from_user.id,
            )
            return
        except TelegramBadRequest as error:
            if "message is not modified" in str(error):
                return

    await PlacesView.view_place_description(
        message=message,
        place_id=place_id,
        callback_data=callback_data,
        db=db,
        search=search,
        user_id=message.from_user.id,
    )


@router.message(StateFilter(PlacesState.awaiting_social_input))
@catch_handler_errors()
@track_handler
async def social_input_expected(message: Message, state: FSMContext, db: AsyncDatabase):
    await PlaceSocialService.finish_social_action(
        message=message,
        state=state,
        db=db,
        user_id=message.from_user.id,
        target_state=PlacesState.industrial_and_abandoned_places,
        delete_current_message=True,
    )
